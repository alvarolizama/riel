# Changelog

Notable changes to Riel. Version numbers refer to `hermes_plugin/riel/plugin.yaml`;
packaged guides carry their own versions.

## 6.1.0

Storage-layout release. Riel 6.1.0 keeps the v6 model (same engine `dispatch`, same six tools, `proves`, evidence valid by command, lifecycle, `close` with `answer`, scope baseline and hooks) and removes generated Markdown view files from disk.

### Added
- **`include_markdown` internal status option**: `run status` with `args.include_markdown: true` returns a top-level `markdown` string rendered in memory from the canonical run dict; it writes no file and is used by the desktop chip's HTTP route.
- **`spec.shaping` context paths**: `run create` and `update` accept either a shaping slug in `.riel/shapings/` or an existing relative `.md` path in the worktree used as free context (`{"slug", "path", "id": null}` plus `shaping_sha` over the file bytes). `shaping_changed` compares the current hash of that file and stays informational only.
- **`shape status` returns `markdown`** with the raw text of `.riel/shapings/<slug>.md` and `path` to that file.

### Changed
- **BREAKING (storage layout vs 6.0.0): runs are JSON only.** `.riel/runs/<slug>.json` is the sole run artifact; the generated `.md` view is no longer written to disk. The desktop chip renders the contract Markdown in memory on request from the canonical JSON. `run archive` moves the JSON (plus any orphan `.md` from an older layout if present) and never recreates one.
- **BREAKING (storage layout vs 6.0.0): shapings live only in editable Markdown.** `.riel/shapings/<slug>.md` is the single source of truth (first line `<!-- riel-shape id:shp_... -->`); there is no shaping `.json`. `shape create`/`update` write the clean Markdown, and `shape status`/`validate` parse the file live from disk so manual edits via `write_file`/`patch` are reflected immediately. Format rules are tolerant (headings case-insensitive and unordered, `###` findings, free bodies, optional `- source:`); validation only requires non-empty `question` and `answer`, at least one finding or `decided_by`, and valid cited sources.
- **BREAKING (storage layout vs 6.0.0): project is JSON only.** `.riel/project.json` is written without any generated `.md` view file beside it.
- **Run and project status return `path`** (`.riel/runs/<slug>.json`, `.riel/project.json`) and `shape status` returns `path` (`.riel/shapings/<slug>.md`).
- **Guide frontmatter and documentation bumped to 6.1.0**: all five guides, both READMEs, the specs (`spec-run.md`, `spec-shaping-format.md`, `spec-project.md`, `spec-plugin-package.md`, plus a pointer note in `specs/v6-contract.md` to `specs/v6.1-layout.md`) describe the new layout.

### Removed
- **BREAKING (storage layout vs 6.0.0): the `view` key** is no longer returned in run, shape or project responses (run status/list/create/update and shape/project status carried the old rendered-Markdown field); use `path` and, for shapings, `markdown`.
- **BREAKING (storage layout vs 6.0.0): generated view files**: `.riel/runs/<slug>.md` and the project Markdown view are gone from disk; shaping `.json` files are no longer created or read (`shape list`/`status`/`create` ignore leftover shaping `.json` files).
- `created_at`/`updated_at` and the `format` field are no longer part of the shaping payload; the shaping dict carries content fields plus `slug`, `id` and `path`.

## 6.0.0

Clean break release. Riel 6.0.0 replaces the Markdown-first v5 contract model with canonical JSON state plus generated Markdown views, a six-tool surface and a lower-friction run flow. There is no compatibility reader, converter or migration path for v5 `.riel/` files.

