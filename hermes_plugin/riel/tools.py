"""Tool handlers — the six-tool Riel plugin surface (v6).

Every task handler calls the **bundled v6 engine** through ONE public function,
`_call_engine(resource, action, args, worktree, timeout=60.0)`, which invokes
`engine.dispatch(request, worktree)` in-process (the fast path, ~1 ms per
call, no chdir and no global stream redirection) and falls back to the CLI
subprocess shape `run.py --worktree DIR '<json request>'` only when the engine
module cannot be imported. The engine stays the sole writer of `.riel/`: runs
and the project live as canonical JSON (`.riel/runs/<slug>.json`,
`.riel/project.json`), and shapings live as editable Markdown in
`.riel/shapings/<slug>.md` — the engine renders a run's Markdown in memory on
request; no `.md` view is written to disk for runs or the project.

The surface is SIX typed tools:

  * `riel_guide`   — the prose (no engine call);
  * `riel_project` — create | update | status | validate;
  * `riel_shape`   — create | update | validate | status | list;
  * `riel_run`     — create | status | list | validate | update | activate |
                     pause | resume | supersede | abandon | archive | slice;
  * `riel_note`    — gate runs (evidence by command, automatic proves) and
                     text/decision/open/close notes;
  * `riel_clean`   — archive .riel/ by default, `force=true` wipes it.

The envelope to the model is always one flat JSON object:

  * success: `{"tool": ..., "worktree": ..., "ok": true, ...fields}`
  * failure: `{"tool": ..., "worktree": ..., "ok": false, "error": "..."}`

Handlers never raise: every exception becomes an `ok: false` envelope. Unknown
parameters are refused BEFORE the engine is touched, with the accepted list.
The `tools` group switch is enforced both by the Hermes `check_fn` and here.

Stdlib only, and importable outside Hermes: nothing imports Hermes at module
level, so the repo suite drives these handlers directly.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys

try:  # a package import when the host loaded us as one …
    from . import _load, todos as _todos
except ImportError:  # … and a by-path load when it did not (repo suite, dashboard)
    def _sibling_load(filename: str):
        spec = importlib.util.spec_from_file_location(
            "riel_plugin_" + filename,
            os.path.join(os.path.dirname(__file__), filename))
        if spec is None or spec.loader is None:
            raise ImportError("cannot load Riel sibling module: " + filename)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    _load = _sibling_load("_load.py")
    _todos = _sibling_load("todos.py")

ENGINE = _load.ENGINE
TIMEOUT_SECS = 60
ENGINE_MISSING_HINT = "reinstall the plugin: hermes plugins update riel"

PROJECT_VERBS = ("create", "update", "status", "validate")
SHAPE_VERBS = ("create", "update", "validate", "status", "list")
RUN_VERBS = (
    "create", "status", "list", "validate", "update",
    "activate", "pause", "resume", "supersede", "abandon", "archive", "slice",
)
TERMINAL_LIFECYCLES = ("done", "superseded", "abandoned")

# Accepted parameter names per tool. These are mirrored EXACTLY by
# `schemas.build_schemas` (properties keys); the test suite asserts equality so
# a schema that forgets a handler parameter can never reject it before the
# handler runs.
GUIDE_ARG_KEYS = ("topic", "section", "full", "worktree")
PROJECT_ARG_KEYS = ("verb", "title", "nodes", "spec", "force", "worktree")
SHAPE_ARG_KEYS = (
    "verb", "slug", "spec", "question", "answer", "force", "allow_invalid",
    "worktree",
)
RUN_ARG_KEYS = (
    "verb", "slug", "run", "phase", "by", "reason", "spec", "objective",
    "title", "activate", "force", "reset_baseline", "worktree",
)
NOTE_ARG_KEYS = (
    "run", "slug", "gates", "command", "covering", "claims", "partial",
    "timeout", "text", "decision", "open", "settled_by", "close", "answer",
    "evidence", "worktree",
)
CLEAN_ARG_KEYS = ("force", "worktree")

ACCEPTED = {
    "riel_guide": GUIDE_ARG_KEYS,
    "riel_project": PROJECT_ARG_KEYS,
    "riel_shape": SHAPE_ARG_KEYS,
    "riel_run": RUN_ARG_KEYS,
    "riel_note": NOTE_ARG_KEYS,
    "riel_clean": CLEAN_ARG_KEYS,
}

# ------------------------------------------------------------------ envelope --


def _dump(payload) -> str:
    """JSON for the caller (handlers always return a JSON string)."""
    if isinstance(payload, str):
        return payload
    return json.dumps(payload, ensure_ascii=False)


def _ok(tool: str, worktree: str, **fields) -> dict:
    payload = {"tool": tool, "worktree": worktree, "ok": True}
    payload.update(fields)
    return payload


def _err(tool: str, worktree: str, message: str, **fields) -> dict:
    payload = {"tool": tool, "worktree": worktree, "ok": False, "error": str(message)}
    payload.update(fields)
    return payload


def _worktree(args: dict, kwargs: dict) -> str:
    return _load.worktree(kwargs, args.get("worktree"))


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _unknown_error(args: dict, allowed: tuple, tool: str, worktree: str):
    unknown = sorted(set(args) - set(allowed))
    if not unknown:
        return None
    names = ", ".join("'{}'".format(key) for key in unknown)
    return _err(
        tool, worktree,
        "unknown parameter {} for {} (accepted: {})".format(
            names, tool, ", ".join(sorted(allowed))),
        accepted=list(allowed),
    )


# -------------------------------------------------------------------- engine --

_ENGINE: dict = {"module": None}


def _engine():
    """The bundled v6 engine loaded in-process; None when it cannot load — YET.

    Only a SUCCESSFUL load that exposes `dispatch` is cached. A failed load is
    retried on the next call so a half-written update (`hermes plugins update`)
    never poisons the loader for the life of the process.
    """
    if _ENGINE["module"] is not None:
        return _ENGINE["module"]
    try:
        spec = importlib.util.spec_from_file_location("riel_engine", str(ENGINE))
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception:
        return None
    if not callable(getattr(module, "dispatch", None)):
        return None
    _ENGINE["module"] = module
    return module


def _call_engine(resource: str, action: str, args, worktree: str,
                 timeout: float = TIMEOUT_SECS) -> dict:
    """Call the engine's `dispatch(request, worktree)`; ALWAYS return a dict.

    Fast path: in-process `dispatch` (explicit worktree, no shared state).
    Fallback: `python3 run.py --worktree DIR '<json request>'` bounded by
    `timeout`. Every error or exception is a clean `{"ok": False, "error": ...}`;
    nothing here raises or returns a traceback.
    """
    wt = str(worktree or "")
    request = {
        "resource": str(resource),
        "action": str(action),
        "args": dict(args or {}),
    }
    engine = _engine()
    if engine is not None and callable(getattr(engine, "dispatch", None)):
        try:
            result = engine.dispatch(request, wt)
        except Exception as exc:
            return {"ok": False, "error": "{}: {}".format(type(exc).__name__, exc)}
        if isinstance(result, dict):
            return result
        return {"ok": False, "error": "engine dispatch did not return an object"}
    try:
        proc = subprocess.run(
            [sys.executable, str(ENGINE), "--worktree", wt,
             json.dumps(request, ensure_ascii=False)],
            cwd=wt if os.path.isdir(wt) else None,
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "the engine timed out after {}s".format(timeout)}
    except Exception as exc:
        return {"ok": False, "error": "{}: {}".format(type(exc).__name__, exc)}
    raw = (proc.stdout or "").strip()
    if not raw:
        return {
            "ok": False,
            "error": (proc.stderr or "").strip() or "engine did not return JSON",
        }
    try:
        parsed = json.loads(raw)
    except ValueError:
        # CLI contract is one JSON line; be forgiving if extra noise preceded it.
        lines = [line for line in raw.splitlines() if line.strip()]
        try:
            parsed = json.loads(lines[-1]) if lines else None
        except ValueError:
            parsed = None
    if not isinstance(parsed, dict):
        return {
            "ok": False,
            "error": (proc.stderr or "").strip() or "engine did not return JSON",
        }
    return parsed


# -------------------------------------------------------------------- todos --

def _sync_enabled() -> bool:
    try:
        return bool(_load.settings().read_bool("sync_todos", True))
    except Exception:
        return True


def _session_id(kwargs: dict) -> str:
    return str(kwargs.get("session_id") or "")


def _has_todo_store(session_id: str) -> bool:
    try:
        return _todos._store_for(_todos._CONTEXT.get("context"), session_id) is not None
    except Exception:
        return False


def _sync_contract_todos(contract, rows, slug, worktree: str, session_id: str) -> None:
    """Publish (or clear) ONE contract's rows in the session TodoStore.

    Only a real store is touched: when no store is reachable `_store_for`
    returns None and this is a silent no-op (no warnings, no extra engine call).
    Terminal lifecycles clear `riel-<slug>-*` rows so no checks are left hanging.
    """
    if not _sync_enabled():
        return
    contract = contract if isinstance(contract, dict) else {}
    target = _text(slug) or _text(contract.get("slug"))
    if not target:
        return
    try:
        lifecycle = contract.get("lifecycle")
        if lifecycle in TERMINAL_LIFECYCLES:
            _todos.synchronize(items=[], slug=target, session_id=session_id)
            return
        if not isinstance(rows, list):
            if not _has_todo_store(session_id):
                return
            res = _call_engine(
                "run", "status",
                {"slug": target, "include_todos": True}, worktree,
            )
            if isinstance(res, dict) and res.get("ok"):
                inner = res.get("contract")
                if isinstance(inner, dict):
                    rows = inner.get("todos")
        if isinstance(rows, list):
            _todos.synchronize(items=rows, slug=target, session_id=session_id)
    except Exception:
        # TodoStore is a side effect; it must never break a tool response.
        pass


def _clear_all_todos(session_id: str) -> None:
    if not _sync_enabled():
        return
    try:
        _todos.synchronize(clear=True, session_id=session_id)
    except Exception:
        pass


def _clean_contract(contract):
    """A status dict without the internal `todos` projection."""
    if not isinstance(contract, dict):
        return contract
    clean = dict(contract)
    clean.pop("todos", None)
    return clean


# ------------------------------------------------------------------- parsers --

def _merge_spec(args: dict, extra_keys=("objective", "title")) -> dict:
    raw = args.get("spec")
    spec = dict(raw) if isinstance(raw, dict) else {}
    for key in extra_keys:
        if key in args and args[key] is not None:
            spec[key] = args[key]
    return spec


def _resolve_slug(args: dict, tool: str, worktree: str):
    """`(slug, error_envelope)`: slug wins over the `run` alias; disagreement refuses."""
    slug = _text(args.get("slug"))
    alias = _text(args.get("run"))
    if slug and alias and slug != alias:
        return "", _err(
            tool, worktree,
            "slug ('{}') and run ('{}') disagree — pass one".format(slug, alias),
        )
    return slug or alias, None


# --------------------------------------------------------------- riel_guide --

def riel_guide(args: dict, **kwargs) -> str:
    """Riel's prose — index (no topic), a guide's outline, one section, or full body."""
    worktree = _worktree(args, kwargs)
    bad = _unknown_error(args, GUIDE_ARG_KEYS, "riel_guide", worktree)
    if bad:
        return _dump(bad)
    module = _load.guide()
    topic = _text(args.get("topic"))
    section = _text(args.get("section")) or None
    full = bool(args.get("full"))

    if not topic:
        rows = module.entries()
        if not rows:
            return _dump(_err(
                "riel_guide", worktree,
                "the package ships no guide/ prose",
                path=str(module.GUIDE_DIR), hint=ENGINE_MISSING_HINT,
            ))
        text = module.index_text()
        return _dump(_ok(
            "riel_guide", worktree,
            topic=None, section=None,
            markdown=text, bytes=len(text.encode("utf-8")),
        ))

    text, error_info = module.read(topic, section, full)
    if error_info:
        extra = {k: v for k, v in error_info.items() if k != "error"}
        return _dump(_err(
            "riel_guide", worktree,
            error_info.get("error") or "guide error", **extra
        ))
    return _dump(_ok(
        "riel_guide", worktree,
        topic=topic, section=section,
        markdown=text, bytes=len(text.encode("utf-8")),
    ))


# ------------------------------------------------------------- riel_project --

def riel_project(args: dict, **kwargs) -> str:
    """The project — the ORDER in which a set of shapings gets executed."""
    worktree = _worktree(args, kwargs)
    bad = _unknown_error(args, PROJECT_ARG_KEYS, "riel_project", worktree)
    if bad:
        return _dump(bad)
    verb = _text(args.get("verb")).lower()
    if verb not in PROJECT_VERBS:
        return _dump(_err(
            "riel_project", worktree,
            "unsupported verb for riel_project: '{}'".format(verb),
            verb=verb, allowed=list(PROJECT_VERBS),
        ))

    raw_spec = args.get("spec")
    spec = dict(raw_spec) if isinstance(raw_spec, dict) else {}
    if args.get("title") is not None:
        spec["title"] = args["title"]
    if args.get("nodes") is not None:
        spec["nodes"] = args["nodes"]

    engine_args: dict = {}
    if verb == "create":
        engine_args["spec"] = spec
        if args.get("force") is not None:
            engine_args["force"] = bool(args["force"])
    elif verb == "update":
        if spec:
            engine_args["spec"] = spec
        if args.get("title") is not None:
            engine_args["title"] = args["title"]
        if args.get("nodes") is not None:
            engine_args["nodes"] = args["nodes"]
    elif verb == "validate":
        if spec:
            engine_args["spec"] = spec

    res = _call_engine("project", verb, engine_args, worktree)
    if not isinstance(res, dict) or not res.get("ok"):
        message = (res.get("error") if isinstance(res, dict) else None) or "engine error"
        return _dump(_err("riel_project", worktree, message))

    if verb == "validate":
        return _dump(_ok(
            "riel_project", worktree,
            valid=bool(res.get("valid", False)),
            issues=list(res.get("issues") or []),
            warnings=list(res.get("warnings") or []),
        ))
    return _dump(_ok("riel_project", worktree, project=res.get("project")))


# --------------------------------------------------------------- riel_shape --

def riel_shape(args: dict, **kwargs) -> str:
    """The shaping — ONE question's evidence before any run is authored."""
    worktree = _worktree(args, kwargs)
    bad = _unknown_error(args, SHAPE_ARG_KEYS, "riel_shape", worktree)
    if bad:
        return _dump(bad)
    verb = _text(args.get("verb")).lower()
    if verb not in SHAPE_VERBS:
        return _dump(_err(
            "riel_shape", worktree,
            "unsupported verb for riel_shape: '{}'".format(verb),
            verb=verb, allowed=list(SHAPE_VERBS),
        ))
    slug = _text(args.get("slug"))
    spec = _merge_spec(args, extra_keys=("question", "answer"))

    engine_args: dict = {}
    if verb == "create":
        engine_args["spec"] = spec
        if slug:
            engine_args["slug"] = slug
        if args.get("force") is not None:
            engine_args["force"] = bool(args["force"])
    elif verb == "update":
        if slug:
            engine_args["slug"] = slug
        if spec:
            engine_args["spec"] = spec
        if args.get("allow_invalid") is not None:
            engine_args["allow_invalid"] = bool(args["allow_invalid"])
    elif verb == "validate":
        if slug:
            engine_args["slug"] = slug
    elif verb == "status":
        if slug:
            engine_args["slug"] = slug
    # list takes no arguments

    res = _call_engine("shape", verb, engine_args, worktree)
    if not isinstance(res, dict) or not res.get("ok"):
        message = (res.get("error") if isinstance(res, dict) else None) or "engine error"
        return _dump(_err("riel_shape", worktree, message))

    if verb == "list":
        return _dump(_ok(
            "riel_shape", worktree,
            shapes=list(res.get("shapes") or []),
        ))
    if verb == "validate":
        return _dump(_ok(
            "riel_shape", worktree,
            valid=bool(res.get("valid", False)),
            issues=list(res.get("issues") or []),
            warnings=list(res.get("warnings") or []),
        ))
    if verb == "status":
        fields = {
            "shape": res.get("shape"),
            "valid": bool(res.get("valid", False)),
            "issues": list(res.get("issues") or []),
            "warnings": list(res.get("warnings") or []),
            "path": res.get("path"),
            "markdown": res.get("markdown", ""),
        }
        return _dump(_ok("riel_shape", worktree, **fields))
    # create / update
    fields = {
        "shape": res.get("shape"),
        "valid": bool(res.get("valid", True)),
    }
    if "path" in res:
        fields["path"] = res.get("path")
    if "issues" in res:
        fields["issues"] = list(res.get("issues") or [])
    if "warnings" in res:
        fields["warnings"] = list(res.get("warnings") or [])
    return _dump(_ok("riel_shape", worktree, **fields))


