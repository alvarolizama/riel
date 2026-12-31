# Spec 8 — The Contract and its run format (`riel-run/v1`)

This document specifies the Contract: the artifact a run executes. The format
tag is `riel-run/v1`; the engine version that implements it is riel 5.1.0. Any
future incompatible change bumps the tag (and this spec gets a new version
section). There is **no converter** and no legacy machinery: `.riel/runs/<slug>.md` is the only
state file, so any other file in `.riel/` is simply invisible to the engine.

## Role and location

A **Contract** is the operational artifact: the exact Definition of what will
be done, the State of what is being done, and the Evidence of what was done.
A **run** is the execution of that Contract, and `.riel/runs/<slug>.md` is the file
that holds both, inside the worktree's `.riel/` directory. "Plan" is not a term
of this model. It executes ONE shaping from `.riel/shapings/` (Spec 2), optionally
ordered by `.riel/project.md` (Spec 9).

The contract is **executed in place**: authored at `.riel/runs/<slug>.md` and never
moved. There is no live file and no archive transition — `done` is derived from
evidence, so a location would carry no information. SEVERAL contracts may be active
at once in one worktree (parallel tracks); every verb takes `run=<slug>` and resolves
the only match when it is omitted, refusing and naming the candidates when several
match. `run list` enumerates them and accepts `--run <slug>` as an optional filter.
For real parallel tracks separate `git worktree`s remain the recommended isolation
(one `.riel/`, build tree and git status per track); contracts in one worktree share
compilation, git status, scope baselines and the state lock. The run replaces riel
v1's contract + ledger pair: the Definition, State, Evidence and runtime Scope live
in the same file, separated by activation.

## File anatomy

