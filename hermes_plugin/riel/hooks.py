"""`pre_verify` — the Riel gate on the ACTIVE run, enforced by the runtime.

Riel's rule: after a turn that edits code in a worktree with an active, non-done
contract, the turn does not close while that contract has pending claims or
gates (unless it is waiting on an open `Q#` question for the owner). Drafts and
finished runs are never counted. The contracts live in `.riel/runs/<slug>.md`.
This hook reads the engine via `tools._engine_call` (in-process first through
`run list --no-todos`; subprocess fallback only if the engine cannot load in
this interpreter) and, if the run is active with work pending, answers
`{"action": "continue", …}` so the agent keeps going instead of closing the turn.

Bounds that keep it honest:

  * **Opt-in per worktree.** No contract in `.riel/runs/` anywhere above the
    edited files → never nudge. A worktree with no `.riel/runs/` contract
    is NOT gated: the gate reads contract state, nothing else.
  * **Only an ACTIVE run.** A run that exists but is not activated (draft,
    written by hand, awaiting validate) or is already done is the agent's
    business, not the gate's.
  * **Waiting for the owner.** An active run with at least one open question
    (`open` value `"open"`) is waiting for the owner's answer: it does not
    nudge and contributes no pending counts.
  * **Self-throttled.** At most `gate_attempts` nudges per turn (default 1),
    on top of Hermes' own cap (`agent.max_verify_nudges`, 3 by default).
  * **Never blocks.** Every failure path — no run, missing bundled engine,
    unparseable status JSON — returns `None` and lets the turn finish. A gate
    that jams is worse than no gate.

Stdlib only and importable without Hermes: the only Hermes touch is the lazy
session-cwd lookup, and it is optional (the edited paths are the primary hint).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

try:  # a package import when the host loaded us as one …
    from . import _load, tools
except ImportError:  # … and a by-path load when it did not (repo suite, dashboard)
    import importlib.util as _ilu
    import pathlib as _pl

    _spec = _ilu.spec_from_file_location(
        "riel_plugin_load", _pl.Path(__file__).resolve().with_name("_load.py"))
    _load = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_load)
    tools = _load.sibling("riel_plugin_tools", "tools.py")

RUN_PARTS = (".riel", "runs")
MAX_ANCESTOR_DEPTH = 12

# Install defaults, filled by register(); the live value is read per call so a
# chip toggle lands on the next turn's gate without a restart.
SETTINGS = {"enabled": True, "attempts": 1}


def gate_enabled() -> bool:
    """The `gate` group right now; an unreadable config falls back to ON."""
    try:
        return _load.settings().read_bool("gate", SETTINGS.get("enabled", True))
    except Exception:
        return bool(SETTINGS.get("enabled", True))


def gate_attempts() -> int:
    """How many nudges this turn may get.

    The manifest types this as `int`, so an int or a digit string is honoured and
    anything else falls back to 1 — a hand-edited `"many"` must not become an
    unbounded gate.
    """
    try:
        value = _load.settings().read("gate_attempts", SETTINGS.get("attempts", 1))
    except Exception:
        value = SETTINGS.get("attempts", 1)
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 1


def _has_run(directory: Path) -> bool:
    """True when .riel/runs/ holds at least one contract (backups don't count)."""
    try:
        folder = directory.joinpath(*RUN_PARTS)
        if not folder.is_dir():
            return False
        return any(p.is_file() and p.suffix == ".md"
                   and not p.name.endswith(".bak.md")
                   for p in folder.iterdir())
    except (OSError, ValueError):
        # ValueError: a NUL byte or an unrepresentable path — never our problem.
        return False


def _normalize(raw, *, require_absolute: bool = False) -> Path | None:
    """Absolute, symlink-resolved path for *raw*, or None when it is junk.

    ``require_absolute`` is for *edited file* paths: Hermes records absolute
    paths, and a relative one can only be resolved against this process's cwd —
    the exact guess this gate must not make.
    """
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        candidate = Path(os.path.expanduser(text))
    except (OSError, ValueError):
        return None
    if require_absolute and not candidate.is_absolute():
        return None
    if not candidate.is_absolute():
        candidate = Path(os.path.abspath(text))
    try:
        return Path(os.path.realpath(candidate))
    except (OSError, ValueError):
        return None


def _is_riel_path(path_str) -> bool:
    """True when *path_str* lives inside a `.riel/` directory."""
    try:
        return ".riel" in Path(str(path_str)).parts
    except (TypeError, ValueError):
        return False


def find_worktree(changed_paths, session_cwd=None, max_depth: int = MAX_ANCESTOR_DEPTH) -> str | None:
    """The Riel-tracked worktree this turn's edits belong to, or None.

    The **edited files win** over the session cwd: the gate asks "did you
    finish the run you just touched", and a turn can edit a worktree other
    than the one the session sits in (absolute paths, several repos). When
    `changed_paths` is non-empty and NONE of those paths resolves to a tracked
    worktree, the session cwd is NOT tried (the turn touched something else).
    The session cwd is the fallback only when `changed_paths` is empty.

    Both are guesses that only count when a contract is actually there —
    "no contract" means "not a Riel task", never "use the gateway's cwd",
    and a worktree without one is left alone. `.riel/` paths are ignored
    (state edits alone never trigger the gate). Blanks and relative
    paths are skipped for the same reason: `Path("")` is `.`, which would
    silently answer about whatever directory the process runs in.
    """
    raw_paths = list(changed_paths or [])
    candidates = []
    for raw in raw_paths:
        if _is_riel_path(raw):
            continue
        start = _normalize(raw, require_absolute=True)
        if start is None:
            continue
        if not start.is_dir():
            start = start.parent
        candidates.append(start)
        # `Path.parents` takes no slice on Python 3.9 — count instead.
        for depth, parent in enumerate(start.parents):
            if depth >= max_depth:
                break
            candidates.append(parent)
    if not raw_paths:
        candidates.append(_normalize(session_cwd))
    for candidate in candidates:
        if candidate is not None and _has_run(candidate):
            return str(candidate)
    return None


def _pending(state, key: str, done_value: str) -> int:
    """Pending count for one register — dict id→word, else 0.

    The engine's `run status` answers DICTS of id → word (`{"P1": "open"}`,
    `{"G1": "pending"}`). A non-dict shape counts as 0 (no legacy shims).
    """
    items = state.get(key) or {}
    if isinstance(items, dict):
        return sum(1 for value in items.values() if value != done_value)
    return 0


def _is_active(state: dict) -> bool:
    """The run is active: the engine says `status: "active"`. A draft is never."""
    return state.get("status") == "active"


def _waiting_owner(state: dict) -> bool:
    """True when an active contract has at least one open question (`Q#` open)."""
    register = state.get("open")
    return isinstance(register, dict) and any(v == "open" for v in register.values())


def assess(worktree) -> dict:
    """Run-state facts the gate decides on. Never raises; no subprocess.

    The engine is called ONCE through `tools._engine_call(["run", "list",
    "--no-todos"], …)`: no TodoStore, no tool wrapper, no side effects.
    Counts include ONLY active, non-done contracts (so claims/gates numbers
    match the pending ones). A contract that fails to read is isolated in
    `broken_slugs`; `facts["error"]` is reserved for a failed GLOBAL call.
    """
    facts = {
        "present": False,
        "active": False,
        "claims": 0,
        "gates": 0,
        "pending_claims": 0,
        "pending_gates": 0,
        "contracts": 0,
        "pending_slugs": [],
        "stale_slugs": [],
        "dirty_slugs": [],
        "scope_violations": {},
        "stuck_gates": {},
        "pending_details": [],
        "waiting_owner_slugs": [],
        "broken_slugs": [],
        "do_not": [],
        "error": None,
    }
    root = _normalize(worktree)
    if root is None or not root.is_dir() or not _has_run(root):
        return facts
    facts["present"] = True
    try:
        code, out, err = tools._engine_call(["run", "list", "--no-todos"], str(root))
    except Exception as exc:
        facts["error"] = f"the gate could not read the run state: {exc}"
        return facts
    if code != 0:
        facts["error"] = (err or "").strip() or "the engine's list call failed"
        return facts
    try:
        listing = json.loads(out or "{}")
    except ValueError:
        facts["error"] = "the engine's list call did not return JSON"
        return facts
    contracts = listing.get("contracts") if isinstance(listing, dict) else None
    if not isinstance(contracts, list):
        facts["error"] = "the engine's list call did not return contracts"
        return facts
    facts["contracts"] = len(contracts)
    for state in contracts:
        if not isinstance(state, dict):
            continue
        slug = state.get("slug") or "?"
        if state.get("error"):
            text = str(state["error"])
            if "stale state" in text.lower():
                facts["stale_slugs"].append(slug)
                facts["active"] = True
            else:
                facts["broken_slugs"].append(slug)
            continue
        if not _is_active(state):
            continue
        facts["active"] = True
        if _waiting_owner(state):
            facts["waiting_owner_slugs"].append(slug)
            continue
        done = bool(state.get("done"))
        if not done:
            facts["claims"] += len(state.get("claims") or {})
            facts["gates"] += len(state.get("gates") or {})
            pending_claims = _pending(state, "claims", "covered")
            pending_gates = _pending(state, "gates", "passed")
            facts["pending_claims"] += pending_claims
            facts["pending_gates"] += pending_gates
            if pending_claims or pending_gates:
                facts["pending_slugs"].append(slug)
        if state.get("dirty_since_evidence"):
            facts["dirty_slugs"].append(slug)
        if state.get("scope_violations"):
            facts["scope_violations"][slug] = list(state["scope_violations"])
        if state.get("stuck_gates"):
            facts["stuck_gates"][slug] = dict(state["stuck_gates"])
        focus = state.get("focus")
        if isinstance(focus, dict):
            if not done:
                pending_g = [
                    {"id": g["id"], "command": str(g.get("command") or "")}
                    for g in (focus.get("pending_gates") or [])
                    if isinstance(g, dict) and g.get("id")
                ]
                open_c = [
                    c["id"]
                    for c in (focus.get("open_claims") or [])
                    if isinstance(c, dict) and c.get("id")
                ]
                if pending_g or open_c:
                    facts["pending_details"].append({
                        "slug": slug,
                        "pending_gates": pending_g,
                        "open_claims": open_c,
                    })
            for bullet in focus.get("do_not") or []:
                text = str(bullet).strip()
                if text and text not in facts["do_not"]:
                    facts["do_not"].append(text)
    return facts


def nudge_message(worktree: str, facts: dict) -> str | None:
    """The continuation message, or None when the run holds the line."""
    if not facts.get("present") or facts.get("error"):
        return None
    if not facts.get("active"):
        return None  # a draft run is not the gate's business
    pending_claims = facts.get("pending_claims", 0)
    pending_gates = facts.get("pending_gates", 0)
    stale_slugs = facts.get("stale_slugs") or []
    dirty_slugs = facts.get("dirty_slugs") or []
    scope_violations = facts.get("scope_violations") or {}
    stuck_gates = facts.get("stuck_gates") or {}
    pending_details = facts.get("pending_details") or []
    do_not = facts.get("do_not") or []

    if not (stale_slugs or scope_violations or dirty_slugs or pending_gates or pending_claims):
        return None

    lines = []
    parts = []
    if pending_gates:
        parts.append(f"{pending_gates} gate(s) sin evidencia")
    if pending_claims:
        parts.append(f"{pending_claims} claim(s) pendiente(s)")

    if parts:
        slugs = facts.get("pending_slugs") or []
        which = ("el run activo tiene" if len(slugs) <= 1 else
                 "los runs activos " + ", ".join("`" + s + "`" for s in slugs) + " tienen")
        selector = "" if len(slugs) <= 1 else (
            " Pasa `run: \"" + slugs[0] + "\"` (o el slug que toque) para elegir el contrato.")
        lines.append(
            f"Riel: este turno editó código dentro de `{worktree}` y {which} "
            f"{', '.join(parts)}.{selector}"
        )
    else:
        lines.append(f"Riel: este turno editó código dentro de `{worktree}` y el run activo requiere atención.")

    if stale_slugs:
        stale_list = ", ".join(f"`{s}`" for s in stale_slugs)
        lines.append(
            f"Contrato stale ({stale_list}): la definición o el shaping cambió; "
            f"`riel_run(verb=\"rebase\", run=\"{stale_slugs[0]}\")` re-fija los hashes, "
            "pero REABRE TODOS los gates y claims del run (la evidencia vieja queda "
            "histórica y hay que volver a registrarla): hazlo sólo si el cambio de "
            "Definition/shaping es intencional."
        )

    if scope_violations:
        for slug, paths in scope_violations.items():
            path_list = ", ".join(str(p) for p in paths)
            lines.append(
                f"Violación de alcance (`{slug}`): archivos fuera de scope: {path_list} — "
                "atribuye primero si son de este run o de otro trabajo en el árbol; "
                "NO reviertas trabajo ajeno. Si son de este run, corrige el código o "
                "ajusta allow: en la Definition (rebase reabre TODOS los gates y claims)."
            )

    if dirty_slugs:
        dirty_list = ", ".join(f"`{s}`" for s in dirty_slugs)
        lines.append(
            f"Cambios tras evidencia ({dirty_list}): la última evidencia aprobada "
            "corresponde a otro contenido del árbol (cambios posteriores en disco); "
            "re-ejecuta los gates con `riel_note` sobre el árbol actual."
        )

    if pending_details:
        detail_chunks = []
        for entry in pending_details:
            slug = entry.get("slug") or "?"
            g_strs = [
                f"{g['id']} (`{g['command']}`)" if g.get("command") else str(g["id"])
                for g in (entry.get("pending_gates") or [])
            ]
            c_strs = [str(c) for c in (entry.get("open_claims") or [])]
            chunk = []
            if g_strs:
                chunk.append("gates: " + ", ".join(g_strs))
            if c_strs:
                chunk.append("claims: " + ", ".join(c_strs))
            if chunk:
                prefix = f"[{slug}] " if len(pending_details) > 1 else ""
                detail_chunks.append(prefix + "; ".join(chunk))
        if detail_chunks:
            lines.append("Pendiente ahora — " + " | ".join(detail_chunks))

    if stuck_gates:
        stuck_strs = [
            f"{gid} ({slug}: {count} fallos)"
            for slug, gmap in stuck_gates.items()
            for gid, count in gmap.items()
        ]
        if stuck_strs:
            lines.append(
                "Gate atascado (" + ", ".join(stuck_strs) + "): detén los parches a ciegas, "
                "revalúa tu hipótesis o escala al usuario."
            )

    if do_not:
        compact_dn = "; ".join(do_not[:4])
        if len(do_not) > 4:
            compact_dn += f" (+{len(do_not) - 4} más)"
        lines.append(f"DO NOT: {compact_dn}")

    if pending_gates or pending_claims:
        lines.append(
            "Antes de cerrar: ejecuta los gates reales con "
            "`riel_note(gates=[\"G#\"], covering=\"alcance que cubre\", claims=[\"P#\"])` "
            "— omite `command` cuando el gate ya tiene comando congelado (`— cmd:`) y "
            "pásalo sólo si el gate no lo tiene; pasa en `claims` sólo los claims que "
            "ese comando ejercita de verdad. Lee `passed`/`gate_passed` (no el "
            "`exit_code` de la nota) para saber si el gate pasó — o actualiza el "
            "estado del run si ya no aplica, y vuelve a cerrar el turno."
        )
    return "\n".join(lines)


def _session_cwd(session_id) -> str | None:
    """The session's recorded cwd — one resolver for the whole package (`_load`)."""
    return _load.session_cwd(session_id)


def pre_verify(session_id: str = "", coding: bool = False, attempt: int = 0,
               changed_paths=None, **kwargs) -> dict | None:
    """Hook callback: continue the turn while the active run has work pending.

    Signature note: Hermes inspects hook signatures and passes every keyword it
    declares, so this stays `**kwargs`-tolerant (a new payload field must never
    break registration). `coding` is accepted but not required — the run check
    is the real scope. Edits under `.riel/` are ignored: a turn that only wrote
    run state never triggers the gate.
    """
    if not gate_enabled():
        return None
    try:
        if not _load.settings().read_bool("tools", True):
            return None
    except Exception:
        pass  # retain the fail-open gate when the settings store is broken
    if attempt >= gate_attempts():
        return None
    try:
        raw_changed = list(changed_paths or [])
        code_changed = [p for p in raw_changed if not _is_riel_path(p)]
        if raw_changed and not code_changed:
            return None
        worktree = find_worktree(code_changed, session_cwd=_session_cwd(session_id))
        if not worktree:
            return None
        message = nudge_message(worktree, assess(worktree))
        return {"action": "continue", "message": message} if message else None
    except Exception:
        # A gate that jams is worse than no gate.
        return None