### Added
- **Structured creation and update**: `riel_run(verb="create")` accepts a `spec` with `objective`, `context`, `deliverable`, `constraints`, `do_not`, `scope`, optional `shaping` and `phases` (`depends_on`, `claims`, `gates` with `cmd`, `timeout`, `proves`). `create` validates and activates by default; `activate: false` creates a `draft`. `update` merges a partial `spec`, conserves evidence and returns the exact `reopened_gates`.
- **Structured shaping**: `riel_shape(verb="create"|"update"|"validate"|"status"|"list")` with `question`, `answer`, `decided_by`, `findings`, `not_wanted`, `decisions`, `open` in JSON (`riel-shape/v4`) and a generated `.md` view. Source verification supports local paths and `repo@rev:` / `repository@rev:` via `git show`, with word-boundary symbols, WARN outside cited lines and issue errors for missing files/symbols.
- **Structured project**: `riel_project(verb="create"|"update"|"status"|"validate")` on `.riel/project.json` (`riel-project/v2`) with `nodes` (`depends_on`, optional `shaping` slug) and persistent `results` so archiving or superseding a finished run never reopens its node.
- **Engine API**: `dispatch(request, worktree)` as the single entry point plus a minimal JSON CLI (`python3 engine/run.py --worktree DIR 'JSON'`). Twelve run verbs: `create`, `validate`, `status`, `list`, `update`, `activate`, `pause`, `resume`, `supersede`, `abandon`, `archive`, `slice`.
- **Lifecycle closure**: `pause`/`resume` with `lifecycle_reason`, `supersede` with `by` (existing successor slug), `abandon`, `archive` of a single contract without touching the rest of `.riel/`, and automatic `active` → `done` transitions on mutations with `update` demotion when the completion formula breaks.
- **Cheap gate execution**: one `riel_note` call accepts several gates with different frozen commands (each distinct command runs once, one `E#` row per command); `proves` derives claims automatically; `claims` is an optional filter; `covering` is optional; `close` questions accept a free-text `answer` or optional passing `evidence`.
- **Scope as flat JSON baseline**: `scope_baseline` stores `{path: blob_sha}`; `update` refreshes it when `scope` changes or `reset_baseline: true`.
- **Archiving clean**: `riel_clean` copies `.riel/` (except `archive/` and `.run.lock`) into a verified `.riel/archive/timestamp/` before removing originals; `force=true` deletes without writing a new archive.
- **JSON reference templates**: `templates/run.spec.json`, `templates/shaping.spec.json`, `templates/project.spec.json`.
- **Runtime integration**: `pre_verify` reads `run list` once, treats an active run with an open `Q#` as waiting for the owner, ignores drafts/paused/terminal runs and `.riel/` edits; static `riel` prompt section; TodoStore sync only on mutations with per-slug namespace, removal on terminal lifecycle and full clear on `clean`; `/riel` command and seven live settings.

### Changed
- **BREAKING:** JSON is truth, Markdown is a view**: `.riel/runs/slug.json`, `.riel/shapings/slug.json` and `.riel/project.json` are canonical; the `.md` files are regenerated by the engine on every write and must not be edited by hand. The old single-file Markdown contract with engine sections below `## Metadata` is gone.
- **Evidence is valid by command**: a gate passes when a non-partial row with `exit_code == 0` names it and its whitespace-normalized command equals the gate's current `cmd` (any passing row for unfrozen gates). Editing plan prose, commits or unrelated files never reopen a gate; changing one gate's `cmd` reopens only that gate and the claims it uniquely proves; `tree` is audit-only; `rev` never filters evidence.
- **`riel_note` envelope**: `{tool, worktree, ok, passed, gate_passed, evidence_ids, results, ...}` with flattened `done`, `lifecycle`, `claims`, `gates`, `open`, `scope_violations`, `current_phase` and `next`. `ok` means the note was processed; `passed` is the gate outcome. `todos` is internal to TodoStore sync and never returned.
- **Derived status**: status dict adds `lifecycle`, `lifecycle_reason`, `superseded_by`, `shaping_changed` (informational only), `focus.open_questions`, `stuck_gates` and stable `next` precedence; `status` without `slug` picks a sole contract and lists slugs on ambiguity; `list` always returns `contracts`.
- **`pre_verify` and prompt section**: only `active`, non-done contracts count; an open question waits for the owner without nudging; scope guidance attributes before reverting and never advises destructive resets; the prompt section stays static with no worktree state.
- **Docs and tooling**: five `guide/` topics rewritten for v6 with every `##` section under 2.5 KB; both READMEs, all five specs and the CHANGELOG rewritten; `make validate`/`make digest` now run `tests.test_docs_consistency`; `make bench` runs `scripts/bench-engine.py`.

