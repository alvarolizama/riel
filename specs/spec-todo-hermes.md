# Spec 1 — Hermes projections

A session todo and the Riel status document are projections. Neither stores
accepted execution state: `.riel/runs/<slug>.md` does. They may be regenerated freely
from the run and never re-imported as evidence.

## Session checklist

The checklist is synchronized ONLY after a mutating operation, and only when the
`sync_todos` setting is true (default). `riel_note` uses the `todos` projection
in its own engine JSON (zero extra engine calls); `riel_run` `activate`/`rebase`
makes ONE auxiliary `run status` call for that contract; `riel_clean` clears
every `riel-` row. Reads (`status`, `list`), the desktop chip's HTTP polling and
the `pre_verify` hook NEVER write the TodoStore.

Rows are the engine's flat projection `{id, content, status, parent}` (statuses
`pending`, `in_progress`, `completed`), nested as
`GOAL → PHASE → CHECK (gate) → step subcheck` via `parent`; the goal row has no
parent. Every id is namespaced by the contract's slug — `riel-<slug>-goal`,
`riel-<slug>-phase-F1`, `riel-<slug>-gate-G1`, `riel-<slug>-step-F1S1` — and the
goal reads `GOAL [<slug>]: …`, so parallel contracts never collide. `todos.py`
adds the `riel-<slug>-` prefix to rows that lack it and replaces ONLY that
contract's rows; user rows and rows of other contracts are preserved. Only
passing current-revision evidence completes a gate or phase.

The write goes to the live TodoStore of the session id on the tool call, never
a process-global store. `_store_for` does NOT fall back to the CLI agent's store
when a non-empty `session_id` is unknown; the classic CLI agent is used only when
the call carries no session id. When no store is reachable the payload is left
untouched (no `todo_sync` key, no warning on `stderr`); the run file remains the
source of truth. A checklist checkbox never writes back to the run.

## Run status

`riel_run(verb="status")` is the machine state for the gate and desktop chip. It
answers the format and status (`"active"` or `"draft"`; there is no paused or
archived state), contract revision, title, derived `current_phase`,
`ready_phases` and `next`, claim and gate results, Open questions, Evidence
(`total`/`counted`), `dirty_since_evidence`, `scope_violations`, `stuck_gates`,
the active-phase `focus` card (`phase`, `deliverable`, `pending_gates` with
commands, `open_claims`, `do_not`, `core`), the bound shaping and computed
`done`.

By direct CLI the engine includes a `todos` projection in `status` and `list`
unless `--no-todos` is passed. The `riel_run` tool always passes `--no-todos` for
`status`/`list` and never attaches `todos` to its envelope. `run list` accepts
`--run <slug>` as an optional filter; without it it lists every contract.

Status failures are explicit: a stale shaping or Definition revision is not silently
interpreted as a new Definition. Mutating code under an active run without closing all
its claims and mandatory gates — or leaving `dirty_since_evidence` or
`scope_violations` unresolved — keeps `done` false.

## Gate hook and prompt section

`pre_verify` reads `run list --no-todos` ONCE through `tools._engine_call`
(in-process first, subprocess only when the engine cannot load). It considers
only contracts with `status == "active"` and `done` false; drafts and finished
runs never add pending counts and never nudge. An active run with any `Open`
`Q#` whose value is `"open"` is waiting for the owner (`waiting_owner_slugs`)
and is not nudged. A contract that fails individually goes to `broken_slugs`
and does not silence other active runs; `facts.error` is reserved for a failed
global read. Edits under `.riel/` are ignored: a turn that only touched `.riel/`
returns `None`. The worktree comes from the edited paths; the session cwd is a
fallback only when the turn changed no files.

The nudge is non-destructive: it attributes scope violations before asking for
any revert (it never orders reverting someone else's work), warns that `rebase`
reopens ALL gates and claims, shows pending gates (with frozen commands) and
claims, `DO NOT`, and `STUCK WARNING` when stuck, and its example `riel_note`
call explains omitting `command` for frozen gates and reading
`passed`/`gate_passed`.

The `riel` prompt section (`section.py`) is 100% STATIC because Hermes freezes
prompt sections once per session: HEAD, the live topic line from `guide/`, the
door line naming the seven tools (including that they are deferred and reached
with `tool_search "riel"`), and the optional `harness_note` when it fits the
3000-char budget. It publishes no worktree state, no contract list, no `Core`
and no pending counts; read those with `riel_run(verb="status")`.

`riel_clean` wipes `.riel/logs/` alongside the rest of `.riel/` (keeping only
the lock and `archive/`) and clears the session's `riel-` checklist rows.

## Packets

`run slice` requires an active contract and a phase; it produces an immutable
Definition subgraph (global sections plus one phase block verbatim and the frozen
Basis) with no independently writable State or Evidence. Children return
candidate command results; the parent reruns commands through `riel_note` before
they enter Evidence.

Display progress therefore travels in one direction: Definition+Evidence to status
and todo, never UI checkbox to Definition, shaping or Evidence.