A run file holds ONE Contract in three parts. The DEFINITION is authored by
hand; the STATE, the EVIDENCE and the runtime Scope section are written only by
the engine (`run activate`, `run rebase`, `note`). The cut is `## Metadata`:
everything before it is the Definition, everything from it down is
engine-written.

    # Run: <title>
    <!-- riel-run/v1 -->

    DEFINITION — authored by hand, frozen and hashed at activation
    ## Objective        the RESULT, one sentence
    ## Context          (### Why, ### Context keywords, ### Shaping, ### Basis — frozen)
    ## Deliverable      the concrete artifacts of the whole run
    ## Constraints      hard rules, global
    ## DO NOT           the PR's boundary, global
    ## Phases           (general DAG, then ### F#: <title> per phase,
                         each with #### Claims, #### Gates, #### Deliverable)
    ---------- activation line (## Metadata) ----------
    STATE — written only by the engine
    ## Metadata
    ## Execution state
    ## Core
    ## Open
    EVIDENCE — append-only, written only by the engine
    ## Evidence
    RUNTIME — written and refreshed by the engine only
    ## Scope           (baseline_b64; present only when the worktree is a git repo)

### Authoring guard

A Definition that still carries `{{placeholder}}` text is a SKELETON, not a
Contract: `run validate` and `run activate` refuse it and list every unfilled
field by name. Non-empty sections are not authoring — `{{objective}}` is
non-empty text, and without this guard `definition_sha256` would freeze the
template as if it were a decision. Placeholders inside HTML comments do not
count; they are documentation, never data.

### Format marker

The second element of the file is the standalone line `<!-- riel-run/v1 -->`
(allowing surrounding blank lines), placed before the first `## ` heading.
`run validate` and every state read refuse a file without it — this is what
makes the format strict: a file without the marker is not a Contract.

### The Definition (the title plus six sections, frozen at activation)

The FRAME comes first and the EXECUTION last: a reader — or a delegated child —
must know the target and the boundary before reading how the work is carried out.

1. `# Run: <title>` — the level-1 title.
2. `## Objective` — one sentence: the RESULT "done" produces. Not the artifacts.
3. `## Context` — conventionally carries `### Why` (surviving rationale),
   `### Context keywords` (`- term → source`, the context-fetch index;
   optional, parsed into slices) and `### Shaping` (`- shaping: <path or uid>`,
   the one shaping this run executes). Only `### Shaping` participates in
   validation (when present or needed by anchors); after activation the engine
   writes the frozen `### Basis`.
4. `## Deliverable` — the CONCRETE artifacts that exist when the whole run is
   done: paths, files, endpoints. The Objective says what result they add up to;
   this says what a reviewer can point at. The two are deliberately distinct.
5. `## Constraints` — hard rules, at least one bullet. GLOBAL: they bind every
   phase. Supports optional enforceable path glob rules (`- allow: path/**`,
   comma-separated globs supporting `*`, `?`, `**`) checked against the run's
   content diff (see Scope).
6. `## DO NOT` — scope enforcement for the whole PR, at least one bullet.
   GLOBAL: no phase may relax it. One run is one shaping is one PR, so the
   boundary is reviewed as a whole, not per phase. Supports optional enforceable
   path glob rules (`- deny: path/**`, supporting `*`, `?`, `**`). Violations
   populate `scope_violations`, print `SCOPE VIOLATION` in `note`, block
   `done`, and trigger `pre_verify`.
7. `## Phases` — the execution structure, in two levels (below). Each phase
   carries its own `#### Deliverable`: its step of the staircase, distinct from
   the run's final artifact.

The flat `## Claims`, `## Graph` and `## Gates` sections are REFUSED, not read:
claims, gates and the DAG live inside `## Phases`. There is no converter.

### The Phases outline

`## Phases` holds the general DAG in its preamble, then one `### F#: <title>`
per phase. Each phase block carries its own steps and its own `#### Claims`,
`#### Gates` and `#### Deliverable` — all three required, all non-empty.

    ## Phases
    <!-- general DAG here: mermaid between phases, or `- F1 → F2 → F3` -->

    ### F1: build the parser
    - READ the spec
    - EDIT engine/run.py
    - RUN make test

    #### Claims
    - P1: the parser cuts at Metadata — anchor: §F1#2

    #### Gates
    - G1: parser tests pass — cmd: make test

    #### Deliverable
    - engine/run.py reads one file

    ### F2: wire the verbs
    - VERIFY make lint

    #### Claims
    - P2: the verbs resolve — anchor: §F2#1

    #### Gates
    - G2: `make lint`

    #### Deliverable
    - tools.py rewired

**Level 1 — the general DAG.** A ` ```mermaid ` flowchart between phases
(parallel branches become ready together when predecessors pass), or an arrow list
`- F1 → F2 → F3`, or nothing: then the authored order of the `### F#` headings
IS the order (the engine chains consecutive headings automatically). In a mermaid
block a bracketed non-phase node must start with a closed verb; an `ASK` node
must quote its trigger (`ASK[irreversible]`, `ASK[outside-claims]` or
`ASK[goal-changing]`); a decision node `{...}` needs a label on every outgoing
edge; `<br/>` and `style` are refused. Loops require a bounded counter guard
(`< 3` / `>= 3`) or validation warns. The phase graph models dependencies and
parallelism; changing direction uses `run rebase` — do not leave dead
conditional branches whose unreachable gates prevent `done`.

**Level 2 — a phase's steps.** Bullets starting with the closed verbs
READ/EDIT/CREATE/RUN/VERIFY/ASK, chained linearly. They are numbered PER PHASE
(`F1S1`, `F1S2`, …, `F2S1`, …), so inserting a step in one phase never
renumbers another phase's anchors. A phase has exactly ONE outgoing edge — to
its first step; the last step edges to the next phase per the general DAG.
Phase ids are `F#` (or `W#`).

**Frozen gate commands.** Inside `#### Gates`, each gate declares its frozen
command via `— cmd: <command>` (or `-- cmd:` / `– cmd:`) or leading backticks
(e.g. `- G1: parser tests pass — cmd: make test`, `- G1: \`make test\``, or
`- G1: \`make test\` — parser tests pass`). When frozen, `note` executes that
command automatically (so `--command` is optional) and REFUSES a different
`--command` (edit the Definition and run `run rebase` to change it). A gate
without a frozen command emits a validation WARN and still requires
`--command`.

**Membership is structural.** A gate belongs to the phase whose block holds
it; there is no `— phase:` suffix and no run-global gate. A leftover suffix
that disagrees with its block is an error. `P#` and `G#` ids stay globally
unique because Evidence rows reference them.

**Anchors and clause separators.** `§F1#2` names step 2 of phase F1 and is
stable against edits in other phases. `§<Section>#n`, a node id, and
`shaping:F#` work as before. Clause separators accept ` — `, ` -- `, and ` – `
(normalized to canonical ` — ` when the engine writes state).

`-`, `*` and `1.` are all accepted as bullets; HTML comments are stripped
before parsing, so a commented-out example never becomes data.

### Activation

`run activate` refuses a run that is already active, resolves the shaping the
Definition declares under `### Shaping` (if any), validates the Definition
(strictly) AND the linked shaping (structure and `— source:` references against
the worktree), then:

- It does NOT rewrite `### Shaping` — the author wrote it. If claims anchor
  `shaping:F#` findings, it copies each referenced finding — text, `— source:`
  and `— confidence:` — into a frozen `### Basis` subsection inside
  `## Context`, naming the shaping and its uid. No bound shaping is allowed ONLY
  when no claim anchors into one; otherwise activation refuses.
- It computes `definition_sha256` over the Definition bytes BEFORE `## Metadata` — that
  is, including the frozen Basis — and `shaping_sha256` over the bound
  shaping's bytes (`none` when the run binds no shaping).
- It captures the git worktree's content blobs as the Scope baseline (see
  Scope).