### Removed
- **BREAKING:** no v5 format support**: `riel-run/v1` Markdown contracts, `riel-shaping/v3` Markdown shapings and `riel-project/v1` Markdown projects are neither read nor converted. A repo with old `.riel/` state must clean or archive it before using v6.
- **BREAKING:** `riel_check` removed** from the product: the surface is six tools (`riel_guide`, `riel_project`, `riel_shape`, `riel_run`, `riel_note`, `riel_clean`). The dense-register and graph-digest machinery is gone.
- **BREAKING:** old flow removed**: template rendering and `run`/`shape`/`project` `new` verbs, the `rebase` verb (replaced by selective `update`), `Core` slots, `definition_sha256` stale marks, `command_b64` encoding (commands are plain strings in JSON evidence), Mermaid dependency parsing, `CLOSED_VERBS`, `ASK[...]` nodes and legacy argparse subcommands.
- **BREAKING:** `clean` archives by default**: a bare `riel_clean` now preserves a verified archive copy; only `force=true` wipes without writing a new archive.
- Old `.md` templates in `templates/` replaced by the JSON reference specs.

### Fixed
- `riel_note` enforces one note, one kind across gates, text/decision, open and close; `close` requires an answer or a passing evidence row still valid for its command; gate commands run outside `.run.lock` and are re-validated before writing.
- Timeouts (call `timeout` → gate `timeout` → `gate_timeout` → `RIEL_NOTE_TIMEOUT` → 120 s) kill the whole process group and record exit code `124`.
- Worktree resolution never returns an empty string and prefers explicit, recorded session cwd, `TERMINAL_CWD`, then process cwd.
- Validation failures write nothing; writes are atomic under `.run.lock`; gate failures record the real exit code.

## 5.1.0

### Added
- **`riel_note --json`** (internal CLI flag used by the tool wrapper): the engine emits
  one JSON object with `message`, `evidence` ids, `gate_exit_code`, `gate_passed`,
  `claims`, `gates`, `done`, `revision`, `slug`, `todos`, and state flags. Plain `note`
  keeps its human text output.
- **Structured `riel_note` tool envelope**: `passed` mirrors `gate_passed` for gate notes
  (top-level `exit_code` only says the note was written), plus `note_ok`, `gate_exit_code`,
  `gate_passed`, `evidence_ids`, `revision`, `done`, `claims`, `gates`, `current_phase`,
  `next`, `dirty_since_evidence`, `scope_violations`, `stuck_gates`, `open`, human
  `stdout` and engine-only `stderr`; `todos` is never returned to the model.
- **Gate timeout controls**: `timeout` parameter on `riel_note` (integer seconds),
  `gate_timeout` setting (default 120 s, read live via `/riel timeout N` or
  `POST /settings`, no gateway restart), and `RIEL_NOTE_TIMEOUT` read per call by the
  engine. Timeouts kill the whole process group and record `gate_exit_code` 124.
- **`sync_todos` setting** (default true) and `/riel sync on|off`; TodoStore
  synchronization only after mutating verbs.
- **`run status --no-todos`, `run list --no-todos`, and `run list --run <slug>`** as an
  optional filter; `riel_run status`/`list` pass `--no-todos` and omit `todos`.
- **`note --timeout`** flags, and `run validate` now validates the linked shaping and its
  `— source:` references (since 5.1.0).
- **`repository@` source alias** alongside `repo@`, both verified against the worktree.

### Changed
- **`tree_sha` is a pure content hash**: tracked working-tree blobs plus untracked
  non-ignored files, excluding `.riel/` and `.git/` — no `HEAD`. Committing passed content
  no longer sets `dirty_since_evidence` nor reopens `done`.