# ----------------------------------------------------------------- riel_run --

def _run_engine_args(verb: str, args: dict, slug: str, worktree: str):
    """`(engine_args, error_envelope)` — exact dispatch args per verb."""
    if verb == "create":
        engine_args = {"spec": _merge_spec(args, ("objective", "title"))}
        if slug:
            engine_args["slug"] = slug
        if args.get("activate") is not None:
            engine_args["activate"] = bool(args["activate"])
        if args.get("force") is not None:
            engine_args["force"] = bool(args["force"])
        engine_args["include_todos"] = True
        return engine_args, None

    if verb == "status":
        engine_args = {"slug": slug} if slug else {}
        return engine_args, None

    if verb == "list":
        return {}, None

    if verb == "validate":
        spec = _merge_spec(args, ("objective", "title"))
        if spec:
            return {"spec": spec}, None
        if slug:
            return {"slug": slug}, None
        return {}, None

    if verb == "update":
        if not slug:
            return None, _err("riel_run", worktree, "riel_run verb='update' needs 'slug'")
        engine_args = {"slug": slug}
        spec = _merge_spec(args, ("objective", "title"))
        if spec:
            engine_args["spec"] = spec
        if args.get("activate") is not None:
            engine_args["activate"] = bool(args["activate"])
        if args.get("reset_baseline") is not None:
            engine_args["reset_baseline"] = bool(args["reset_baseline"])
        engine_args["include_todos"] = True
        return engine_args, None

    if not slug:
        return None, _err(
            "riel_run", worktree,
            "riel_run verb='{}' needs 'slug'".format(verb),
        )

    if verb in ("activate", "resume"):
        return {"slug": slug, "include_todos": True}, None
    if verb == "archive":
        return {"slug": slug}, None
    if verb in ("pause", "abandon"):
        engine_args = {"slug": slug}
        reason = _text(args.get("reason"))
        if reason:
            engine_args["reason"] = reason
        return engine_args, None
    if verb == "supersede":
        by = _text(args.get("by"))
        if not by:
            return None, _err(
                "riel_run", worktree,
                "riel_run verb='supersede' needs 'by' (successor slug)",
            )
        return {"slug": slug, "by": by}, None
    if verb == "slice":
        phase = args.get("phase")
        if isinstance(phase, str):
            phase = phase.strip()
        if phase is None or phase == "":
            return None, _err(
                "riel_run", worktree,
                "riel_run verb='slice' needs 'phase' (the phase id)",
            )
        return {"slug": slug, "phase": phase}, None
    return None, _err("riel_run", worktree, "unsupported verb '{}'".format(verb))