- It appends Metadata (`format`, `revision: r1`, `activated`, `definition_sha256`,
  `shaping`, `shaping_id`, `shaping_sha256`), then Execution state, Core, Open,
  Evidence, and — inside a git worktree — `## Scope`. A run activates exactly
  once.

### State and Evidence

- `## Metadata` — the activated hashes, the revision, and the shaping binding
  (`shaping` path, `shaping_id` uid, `shaping_sha256`). The Definition hash is
  `definition_sha256` and it is REQUIRED: a run carrying the pre-rename
  `plan_sha256` key, or no Definition hash at all, is refused as stale. There
  is no upgrade path — re-author the Definition and activate again.
- `## Execution state` — `current_phase: F1` (derived; see Derivation).
- `## Core` — `- 1. name — fact`; slots are 1-BASED.
- `## Open` — `- Q1: <question> — settled-by: <test>`; closing appends
  `— closed by: E#` to the line. Open ids are never reused, including for
  closed questions. An empty Open section is fine: open questions do not
  block done.
- `## Evidence` — one record per line:

      - E1 gate:G1 claims:P1,P2 revision:r1 command_b64:<base64-of-exact-UTF-8-command> exit_code:0 covering:parser tree:a1b2c3d4e5f6 files:2
        out: make test … bounded captured output snippet

  `gate:` is the G# (or comma list) this evidence records; `claims:` the
  P# list it covers (`none` allowed); `revision:` the run revision the
  evidence was produced under. `command_b64:` is the base64 encoding of the
  exact UTF-8 command passed to the shell; Unicode and newlines survive byte
  for byte. State is an engine-written serialization, not an editable command
  list. Decode the field to display the executed command.
  `exit_code:` the REAL captured exit code — there is no flag to self-supply
  one; `covering:` the scope; optional `partial:true` when `--partial` was
  passed; inside a git worktree, `tree:<12hex>` (a PURE hash of worktree
  content: tracked working-tree blobs plus untracked non-ignored files,
  excluding `.riel/` and `.git/` — it does NOT include `HEAD`) and `files:<N>`
  (the count of changed files). The indented `out:` line carries a bounded
  output snippet (up to 240 chars); when output exceeds 240 chars or
  `exit_code != 0`, full raw output is written to `.riel/logs/<E#>.log`.
- `## Scope` — runtime section after `## Evidence`, present only in a git
  worktree: `- baseline_b64: <base64 of zlib-compressed JSON {path: blob_sha1}>`.
  `activate` writes it from the current tree; `rebase` refreshes it from the
  current tree; `note` preserves it unchanged; `status`/`list` never rewrite it.
  It sits below `## Metadata`, so it is NOT part of the hashed Definition and
  updating it never changes `definition_sha256`. Never edit or delete it by
  hand; deleting it switches the run to the legacy `git status` fallback for
  scope.