- **Attributed scope via a runtime `## Scope` section**: `activate` stores a fixed
  baseline (`baseline_b64`, zlib+base64 `{path: blob_sha1}`) after `## Evidence`, outside
  the hashed Definition; `note` preserves it and `rebase` refreshes it. `scope_violations`
  is `delta(baseline, current)` filtered by `allow:`/`deny:` globs: pre-existing dirty
  files untouched by the run are clean, committing an out-of-scope file does not launder
  it, reverting it to baseline content (or deleting a new untracked violator) clears it,
  and `rebase` starts a new baseline while reopening all gates and claims. Runs without
  `## Scope` fall back to `git status` paths.
- **Gate command runs outside `.run.lock`**: a slow gate never blocks other contracts; the
  lock covers only the brief evidence write, which refuses with "contract changed while
  gate was running — re-run the gate" if the revision or hashes moved.
- **Timeout resolution per call** (flag → `gate_timeout` setting → `RIEL_NOTE_TIMEOUT` →
  120 s) and process-group kill (`start_new_session` + `killpg`).
- **`section.py` prompt section is 100% static**: HEAD, live topic line, tool door line
  (including the deferred `tool_search "riel"` note) and optional `harness_note`; it no
  longer publishes worktree state, Core or pending counts (Hermes freezes sections once
  per session).
- **`pre_verify`** reads `run list --no-todos` once via `tools._engine_call`
  (in-process first, subprocess only as fallback), counts only active non-done contracts,
  treats an active run with an open `Q#` as waiting for the owner, isolates per-contract
  errors in `broken_slugs`, ignores `.riel/` edits, uses the session cwd only when the
  turn edited no files, and emits non-destructive nudges (attribute before reverting;
  rebase reopens all gates/claims; frozen gates omit `command`; read `passed`).
- **`riel_guide` returns text in `stdout` only** (no duplicate `content` key); a topic
  returns the section outline, `section` selects one `## heading`, `full=true` the body.
- **`core` separators** accept em-dash, en-dash, `--`, ` - ` and `:` (normalized to
  ` — `); `CORE_MAX = 2` enforced per run.
- **TodoStore sync only on mutations** (`note` from its own JSON with no extra engine
  call; `activate`/`rebase` with one auxiliary status call; `clean` clears), namespace
  `riel-<slug>-`, preserving user rows and other contracts.

### Fixed
- **`worktree` resolution** never returns `''` and falls back in order: explicit →
  recorded session cwd by `task_id`/`session_id`/`session_key` → `TERMINAL_CWD` →
  `os.getcwd()`; documentation recommends passing an absolute path for destructive or
  ambiguous calls.
- **`pre_verify` counted drafts** in pending totals and could silence the gate when one
  draft or broken contract failed to read; both fixed (`status == "active"` only,
  `broken_slugs`).
- **Nudge was destructive**: it ordered reverting scope paths and blind rebase; it now
  attributes first and warns that rebase reopens everything.
- **`close` accepted failed, partial or old-revision evidence**; it now requires an
  existing, counted, passing `E#` of the current revision.
- **`partial` evidence reset or extended `stuck_gates` streaks**; only complete evidence
  counts now.
- **`one note, one kind` was incomplete**: mixing gate, core, open or close is now
  refused for every pair.
- **`repository@` passed without verification** and `repo@<sha>` ignored the revision;
  both now verify (`git show` for a concrete rev, worktree for `HEAD`/none); symbol
  matching uses word boundaries and an out-of-range symbol is a WARN (exit 0).
- **Invisible placeholders in `shape new`**: leftover `{{…}}` markers are reported by the
  renderer (comment markers excluded).
- **`run list --run` argparse error** fixed; `run list` accepts `--run` as an optional
  filter.
- **Desktop chip HTTP polling** made a double `run list` call and wrote the TodoStore;
  `ledger_status` calls `_engine_call` once with `--no-todos`.
