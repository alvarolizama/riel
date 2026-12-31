"""Tool handlers — machinery for the Riel plugin.

Every task handler runs the **bundled engine** in-process. The engine's runner
binds every path to the worktree by parameter and takes EXPLICIT per-call
sinks — ``run_verb(argv, worktree=…, out=…, err=…)`` — so this module never
touches ``redirect_stdout``: a global redirect is shared state, and a gateway
process serves several sessions at once. The engine stays the sole writer of
`.riel/`: this module adds no run semantics, no format, no state of its own.

Isolation without a subprocess: the engine resolves `.riel/` from the explicit
worktree argument, never from the process cwd — an `os.chdir` would be global
state shared by every session in a gateway, while a worktree parameter is
per-call. The fast path costs ~1 ms per call instead of ~40 ms; the fallback
keeps the same `--worktree` subprocess shape for the rare interpreter that
cannot load the engine.

The surface is SEVEN typed tools (the project/shaping/run model — the
seven doors, no compatibility shims):

  * `riel_guide` — the prose (no engine call);
  * `riel_project` — new | validate | status, the ordering of shapings;
  * `riel_shape` — new | validate, one question's evidence;
  * `riel_run`   — new | validate | activate | rebase | status | list | slice;
    activation and every later mutation also refresh the session's checks;
  * `riel_note`  — run-state writes, gates included (the engine executes the
    gate's command and records the evidence E#; a caller never passes an
    exit code);
  * `riel_clean` — wipe the worktree's `.riel/` (archiving is opt-in);
  * `riel_check` — the delivery check on one file.

Rules this module follows by construction (see `_load.py`):

  * one loader — no by-path dance here;
  * one worktree resolver — no per-handler cwd guesses;
  * one envelope — `{tool, worktree, exit_code, passed, stdout, stderr}` from
    every tool, NEGATIVES INCLUDED (an error is an envelope at exit_code 1,
    never a bare `{error: …}`).

Stdlib only, and importable outside Hermes: nothing here imports Hermes at
module level, so the repo's test suite can exercise these handlers directly.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import subprocess
import sys

def _sibling_load(filename: str):
    spec = importlib.util.spec_from_file_location("riel_plugin_" + filename,
                                                  os.path.join(os.path.dirname(__file__), filename))
    if spec is None or spec.loader is None:
        raise ImportError("cannot load Riel sibling module: " + filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


try:  # a package import when the host loaded us as one …
    from . import _load, todos as _todos
except ImportError:  # … and a by-path load when it did not (repo suite, dashboard)
    _load = _sibling_load("_load.py")
    _todos = _sibling_load("todos.py")

ENGINE = _load.ENGINE
TIMEOUT_SECS = 60
ENGINE_MISSING_HINT = "reinstall the plugin: hermes plugins update riel"

PROJECT_VERBS = ("new", "validate", "status")
SHAPE_VERBS = ("new", "validate")
RUN_VERBS = ("new", "validate", "activate", "rebase", "status", "list", "slice")
MAX_PARAMS = 24


def _params():
    """`engine/params.py` — the one declaration of `riel_note`'s parameters."""
    return _load.sibling("riel_engine_params", "engine/params.py")


def _dump(payload) -> str:
    """JSON for the caller — already-JSON strings pass through untouched."""
    return payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)


def _error(message: str, **extra) -> str:
    return _dump(_load.error(message, **extra))


def _worktree(args: dict, kwargs: dict) -> str:
    return _load.worktree(kwargs, args.get("worktree"))