def riel_run(args: dict, **kwargs) -> str:
    """The run — ONE door for a contract in .riel/runs/slug.json."""
    worktree = _worktree(args, kwargs)
    bad = _unknown_error(args, RUN_ARG_KEYS, "riel_run", worktree)
    if bad:
        return _dump(bad)
    verb = _text(args.get("verb")).lower()
    if verb not in RUN_VERBS:
        return _dump(_err(
            "riel_run", worktree,
            "unsupported verb for riel_run: '{}'".format(verb),
            verb=verb, allowed=list(RUN_VERBS),
        ))
    slug, conflict = _resolve_slug(args, "riel_run", worktree)
    if conflict:
        return _dump(conflict)
    engine_args, early = _run_engine_args(verb, args, slug, worktree)
    if early:
        return _dump(early)

    res = _call_engine("run", verb, engine_args, worktree)
    if not isinstance(res, dict) or not res.get("ok"):
        message = (res.get("error") if isinstance(res, dict) else None) or "engine error"
        return _dump(_err("riel_run", worktree, message))

    if verb == "list":
        contracts = [
            _clean_contract(item) for item in (res.get("contracts") or [])
            if isinstance(item, dict)
        ]
        return _dump(_ok("riel_run", worktree, contracts=contracts))

    if verb == "validate":
        return _dump(_ok(
            "riel_run", worktree,
            valid=bool(res.get("valid", False)),
            issues=list(res.get("issues") or []),
            warnings=list(res.get("warnings") or []),
        ))

    if verb == "slice":
        return _dump(_ok("riel_run", worktree, slice=res.get("slice")))

    if verb == "archive":
        return _dump(_ok(
            "riel_run", worktree,
            archived_slug=res.get("archived_slug", slug),
            archived_to=res.get("archived_to"),
        ))

    raw_contract = res.get("contract")
    contract = _clean_contract(raw_contract) if isinstance(raw_contract, dict) else {}
    rows = raw_contract.pop("todos", None) if isinstance(raw_contract, dict) else None
    target_slug = contract.get("slug") or slug

    if verb in ("create", "update", "activate", "resume"):
        if not (verb == "create" and contract.get("lifecycle") == "draft"):
            _sync_contract_todos(
                contract, rows, target_slug, worktree, _session_id(kwargs))

    fields = {"contract": contract}
    if isinstance(res.get("warnings"), list):
        fields["warnings"] = res["warnings"]
    if "reopened_gates" in res:
        fields["reopened_gates"] = list(res.get("reopened_gates") or [])
    return _dump(_ok("riel_run", worktree, **fields))


