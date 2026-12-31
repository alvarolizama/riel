# Spec 8 — The Contract and its run format (riel-run/v2)

This document specifies the contract: the artifact a run executes. In Riel 6.1.0 the canonical file is `.riel/runs/slug.json` with `format: "riel-run/v2"`. Runs are JSON only: no `.md` view file is written under `.riel/runs/`. There is no converter and no reader for v5 `riel-run/v1` Markdown contracts: any other file in `.riel/runs/` is invisible to the engine.

## Role and location

A run is one contract executed in place at `.riel/runs/slug.json` inside the worktree's `.riel/` directory. It may bind one shaping from `.riel/shapings/` — or, as free context, any existing relative `.md` file in the worktree (Spec 2) — and may be ordered by `.riel/project.json` (Spec 9). Several contracts may coexist in one worktree; `slug` selects one, and `status` without a slug resolves only when there is exactly one contract, otherwise it fails naming the available slugs. `list` always returns every contract sorted by slug. For parallel tracks, separate `git worktree` checkouts remain the recommended isolation.

Other files under `.riel/`: `logs/E#.log` for raw gate output, `shapings/<slug>.md` for editable Markdown shapings, `project.json` for the project, `archive/timestamp/` for archived state, and `.run.lock` for short exclusive writes. The lock is never held while a gate command runs.

## Canonical JSON only

`.riel/runs/slug.json` holds:

- `format`: `"riel-run/v2"`.
- `slug`: matches `^[a-z0-9][a-z0-9-]{0,63}$`; derived from `objective` on `create` when omitted.
- `title`, `objective`, `context`, `deliverable`, `constraints`, `do_not`.
- `scope`: `{"allow": [...], "deny": [...]}` glob lists.
- `shaping`: null, `{"slug": "shop", "path": ".riel/shapings/shop.md", "id": "shp_..."}` for a shaping slug, or `{"slug": "docs/ctx.md", "path": "docs/ctx.md", "id": null}` for an external `.md` context file; `shaping_sha` is the sha256 of the linked `.md` bytes (informational; drives `shaping_changed` only).
- `lifecycle`: one of `draft`, `active`, `paused`, `done`, `superseded`, `abandoned`.
- `rev`: integer incremented by definition changes (`create`, `update`), not by evidence.
- `phases`: list of `{id, title, steps, depends_on, claims, gates}`. A claim is `{id, text}`; a gate is `{id, label, cmd, timeout, proves}`.
- `evidence`: list of `{id: "E#", rev, gates, claims, command, exit_code, partial, covering, tree, ts, out, log}`.
- `open`: list of `{id: "Q#", question, settled_by, answer, evidence, closed_at}`.
- `notes`: list of `{ts, kind: "note"|"decision", text}` (last 100 kept).
- `scope_baseline`: flat JSON map `{path: blob_sha}` or null.
- `lifecycle_reason`, `superseded_by`, `created_at`, `updated_at`.

Writes are atomic (temp file in the same directory plus `os.replace`), under `.run.lock` for mutations, and always refresh `updated_at`. No operation writes a `.md` file in `.riel/runs/`; a human view is rendered in memory by the engine from the canonical dict only when `include_markdown` is requested (see Status derivation). `run archive` may move an orphan `.md` left by an older layout along with the JSON, but never regenerates one. Shapings are editable Markdown only (Spec 2); the project is JSON only (Spec 9).

## Spec and validation

`create` args: `slug` optional, `spec` dict required, `activate` bool default true, `force` bool default false. `spec` accepts `objective` (required non-empty), `title`, `context`, `deliverable`, `constraints` and `do_not` (list of strings or a line/comma-separated string), `scope` (`allow`/`deny` lists, also accepted directly on `spec`), `shaping` (slug string or `{"slug": ...}`; the shaping slug or `.md` context path must exist) and `phases` (non-empty list).

A `spec.shaping` value is resolved as follows: an existing `.riel/shapings/<value>.md` wins (shaping by slug); otherwise a relative path ending in `.md` that exists inside the worktree is accepted as free context (no Riel format and no source validation are applied to that file). Absolute paths or paths escaping the worktree are rejected. The run records `shaping` (`slug`, `path`, `id`) and `shaping_sha` over the file bytes; `status.shaping_changed` compares the current hash and is informational only — it never affects `done`.

Id normalization: phase ids default `F1..Fn` in order, claim ids default `P1..Pn` across phases in order, gate ids default `G1..Gm` across phases in order. Explicit ids must be unique per kind. `depends_on` must reference existing phase ids, be acyclic and exclude self-dependency. A run needs at least one gate in total (`run needs at least one gate`). Each gate accepts `label` (default `cmd` or `gate ID`), `cmd` (string or null; empty string becomes null), `timeout` (positive int or null) and `proves`. If the `proves` key is absent, the gate proves every claim of its own phase; `proves: []` proves none; an explicit list must name existing claim ids. Warnings (non-blocking) report unfrozen gates (`cmd` null), claims no gate proves, and phases without gates or claims.

