"""Session-owned TodoStore synchronization for the Riel run projection.

The run engine stays host-independent: it projects the goal, phases, gates and
steps into the flat ``{id, content, status, parent}`` list Hermes accepts. This
module writes that projection into the CALLING session's TodoStore, namespacing
every row by its contract slug (the engine already emits ``riel-<slug>-…`` ids;
ids without the prefix are prefixed here) and replacing ONLY that contract's
rows. User rows and rows of other active contracts are preserved.

No process-global store is created. The store belongs to the live AIAgent of
the session id Hermes puts on the tool call; the classic CLI fallback (the
agent attached to the plugin context) is used ONLY when the call carries no
session id. A non-empty unknown session id never falls back to another
session's store. When no store is reachable the run state remains the source
of truth: `attach` omits `todo_sync` and never writes a warning to stderr.
"""
from __future__ import annotations

import sys

TODO_PREFIX = "riel-"
_CONTEXT = {"context": None}


def configure(context) -> None:
    """Record the plugin context used as the classic-CLI fallback."""
    _CONTEXT["context"] = context


def _store_for(context, session_id):
    """The live TodoStore for this session, or None.

    Gateway/TUI sessions are held in ``tui_gateway.server._sessions`` keyed by
    the same id Hermes passes to tool handlers. When a NON-EMPTY session_id is
    given and not found there, this returns None — never the CLI agent's store,
    which would write into a different session's checklist. The classic CLI
    agent on ``PluginContext._manager._cli_ref`` is used only when session_id
    is empty (a CLI call without a session id).
    """
    if session_id:
        server = sys.modules.get("tui_gateway.server")
        sessions = getattr(server, "_sessions", None) if server is not None else None
        if not isinstance(sessions, dict):
            return None
        record = sessions.get(session_id)
        agent = record.get("agent") if isinstance(record, dict) else None
        store = getattr(agent, "_todo_store", None)
        return store if store is not None else None
    manager = getattr(context, "_manager", None)
    agent = getattr(getattr(manager, "_cli_ref", None), "agent", None)
    return getattr(agent, "_todo_store", None)


def _publish(session_id, state) -> None:
    """Best-effort `todo.updated` to the live client; the store write is the truth."""
    server = sys.modules.get("tui_gateway.server")
    emit = getattr(server, "_emit", None) if server is not None else None
    if callable(emit) and session_id:
        try:
            emit("todo.updated", session_id, state)
        except Exception:
            pass


def _prefix_for(slug) -> str:
    text = str(slug or "").strip()
    return TODO_PREFIX + (text + "-" if text else "")


def _normalize_row(row, prefix: str) -> dict:
    """Copy one projection row, namespacing its id/parent when it lacks `riel-`."""
    out = dict(row)
    rid = str(out.get("id") or "")
    if rid and not rid.startswith(TODO_PREFIX):
        out["id"] = prefix + rid
    parent = out.get("parent")
    if parent and not str(parent).startswith(TODO_PREFIX):
        out["parent"] = prefix + str(parent)
    return out


def _is_slug_row(row, slug: str) -> bool:
    return str(row.get("id", "")).startswith(TODO_PREFIX + str(slug) + "-")


def synchronize(context=None, store=None, items=None, clear=False, session_id="",
                slug=None, run_slug=None):
    """Replace only this contract's Riel rows; report the actual outcome.

    * ``clear=True`` removes EVERY `riel-` row (used by `riel_clean`).
    * ``slug=<slug>`` (or ``run_slug=<slug>``) replaces only rows whose id
      starts with `riel-<slug>-`; user rows and other contracts' rows stay.
      Passing ``items=[]`` with a slug clears just that run's rows — the v6
      terminal-lifecycle cleanup for done/superseded/abandoned runs.
    * ``slug=None`` (direct legacy callers) replaces every `riel-` row.
    """
    if slug is None and run_slug is not None:
        slug = run_slug
    store = store or _store_for(context or _CONTEXT.get("context"), session_id)
    if store is None:
        return {"status": "unavailable", "namespace": TODO_PREFIX,
                "reason": "this session exposes no TodoStore to the plugin"}
    try:
        snapshot = store.snapshot()
        existing = snapshot.get("todos", [])
        if clear:
            preserved = [row for row in existing
                         if not str(row.get("id", "")).startswith(TODO_PREFIX)]
            rows = []
        else:
            if slug:
                target = str(slug).strip()
                preserved = [row for row in existing
                             if not _is_slug_row(row, target)]
                prefix = _prefix_for(target)
            else:
                preserved = [row for row in existing
                             if not str(row.get("id", "")).startswith(TODO_PREFIX)]
                prefix = _prefix_for("")
            rows = items
            if rows is None:
                raise ValueError("the run returned no todo projection")
            if not isinstance(rows, list):
                raise ValueError("the run returned an invalid todo projection")
            rows = [_normalize_row(row, prefix) if isinstance(row, dict) else row
                    for row in rows]
        written = store.write(preserved + rows)
        if len(written) != len(preserved) + len(rows):
            raise ValueError("the host dropped a todo row")
        state = store.snapshot()
        _publish(session_id, state)
        return {"status": "cleared" if clear else "synced",
                "items": 0 if clear else len(rows),
                "revision": state.get("revision"), "namespace": TODO_PREFIX}
    except Exception as exc:
        return {"status": "unavailable", "namespace": TODO_PREFIX,
                "reason": str(exc)[:400]}


def attach(payload, context=None, store=None, items=None, clear=False, session_id="",
           slug=None, run_slug=None):
    """Attach the sync result to a successful envelope when a store exists.

    When no store is reachable the payload is left untouched (no `todo_sync`
    key, no warnings): the model gets a minimal answer and the run state
    remains the source of truth. Accepts both the v6 envelope (`ok: true`) and
    legacy `exit_code` payloads.
    """
    if payload.get("ok") is False or payload.get("exit_code") not in (0, None):
        return payload
    result = synchronize(
        context, store, items=items, clear=clear, session_id=session_id,
        slug=slug, run_slug=run_slug)
    if result.get("status") != "unavailable":
        payload["todo_sync"] = result
    return payload