- **TodoStore warnings on successful stderr** removed; no store means no `todo_sync` and
  silent stderr. `_store_for` no longer falls back to the CLI agent's store when a
  non-empty unknown `session_id` is given.
- **Legacy fallbacks in hooks/section/ledger_status** removed (no camelCase aliases or
  silent cross-session cwd).

### Removed
- **`template` parameter / `--template` on `run new`**: it renders the `run` template;
  `params` fills placeholders only.
- Dead code `shaping_answer`, `shaping_title`, `slugify` and `_declare_shaping`;
  `activate` no longer rewrites `### Shaping` (the author writes it, `activate` inserts
  `### Basis`).

## 5.0.0

### Added
- **Frozen gate commands in `#### Gates`** (`— cmd: <command>`, `-- cmd:`, or
  leading backticks like `- G1: \`make test\``): `riel_note` runs the frozen
  command automatically when `command` is omitted and refuses substituting a
  different command (edit the Definition and run `run rebase` to change it).
  Unfrozen gates emit a validation warning and still require `command`.
- **`--partial` (`partial=true`) on `riel_note`:** records intermediate `E#`
  evidence (`partial:true`) without passing the gate or covering claims.
- **Transparent gate failure output, `.riel/logs/<E#>.log`, and Stuck Breaker:**
  `riel_note` reports `gate_exit_code`, `gate_passed`, `diff_stat` (with
  warnings when test files were modified), Focus Card lines for the active
  phase, and up to 3,000 chars of newline-preserved failure output directly;
  large or failing outputs are saved to `.riel/logs/<E#>.log`. Consecutive
  failures on the same gate in the current revision populate `stuck_gates` and
  emit a `STUCK WARNING` at `>= 3` failures.
- **Git `tree_sha`, `dirty_since_evidence`, and enforceable `allow`/`deny` scope
  globs:** inside git worktrees, `E#` records `tree:<12hex>` (hash of `HEAD`
  plus dirty/untracked files outside `.riel/`) and `files:<N>`. Later edits
  outside `.riel/` set `dirty_since_evidence: true` and block `done` until
  re-verified. `- allow: path/**` and `- deny: path/**` rules (`*`, `?`, `**`)
  in `## Constraints` / `## DO NOT` populate `scope_violations`, print
  `SCOPE VIOLATION`, and block `done`.
- **Worktree verification of shaping `— source:` references:** `shape validate`
  and `run activate` check `repo@<rev>:<path>[:start[-end]][#symbol]` and local
  `<path>:start[-end][#symbol]` against the worktree (failing on missing files,
  worktree escapes, out-of-range lines, or missing symbols; warning when a
  symbol lies outside the cited lines; accepting non-file sources such as URLs,
  `cmd:`, and `benchmark:` without file checks).
- **`focus` and `ready_phases` in `run status`:** `focus` surfaces `phase`,
  `deliverable`, `pending_gates` (with commands), `open_claims`, `do_not`, and
  `core`; `ready_phases` lists all phases whose DAG predecessors are complete.

### Changed
- **Real DAG phase derivation:** phase completion and `ready_phases` follow real
  DAG edges (parallel phases become ready together when predecessors pass;
  linear authored order when no preamble edges exist).
- **Postel clause separators:** ` — `, ` -- `, and ` – ` are all accepted across
  parsers and normalized to ` — ` when the engine writes state.
- **Gate hook and prompt section surfacing:** `pre_verify` catches `stale`,
  `dirty_since_evidence`, and `scope_violations`, printing pending gates/claims
  plus `DO NOT`; `section.py` surfaces `DO NOT`, `Core`, and stale/dirty/scope
  alerts.

### Fixed
- Fixed stale `## Graph` reference in `templates/shaping.md` (`## Phases`).

### Removed
- **`confidence` on `riel_note`:** removed `--confidence` (`1..20`) and the
  `>= 12` gate heuristic; evidence passes iff `exit_code == 0` and not
  `partial`. (Shaping findings continue to use `confidence high|med|low`.)

