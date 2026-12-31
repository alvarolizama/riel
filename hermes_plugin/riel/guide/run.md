---
topic: run
trigger: "Use when creating, executing, updating or closing a Riel contract: one canonical JSON run at .riel/runs/slug.json with no view files on disk, phases, claims, gates, command-based evidence, scope baseline and lifecycle."
version: 6.1.0
---
# run — A contract, its evidence and its lifecycle

A run is one contract executed against a worktree. The engine owns the canonical JSON state at `.riel/runs/<slug>.json`; you drive the contract through the `riel_run` and `riel_note` tools.

## Lifecycle and files

A run is one contract over `.riel/`, with JSON as the single source of truth. The canonical state is `.riel/runs/slug.json` with `format: "riel-run/v2"`, written only by the engine — runs are `.json` only, and no `.md` file is created beside a run in `.riel/runs/`. To change the plan use `riel_run(verb="update")`; never edit the JSON by hand. Shapings are plain editable Markdown at `.riel/shapings/<slug>.md`, and a project lives in `.riel/project.json` (JSON only).

For an agent the run is read with `riel_run(verb="status")` or `slice`. For a human, the desktop chip renders the contract Markdown in memory from the canonical JSON when asked (HTTP `/run?worktree=...&slug=...`); that is why you will not find a `.md` file per run in `.riel/runs/`, and it keeps view files from drifting out of sync.

`lifecycle` is one of six values: `draft` (created with `activate: false`, no baseline yet), `active` (being executed), `paused` (waiting on an external event or the owner), `done` (every claim covered and every gate passed, with clean scope), `superseded` (replaced by another run), and `abandoned` (dropped). A finished run carries `lifecycle: "done"` — there is no active run with a done flag. Gate output logs go to `.riel/logs/E#.log`, the write lock is `.riel/.run.lock`, and archived runs go to `.riel/archive/timestamp/`.

Prefer one active run per worktree; `slug` selects the contract when several exist. For genuinely parallel tracks use separate `git worktree` checkouts, each with its own `.riel/`, build tree and git status. Parallel runs in one worktree share compilation, scope baselines and the lock.

## Creating a run in one call

A clear brief goes straight to `riel_run(verb="create")` in a single call; no shaping is required and no separate validate/activate step is needed, because `create` validates the spec and activates the run by default (`activate: true`). Pass `activate: false` when you want a `draft` to review before activation.

```json
{
  "verb": "create",
  "slug": "filtros-tenant",
  "spec": {
    "objective": "Filter orders by tenant",
    "context": "Orders are shared across tenants; the owner wants isolation.",
    "deliverable": "A query filter plus tests",
    "constraints": ["stdlib only"],
    "do_not": ["do not touch migrations"],
    "scope": {"allow": ["lib/**", "test/**"], "deny": []},
    "phases": [
      {
        "id": "F1",
        "title": "Query filter",
        "steps": ["Add a where tenant_id clause"],
        "depends_on": [],
        "claims": [{"id": "P1", "text": "Tenants never mix"}],
        "gates": [
          {"id": "G1", "label": "query tests", "cmd": "mix test test/query_test.exs", "proves": ["P1"]}
        ]
      }
    ]
  }
}
```

The response carries `contract` (the status object), `warnings` and `path` (`.riel/runs/<slug>.json`). If the slug already exists, `create` refuses unless you pass `force: true`, which first backs up the old file under `.riel/archive/`. `spec.shaping` optionally binds a shaping — a slug in `.riel/shapings/` or an existing relative `.md` path in the worktree used as free context — which must exist. A full reference spec ships as `templates/run.spec.json` in the package.

## Spec rules and validation

`spec` requires a non-empty `objective` and a non-empty `phases` list, plus any of `title`, `context`, `deliverable`, `constraints`, `do_not`, `scope` and `shaping`. `constraints` and `do_not` accept a list of strings or a single string split by lines or commas. `scope` is `{"allow": [...], "deny": [...]}`; `allow` and `deny` may also sit at the top of `spec`.

Ids are assigned automatically when omitted: phases become `F1..Fn` in order, claims become `P1..Pn` across phases in order, and gates become `G1..Gm` across phases in order. Explicit ids must be unique per kind (phase, claim and gate separately). `depends_on` lists phase ids; every id must exist, a phase cannot depend on itself, and the phase graph must be acyclic. A run needs at least one gate in total, otherwise validation fails with `run needs at least one gate`.

Each gate takes `label` (defaults to `cmd` or `gate G#`), `cmd` (string or null; an empty string becomes null, meaning unfrozen), `timeout` (positive integer or null) and `proves`. When the `proves` key is omitted, the gate proves every claim of its own phase. `proves: []` proves nothing. An explicit list must name existing claim ids in the run or validation fails. Claims and gates belong to the phase that contains them; `proves` may point to any claim in the run.

`riel_run(verb="validate")` accepts `spec` or `slug` and returns `valid`, `issues` and `warnings` without writing anything. Warnings flag gates without a frozen `cmd` (they will need `command` on `note`), claims that no gate proves, and phases with neither gates nor claims. Validating a stored `slug` also checks the linked shaping in `.riel/shapings/` and its sources (an external `.md` context file is only checked for existence). `create` refuses a spec with issues; warnings do not block.