# ---------------------------------------------------------------- riel_note --

def _note_engine_args(args: dict, slug: str, default_timeout: int) -> dict:
    engine_args: dict = {}
    if slug:
        engine_args["slug"] = slug
    for key in ("gates", "command", "covering", "claims", "partial", "timeout",
                "text", "decision", "open", "settled_by", "close", "answer",
                "evidence"):
        value = args.get(key)
        if value is not None:
            engine_args[key] = value
    engine_args["default_timeout"] = default_timeout
    return engine_args


def _note_timeout_setting() -> int:
    try:
        value = _load.settings().read("gate_timeout", 120)
    except Exception:
        value = 120
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return 120


def riel_note(args: dict, **kwargs) -> str:
    """Write to the run state — and run its gates (or a note/open/close)."""
    worktree = _worktree(args, kwargs)
    bad = _unknown_error(args, NOTE_ARG_KEYS, "riel_note", worktree)
    if bad:
        return _dump(bad)

    # Copy so normalization never mutates the caller's dict.
    normalized = dict(args)
    for key in ("close", "evidence"):
        value = normalized.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            normalized[key] = str(value)
    slug, conflict = _resolve_slug(normalized, "riel_note", worktree)
    if conflict:
        return _dump(conflict)

    for key in ("gates", "claims"):
        value = normalized.get(key)
        if value is not None and (
                not isinstance(value, list)
                or any(not isinstance(item, str) for item in value)):
            return _dump(_err(
                "riel_note", worktree,
                "{} must be an array of strings".format(key),
            ))
    timeout = normalized.get("timeout")
    if timeout is not None and (
            isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0):
        return _dump(_err(
            "riel_note", worktree,
            "timeout must be a positive integer (seconds)",
        ))

    default_timeout = _note_timeout_setting()
    effective_timeout = timeout if isinstance(timeout, int) and timeout > 0 else default_timeout
    engine_args = _note_engine_args(normalized, slug, default_timeout)

    res = _call_engine(
        "note", "write", engine_args, worktree,
        timeout=float(effective_timeout + 30),
    )
    if not isinstance(res, dict) or not res.get("ok"):
        message = (res.get("error") if isinstance(res, dict) else None) or "engine error"
        return _dump(_err("riel_note", worktree, message))

    raw_contract = res.get("contract")
    contract = _clean_contract(raw_contract) if isinstance(raw_contract, dict) else {}
    rows = raw_contract.pop("todos", None) if isinstance(raw_contract, dict) else None
    target_slug = contract.get("slug") or slug
    _sync_contract_todos(
        contract, rows, target_slug, worktree, _session_id(kwargs))

    is_gate = (
        isinstance(res.get("results"), list)
        or "gate_passed" in res
        or "evidence_ids" in res
    )
    if is_gate:
        results_out = []
        for row in res.get("results") or []:
            if isinstance(row, dict):
                kept = {}
                for key in ("evidence", "gates", "claims", "exit_code",
                            "passed", "out_tail"):
                    if key in row:
                        kept[key] = row[key]
                results_out.append(kept)
            else:
                results_out.append(row)
        passed = bool(res.get("passed", False))
        scope_violations = res.get("scope_violations")
        if scope_violations is None:
            scope_violations = contract.get("scope_violations") or []
        return _dump(_ok(
            "riel_note", worktree,
            passed=passed,
            gate_passed=bool(res.get("gate_passed", passed)),
            evidence_ids=list(res.get("evidence_ids") or []),
            results=results_out,
            done=contract.get("done", False),
            lifecycle=contract.get("lifecycle"),
            claims=contract.get("claims", {}),
            gates=contract.get("gates", {}),
            open=contract.get("open", {}),
            scope_violations=list(scope_violations or []),
            current_phase=contract.get("current_phase"),
            next=contract.get("next"),
        ))

    fields = {
        "passed": bool(res.get("passed", True)),
        "done": contract.get("done", False),
        "lifecycle": contract.get("lifecycle"),
        "open": contract.get("open", {}),
    }
    if res.get("question_id") is not None:
        fields["question_id"] = res.get("question_id")
    if isinstance(res.get("notes_count"), int):
        fields["notes_count"] = res.get("notes_count")
    return _dump(_ok("riel_note", worktree, **fields))


