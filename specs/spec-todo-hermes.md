# Spec 1 — Hermes projections

A session todo and the Riel status document are projections. Neither stores accepted execution state: `.riel/runs/slug.json` does. They may be regenerated freely from the run and are never re-imported as evidence.

## Session checklist

The checklist is synchronized only after a mutating operation, and only when the `sync_todos` setting is true (default). Mutating verbs are `create`, `update`, `activate`, `resume`, `note` and `clean`. Reads (`status`, `list`), the desktop chip's HTTP polling and the `pre_verify` hook never write the TodoStore. When no real store is reachable for the calling session, nothing is written, no `todo_sync` key is attached and no warning is written to stderr.

Rows are the engine's flat projection `{id, content, status, parent}` with statuses `pending`, `in_progress` and `completed`. They nest as goal → phase → gate → step via `parent`; the goal row has no parent. Every id is namespaced by contract slug: `riel-slug-goal`, `riel-slug-phase-F1`, `riel-slug-gate-G1`, `riel-slug-step-F1S1`. `todos.py` adds the `riel-slug-` prefix to rows missing it and replaces only that contract's rows: user rows and rows of other contracts are preserved.

Only passing evidence valid for the gate's current command completes a gate or phase. When a contract reaches a terminal lifecycle (`done`, `superseded`, `abandoned`), its `riel-slug-*` rows are removed so no checked items linger. `riel_clean` on success clears every `riel-` row (`clear=True`). A checklist checkbox never writes back to the run.

The write targets the live TodoStore of the session id on the tool call, never a process-global store. `_store_for` looks up `tui_gateway.server._sessions[session_id]` when `session_id` is non-empty and returns `None` when that session is unknown — it never falls back to another session's store. The classic CLI agent on the plugin context is used only when the call carries no session id. The store write and `todo.updated` publish stay silent on failure.

## Engine `include_todos`

The status dict includes `"todos"` only when the engine is called with `include_todos=True` (internal use by `tools.py` and `todos.py`). `riel_run(verb="status")` and `list` never request it, and `riel_note` strips `todos` from the contract it returns to the model; only the tool layer uses the projection to synchronize. Direct engine CLI `dispatch({"resource": "run", "action": "list", "args": {"include_todos": true}})` exposes it for diagnostics.

## Run status

`riel_run(verb="status")` is the machine state for the gate, the chip and the model. It returns the run's `slug`, `title`, `objective`, `lifecycle` (`draft`, `active`, `paused`, `done`, `superseded` or `abandoned`), `done` bool, `rev`, derived `current_phase`, `ready_phases` and `next`, claim and gate results, open questions (`open`/`closed`), `evidence` (`total`, `counted`), `scope_violations`, `stuck_gates`, `shaping`, `shaping_changed`, the `focus` card (`phase`, `deliverable`, `pending_gates`, `open_claims`, `do_not`, `open_questions`), `lifecycle_reason`, `superseded_by` and `path` (`.riel/runs/slug.json`; no rendered-Markdown key). With no `slug`, `status` succeeds only when exactly one contract exists; with several it fails listing the slugs. `list` always returns `contracts` sorted by slug, empty included.

## Gate hook and prompt section

`pre_verify` reads the engine ONCE per assessment through `tools._call_engine("run", "list", {}, worktree)` (never `tools.riel_run`). It considers only contracts with `lifecycle == "active"` and `done` false; draft, paused, done, superseded and abandoned runs never add pending counts and never nudge. An active run with any value `"open"` in `state["open"]` is waiting for the owner (`waiting_owner_slugs`) and is not nudged. A contract that fails individually goes to `broken_slugs` and does not silence other active runs; `facts["error"]` is reserved for a failed global read. Edits under `.riel/` are ignored: a turn that only touched `.riel/` returns `None`. The worktree comes from the edited paths; the session cwd is a fallback only when the turn changed no files. The nudge attributes scope violations before asking for changes, never orders reverting someone else's work, prints pending gates/claims, `do_not` and stuck warnings, and its example explains `riel_note(gates=["G#"], run="slug")`, omitting `command` for frozen gates, and reading `passed`.

The `riel` prompt section (`section.py`) is static because Hermes freezes prompt sections once per session: a short v6 HEAD, the live topic line from `guide/`, the door line naming the six tools (noting they are deferred and reached with `tool_search "riel"`), and the optional `harness_note` within the 3000-char budget. It publishes no volatile worktree state, no contract list and no pending counts; read those with `riel_run(verb="status")`.

## Packets and display direction

`run slice` returns a JSON slice of global fields plus one phase; children do not receive mutable state or evidence, and the parent records evidence itself. Display progress travels one way: canonical JSON and evidence to status and todo, never a UI checkbox back to the contract.