## `note` — the only state writer

    riel note --gate G1 --claim P1 [--command CMD] --covering WHAT [--partial]
               [--timeout SECS] [--json] [--run SLUG]
    riel note --core "name — fact" [--core-slot N]
    riel note --open "question" --settled-by TEST
    riel note --close 1 --evidence 1

Rules:

- `--gate` (repeatable) records evidence; it requires `--covering` and runs the
  command in the worktree (capturing the real exit code). Unknown `--gate` or
  `--claim` ids are rejected. A gate note passes only when `exit_code == 0`
  and not `partial`.
- When the target gate declares a frozen command in `#### Gates`, `--command` is
  optional and the engine executes the frozen command automatically; passing a
  different `--command` is REFUSED (edit Definition and run `run rebase` to
  change it). Multiple gates in one `note` call without `--command` must share
  the same frozen command. Gates without a frozen command require `--command`.
- Timeout: `--timeout SECS` (integer) → `gate_timeout` setting (applied by the
  tool wrapper, default 120 s) → `RIEL_NOTE_TIMEOUT` env read by the engine per
  call → 120 s. A timeout kills the whole process group (`start_new_session` +
  `killpg`) and records `exit_code` 124 with a `[timeout after Ns]` tail.
- The gate command runs OUTSIDE `.run.lock`; the lock is taken only to re-read
  the contract and write evidence, refusing with "contract changed while gate
  was running — re-run the gate" when the revision, hashes or Definition bytes
  changed during execution (nothing is written).
- `--partial` records intermediate evidence (`partial:true` on `E#`) without
  passing the gate or covering claims, and does not reset or extend
  `stuck_gates` streaks. Evidence passes iff `exit_code == 0` and not
  `partial`. There is no `--confidence` or `--source` flag.
- `stuck_gates` counts consecutive COMPLETE failed evidence for the same gate
  in the current revision; 3 or more (`STUCK_THRESHOLD`) populates it and emits
  `STUCK WARNING`. Passing evidence resets the count.
- Output feedback (plain mode): `note` prints `noted E# — revision …`, then
  `gate_exit_code: N | gate_passed: true|false`, `diff_stat` (with a warning
  when test files were modified), `SCOPE VIOLATION` on `allow`/`deny` breaches,
  `STUCK WARNING`, the active phase's Focus Card (`focus phase`, `deliverable`,
  `pending_gates`, `open_claims`, `do_not`, `core`), and on non-zero exit code
  the newline-preserved output tail (up to 3,000 chars) plus
  `log: .riel/logs/<E#>.log`.
- `--json` (internal CLI flag used by the plugin wrapper) prints ONE JSON
  object instead: `ok`, `message`, `evidence` (created ids), `revision`, `slug`,
  `gate_exit_code`, `gate_passed`, `claims`, `gates`, `claims_covered`,
  `claims_total`, `done`, `current_phase`, `next`, `dirty_since_evidence`,
  `scope_violations`, `stuck_gates`, `open`, `test_files`, `todos`. The
  `riel_note` tool folds this into its envelope: top-level `exit_code` is 0
  when the note was written, `passed` equals `gate_passed` for gate notes
  (true for non-gate notes), plus `note_ok`, `evidence_ids`, `gate_exit_code`,
  `gate_passed`, `revision`, `done`, `claims`, `gates`, `current_phase`,
  `next`, `dirty_since_evidence`, `scope_violations`, `stuck_gates`, `open`,
  human `stdout` and engine-only `stderr`; the tool never returns `todos`.
- One note, one kind, FULLY enforced: gate evidence (with or without
  `partial`), or `core`, or `open`+`settled_by`, or `close`+`evidence` — mixing
  any pair is refused.
- `--core` writes `## Core` as `name — fact`; separators `—`, `–`, `--`,
  ` - ` and `:` normalize to ` — `. At most 2 entries per run (`CORE_MAX = 2`);
  `--core-slot N` is 1-based: an existing slot is replaced, slot `len+1`
  appends until full; with 2 filled a new slot is refused (`Core is full
  (2/2)`). Core is per run.