`activate: true` (default) sets `lifecycle = "active"` and snapshots `scope_baseline`; `activate: false` creates a `draft` with `scope_baseline: null`. An existing slug refuses without `force: true`, which backs up the old file under `.riel/archive/timestamp/runs/`. Validation failures return `ok: false` and write nothing.

`validate` accepts `spec` or `slug`. With `spec` it validates the spec shape and requires any named shaping to exist; with `slug` it validates the stored run including its linked shaping in `.riel/shapings/` and its sources (an external `.md` context file is only checked for existence). It returns `ok: true` with `valid`, `issues` and `warnings` (or `ok: false` when the slug does not exist).

## Evidence by command

Validity is per command, never per prose revision or tree hash:

- A gate `G` is `passed` when an evidence row has `exit_code == 0`, `partial == false`, includes `G.id` in `gates`, and its `command` normalized by whitespace (`" ".join(cmd.split())`) equals the gate's current normalized `cmd`. When `G.cmd` is empty/null, any passing non-partial row naming `G` counts.
- A claim `P` is `covered` when a passing non-partial row lists `P` in `claims` and every gate named on that row is still valid for its current command.
- Changing a gate's `cmd` reopens only that gate (and claims uniquely proved by it). Editing title, context, steps, notes or adding phases/claims does not reopen gates. Commits and unrelated files do not invalidate evidence.
- `tree` on an evidence row is audit information only and never blocks `done`.
- `rev` is never used to filter evidence; rows from older revisions remain in `evidence` for history but their command comparison governs validity.

## Engine API and tool mapping

`engine/run.py` exports `VERSION = "6.1.0"`, `EngineError`, and `dispatch(request: dict, worktree: str) -> dict`. `dispatch` never raises: errors become `{"ok": false, "error": "..."}`. The request shape is `{"resource": "run"|"shape"|"project"|"note"|"clean", "action": "...", "args": {...}}`. The minimal CLI is `python3 run.py --worktree DIR "json-request"`, printing one JSON line and exiting 0 when `ok` is true or 1 otherwise; `--version` prints `6.1.0`. There are no legacy argparse subcommands.

The tool layer maps `riel_run(verb=...)` to `resource: "run"`, `action: verb`, and passes `slug` (or the `run` alias), `phase`, `by`, `reason`, `spec`, `activate`, `force`, `reset_baseline`. `riel_note` maps to `resource: "note"`, `action: "write"` with the note arguments; it injects `default_timeout` from the `gate_timeout` setting when the caller did not pass `timeout`.

## `note` — the only evidence and note writer

`note` accepts `slug` (or `run`), `gates`, `command`, `covering`, `claims`, `partial`, `timeout`, `default_timeout`, `text`, `decision`, `open`, `settled_by`, `close`, `answer` and `evidence`. One note has one kind: the active categories are gates, text/decision, open and close; mixing categories fails with `one note, one kind`, and zero categories fails with `nothing to note`. `answer`/`evidence` require `close`; `command`/`covering`/`partial`/`timeout` require `gates`.

