<div align="center">

<img src="assets/riel-header.png" width="380" alt="Riel" />

### The rail a coding agent runs on. Steering, not horsepower.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-6.1.0-FF6B00.svg)](./hermes_plugin/riel/plugin.yaml)
[![Python](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![Hermes](https://img.shields.io/badge/Hermes-plugin-5B8DEF)](https://www.nousresearch.com)

</div>

---

## What Riel is

Riel is a **steering layer for coding agents**. It gives a long task three things an agent does not have on its own: a written contract, persistent execution state, and verification that comes from running commands instead of from confidence.

The name is Spanish for *rail*. A rail does not make the train faster — it makes the train go where the track says, and it makes a derailment visible. Riel adds no intelligence to the model. It adds a track, and it checks the wheels.

Everything Riel writes lives inside one gitignored directory in your repository:

```
.riel/
  project.json          optional ordering of shaping nodes (JSON only)
  shapings/slug.md      one question's sourced answer, plain editable Markdown
  runs/slug.json        one contract per track, canonical JSON (no view files)
  logs/E#.log           raw gate output when a command fails or is verbose
  archive/timestamp/    verified copies kept by archive and default clean
  .run.lock             short write lock; never held during a gate command
```

**JSON is the truth and shapings are plain Markdown.** Runs and project are canonical JSON only; shapings are plain editable Markdown. No view files are written to disk; the desktop chip renders the contract view in memory on request. Change a run plan with `riel_run(verb="update")`, never by editing its JSON by hand; edit a shaping `.md` file directly or through `riel_shape`.

## What changed in v6

Riel v6 is a clean cut, not a migration layer:

- **Four moments, less friction.** A clear brief goes straight to `riel_run(verb="create")` in one call, which validates and activates by default. Shaping is optional research, created in one structured call. There is no mandatory template rendering, no diagram parsing and no separate validate/activate ceremony.
- **Structured contracts.** Dependencies between phases are lists of ids in `depends_on`; each gate carries `cmd` and `proves`; claims are auto-numbered and proved automatically when a gate passes. Runtime state is canonical JSON.
- **Evidence valid by command.** Editing plan prose does not reopen gates; changing one gate's `cmd` reopens only that gate and tells you with `reopened_gates`. One `note` call can run several gates with different commands.
- **Real closure.** Lifecycle is `draft`, `active`, `paused`, `done`, `superseded` or `abandoned`; a finished run has `lifecycle: "done"`. `archive` and `supersede` preserve traceability, and `clean` archives by default.
- **Six tools, no command line.** The old dense-register tool and the old subcommand surface are gone. There is no reader or converter for v5 contract files. If a repository still has an old `.riel/` directory, archive or remove it (`riel_clean` archives by default; `force=true` wipes without a new archive) before starting with v6.

### What changed in v6.1.0 (storage layout)

Riel 6.1.0 keeps the v6 model and makes the layout smaller:

- Runs are `.riel/runs/slug.json` only; no `.md` view is written to disk for a run. The desktop chip renders the contract Markdown in memory from the JSON on request (`GET /run?worktree=...&slug=...`), and the internal status option `include_markdown` serves only that route.
- Shapings are `.riel/shapings/slug.md` only: a plain, editable Markdown file read live on every `shape status`/`validate`. There is no shaping JSON mirror to go stale, and a run may still bind a shaping by slug or bind any existing `.md` context file in the worktree through `spec.shaping`.
- Project state is `.riel/project.json` only; no Markdown view is generated beside it.
- Responses carry `path` (`.riel/runs/slug.json`, `.riel/shapings/slug.md`, `.riel/project.json`) and no longer include the old rendered-view key; `shape status` returns `markdown` with the raw file text.

## The problem it solves

An agent working on a multi-step task fails in four predictable ways:

| Failure | What it looks like | What Riel does |
|---|---|---|
| **Self-declared completion** | "Done, tests pass" — no test was run | A claim closes only against evidence the engine produced by executing a command and recording its real exit code |
| **Amnesia across sessions** | The next session re-derives the plan from chat history | State lives in `.riel/runs/slug.json`; `status` computes the cursor, the next step and `done` from evidence |
| **Scope drift** | The fix grows into a refactor nobody asked for | `scope.allow` and `scope.deny` globs are checked against a content baseline, and `do_not` travels with every slice |
| **Research that evaporates** | The reasoning behind a decision is lost, so it gets relitigated | A shaping records the question, the sourced findings, what was rejected and why |

Riel is for work that spans sessions, needs proof, or gets delegated. A small edit needs none of it.

## The four moments of v6

### 1. Input by lane, no mandatory shaping

Small work skips Riel entirely. A clear brief goes straight to a contract. Shaping is optional and only earns its place when there is real research to record: code to read, a tradeoff to settle, findings another session should not have to rediscover. Both creation paths are one structured call, with no skeleton to copy or transcribe; a shaping is stored as editable Markdown that you can refine by hand afterwards.

### 2. A structured contract, no diagram to parse

A run is `riel-run/v2` JSON: `objective`, `context`, `deliverable`, `constraints`, `do_not`, `scope`, optional `shaping`, and `phases`. Each phase has `id`, `title`, `steps`, `depends_on`, `claims` and `gates`. Each gate has `label`, `cmd`, `timeout` and `proves`. The engine assigns ids when omitted, validates the phase DAG and the `proves` references, and writes the canonical JSON only — no Markdown view file is generated on disk.

`proves` is the link between proof and promise. Omit it on a gate and the gate proves every claim of its own phase; set `proves: []` for a structural gate such as a format check; list explicit claim ids to prove a subset. When a gate passes, its proved claims are covered automatically.

### 3. Execution with cheap changes

Register evidence by naming gates: `riel_note(run="slug", gates=["G1"])`. Omit `command` for gates with a `cmd`; the engine runs the frozen command and refuses a different one. One call accepts gates with different commands and runs each distinct command once, creating one evidence row `E#` per command. `claims` is only an optional filter over `proves`; `covering` is optional.

Because evidence is valid per command, editing the plan's prose never reopens a gate. Changing one gate's `cmd` through `riel_run(verb="update")` reopens only that gate, and the response's `reopened_gates` names exactly what moved. Questions to the owner close with `riel_note(run="slug", close="Q1", answer="...")` in free text, or optionally with an evidence id. Notes and decisions use `text` or `decision`. `pause` and `resume` cover waiting on an external event or the owner.

### 4. Real closure and a healthy project

`done` is computed, never declared: every claim covered, every gate passed, scope clean. Mutations move an active run to `lifecycle: "done"` automatically; `status` never reopens a finished run, while an `update` that breaks the formula returns it to `active`. `archive` moves one contract to `.riel/archive/` without touching the rest of `.riel/` and without reopening project nodes, thanks to persistent `project.json` results. `supersede` with `by` replaces a contract while keeping traceability. `clean` archives everything in `.riel/` into a verified timestamped folder by default; only `force=true` deletes without writing a new archive. Committing code after passing gates never touches `done`.

## Quickstart

The real four-call cycle. Skip step 1 when there is no research to do.

```json
{"verb": "create", "slug": "checkout-tenant", "spec": {
  "question": "How do tenants isolate in checkout?",
  "answer": "By the tenant_id column on orders, decided by the owner",
  "decided_by": "owner",
  "findings": [{"title": "orders already has tenant_id", "source": "owner: architecture brief"}],
  "not_wanted": ["One database per tenant"],
  "decisions": ["Filter at the context boundary"],
  "open": []
}}
```

That is `riel_shape(verb="create")`; it writes `.riel/shapings/checkout-tenant.md`, which you can also edit by hand in Markdown. With the decision recorded — or with no shaping at all — create the contract in one call:

```json
{"verb": "create", "slug": "filtros-tenant", "spec": {
  "objective": "Filter orders by tenant",
  "context": "Orders are shared across tenants.",
  "deliverable": "A query filter plus tests",
  "constraints": ["stdlib only"],
  "do_not": ["do not touch migrations"],
  "scope": {"allow": ["lib/**", "test/**"], "deny": []},
  "phases": [{
    "id": "F1", "title": "Query filter",
    "steps": ["Add a where tenant_id clause"],
    "depends_on": [],
    "claims": [{"id": "P1", "text": "Tenants never mix"}],
    "gates": [{"id": "G1", "label": "query tests", "cmd": "mix test test/query_test.exs", "proves": ["P1"]}]
  }]
}}
```

That is `riel_run(verb="create")`. It validates and activates unless you pass `activate: false`, and stores the canonical JSON at `.riel/runs/filtros-tenant.json` (only JSON; no view file is written). Then run the gates and read status:

```json
{"run": "filtros-tenant", "gates": ["G1"]}
```

```json
{"verb": "status", "slug": "filtros-tenant"}
```

That is `riel_note` and `riel_run(verb="status")`. The gate ran the frozen command itself; `passed` in the response is its outcome, and the run became `done` automatically when every claim was covered and scope was clean.

## The six tools

| Tool | Verbs | Key parameters | What it does |
|---|---|---|---|
| `riel_guide` | none | `topic`, `section`, `full` | Serves the packaged prose by section; text once in `markdown` |
| `riel_project` | `create`, `update`, `status`, `validate` | `title`, `nodes`, `spec`, `force` | Orders shaping nodes and derives node states from linked runs |
| `riel_shape` | `create`, `update`, `validate`, `status`, `list` | `slug`, `spec`, `force`, `allow_invalid` | Creates and validates one question's sourced answer as editable Markdown |
| `riel_run` | `create`, `update`, `activate`, `pause`, `resume`, `supersede`, `abandon`, `archive`, `status`, `list`, `validate`, `slice` | `slug` (alias `run`), `phase`, `by`, `reason`, `spec`, `activate`, `force`, `reset_baseline` | The contract's lifecycle over canonical JSON |
| `riel_note` | none | `run`/`slug`, `gates`, `command`, `covering`, `claims`, `partial`, `timeout`, `text`, `decision`, `open`, `settled_by`, `close`, `answer`, `evidence` | Runs gates, records evidence, closes questions, writes notes |
| `riel_clean` | none | `force` | Archives and cleans `.riel/`; `force=true` wipes without a new archive |

Every response is one flat JSON object `{tool, worktree, ok, ...}`. `ok` means the operation was processed; in `riel_note`, `passed` (mirrored by `gate_passed`) is the result of the gate commands. Every schema sets `additionalProperties: false`, and unknown parameters are refused with the accepted list. `riel_guide` returns its text once in `markdown` with a `bytes` count.

## The formats

### Run — `.riel/runs/slug.json` · `riel-run/v2`

Fields: `format`, `slug`, `title`, `objective`, `context`, `deliverable`, `constraints`, `do_not`, `scope`, `shaping`, `shaping_sha`, `lifecycle`, `rev`, `phases`, `evidence`, `open`, `notes`, `scope_baseline`, `lifecycle_reason`, `superseded_by`, `created_at`, `updated_at`. The engine assigns `F#`, `P#` and `G#` ids when omitted and validates unique ids, an acyclic `depends_on` graph, at least one gate in total and valid `proves` references. Runs are JSON only: no `.md` view file lives in `.riel/runs/`. `shaping` is null or `{slug, path, id}` and `shaping_sha` hashes the linked `.md` bytes.

A gate's command is frozen when `cmd` is non-empty; a gate without `cmd` is unfrozen and needs `command` on `note`. Timeouts resolve per call: `timeout` argument → gate `timeout` → `gate_timeout` setting (default 120) → `RIEL_NOTE_TIMEOUT` env → 120 seconds. A timeout kills the process group and records exit code `124`. The command runs outside `.run.lock`; the lock covers only the brief write that appends evidence, and the write is refused if a gate command changed while the command was running.

### Shaping — `.riel/shapings/slug.md` · editable Markdown

A shaping is one plain Markdown file with sections `## Question`, `## Answer` (optionally with a final `- decided_by: ...` bullet), `## Findings`, `## Not wanted`, `## Decisions` and `## Open`. Each finding in `## Findings` starts with a `###` heading (`### F1 — title` or just `### Title`); its free paragraphs are the body and a `- source: ...` bullet sets its source. The engine writes the clean file on `shape create`/`update` (first line `<!-- riel-shape id:shp_... -->`), and the parser is tolerant: headings are matched case-insensitively in any order, `- ...` bullets under Not wanted, Decisions and Open are list items, and a file authored by hand without the id comment gets a stable id derived from the slug. `question` and `answer` must be non-empty, and at least one finding or a non-empty `decided_by` is required.

A `source` is optional and is verified when it looks like a file reference: `[repo@rev:|repository@rev:]path[:L1[-L2]][#symbol]`, read from the worktree or via `git show rev:path` for a concrete commit. A missing file, out-of-range lines or a missing symbol (word-boundary match) is an issue; a symbol present outside the cited lines is a warning with `valid: true`. Non-file prefixes such as `https://`, `owner:`, `decision:`, `cmd:` and `note:` are accepted without file checks. `riel_shape(verb="validate")` is the explicit verifier, and `shape status`/`validate` read the `.md` from disk live; `create` and `update` also validate before writing. A run can bind a shaping slug or any existing relative `.md` context file through `spec.shaping`; `shaping_changed` on a run is informational only.

### Project — `.riel/project.json` · `riel-project/v2`

Fields: `format`, `title`, `nodes`, `results`, `created_at`, `updated_at`. Each node has `id` (auto `S1..Sn`), `title`, `question`, optional `shaping` (must exist as `.riel/shapings/<slug>.md`) and `depends_on` (acyclic). Status derives node states in the order `done`, `active`, `blocked`, `pending`; `next` is the first pending node in topological order. `results` records closed nodes so archiving or superseding a finished run never reopens them. The project file is JSON only; no Markdown view is generated beside it.

## Rules that make it honest

- **Evidence by command.** A gate is passed when a passing, non-partial row names it and its normalized command equals the gate's current `cmd`. Claims are covered only by passing rows whose gates are all still valid.
- **`proves` covers chains.** A passing gate covers the union of its `proves`; an explicit `proves` list is validated against the run's claims.
- **Scope is a baseline delta.** Activation snapshots content blobs into `scope_baseline`; `update` refreshes it only when `scope` changes or `reset_baseline: true`. `allow`/`deny` globs support `*`, `?` and `**`; `deny` wins; `.riel/` is ignored. Committing an out-of-scope file does not launder it; reverting to baseline clears it.
- **Lifecycle is derived.** `done` needs every claim covered, every gate passed and no scope violations. Open questions do not block `done`; closing one works on active, paused or done runs and never reopens a finished run.
- **No view files on disk.** Runs and project are canonical JSON only; shapings are editable Markdown only. The desktop chip renders contract Markdown in memory on request, so there is no generated file in `.riel/` to edit by mistake or drift.
- **Clean is safe by default.** `riel_clean` verifies a full copy under `.riel/archive/timestamp/` before removing anything. `force=true` is the explicit destructive form.

## Hermes integration

The package in `hermes_plugin/riel/` registers six tools, the `/riel` command, the `pre_verify` hook and the static `riel` prompt section.

- **`pre_verify` hook.** After a turn that edits code in a worktree with an active contract, the turn does not close while claims or gates are pending, unless the contract is waiting on an owner (`Q#` open). Drafts, paused, done, superseded and abandoned runs never count; `.riel/`-only edits are ignored; a broken contract is isolated; any failure lets the turn close. It reads settings live per turn and never exceeds `gate_attempts` nudges.
- **Static prompt section.** Hermes freezes prompt sections per session, so the `riel` section publishes only a short v6 HEAD, the live topic list, the door line to the six tools and the optional `harness_note`. It carries no live worktree state; read that with `riel_run(verb="status")`.
- **Settings and `/riel`.** Under `plugins.entries.riel.settings`: `gate`, `tools`, `context` (group switches), `gate_attempts`, `gate_timeout`, `sync_todos`, `harness_note`. `/riel status`, `/riel on|off gate|tools|context`, `/riel timeout N`, `/riel sync on|off`, `/riel note "text"` and `/riel note -` are the same surface from any chat.
- **TodoStore.** Only mutations (`create`, `update`, `activate`, `resume`, `note`, `clean`) sync the flat `{id, content, status, parent}` projection under `riel-slug-` rows, preserving user rows and other contracts. Terminal runs drop their rows; `clean` clears every `riel-` row; without a reachable store nothing is written and no warning goes to stderr.
- **Desktop chip.** `desktop/plugin.js` shows **Riel** when the focused worktree has a contract and **Riel ● tool-name** while a tool runs. It reads `GET /api/plugins/riel/health`, `/run?worktree=...` (and `&slug=...`, which returns the contract Markdown rendered in memory from the canonical JSON), `/settings` (GET and POST) and `/session_cwd?session_id=...`.

## Install

```bash
hermes plugins install "https://github.com/alvarolizama/riel.git#hermes_plugin/riel" --force --enable --yes-deps
hermes plugins validate ~/.hermes/plugins/riel
```

The installer copies only the `hermes_plugin/riel` subdirectory into `$HERMES_HOME/plugins/riel` (`~/.hermes` for the default profile, or the profile's directory for a named profile; named profiles inherit base plugins unless overridden). There is no `.git` inside the installed copy, so upgrading means reinstalling with the same command. Restart the gateway from outside the gateway process, then start a new session. For a local checkout use `"file://$(pwd)#hermes_plugin/riel"`.

**Requirements:** Python 3 and Hermes. The engine and plugin layer are stdlib only; FastAPI is used solely by the dashboard routes that ship with the Hermes desktop.

## Upgrading from v5 (clean cut)

Riel v6 does not read v5 contract files (v5 kept state in `.md` bullets; v6 keeps canonical `.json`). Upgrading an agent or fleet is three steps:

1. **Install the v6.1 package and restart the gateway.** Reinstall with the command above, confirm `version: 6.1.0` in `$HERMES_HOME/plugins/riel/plugin.yaml`, then restart `hermes-gateway.service` **from a shell outside the gateway** (e.g. another terminal or SSH session) and start a new chat session so Hermes registers the six v6 tools and their schemas.
2. **Refresh the operator skill.** The plugin does not ship or install skills. Make sure your `riel-workflow` skill is `version: 6.1.0` (or compatible with v6) — skills still targeting the v5 Markdown contracts or old verbs like `new` will mislead the model.
3. **Archive old `.riel/` state per repository.** For each repository that has a `.riel/` directory from v5 — or from the 6.0.0 layout, whose `.riel/` holds shaping `.json` files and generated `.md` view files — call `riel_clean` once with the absolute `worktree` and **without** `force`:
   ```json
   {"worktree": "/absolute/path/to/repo"}
   ```
   This moves all previous contracts, shapings, logs and old view files into a sha256-verified folder `.riel/archive/<timestamp>/` (returning `archived_to` and a `restore` command) and leaves `.riel/` clean for the v6.1 layout. A second `clean` reports `nothing to clean`. Use `force=true` only if you explicitly want to delete old state without writing a new archive. If `.riel/` was ever committed to git, unstage or commit its removal deliberately.

## Development

There is no build step and no PATH command: edit the package in place and verify it here.

```bash
make test       # full stdlib regression suite (engine, plugin layer, docs)
make lint       # byte-compile Python; shellcheck scripts/*.sh when present and installed
make validate   # static docs consistency checks for v6
make digest     # alias of validate
make bench      # engine status/list/note latency via scripts/bench-engine.py (optionally N=200)
```

`templates/` ships reference specs as JSON (`run.spec.json`, `shaping.spec.json`, `project.spec.json`); `shaping.spec.json` is the JSON `spec` argument for `shape create`, which stores the shaping as `.md`. `specs/` holds the versioned format and package specifications; `specs/v6-contract.md` is the binding design contract for the v6 line, and `specs/v6.1-layout.md` is the storage-layout override for 6.1.0.

## Repository layout

```
hermes_plugin/riel/        the product: installed as one subdirectory
  guide/                   five prose topics served by riel_guide
  engine/run.py            stdlib engine (dispatch + minimal CLI)
  templates/               valid reference specs in JSON
  dashboard/               FastAPI routes + status reader
  desktop/plugin.js        the statusbar chip and its settings actions
  plugin.yaml              manifest: 6 tools, pre_verify hook, 7 settings
  tools.py schemas.py      handlers and JSON schemas
  hooks.py                 the pre_verify gate
  section.py               the static prompt section
  todos.py settings.py     TodoStore sync and live settings
  commands.py              the /riel slash command
  guide.py                 the prose reader
specs/                     format and package specifications
scripts/                   bench-engine.py, probe-session-cwd.py
tests/                     stdlib unittest suite
```

Riel is MIT licensed.