- `--open` REQUIRES `--settled-by` and mints the next `Q#`. `--close N`
  requires `--evidence N` of an existing `E#` that belongs to the CURRENT
  revision (not reserved from an older one) and PASSED (`exit_code == 0`, not
  `partial`); closing against failed, partial or old evidence is refused.
- note NEVER writes goals, nexts, phases or claims: those live in the Definition,
  or are derived.
- note refuses stale state (exit 3): if the Definition or the BOUND shaping's bytes
  no longer match the activated hashes, run `run rebase`. A sibling shaping's
  bytes are irrelevant to this run.

## Derivation (status, todo, done)

- Evidence counts only when its `revision:` equals the current revision.
  Evidence passes iff `exit_code == 0` AND not `partial`.
- Phase completion and `ready_phases` follow the real DAG edges (topological
  predecessors; parallel phases become ready together when predecessors pass;
  linear authored order when no preamble edges exist). A phase is complete when
  all its DAG predecessor phases are complete AND every gate INSIDE its block
  has passing, counted evidence. `current_phase` is the first phase in
  `ready_phases` (or first incomplete phase); `next` is the first work step of
  that phase (its label), or the phase label if it has no steps.
- Gate completion drives the phase — never counts of evidence lines.
- `tree_sha` is a pure hash of worktree content (tracked working-tree blobs plus
  untracked non-ignored files, excluding `.riel/` and `.git/` — no `HEAD`).
  Inside a git worktree, if the current `tree_sha` differs from the latest
  passing counted evidence's `tree`, `dirty_since_evidence` becomes `true` and
  blocks `done` until a gate is re-run on the current tree. Committing the same
  content (even an empty commit) leaves `tree_sha` unchanged, so it never sets
  `dirty_since_evidence` nor reopens `done`. Outside git repos this degrades
  cleanly to off.
- `scope_violations` is the run's content delta against the fixed baseline in
  `## Scope`: `delta(baseline, current)` (paths whose blob was added, changed or
  removed) filtered by `allow:` (in `## Constraints`) and `deny:` (in
  `## DO NOT`) rules; `allow_paths:`/`deny_paths:` are accepted too,
  comma-separated, `*`/`?`/`**` globs. Files already dirty before `activate`
  that nobody touched have the same blob as the baseline, so they are not
  violations. Committing an out-of-scope file does not change its content blob,
  so commit cannot launder a violation. Reverting the file to its exact baseline
  content — or deleting a newly added out-of-scope untracked file — removes it
  from the delta and clears the violation without touching `.riel/` or running
  rebase. Active runs without a `## Scope` section (legacy) fall back to
  `git status` changed paths. `.riel/` is always ignored. Outside git,
  `scope_violations` is empty.
- `done` is true when the run has at least one claim, ALL claims are covered by
  PASSING, counted evidence, ALL gates have passing evidence,
  `scope_violations` is empty, and `dirty_since_evidence` is false. Open
  questions do NOT block `done`. A run with no claims cannot be done.
- `run status` includes `status` (`active`/`draft`), `revision`, `title`,
  `ready_phases`, `current_phase`, `next`, `claims`, `gates`, `open`,
  `evidence` (`total`/`counted`), `dirty_since_evidence`, `scope_violations`,
  `stuck_gates`, `focus` (`{phase, deliverable, pending_gates, open_claims,
  do_not, core}`) and `shaping` (`path`, `id`, `sha256` or null). Direct CLI
  `status`/`list` include `todos` unless `--no-todos` is passed; the
  `riel_run` tool passes `--no-todos` and omits `todos` from its envelope.

## Rebase

`run rebase` is for after activation: it re-validates the current Definition
and the bound shaping (structure and `— source:` references), re-freezes the
Basis, recomputes both hashes, refreshes the `## Scope` baseline from the
current tree, and bumps the revision (`r2`, `r3`, …). It **REOPENS ALL gates
and claims**: evidence recorded under an older revision is RETAINED verbatim
but no longer counted (`counted_evidence` holds only current-revision rows), so
every gate must be re-run. If nothing changed, rebase says
`nothing to rebase — definition and shaping match rN` and changes nothing.

## Slice