## Evidence by command

Evidence is valid per command, not per prose revision or tree hash. A gate is `passed` when at least one evidence row has `exit_code == 0` and `partial == false`, names that gate in its `gates` list, and records a command equal (after whitespace normalization) to the gate's current `cmd`. When a gate has no frozen `cmd`, any passing non-partial row that names it counts.

Consequences: editing prose in the plan — title, context, steps, notes, even adding a phase or claim — does not reopen a gate. Changing the `cmd` of one gate reopens only that gate; every other gate with an unchanged command stays passed. Commits, unrelated files elsewhere in the tree, or a dirty working tree never invalidate existing evidence. The `tree` hash stored on each evidence row is informational for audit only and never blocks `done`.

A claim is `covered` when a passing non-partial row lists it in `claims` and every gate named on that row is still valid for its current command. If you change the command of the gate that produced the row, the row stops covering that claim too — that is the causal precision the rule buys. A failing or `partial` row never covers a claim and never passes a gate, but it stays in `evidence` for history. `stuck_gates` reports gates with three or more consecutive complete failures.

## Running gates with note

Record evidence by naming only the gates: `riel_note(run="slug", gates=["G1"])`. Omit `command` for gates with a frozen `cmd`; the engine runs the frozen command and refuses a different one. Unfrozen gates require `command`. One call accepts gates with different frozen commands: each distinct command runs once, in order, and creates one evidence row `E#` per command. Several gates that share a command still run it once.

On success `proves` does the bookkeeping: a passing row covers the union of `proves` from the gates in its command group, so you normally omit `claims`. Pass `claims` only as a filter to narrow coverage; every id must belong to the `proves` of the gates you named or the call fails. `covering` is optional and defaults to the joined gate labels. `partial: true` runs the command and records a row without passing the gate or covering claims.

The envelope separates two questions: `ok` says the note was processed, and `passed` says every command in this call exited 0 without `partial`; `gate_passed` mirrors `passed`. Per-command detail is in `results` (evidence id, gates, claims, exit code, passed, output tail) and `evidence_ids` lists the new rows. The response also flattens the contract fields `done`, `lifecycle`, `claims`, `gates`, `open`, `scope_violations`, `current_phase` and `next`, never `todos`. Gate notes only run on an `active` run; paused, draft, done, superseded and abandoned runs are refused.

## Timeouts and locking

Each command has a timeout resolved per call, first match wins: the `timeout` argument on `riel_note` in seconds → the gate's own `timeout` (the minimum non-null among gates in that command group) → the `gate_timeout` setting (default 120) → the `RIEL_NOTE_TIMEOUT` environment variable read at call time → 120 seconds.

When the timeout expires, the engine kills the whole process group (the command starts in a new session) and records `exit_code: 124` with a `[timeout after Ns]` suffix in the output tail. The full output is written to `.riel/logs/E#.log` when it is large or the command failed.

Gate commands execute outside `.run.lock`: a slow test suite never blocks notes on another run. The lock is taken only for the brief write that re-reads the JSON, checks the run is still `active`, and appends the evidence rows. If a gate's `cmd` changed while the command was running, the write is refused with `gate command changed while running — re-run` and nothing is recorded. The real exit code always comes from the engine; callers cannot supply one.

## Scope and done

At activation (`create` with `activate: true`, or `activate`/`resume` on a draft) the engine snapshots the worktree's content blobs into `scope_baseline`, a flat JSON map of path to git blob sha. `update` refreshes it only when `scope` changes or when you pass `reset_baseline: true`. Scope violations are the delta between that fixed baseline and the current blob map, filtered by the globs `allow` (empty means everything is allowed) and `deny` (a denied path always violates; deny wins). `*` and `?` do not cross `/`, `**` does. `.riel/` never violates, and outside a git repository there are no violations.

Because violations are content deltas, files already dirty before activation that you did not touch are clean; committing an out-of-scope file does not launder it; reverting that file to its baseline content, or deleting a new out-of-scope untracked file, clears the violation by itself.

`done` is true when `lifecycle == "done"`, or when `lifecycle == "active"`, the run has at least one claim or gate, every claim is covered, every gate is passed and `scope_violations` is empty. On every mutation (`create`, `update`, `note`, `resume`), an `active` run that meets the formula automatically becomes `done`; a `done` run whose plan is changed by `update` so the formula no longer holds returns to `active`. `status` and `list` never reopen a finished run; only a mutating `update` does. Open questions do not block `done`.

## Updating a live plan

Use `riel_run(verb="update", slug="slug", spec={...})` for a partial change to a live contract. Only the keys present in `spec` are merged: `title`, `objective`, `context`, `deliverable`, `constraints`, `do_not`, `scope`, `shaping` or `phases`. When `phases` is present it is re-normalized, keeping explicit ids and re-validating the dependency DAG. The verb is refused on `superseded` and `abandoned` runs; pass `activate: true` to activate a draft and `reset_baseline: true` to snapshot the current tree as the new scope baseline.