## 4.1.0

### Changed
- **`clean --archive` keeps its copy INSIDE `.riel/`.** The snapshot used to land
  in `~/.hermes/riel/archive/<worktree>/<timestamp>/`, outside the worktree; it
  now lands in `.riel/archive/<timestamp>/`, is sha256-verified before anything
  is removed, and survives the wipe (`clean` keeps the lock and `archive/`). A
  worktree therefore holds ALL of Riel's local state inside `.riel/`, and nothing
  is written beside it. A later `clean` appends a snapshot; archives are never
  nested and never pruned.
- **The project prose matches the engine again.** `specs/spec-project.md` claimed
  parallel tracks need separate worktrees because a worktree holds one active run
  (false since 4.0.0), and `guide/project.md` said `project status` names "the next
  shaping (or several)": `next` is ONE id, and every `pending` node is ready.
- **Delegation briefs carry absolute paths only** (`guide/delegate.md` 2.2.1):
  inside a worktree nothing a child leaves behind may live outside `.riel/`, and
  the parent checks `git status --porcelain` after every child — an unexpected
  `?? <dir>/` is a failed wave, not noise.

## 4.0.0

### Changed
- **Contracts are executed in place.** `.riel/run.md` is gone: a contract is
  authored at `.riel/runs/<slug>.md` and stays there, live and finished alike.
  `done` is derived from evidence, so encoding it as a location carried no
  information and forced a move when the work finished.
- **Several contracts may be active at once in one worktree** — parallel tracks
  no longer need separate worktrees. Every run verb and `note` accept
  `run=<slug>`; with one match it is optional, with several the verb REFUSES and
  names them rather than guessing which contract it is writing.
- `project status` matches a node to its contract by the contract's `### Shaping`
  declaration (path or uid), not by filename, and reads one code path instead of
  the old live-vs-archived split.
- The gate aggregates across active contracts: it holds the turn while ANY of
  them owes evidence, and names the pending slugs. The prompt section lists every
  active contract with its cursor and pending counts, one line each.
- The desktop chip shows `pending/active` and its dialog LISTS the contracts;
  picking one renders its markdown. `GET /run` returns the listing, and
  `GET /run?slug=` returns one contract.

### Added
- `run list` — every contract with its status object, slug and path. A contract
  that cannot be read is reported WITH its error, never skipped.
- `run` selector on `riel_run` (validate/activate/rebase/status/slice) and on
  `riel_note`; `title` in the status object.

### Fixed
- **The session checklist froze with several active contracts.** The refresh read
  one contract's status without forwarding the selector, so with two tracks it hit
  the ambiguity refusal and wrote NOTHING — no rows, no `todo_sync`, no warning,
  while the work advanced. It now reads `run list` and aggregates every activated
  contract. Ids are namespaced by slug (`riel-<slug>-goal`) because two contracts
  used to collide on `riel-goal`; the goal row reads `GOAL [<slug>]: …`. An
  unreadable contract is reported in `todo_sync.unreadable`.
- `scripts/bench-engine.py` could not run at all: its fixture used the refused flat
  format (`## Claims`/`## Graph`/`## Gates`) and wrote `.riel/run.md`. Rebuilt as a
  real contract with a bound shaping and one phase, executed in place.
- Prose that contradicted the engine: the project guide still said one active run
  per worktree (contradicting itself two lines later), the todo spec described a
  phase without a gate (every phase must declare `#### Gates`), a docstring and a
  schema example pointed at a guide section that does not exist, and comments
  still called the engine "v2".
- Step ids are ASSIGNED, not authored: a step bullet starts with its closed verb
  (`- READ the spec`). The template and the run guide said "numbered per phase",
  which read as an instruction to write `F1S1:` by hand — the engine refuses that.

### Removed
- `run archive` — there is nothing to move. Contracts are never pruned.
- The fixed `.riel/run.md` path and every `paths["run"]` resolution.

## 3.0.0