def _engine_call(argv, worktree, timeout=TIMEOUT_SECS):
    """Run the engine and return ``(exit_code, stdout, stderr)`` — never raises.

    In-process through the cached engine module when available (explicit
    worktree, explicit sinks — no chdir, no global redirect); falls back to the
    ``--worktree`` subprocess shape when the engine cannot load in this
    interpreter. No envelope, no TodoStore side effect, no wrapper: the caller
    parses what the engine wrote.
    """
    engine = _engine()
    if engine is not None:
        out, err = io.StringIO(), io.StringIO()
        code = 1
        try:
            code = engine.run_verb(argv, worktree=worktree, out=out, err=err)
        except SystemExit as exc:  # argparse refusals
            code = exc.code if isinstance(exc.code, int) else 1
        except Exception as exc:  # a jammed verb must not jam the caller
            err.write("{}: {}\n".format(type(exc).__name__, exc))
            code = 1
        return (1 if code is None else int(code)), out.getvalue(), err.getvalue()
    try:
        proc = subprocess.run(
            [sys.executable, str(ENGINE), "--worktree", worktree, *argv],
            cwd=worktree, capture_output=True, text=True, timeout=timeout,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", f"the engine timed out after {timeout}s"
    except Exception as exc:
        return 1, "", "{}: {}\n".format(type(exc).__name__, exc)


def _single_run_slug(worktree: str) -> str:
    """Stem of the only contract in `.riel/runs/`, or `""` — filesystem only."""
    try:
        folder = os.path.join(worktree, ".riel", "runs")
        if not os.path.isdir(folder):
            return ""
        names = [n[:-3] for n in sorted(os.listdir(folder))
                 if n.endswith(".md") and not n.endswith(".bak.md")]
        return names[0] if len(names) == 1 else ""
    except OSError:
        return ""


def _todo_sync(payload: dict, args: dict, kwargs: dict, tool: str, verb: str = "",
               rows=None, slug=None) -> dict:
    """Refresh the calling session's checks after a successful mutation.

    Bounded and opt-in:
      * only successful mutating verbs reach the TodoStore — `riel_clean`
        clears every `riel-` row of the session, `riel_note` uses the `todos`
        and `slug` already present in its JSON response (ZERO extra engine
        calls), and `riel_run` activate/rebase makes ONE `run status` call for
        that contract (status includes `todos` because `--no-todos` is not
        passed there);
      * reads (`status`/`list`) pass `--no-todos` to the engine and never
        touch the TodoStore;
      * the `sync_todos` switch off ⇒ no TodoStore access and no warning.
    """
    if payload.get("exit_code") != 0:
        return payload
    try:
        if not _load.settings().read_bool("sync_todos", True):
            return payload
    except Exception:
        pass
    worktree = payload.get("worktree") or _worktree(args, kwargs)
    session_id = str(kwargs.get("session_id") or "")
    try:
        if tool == "riel_clean":
            return _todos.attach(payload, items=[], clear=True, session_id=session_id)
        if tool == "riel_note":
            if rows is None:
                return payload
            return _todos.attach(payload, items=rows, slug=slug, session_id=session_id)
        if tool == "riel_run" and verb in ("activate", "rebase"):
            selector = str(args.get("run") or "").strip()
            argv = ["run", "status"] + (["--run", selector] if selector else [])
            code, out, err = _engine_call(argv, worktree)
            if code != 0:
                return payload
            try:
                state = json.loads(out or "{}")
            except ValueError:
                return payload
            if not isinstance(state, dict) or state.get("error"):
                return payload
            items = state.get("todos")
            if not isinstance(items, list):
                return payload
            target = str(state.get("slug") or selector or "").strip()
            if not target:
                target = _single_run_slug(worktree)
            return _todos.attach(payload, items=items, slug=target, session_id=session_id)
    except Exception:
        return payload
    return payload


def _run(argv: list, args: dict, kwargs: dict, tool: str, verb: str = "") -> str:
    """Run the engine against the worktree; always return a JSON string, never raise.

    Fast path: the engine loaded IN-PROCESS; `run_verb` binds every path to
    the worktree by parameter (no chdir — safe in a multiplexed gateway) and
    takes explicit `out`/`err` sinks, so nothing here redirects a global
    stream. Fallback: the same subprocess call, when the engine cannot load in
    this interpreter. `tool`/`verb` are the envelope's provenance: WHICH tool
    answered and, when the tool takes one, with which verb.
    """
    worktree = _worktree(args, kwargs)
    if not os.path.isdir(worktree):
        return _error(f"worktree is not a directory: {worktree}", tool=tool, worktree=worktree)
    if not ENGINE.exists():
        return _error(
            "bundled engine is missing — the package has no engine/ tree",
            tool=tool, worktree=worktree, path=str(ENGINE), hint=ENGINE_MISSING_HINT,
        )
    code, stdout, stderr = _engine_call(argv, worktree, timeout=TIMEOUT_SECS)
    payload = _load.envelope(
        tool, worktree,
        exit_code=1 if code is None else int(code),
        stdout=stdout, stderr=stderr,
    )
    if verb:
        payload["verb"] = verb
    payload = _todo_sync(payload, args, kwargs, tool, verb)
    return _dump(payload)


_ENGINE: dict = {"module": None}


def _engine():
    """The bundled engine loaded in-process; None when it cannot load — YET.

    Only a SUCCESSFUL load is cached. A failed one is retried on the next
    call: the engine ships inside an installable copy and a half-written
    update (`hermes plugins update`) must not poison the loader for the life
    of the process — the call after the update lands works, with no restart.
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
        return None  # not cached: the next call tries again
    _ENGINE["module"] = module
    return module


def _check_unknown(args: dict, allowed: tuple, tool: str) -> str:
    """Refuse unknown parameters with the same clear envelope `riel_note` uses."""
    unknown = set(args) - set(allowed)
    if not unknown:
        return ""
    return _error(
        "{} received unknown parameter(s): {}".format(
            tool, ", ".join(sorted(unknown))),
        tool=tool, accepted=sorted(allowed),
    )


def _params_arg(raw, tool: str) -> "list | str":
    """`[\"key=value\", …]` from the caller as the engine's `--param` pairs."""
    if raw is None:
        return []
    if not isinstance(raw, list) or any(
            not isinstance(item, str) or "=" not in item for item in raw):
        return _error('params must be an array of "key=value" strings', tool=tool)
    if len(raw) > MAX_PARAMS:
        return _error(f"params accepts at most {MAX_PARAMS} entries", tool=tool)
    argv: list = []
    for item in raw:
        argv += ["--param", item]
    return argv


def _verb_args(args: dict, verbs: tuple, tool: str) -> str:
    verb = str(args.get("verb") or "").strip().lower()
    if verb not in verbs:
        return verb  # caller checks membership; "" and strays come back
    return verb


# --------------------------------------------------------------- project ---
PROJECT_ARG_KEYS = ("verb", "params", "file", "worktree")
SHAPE_ARG_KEYS = ("verb", "params", "file", "worktree")
RUN_ARG_KEYS = ("verb", "params", "file", "run", "phase", "out", "worktree")
CLEAN_ARG_KEYS = ("archive", "worktree")
CHECK_ARG_KEYS = ("file", "mermaid", "worktree")
GUIDE_ARG_KEYS = ("topic", "section", "full", "worktree")


def riel_project(args: dict, **kwargs) -> str:
    """The project — the ORDER in which a set of shapings gets executed.

    `new` RENDERS the project template to stdout (the editor is the writing
    path — the tool never writes `.riel/project.md`), `validate` checks the
    graph of shapings, `status` derives each shaping's progress from the runs'
    own evidence (every contract in `.riel/runs/`). Nothing here authors a
    shaping or writes state.
    """
    bad = _check_unknown(args, PROJECT_ARG_KEYS, "riel_project")
    if bad:
        return bad
    verb = _verb_args(args, PROJECT_VERBS, "riel_project")
    if verb not in PROJECT_VERBS:
        return _error("unsupported verb for riel_project", tool="riel_project",
                      verb=verb, allowed=list(PROJECT_VERBS))
    argv = ["project", verb]
    if verb == "new":
        params = _params_arg(args.get("params"), "riel_project")
        if isinstance(params, str):
            return params
        argv += params
    else:
        target = str(args.get("file") or "").strip()
        if target:
            argv.append(os.path.expanduser(target))
    return _dump(_run(argv, args, kwargs, tool="riel_project", verb=verb))


# ---------------------------------------------------------------- shaping ---
def riel_shape(args: dict, **kwargs) -> str:
    """The shaping — the evidence (Spec 7) before any run is authored.

    `new` RENDERS the shaping template to stdout (the editor is the writing
    path — the tool never writes a shaping file), `params` as
    `[\"key=value\", …]` fill the placeholders; `validate` checks the
    structural rules over `file`.
    """
    bad = _check_unknown(args, SHAPE_ARG_KEYS, "riel_shape")
    if bad:
        return bad
    verb = _verb_args(args, SHAPE_VERBS, "riel_shape")
    if verb not in SHAPE_VERBS:
        return _error("unsupported verb for riel_shape", tool="riel_shape",
                      verb=verb, allowed=list(SHAPE_VERBS))
    argv = ["shape", verb]
    if verb == "new":
        params = _params_arg(args.get("params"), "riel_shape")
        if isinstance(params, str):
            return params
        argv += params
    else:
        target = str(args.get("file") or "").strip()
        if target:
            argv.append(os.path.expanduser(target))
    return _dump(_run(argv, args, kwargs, tool="riel_shape", verb=verb))


# ------------------------------------------------------------------- run ----
def riel_run(args: dict, **kwargs) -> str:
    """The run — ONE door for a contract in `.riel/runs/<slug>.md`.

    `new` PRINTS the draft template — the agent saves it under `.riel/runs/`
    itself, then `validate` (the strict riel-run/v1 rules, hashing
    definition+shaping) and `activate` (freezes the definition, computes the
    hashes, opens r1). `rebase` re-freezes the hashes after a definition/shaping
    edit, `status` answers one contract's state as ONE JSON object,
    `list` enumerates every contract with its state, `slice` extracts one phase
    (`phase` required) as a child packet. Contracts are executed IN PLACE at
    `.riel/runs/<slug>.md`; several may be active at once, and `run` selects one.
    """
    bad = _check_unknown(args, RUN_ARG_KEYS, "riel_run")
    if bad:
        return bad
    verb = _verb_args(args, RUN_VERBS, "riel_run")
    if verb not in RUN_VERBS:
        return _error("unsupported verb for riel_run", tool="riel_run",
                      verb=verb, allowed=list(RUN_VERBS))

    argv = ["run", verb]
    if verb == "new":
        params = _params_arg(args.get("params"), "riel_run")
        if isinstance(params, str):
            return params
        argv += params
    elif verb == "slice":
        phase = str(args.get("phase") or "").strip()
        if not phase:
            return _error("riel_run verb='slice' needs 'phase' (the phase id)", tool="riel_run")
        argv.append(phase)
        out = str(args.get("out") or "").strip()
        if out:
            argv += ["-o", os.path.expanduser(out)]
    elif verb == "validate":
        # the one verb that takes a file: the draft may live anywhere
        target = str(args.get("file") or "").strip()
        if target:
            argv.append(os.path.expanduser(target))
    # Every verb but `new` acts on a contract in .riel/runs/. With one
    # matching contract the selector is optional; with several it is required.
    # `list` accepts the selector as an optional filter too.
    selector = str(args.get("run") or "").strip()
    if selector and verb != "new":
        argv += ["--run", selector]
    if verb in ("status", "list"):
        argv.append("--no-todos")
    return _dump(_run(argv, args, kwargs, tool="riel_run", verb=verb))


# ------------------------------------------------------------------ note ----
def _note_argv(args: dict) -> list:
    """Map the tool's arguments onto the engine's flags — derived from params.py.

    Every parameter comes from `engine/params.py`; the wrapper re-types
    nothing. Repeat parameters travel as ONE array from the caller (`claims`)
    and land as repeated flags (`note_caller_name` in `_load.py`).
    """
    argv: list = []
    for param in _load.note_params(_params()):
        name = param["name"]
        flag, kind = param["flag"], param.get("kind", "str")
        caller_name = _load.note_caller_name(param)
        value = args.get(caller_name)
        if value is None or (kind != "bool" and isinstance(value, str) and not value.strip()):
            continue
        if caller_name != name:
            if not isinstance(value, list) or any(not isinstance(i, str) for i in value):
                raise ValueError(f"{caller_name} must be an array of strings")
            for item in value:
                argv += [flag, item]
        elif kind == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{caller_name} must be a boolean, got {value!r}")
            if value:
                argv.append(flag)
        elif kind == "int":
            if isinstance(value, bool):
                raise ValueError(f"{caller_name} must be an integer, got {value!r}")
            try:
                argv += [flag, str(int(value))]
            except (TypeError, ValueError):
                raise ValueError(f"{caller_name} must be an integer, got {value!r}") from None
        else:
            argv += [flag, str(value)]
    return argv


def _note_param_names() -> list:
    """The caller-facing names the note tool accepts (the schema's contract)."""
    return [_load.note_caller_name(p) for p in _load.note_params(_params())]


def _note_fallback(payload: dict) -> str:
    """Fallback for an engine that answered non-JSON (old stdout shape)."""
    match = re.search(
        r"gate_exit_code:\s*(\d+)\s*\|\s*gate_passed:\s*(true|false)",
        payload.get("stdout") or "",
    )
    if match:
        payload["gate_exit_code"] = int(match.group(1))
        payload["gate_passed"] = (match.group(2) == "true")
        payload["passed"] = payload["gate_passed"]
        payload["note_ok"] = True
    return _dump(payload)


def riel_note(args: dict, **kwargs) -> str:
    """Write to the run state — and run its gates.

    The engine runs with `--json`: its stdout is ONE structured object carrying
    the human message, evidence ids, claim/gate words, gate exit code/passed
    and the todo projection. This handler turns that into the tool envelope:
    top-level ``exit_code`` is ONLY whether the note was written (0 once the
    contract recorded it); the gate's own result lives in ``gate_exit_code`` /
    ``gate_passed``, and ``passed`` mirrors ``gate_passed`` for a gate note
    (True for notes that run no gate). ``todo_sync`` feeds the session
    TodoStore; ``todos`` itself is never echoed back to the model.
    """
    unknown = set(args) - set(_note_param_names()) - {"worktree"}
    if unknown:
        return _error(
            "riel_note received unknown parameter(s): {}".format(
                ", ".join(sorted(unknown))),
            tool="riel_note", accepted=_note_param_names(),
        )
    try:
        argv = _note_argv(args)
    except ValueError as exc:
        return _error(str(exc), tool="riel_note")
    if not argv:
        return _error(
            "riel_note needs at least one content flag",
            tool="riel_note",
            accepted=_note_param_names(),
            note=(
                "a gate takes gates=['G1'], covering='alcance', "
                "claims=['P1'] and command only when the gate has none frozen — "
                "the engine runs it and records the evidence"
            ),
        )
    if args.get("timeout") is None and "--timeout" not in argv:
        try:
            setting = _load.settings().read("gate_timeout", 120)
        except Exception:
            setting = 120
        if isinstance(setting, int) and not isinstance(setting, bool) and setting > 0:
            argv += ["--timeout", str(setting)]
    argv = [*argv, "--json"]
    raw = _run(["note", *argv], args, kwargs, tool="riel_note")
    try:
        payload = json.loads(raw)
    except ValueError:
        return raw
    if payload.get("exit_code") != 0:
        return raw
    try:
        res = json.loads(payload.get("stdout") or "")
    except (ValueError, TypeError):
        return _note_fallback(payload)
    if not isinstance(res, dict):
        return _note_fallback(payload)
    gate_passed = res.get("gate_passed")
    passed = True if gate_passed is None else (gate_passed is True)
    result = _load.envelope(
        "riel_note", payload.get("worktree", ""),
        exit_code=0,
        stdout=(res.get("message") or "") + "\n",
        stderr=payload.get("stderr") or "",
    )
    result["passed"] = passed
    result["note_ok"] = True
    result["gate_exit_code"] = res.get("gate_exit_code")
    result["gate_passed"] = gate_passed
    result["evidence_ids"] = res.get("evidence") or []
    result["revision"] = res.get("revision")
    result["done"] = res.get("done")
    result["claims"] = res.get("claims")
    result["gates"] = res.get("gates")
    result["current_phase"] = res.get("current_phase")
    result["next"] = res.get("next")
    result["dirty_since_evidence"] = res.get("dirty_since_evidence")
    result["scope_violations"] = res.get("scope_violations") or []
    result["stuck_gates"] = res.get("stuck_gates") or {}
    result["open"] = res.get("open")
    rows = res.get("todos")
    if isinstance(rows, list):
        result = _todo_sync(result, args, kwargs, "riel_note",
                            rows=rows, slug=res.get("slug"))
    return _dump(result)


def riel_clean(args: dict, **kwargs) -> str:
    """Remove EVERYTHING inside the worktree's `.riel/`: the run, project.md,
    shapings/, the contracts and any other file. Only the lock and `archive/`
    stay. Archiving is OPT-IN (`archive=true`) and lands in `.riel/archive/`,
    verified by sha256 before anything is removed. Without it the removal is not
    recoverable — `.riel/` is gitignored local state. Ask the user before
    cleaning a worktree whose state is not yours.
    """
    if "scope" in args:
        return _error(
            "riel_clean no longer takes 'scope' — it cleans all of .riel/; "
            "pass archive=true to keep a verified copy first",
            tool="riel_clean")
    bad = _check_unknown(args, CLEAN_ARG_KEYS, "riel_clean")
    if bad:
        return bad
    argv = ["clean"] + (["--archive"] if args.get("archive") else [])
    return _run(argv, args, kwargs, tool="riel_clean")


def riel_check(args: dict, **kwargs) -> str:
    """A file's delivery check: dense markers, the graph digest and — when asked
    with `mermaid=true` — the parser-level check of every mermaid block (mmdc).

    ONE engine call: the engine's `check` verb runs the report functions in
    one process, and this handler folds them into the shared envelope.
    """
    bad = _check_unknown(args, CHECK_ARG_KEYS, "riel_check")
    if bad:
        return bad
    target = str(args.get("file") or "").strip()
    if not target:
        return _error("riel_check needs 'file'", tool="riel_check")
    argv = ["check", os.path.expanduser(target)]
    if args.get("mermaid"):
        argv.append("--mermaid")
    raw = json.loads(_run(argv, args, kwargs, tool="riel_check"))
    if raw.get("error") or raw.get("exit_code") is None:
        return _dump(raw)
    try:
        body = json.loads(raw.get("stdout") or "{}")
    except ValueError:
        return _dump(raw)
    halves = {}
    for name, half in (body.get("halves") or {}).items():
        passed = bool(half.get("passed"))
        halves[name] = {
            "exit_code": 0 if passed else 1,
            "passed": passed,
            "stdout": half.get("stdout") or "",
            "stderr": "",
        }
    ok = bool(body.get("passed"))
    payload = _load.envelope(
        "riel_check", raw.get("worktree", ""), exit_code=0 if ok else 1,
        stdout="\n".join((half["stdout"] or "") for half in halves.values()).strip(),
        stderr=raw.get("stderr") or "",
        file=body.get("file") or target,
    )
    payload.update(halves)
    return _dump(payload)


def riel_guide(args: dict, **kwargs) -> str:
    """Riel's prose — the index (no `topic`), one guide's outline, or a section.

    Reads the package's own `guide/`, so it needs no worktree state and runs no
    engine: the prose ships with the plugin. A topic answers with that guide's
    SECTION OUTLINE by default; `full=true` pays for the whole body, and
    `section=` reads one `## heading`. The envelope is the shared one, with the
    text in `stdout` ONLY (never duplicated in a second field).
    """
    bad = _check_unknown(args, GUIDE_ARG_KEYS, "riel_guide")
    if bad:
        return bad
    module = _load.guide()
    worktree = _worktree(args, kwargs)
    topic = str(args.get("topic") or "").strip()
    section = str(args.get("section") or "").strip() or None

    if not topic:
        rows = module.entries()
        if not rows:
            return _error(
                "the package ships no guide/ prose",
                tool="riel_guide", worktree=worktree,
                path=str(module.GUIDE_DIR), hint=ENGINE_MISSING_HINT,
            )
        text = module.index_text()
        payload = _load.envelope("riel_guide", worktree, stdout=text,
                                 topic=None, topics=module.topics(), bytes=len(text))
        return _dump(payload)

    text, error_info = module.read(topic, section, bool(args.get("full")))
    if error_info:
        payload = dict(error_info)
        payload["tool"] = "riel_guide"
        payload["worktree"] = worktree
        payload["exit_code"] = 1
        payload["passed"] = False
        payload.setdefault("stdout", "")
        payload.setdefault("stderr", payload.get("error", ""))
        return _dump(payload)
    payload = _load.envelope("riel_guide", worktree, stdout=text, topic=topic,
                             section=section, full=bool(args.get("full")),
                             bytes=len(text))
    return _dump(payload)


# ------------------------------------------------------------------- guard ---
# The `tools` group switch. The check_fn Hermes runs hides a tool from the
# model, but `dispatch` does not re-evaluate it — a prompt frozen before the
# switch still knows the tool — so the handler refuses too, BEFORE the engine.
# Fail-open on the read; explicit refusal on the call.
def _group_off_error(group: str, tool: str = "") -> str:
    return _error(
        f"the '{group}' group is off — this tool would not run",
        group=group, tool=tool,
        hint=(
            "Re-enable it in the Riel chip or with /riel on " + group
            + ". The gate switch applies next turn; tool visibility updates "
            "on the next turn's tool catalog."
        ),
    )


def _guard(fn):
    def handler(args: dict, **kwargs) -> str:
        try:
            enabled = _load.settings().read_bool("tools", True)
        except Exception:
            enabled = True  # fail-open: a broken settings read never disables work
        if not enabled:
            return _group_off_error("tools", getattr(fn, "__name__", ""))
        return fn(args, **kwargs)

    handler.__name__ = getattr(fn, "__name__", "handler")
    return handler


HANDLERS = {
    "riel_guide": _guard(riel_guide),
    "riel_project": _guard(riel_project),
    "riel_shape": _guard(riel_shape),
    "riel_run": _guard(riel_run),
    "riel_note": _guard(riel_note),
    "riel_clean": _guard(riel_clean),
    "riel_check": _guard(riel_check),
}