Gate mode runs only on an `active` run. Frozen gates use their own `cmd`; passing a different `command` fails, and passing `command` with multiple distinct frozen commands is ambiguous. Unfrozen gates require `command`. Groups are formed by command; each distinct command runs once in order, creating one `E#` row per command. A passing group covers the union of `proves` of its gates, optionally filtered by `claims` (each filtered id must belong to the named gates' `proves`). `covering` defaults to the joined labels. `partial: true` records a row without passing or covering. `results` reports per-row detail; top-level `passed` is true only if every executed command exited 0 and `partial` is false; `gate_passed` mirrors `passed`; `ok` only says the note was written. The response includes `contract` with `todos` internally for the tool and flattens `done`, `lifecycle`, `claims`, `gates`, `open`, `scope_violations`, `current_phase`, `next` for the model.

Timeout resolution per command group: call `timeout` → minimum non-null gate `timeout` in the group → `default_timeout` (from the `gate_timeout` setting) → `RIEL_NOTE_TIMEOUT` read at call time → 120 seconds. Commands run with `shell=True`, `cwd=worktree`, `start_new_session=True`, outside `.run.lock`; on timeout the engine kills the process group (`SIGKILL`), records `exit_code: 124` and appends `[timeout after Ns]`. Before writing, under lock, the engine verifies the run is still active and the target gate commands did not change; otherwise it refuses and writes nothing.

Open mode: `open` question string with optional `settled_by`; mints the next `Q#`. Close mode: `close` normalized from `Q1`, `1` or `"1"`; a question can be closed once; requires `answer` non-empty or `evidence` (a passing, non-partial row still valid for its commands); works in active, paused or done and never reopens `done`. Text/decision mode appends to `notes` with the corresponding kind in draft/active/paused/done.

## Scope baseline and violations

`scope_baseline` is fixed on activation and refreshed only when `update` changes `scope` or receives `reset_baseline: true`. Paths evaluated are the delta between `scope_baseline` and current content blobs (`_git_state` blob map); without a baseline but inside git, changed paths from `git status` are used. Globs support `*`, `?` and `**` (`**` crosses `/`; `*` and `?` do not). `deny` wins; if `allow` is non-empty and the path matches no allow glob it violates. `.riel/` never violates. Outside git, `scope_violations` is empty. Pre-existing dirty files untouched by the run are not in the delta; committing an out-of-scope file does not remove it from the delta (blob unchanged); reverting to baseline content or deleting a new untracked file clears it.

## Status derivation

The status dict contains `slug`, `title`, `objective`, `lifecycle`, `done`, `rev`, `current_phase`, `ready_phases`, `next`, `claims` (`covered`/`open`), `gates` (`passed`/`pending`), `open` (`open`/`closed`), `scope_violations`, `stuck_gates`, `evidence` (`total`, `counted`), `shaping`, `shaping_changed`, `focus` (`phase`, `deliverable`, `pending_gates`, `open_claims`, `do_not`, `open_questions`), `lifecycle_reason`, `superseded_by` and `path` (`.riel/runs/slug.json`). It carries no `view` key.

`status` accepts an internal `include_markdown: true` argument used by the desktop chip: the top-level response then also carries `markdown`, the full contract Markdown rendered in memory from the run dict (starting with an HTML comment that it is rendered in memory by Riel and must be edited via `riel_run update`). No file is written; when `include_markdown` is false or absent the `markdown` key is omitted.

A phase is complete when all its gates are passed and all its claims covered (a phase with neither is complete when its predecessors are complete). `ready_phases` lists incomplete phases whose `depends_on` are complete in topological, definition-stable order; `current_phase` is the first. `next` precedence: `paused` when paused; `superseded by successor` when superseded; `abandoned` when abandoned; `run G# (label)` when the current phase has a pending gate; `close open questions` when gates and claims are ready but a question remains open; `done` when complete.

`done` is `lifecycle == "done"` or (`lifecycle == "active"` and at least one claim or gate exists, all claims covered, all gates passed and no scope violations). Mutations (`create`, `update`, `note`, `resume`) promote an active run to `done` when the formula holds and demote a done run back to `active` when an `update` breaks it; `status` and `list` never reopen a finished run. `stuck_gates` maps `G#` to the count of consecutive complete failures (`exit_code != 0 and not partial`), skipping partial rows without resetting, resetting on a pass; counts of 3 or more are reported.

`todos` is included in the status dict only when the engine is called with `include_todos=True`; `tools.py` uses it for TodoStore and strips it before answering the model (Spec 1).

## Lifecycle and verbs

`create`, `validate`, `status`, `list`, `update`, `activate`, `pause`, `resume`, `supersede`, `abandon`, `archive`, `slice` are the twelve run actions.

- `update` merges only keys present in `spec`; refuses `superseded`/`abandoned`; conserves `evidence`; returns `contract` and `reopened_gates` (gate ids that became pending). A changed `shaping` updates the recorded hash and reports `shaping_changed` informationally.
- `activate` moves draft → active with a baseline; idempotent on active; errors on paused/terminal.
- `pause` moves active → paused with optional `reason` stored in `lifecycle_reason`. `resume` moves paused → active (or done when the formula holds) and draft → active.
- `supersede` requires `by` to be an existing different run slug; sets `lifecycle = "superseded"`, `superseded_by = by`; updates project results for linked nodes.
- `abandon` sets `lifecycle = "abandoned"` with optional reason.
- `archive` moves the `.json` of one run (plus any orphan `.md` from an older layout) into `.riel/archive/timestamp/runs/`, first persisting a `done` outcome in `project.json` results; returns `archived_slug` and `archived_to`. It never creates a `.md` file.
- `slice` takes `slug` and `phase` (id or 1-based index) and returns `slice` with the run's global fields and one phase; the run must exist and be active or paused.

## Persistence guarantees

Errors are structured (`ok: false`, no tracebacks). Writes are atomic via temp file plus rename. Symlinks resolving outside the worktree are refused. The lock serializes brief mutations; gate commands run outside it and the write re-validates gate commands under lock. Readers take no lock and observe complete files. `clean` lives in its own action (Spec 3).