Evidence is conserved verbatim. Because validity is by command, gates whose `cmd` did not change remain `passed`, and only gates whose `cmd` changed return to `pending`. The response includes `reopened_gates`: the exact list of gate ids that became pending, normally empty or one id. That makes a plan edit a cheap operation instead of a full re-verification.

Editing plan text never reopens anything; changing a gate command reopens that gate and the claims it uniquely proves. A changed `shaping` (slug or `.md` context path) only updates the recorded shaping hash and reports `shaping_changed` for information — it never blocks `done` and never invalidates evidence. If you need a fresh scope baseline without changing the plan, pass `reset_baseline: true`. `update` bumps `rev` once for the whole mutation; evidence does not bump `rev`. This verb is the only way to change a stored plan; never edit `.riel/runs/<slug>.json` by hand.

## Questions, notes and decisions

A note has exactly one kind. The four categories are `gates` (run evidence), `text` or `decision` (a free note), `open` (open a question for the owner), and `close` (answer a question). Sending fields from two categories in one call is refused with `one note, one kind`; sending none is refused too. `answer` and `evidence` are only valid with `close`; `command`, `covering`, `partial` and `timeout` are only valid with `gates`.

Open a question with `riel_note(run="slug", open="Which tenant column?", settled_by="owner decision")`. The engine assigns the next `Q#` and returns `question_id`. Close it with `riel_note(run="slug", close="Q1", answer="Use orders.tenant_id")` — `close` accepts `"Q1"`, `1` or `"1"`, and `answer` is the owner's decision in free text, with no evidence id required. You may also pass `evidence: "E3"` (an existing passing, non-partial row still valid for its command) instead of or alongside `answer`. Closing an already closed question fails; closing works in `active`, `paused` or `done` and never reopens a finished run.

Record a plain note or a decision with `text` or `decision`; it is appended to the run's `notes` list (the last 100 are kept) with its kind and timestamp. Notes are allowed in draft, active, paused and done runs. For gates, remember the engine derives claims from `proves`; you never pass `core` or an exit code, and `claims` is only an optional filter.

## Lifecycle verbs

`activate` moves a `draft` to `active` and snapshots the scope baseline; activating an already active run is idempotent, and terminal or paused runs are refused. `pause` moves `active` to `paused` with an optional reason (stored as `lifecycle_reason`), and `resume` moves `paused` back to `active` (or straight to `done` if the completion formula already holds); `resume` on a draft also activates. Pause when you wait on an external event or on the owner.

`supersede` takes `by`, the slug of an existing successor run that must differ from the target. The old run becomes `superseded` with `superseded_by` set to that slug, and linked project nodes record the successor so traceability survives. `abandon` marks a run `abandoned` with an optional `reason`. A terminal run cannot be updated; create a new one or archive it.

`archive` moves one contract's JSON (and any orphan `.md` left from an older layout beside it) to `.riel/archive/timestamp/runs/` without touching the rest of `.riel/`; it never creates a `.md` file. Before moving, a `done` run records its outcome in `project.json` results, so archiving a finished contract never reopens a project node. The response names `archived_slug` and `archived_to`.

`slice` takes `slug` and `phase` (an id such as `F1`, or a 1-based index) and returns a `slice` object with the run's global fields (`slug`, `title`, `objective`, `context`, `deliverable`, `constraints`, `do_not`, `scope`) plus that phase's `id`, `title`, `steps`, `depends_on`, `claims` and `gates`. The run must exist and be active or paused.

## Reading status cheaply

`riel_run(verb="status")` with a `slug` returns `contract` for that run. Without a slug it picks the only contract in `.riel/runs/`; with zero or several contracts it returns `ok: false` naming the available slugs, so pass `slug` explicitly when several exist. `riel_run(verb="list")` always succeeds and returns `contracts` sorted by slug, an empty list included; it never demands a selector.

The status object carries `slug`, `title`, `objective`, `lifecycle`, `done`, `rev`, `current_phase`, `ready_phases`, `next`, `claims` (`covered` or `open`), `gates` (`passed` or `pending`), `open` (`open` or `closed`), `scope_violations`, `stuck_gates`, `evidence` with `total` and `counted`, `shaping`, `shaping_changed`, `focus` (`phase`, `deliverable`, `pending_gates`, `open_claims`, `do_not`, `open_questions`), `lifecycle_reason`, `superseded_by` and `path` (`.riel/runs/<slug>.json`). The engine only renders the contract Markdown in memory when the chip asks for `include_markdown` internally; it writes no `.md` file. `todos` is internal to the TodoStore sync and never returned to the model.

`ready_phases` lists incomplete phases whose `depends_on` phases are complete, in topological order; `current_phase` is the first of them. `next` is stable: `paused` while paused; `superseded by slug` when superseded; `abandoned` when abandoned; `run G# (label)` when the current phase has a pending gate; `close open questions` when gates and claims are ready but a question is open; `done` when complete. Prefer `focus` to read the current phase without loading the whole contract, and do not re-read unchanged guides or old evidence rows at every step.