### Added
- `.riel/project.md` (`riel-project/v1`): a project orders shapings. `## Graph`
  nodes are shapings (list register or mermaid), and `project status` derives
  each node's progress from the runs' own evidence — the live run plus the
  archived ones. No gates, no commands and no state of its own.
- `riel_project` (`new|validate|status`), the seventh tool.
- `.riel/shapings/<slug>.md`: several shapings coexist, one per question. Each
  carries a uid (`shp_xxxxxxxx`) in its marker, so identity survives a rename.
- A run binds ONE shaping, declared under `### Shaping` in Context (path or
  uid). Activation records `shaping`, `shaping_id` and `shaping_sha256` in
  Metadata; `run status` reports the binding.
- `run archive`: moves the finished run to `.riel/runs/<slug>.md`, byte-verified
  and never pruned — that file is the project's proof.
- `clean archive=true`: copies `.riel/` outside the worktree
  (`~/.hermes/riel/archive/<worktree>/<timestamp>/`) and verifies every sha256
  before removing anything, then prints the restore command.
- Authoring guard on BOTH artifacts: `run validate`/`run activate` refuse a
  Definition, and `shape validate` refuses a shaping, that still carries
  `{{placeholder}}` text — listing every unfilled field by name. Before this,
  filling only the anchor let a Contract with 21 raw placeholders activate and
  freeze, and a shaping with 18 raw placeholders validate clean: non-empty
  sections were mistaken for authoring. Placeholders inside HTML comments do
  not count.
- The Definition's frame comes before its execution: Objective · Context ·
  Deliverable · Constraints · DO NOT · Phases. Deliverable and DO NOT used to sit
  AFTER the phases, so a reader learned the target and the boundary only after
  reading all the steps. `run slice` emits the packet in the same order.
- Objective and Deliverable are deliberately distinct: the Objective is the
  RESULT in one sentence, the Deliverable is the CONCRETE artifacts (paths,
  files, endpoints). Each phase also carries its own `#### Deliverable` — its
  step of the staircase, not the run's final artifact.
- The Definition is restructured around phases: `## Claims`, `## Graph` and
  `## Gates` are gone, replaced by `## Phases` — the general DAG in its
  preamble, then one `### F#: <title>` per phase carrying its own steps and its
  own `#### Claims`, `#### Gates` and `#### Deliverable`. Seven Definition
  headings instead of nine. The flat sections are REFUSED, not converted.
- Gate membership is STRUCTURAL: a gate belongs to the phase whose block holds
  it. The `— phase:` suffix and the run-global gate fallback are gone; a
  leftover suffix that disagrees with its block is an error.
- Steps are numbered PER PHASE (`F1S1`, `F1S2`, …) instead of one global
  counter. Inserting a step in one phase no longer renumbers another phase's
  anchors, and `§F1#2` resolves to a phase's step — stable, addressable sections
  instead of fragile positional node ids. Checklist rows are `riel-step-F1S1`.
- `run slice F1` copies the phase block VERBATIM with the global sections and
  the frozen Basis, so the packet's anchors resolve exactly as in the parent
  and no other phase's claims or findings travel.
- No legacy support: only `riel-shaping/v3` is read. v1/v2 shapings are refused,
  not converted, and a loose `.riel/shaping.md` is not read at all. There is no
  migration verb and no converter.
- Guides and specs for the new model: `guide/project.md`, `specs/spec-project.md`,
  and an "Authoring outside Riel" section in the shaping guide.

### Changed
- The operational artifact is a **Contract** with three named parts: the
  **Definition** (exactly what will be done, authored and frozen), the **State**
  (what is being done) and the **Evidence** (what was done). A run is the
  execution of a Contract; `.riel/runs/<slug>.md` holds it. The word "plan" is gone from
  the model, the identifiers (`DEFINITION_TITLES`, `_split_definition`,
  `_check_definition`, `definition_sha256`) and every guide and spec.