`run slice F1` requires an ACTIVE contract and the `phase` argument; it emits
a self-validating packet: a DRAFT Contract (format
marker, the title plus the six Definition sections, no State, Evidence or Scope)
carrying the parent's Objective, Context (with the frozen Basis, Why and
keywords), Deliverable, Constraints and DO NOT — all global — plus ONE
`### F1: <title>` block copied VERBATIM: its steps, its `#### Claims`, its
`#### Gates` and its `#### Deliverable`. No other phase travels, so the child
never sees another track's claims or findings.

Because the block is verbatim, its anchors resolve exactly as in the parent:
`§F1#2` names the same step, and `shaping:F#` resolves against the frozen
Basis inside the packet — no external shaping file is needed. `run validate`
on the packet passes; the slice validates itself before it is emitted.
Graph walks are iterative, so deep or cyclic graphs never hit a recursion
limit.

## Other public verbs

- `shape validate [PATH]` — validate a shaping (Spec 2): title, marker with uid,
  ONE question on ONE line, ONE answer on ONE line with no `?` and cited backing
  (`— supported by F#` or `— decided by: owner`), Findings with UNIQUE F# ids
  and a `— source:` on each (a finding without a source is a hypothesis, a hard
  error), real worktree verification of repository `— source:` file/line/symbol
  references, and the seven sections in order with Open last. Only v3 is read.
  With no PATH it answers for the only file in `.riel/shapings/`; with several,
  the caller must choose.
- `shape new` / `run new` / `project new` — render the template to STDOUT with
  `--param k=v`; they never write state. An editor, a project system or a
  copy-paste is the writing path. `shape new` mints the shaping's uid.
  `run new` renders the `run` template; it has NO `--template` option.
- `project validate [FILE]` / `project status [FILE]` — validate the ordering of
  shapings (including every node's shaping and its sources) and derive its
  progress (Spec 9); an invalid project or shaping makes `status` exit 1.
- `run validate [FILE] [--run SLUG]` — validates a draft or active contract:
  Definition structure, anchors, the linked shaping and its sources (since
  5.1.0), and stale hashes when active.
- `run list [--run SLUG] [--no-todos]` — every contract in `.riel/runs/` with its
  status object, slug and path; `--run` is an optional filter and
  `--no-todos` drops the `todos` projection. A contract that cannot be read is
  reported WITH its error, never skipped: a silent omission would let the gate
  believe the work is finished.
- `todo [--run SLUG]` — JSON array mirror: flat rows
  `{id, content, status, parent}` (goal, phases, gates and step subchecks;
  ids namespaced `riel-<slug>-…`).
- `clean [--archive]` — remove EVERY entry inside `.riel/` (contracts, project,
  shapings, logs, backups, any other file); only the lock file and `archive/` stay.
  `--archive` first copies the tree to `.riel/archive/<ts>/` and verifies every
  sha256; that copy survives the wipe. Without it there is no backup and no way
  back. Nothing is ever written outside `.riel/`.
- `check FILE [--mermaid]` — dense-register markers + graph digest (+mmdc)
  as one JSON envelope (the riel_check behavior, unchanged).

## Persistence guarantees

- Writes go through a temp file + fsync + atomic rename inside the worktree.
- Strict symlink confinement: any symlink on the state path (from the
  worktree down to the file) is refused, and the real parent must resolve
  back inside the worktree.
- A cross-process exclusive flock is held around activate / rebase and around
  the brief evidence-write phase of `note`; the gate COMMAND itself runs
  outside the lock, and before writing `note` re-reads the contract and refuses
  if the revision, hashes or Definition bytes changed while the command ran.
  Readers take no lock and rely on the atomic rename, so a reader never sees an
  empty or partial state file.
- Churn backups are flat (`<slug>-<stamp>.bak.md` next to the contract) and pruned
  to the last 3 — no unbounded accumulation. They are NOT contracts: the resolver
  skips them. Contracts (`.riel/runs/*.md`) and a clean archive are NEVER pruned:
  they are evidence, not churn.
- Every error is clean text on the error sink, never a traceback; every
  output goes to explicit sinks (`run_verb(argv, worktree, out, err)`),
  never to process-global stdout/stderr.