# --------------------------------------------------------------- riel_clean --

def riel_clean(args: dict, **kwargs) -> str:
    """Archive `.riel/` by default (`force=true` wipes it without a new archive)."""
    worktree = _worktree(args, kwargs)
    bad = _unknown_error(args, CLEAN_ARG_KEYS, "riel_clean", worktree)
    if bad:
        return _dump(bad)
    engine_args = {"force": bool(args.get("force", False))}
    res = _call_engine("clean", "run", engine_args, worktree)
    if not isinstance(res, dict) or not res.get("ok"):
        message = (res.get("error") if isinstance(res, dict) else None) or "engine error"
        return _dump(_err("riel_clean", worktree, message))
    if res.get("cleaned"):
        _clear_all_todos(_session_id(kwargs))
    fields = {
        key: value for key, value in res.items()
        if key not in ("ok", "tool", "worktree")
    }
    return _dump(_ok("riel_clean", worktree, **fields))


# ------------------------------------------------------------------- guard ---

def _group_off_error(group: str, tool: str = "", worktree: str = "") -> str:
    return _dump(_err(
        tool, worktree,
        "the '{}' group is off — this tool would not run".format(group),
        group=group,
        hint=(
            "Re-enable it in the Riel chip or with /riel on " + group
            + ". The gate switch applies next turn; tool visibility updates "
            "on the next turn's tool catalog."
        ),
    ))