- Metadata's Definition hash is `definition_sha256` and is REQUIRED on an active
  run: the pre-rename `plan_sha256` key is not read, and a run without a
  Definition hash is refused as stale.
- Shaping format is `riel-shaping/v3`. The marker carries the uid, and the
  shaping now ANSWERS its question: seven sections in a fixed order —
  `Question` (ONE line, ONE `?`), `Answer` (ONE line, no `?`, backed by
  `— supported by F#` or `— decided by: owner`), `Findings`, `Facts`,
  `Not wanted`, `What we want`, and `Open` LAST (the residue).
- Findings are `### F#` dossiers: the heading is the citable claim, the body is
  its support, and a finding may carry its own `#### Diagram`. The frozen Basis
  copies heading + source + confidence, never the body — slices stay small.
  This removes the one-physical-line trap of the bullet register.
- `Alternatives bounced` is now `Not wanted`; `Verdict (→ run)` splits into
  `Answer` (the resolution, which feeds the Contract's Why) and `What we want`
  (the commission: We need · Claim seeds · Scope). The top-level `Diagrams`
  section folds into per-finding `#### Diagram`.
- v2 and v1 sources are refused. Upgrading is deliberate authoring: the Answer,
  `Not wanted`, `What we want` and the dossier findings are decisions, not
  something a converter can invent from old prose.
- `shape validate` with no path answers for the only file in `.riel/shapings/`;
  with several, the caller must choose.
- The stale check watches the BOUND shaping. Editing a sibling shaping no longer
  makes a run stale.
- `clean` removes EVERY entry inside `.riel/` (run, project, shapings, archived
  runs, backups, any other file); only the lock file stays. Archiving is opt-in,
  never the default.
- Riel explains the formats and validates them; it never authors a shaping or a
  project. `new` renders to stdout for every artifact.

### Removed
- `run fetch` and `shape fetch`, and the whole secure-fetch transport (redirect
  policy, sha256 pin, headers, bounds). Producers write the bytes; Riel validates
  them.
- `clean`'s `scope` parameter (`run|all|purge`) and its default backup.
- The canonical single `.riel/shaping.md` as the binding target.

### Upgrade
There is no upgrade path for old state: a v1/v2 shaping must be re-authored in
v3, and a run whose Metadata predates `definition_sha256` must be re-activated.
Archived runs and project files are new — nothing to convert.
`clean` is now destructive by default: pass `archive=true` to keep a verified
copy.

## 2.0.0

### Changed
- Replaced separate contract and ledger state with `.riel/runs/<slug>.md`: one immutable
  Plan, revision-bound State and typed Evidence.
- Shaping stays separate as `.riel/shaping.md`, versioned `riel-shaping/v1`,
  and its referenced Findings are frozen into run slices.
- Six tools: `riel_guide`, `riel_shape`, `riel_run`, `riel_note`,
  `riel_clean`, `riel_check`.
- Activating a run keeps the session checklist synchronized automatically:
  phases and gates are checks, steps are their subchecks, and only passing
  evidence completes them. Non-Riel rows are preserved.
- Gate calls execute their commands and record their actual exit codes.
  Current gate and claim IDs—not checkpoint counts—drive progress.
- Added atomic writes, cross-process locks, bounded backups and per-call output
  sinks. Remote fetch requires SHA-256 and applies its safety policy to every
  redirect.
- README reduced to purpose, use cases, practical flow and installation.

### Removed
- `.riel/contract.md` and `.riel/ledger.md` support, conversion and fallback.
- `riel_plan` and `riel_seam`; separate graph/context verbs and legacy templates.
  Graph checks remain in `riel_check`.
- Free-form claim creation, Goal/Phase/Next state edits and self-supplied gate
  exit codes through `riel_note`.

### Upgrade
This is a deliberate breaking release. Archive any previous local task state and
start a new run; there is no automatic migration.

## 1.0.0

- Seven concrete tools under one plan door, in-process engine and a contract
  supporting mermaid or plain phase lists.
- Prose shipped inside the plugin, read by section, with an optional desktop chip.