def _guard(fn):
    name = getattr(fn, "__name__", "handler")

    def handler(args: dict, **kwargs) -> str:
        try:
            enabled = _load.settings().read_bool("tools", True)
        except Exception:
            enabled = True  # fail-open: a broken settings read never disables work
        if not enabled:
            worktree = ""
            try:
                worktree = _worktree(args if isinstance(args, dict) else {}, kwargs)
            except Exception:
                pass
            return _group_off_error("tools", name, worktree)
        try:
            return fn(args, **kwargs)
        except Exception as exc:  # a handler must never throw at the model
            worktree = ""
            try:
                worktree = _worktree(args if isinstance(args, dict) else {}, kwargs)
            except Exception:
                pass
            return _dump(_err(
                name, worktree,
                "{}: {}".format(type(exc).__name__, exc),
            ))

    handler.__name__ = name
    return handler


# The public handler functions ARE guarded (the `tools` switch + exception
# boundary), so both HANDLERS and direct module calls have the same contract.
riel_guide = _guard(riel_guide)
riel_project = _guard(riel_project)
riel_shape = _guard(riel_shape)
riel_run = _guard(riel_run)
riel_note = _guard(riel_note)
riel_clean = _guard(riel_clean)

HANDLERS = {
    "riel_guide": riel_guide,
    "riel_project": riel_project,
    "riel_shape": riel_shape,
    "riel_run": riel_run,
    "riel_note": riel_note,
    "riel_clean": riel_clean,
}
