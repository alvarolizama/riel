<div align="center">

<img src="assets/riel-header.png" width="380" alt="Riel" />

### The rail a coding agent runs on. Steering, not horsepower.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-5.1.0-FF6B00.svg)](./hermes_plugin/riel/plugin.yaml)
[![Python](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![Hermes](https://img.shields.io/badge/Hermes-plugin-5B8DEF)](https://www.nousresearch.com)

</div>

---

## What Riel is

Riel is a **steering layer for coding agents**. It gives a long task three things an
agent does not have on its own: a written contract, persistent execution state, and
verification that comes from running commands instead of from confidence.

The name is Spanish for *rail*. A rail does not make the train faster — it makes the
train go where the track says, and it makes a derailment visible. That is the whole
idea. Riel adds no intelligence to the model. It adds a track, and it checks the wheels.

Everything lives in one directory inside your repository:

```
.riel/
  project.md            optional — the order of the questions
  shapings/<slug>.md    one question each, with its evidence
  runs/<slug>.md        one contract per track, executed IN PLACE —
                        live and finished alike, never pruned
  logs/<E#>.log         full raw output when a gate fails or output is large
```

`.riel/` is gitignored. It is working state, not source.

## The problem it solves

An agent working on a multi-step task fails in four predictable ways:

| Failure | What it looks like | What Riel does |
|---|---|---|
| **Self-declared completion** | "Done, tests pass" — no test was run | A claim closes only against evidence the engine produced by executing a command and recording its real exit code |
| **Amnesia across sessions** | The next session re-derives the plan from chat history | State lives in a file. `status` computes the cursor, the next step and `done` from evidence |
| **Scope drift** | The fix grows into a refactor nobody asked for | `DO NOT` is written before execution and travels with every delegated slice |
| **Research that evaporates** | The reasoning behind a decision is lost, so it gets re-litigated | A shaping records the question, the sourced findings, what was rejected and why |

Riel is for work that spans sessions, needs proof, or gets delegated. A one-step edit
needs none of it.

## The model: three artifacts

Riel separates **asking**, **committing** and **ordering**. Each has its own file, its
own format and its own job. Mixing them is what makes agent plans unreadable.

### 1. Shaping — one question, answered

`.riel/shapings/<slug>.md` · format `riel-shaping/v3`

A shaping answers **exactly one question** with evidence. Not a task list, not a design
doc: a question, its answer, and what supports the answer.

**Why one question?** Because one question is the unit that fits a single pull request.
Two questions in one file means two tracks tangled in one diff, and no way to tell which
evidence belongs to which decision. The validator enforces it: `## Question` must be one
line with one `?`. Two questions are two shapings.

**Why a separate file from the contract?** Research and commitment change at different
rates. You revise your understanding of a problem many times; you freeze a promise once.
Keeping them apart lets a shaping evolve without silently rewriting what was promised.

### 2. Run — one contract, executed

`.riel/runs/<slug>.md` · format `riel-run/v1`

A run executes **exactly one shaping** (with one engine exception: a run with no
`### Shaping` may activate only when no claim anchors `shaping:F#`) and delivers one
PR. It is authored in
`.riel/runs/` and **executed in place** — no live copy, no archive move. Several
contracts may be active at once in one worktree; for real parallel tracks prefer
separate `git worktree`s (one `.riel/` and isolated build tree per track), since
contracts in one worktree share compilation, git status, scope baselines and the
state lock. The file holds three parts with different owners:

- **Definition** — authored by you, frozen and hashed at activation.
- **State** — written only by the engine.
- **Evidence** — append-only, written only by the engine.

**Why one file?** Because a plan in one file and a ledger in another drift apart. The
cut is `## Metadata`: everything above it is the promise, everything below it is the
record. One file, one hash, one revision.

**Why a selector instead of one live file?** Encoding "which run is active" as a
location forces a move when the work finishes, and makes parallel tracks impossible
without separate worktrees. A contract's state is already derivable from its evidence,
so the location carries no information. With several active contracts a verb refuses
and names them rather than guessing which one it is writing.

### 3. Project — the order of the questions

`.riel/project.md` · format `riel-project/v1` · optional

A project orders several shapings. It is **not** another execution engine: it has no
gates and writes no state. `project status` derives each node's progress from the
contract bound to that shaping.

**Why derive instead of record?** Because a recorded "done" is a claim, and a derived
"done" is a fact. Delete a contract and its node reopens — the project cannot lie
about work whose proof is gone.

## Install

```bash
hermes plugins install "git@github.com:alvarolizama/riel.git#hermes_plugin/riel" --enable
hermes plugins update riel         # after a new version
hermes plugins doctor riel         # verify the installation
```

Enable the desktop integration in **Capabilities → Plugins → riel**, then start a new
session. The installer copies a commit: uncommitted local changes do not travel through it.

**Requirements:** Python 3 and Hermes. No third-party packages — the engine is stdlib
only. There is no CLI on `PATH`: Riel's surface is seven typed tools.

For a local checkout:

```bash
hermes plugins install "file://$(pwd)#hermes_plugin/riel" --enable
```

## Use

The full cycle, with the real calls. Every `new` verb **renders a skeleton to stdout and
writes nothing** — Riel explains formats and validates them but never authors them.

### Who writes what

| step | who |
|---|---|
| `new` → the skeleton | **the tool** — renders to stdout, writes no file |
| saving the file under `.riel/` | **the agent, you in an editor, or your project system** (MCP, API, copy-paste) |
| filling the sections | whoever authors — from the shaping's evidence and the owner's decisions |
| `validate` · `activate` | **the tool** — refuses or accepts, then freezes and hashes |
| State and Evidence below `## Metadata` | **the engine alone**, through `riel_note` |

The uid is minted at RENDER time (`shape new` puts it in the marker); an external
system may supply its own with `params=["id=shp_…"]`. That is what makes the format
usable from a project manager that has never heard of Riel.

### Shape the question

```python
riel_shape(verb="new", params=["name=storage"])
# save the draft at .riel/shapings/storage.md, then fill it
riel_shape(verb="validate", file=".riel/shapings/storage.md")
```

### Order the questions (when there are several)

```python
riel_project(verb="new")
# save at .riel/project.md and list the shapings
riel_project(verb="validate")
riel_project(verb="status")     # names the next shaping to run
```

### Write and activate the contract

```python
riel_run(verb="new")
# save at .riel/runs/<slug>.md, fill it, declare its shaping under ### Shaping
riel_run(verb="validate")
riel_run(verb="activate")
```

`run new` renders the run template (no template-name option; `params` fills
placeholder values). Activation validates the Definition and the bound shaping
(including its `— source:` references), resolves every `shaping:F#`
anchor, copies the cited findings into a frozen `### Basis`, and records the shaping's
path, uid and sha256. After this the contract is self-contained.

### Execute and verify

```python
riel_note(
    gates=["G1"],
    claims=["P1"],
    covering="the parser and its neighbouring regressions",
)
```

When `G1` declares a frozen command in `#### Gates` (e.g.
`- G1: parser tests pass — cmd: make test` or ``- G1: `make test` ``), the
engine **runs** that frozen command automatically in the worktree and refuses
substituting a different command (edit Definition and `rebase` to change it).
Gates without a frozen command require `command=…`. You never pass an exit code
— the schema does not accept one. Pass `partial=True` to log intermediate
evidence without passing the gate or covering claims, and `timeout=<seconds>` to
bound the command (default 120 s, or the live `gate_timeout` setting; a timeout
kills the process group and records `gate_exit_code` 124). In the response,
`exit_code: 0` only says the note was written; for a gate note `passed` mirrors
`gate_passed` and `gate_exit_code` is the real command exit.

### Read the result

```python
riel_run(verb="status", run="storage")   # one JSON object: cursor, ready_phases, focus, done
riel_run(verb="list")                    # every contract in .riel/runs/, with its state
```

The contract stays where you authored it — there is no archive step and no live
copy. Contracts are never pruned: they are the project's proof. Several tracks may
be active at once; `run=<slug>` picks one, and with a single match it is optional.
To delegate a phase:

```python
riel_run(verb="slice", phase="F1")
```

The child receives an immutable packet — the global sections plus that one phase block
verbatim, with the frozen Basis. No other phase travels. The parent integrates the code
and re-runs the gate before accepting evidence.

## Talking to the agent

You do not call these tools by hand — you talk to the agent in a Hermes chat and it
drives them. What follows is what you say and what actually happens.

One thing to expect: **the agent asks you the decisions it cannot make.** Which command
proves a claim, where the scope boundary sits, which tradeoff wins — those are yours.
It renders, writes and validates; it does not invent your answers.

### Shape a question before committing

> I need to decide where the contract state lives. Shape it before we build anything.

The agent renders the skeleton with `riel_shape(verb="new")`, asks you the open
decisions, writes `.riel/shapings/state.md`, and validates it. You get one question, one
answer backed by a finding, sourced evidence, what was rejected and why, and what stays
open. Two questions in your request become two shapings — it will tell you to split them.

### Order several tracks

> This feature is three tracks: storage, verbs, docs. Set up the project and tell me
> what to run first.

`riel_project(verb="new")` → the agent writes `.riel/project.md` listing the three
shapings → `validate` → `status`. You get: *S1 storage is next; S2 and S3 are blocked
behind it.* Nothing is marked done by hand.

### Run one track

> Run the storage track.

`riel_run(verb="new")` → the agent saves `.riel/runs/storage.md`, declares the shaping
under `### Shaping`, and asks you for the gate commands and the `DO NOT` boundary →
`validate` → `activate`. You get: *activated r1, current_phase F1, next: READ the spec.*

If it tries to activate with a field still unfilled, the engine refuses and names the
field. A skeleton never becomes a contract by accident.

### Work, and prove it

> Implement the parser and prove it.

The agent edits the code, then calls:

```python
riel_note(run="storage", gates=["G1"], claims=["P1"],
          covering="the parser and its neighbouring regressions")
```

You get: *E1 recorded, gate_exit_code: 0 | gate_passed: true, diff_stat,
Focus Card for the next phase, phase advanced to F2.* The engine ran the
frozen `make test` command itself and captured the real exit code. On failure,
it prints up to 3,000 chars of newline-preserved output directly and saves the
full log to `.riel/logs/E1.log`; 3+ consecutive failures trigger a
`STUCK WARNING`. An agent saying "tests pass" records nothing.

### The gate catches a premature close

> That's done, wrap up.

…but `P2` still has no evidence, or a tracked file was edited after the last
passing gate (`dirty_since_evidence`), or an `allow:`/`deny:` rule was violated.
You do not have to remember to check: `pre_verify` fires on the turn that edited
code, catches pending work, `stale`, `dirty_since_evidence`, and
`scope_violations`, and prints the pending gates/claims plus `DO NOT`. The agent
keeps going. A worktree with no contract, or a draft, is never gated.

### Resume after a gap

> Where was I on this repo?

`riel_run(verb="list")` → `riel_run(verb="status", run="storage")`. You get the derived
cursor, the open claims and the pending gates — computed from evidence, not summarised
from chat history. A new session starts oriented instead of guessing.

### Two tracks at once

> Start the verbs track too, in parallel.

The agent authors `.riel/runs/verbs.md` and activates it. Now two contracts are active
in the same worktree (supported; for heavy parallel work, separate `git worktree`s give
real build/state isolation).

> How's the verbs track?

`riel_run(verb="status", run="verbs")`. Without the selector the verb refuses and names
both — it will not guess which contract you meant. Evidence for one track never advances
the other.

### Delegate a phase

> Delegate phase F1 to a subagent.

`riel_run(verb="slice", phase="F1", run="storage")` produces an immutable packet: the
global sections plus that one phase block verbatim, with the frozen Basis. The agent
gives the child the packet and an exact file allowlist. The child returns a diff and a
self-report; the parent integrates the code and **re-runs the gate itself** before
recording evidence. A child's "passed" is never proof.

### Clean up

> Clean this worktree, but keep a copy.

`riel_clean(archive=true)` copies `.riel/` into `.riel/archive/<ts>/`, verifies every
sha256, and only then wipes the rest. Say just "clean this worktree" and there is no copy and no way
back — `.riel/` is gitignored, so the agent should confirm before doing it.

### Read the prose yourself

> Who is allowed to write the contract's state?

`riel_guide(topic="run", section="State and Evidence")` returns just that slice. No topic
gives the index; a topic gives its section outline; `full=true` gives the whole guide.
The prose ships with the plugin, so the agent reads the rules it is being held to.

## The seven tools

| Tool | Verbs / flags | What it is for |
|---|---|---|
| `riel_guide` | `topic`, `section`, `full` | The prose, on demand. No topic → index; a topic → one guide; a section → just that slice |
| `riel_project` | `new` · `validate` · `status` | Order several shapings and derive their progress |
| `riel_shape` | `new` · `validate` | Render and validate one question's evidence |
| `riel_run` | `new` · `validate` · `activate` · `rebase` · `status` · `list` · `slice` | The contract's whole lifecycle |
| `riel_note` | `run`, `gates[]`, `claims[]`, `command`, `covering`, `partial`, `timeout`, `core`, `core_slot`, `open`, `settled_by`, `close`, `evidence` | Runs gates (auto-running frozen gate commands), records evidence and manages Core/Open. `run` picks the contract when several are active. `core`, `open` and `settled_by` are one string each, not arrays; `core_slot` is 1-based |
| `riel_clean` | `archive` | Wipe `.riel/`. With `archive=true`, keep a sha256-verified copy inside it first |
| `riel_check` | `file`, `mermaid` | Check any Markdown for dense-register markers and graph digest; not gate evidence |

All schemas set `additionalProperties: false` and handlers reject unknown
parameters with the accepted list. `riel_run(status|list)` never returns
`todos` (the tool passes `--no-todos`); `run list` accepts `run` as an optional
filter. `riel_guide` returns its text once in `stdout` (no duplicate `content`
field); a topic yields the section outline, `section` one heading, `full=true`
the body.

Guides ship with the package: `run`, `shaping`, `project`, `delegate`, `tools` —
that is the operational reference the agent reads through `riel_guide`. The
repository's `specs/` holds the design specifications behind those rules.

## The formats, and why each part exists

### Shaping — `riel-shaping/v3`

````markdown
# Shaping: storage
<!-- riel-shaping/v3 id:shp_1a2b3c4d -->

## Question
Where does the contract state live?

## Answer
In one file, cut at Metadata — because two files drift — supported by F1

## Findings

### F1: one file holds the Definition and the State
The cut is `## Metadata`; above it is authored, below it is engine-written.
— source: repo@057dc31:engine/run.py:442-452#_split_definition, confidence high

#### Diagram
```mermaid
flowchart TD
  A["run.md"] --> B["Definition"]
  A --> C["State + Evidence"]
```

## Facts
- stdlib only, no dependencies

## Not wanted
- A1: two files — pro: separation / contra: drift — verdict: discarded: drift

## What we want
- We need a motor that reads one file with three parts
- Claim seeds: the parser cuts at Metadata — supported by F1
- Scope: in engine · out ui

## Open
- Q1: does the reader survive a partial write? — settled by: kill -9 mid-rename
````

| Section | Why it exists |
|---|---|
| `Question` | One line, one `?`. The unit of work. Two questions fail validation |
| `Answer` | One line, no `?`, backed by `— supported by F#` or `— decided by: owner`. A shaping that never answers its question is research theatre. The backing clause is checkable; whether it *really* answers is a human review |
| `Findings` | `### F#` dossiers: the heading is the citable claim, the body is its support, `— source:` is mandatory. A finding without a source is a hypothesis, and the validator says so. Each may carry its own `#### Diagram` |
| `Facts` | Constraints the design must respect, discovered rather than chosen |
| `Not wanted` | Rejected options **with the reason**. This is what stops the next session from re-litigating a settled decision |
| `What we want` | The commission: `We need` seeds the Objective, `Claim seeds` become pre-registered claims, `Scope` becomes Constraints and DO NOT |
| `Open` | **Last**, because it is the residue — what the shaping could not close. Each item names the cheapest test that would settle it, on the same line |

The uid in the marker is the identity: it survives a rename. The slug is the location.
The sha256 is the revision. Three layers, three jobs.

### Contract — `riel-run/v1`

```markdown
# Run: contract model
<!-- riel-run/v1 -->

## Objective
The engine reads one contract file with three parts.

## Context

### Why
Two files drift; one file with a cut cannot.

### Context keywords
- riel → repo

### Shaping
- shaping: .riel/shapings/storage.md

## Deliverable
The engine reads one contract file.

## Constraints
- stdlib only
- allow: engine/**, tests/**

## DO NOT
- touch the ui
- deny: assets/**

## Phases
<!-- general DAG here: mermaid between phases, `- F1 → F2`, or the heading order -->

### F1: build the parser
- READ specs/spec-run.md
- EDIT engine/run.py
- RUN make test

#### Claims
- P1: the parser cuts at Metadata — anchor: §F1#2

#### Gates
- G1: parser tests pass — cmd: make test

#### Deliverable
- engine/run.py reads one file

### F2: rewire the verbs
- VERIFY make lint

#### Claims
- P2: the verbs resolve — anchor: §F2#1

#### Gates
- G2: `make lint`

#### Deliverable
- tools.py without the old register

## Metadata            ← the cut: below here, only the engine writes
## Execution state
## Core
## Open
## Evidence
## Scope             ← runtime baseline (git worktrees only)
```

| Part | Why it exists |
|---|---|
| `Objective` | One sentence: the RESULT "done" produces. Not the artifacts — those are the Deliverable. The rationale lives in `### Why` |
| `### Why` | The **surviving** rationale. The alternatives that lost stay in the shaping |
| `### Context keywords` | `term → source`: what to pull from memory before executing. An index, not prose |
| `### Shaping` | The binding: one path or uid. One run, one shaping, one question, one PR |
| `### Basis` | Engine-frozen at activation: the cited findings, with source and confidence. This is why a delegated slice needs no external file |
| `Deliverable` | The CONCRETE artifacts of the whole run: paths, files, endpoints. What a reviewer can point at |
| `Constraints` | Hard rules, **global**. They bind every phase; supports optional enforceable `- allow: path/**` globs |
| `DO NOT` | Scope enforcement for the whole PR, **global**. No phase may relax it; supports optional `- deny: path/**` globs |
| `Phases` | The execution structure, in two levels (below). Each phase carries its own `#### Deliverable` — its step of the staircase |
| `Metadata` | `format`, `revision`, `activated`, `definition_sha256`, `shaping`, `shaping_id`, `shaping_sha256`. The hashes are what make drift detectable |
| `Execution state` | `current_phase`, derived — never asserted |
| `Core` | At most two load-bearing working facts, 1-based slots. A small working memory, not a dump |
| `Open` | `Q#` with the test that settles them; each closes against a real `E#` |
| `Evidence` | Append-only `E#` rows: gate, claims, revision, command (base64), **real exit code**, covering scope, optional `partial:true`, git `tree` + `files` (`tree` is a content hash, no `HEAD`) |
| `Scope` | Runtime section the engine writes at `activate` (refreshed by `rebase`, preserved by `note`): `baseline_b64`, the compressed `{path: blob_sha1}` snapshot the run's content diff is measured against. Outside the hashed Definition; never edit or delete it |

**Why phases are sections.** `## Phases` holds the general DAG in its preamble, then one
`### F#: <title>` per phase carrying its own steps and its own `#### Claims`,
`#### Gates` and `#### Deliverable`. Everything about a phase is in one place — you no
longer cross-reference three flat sections by id.

**Why gate membership is structural.** A gate belongs to the phase whose block holds it.
There is no `— phase:` suffix to drift out of sync, and no run-global gate. A leftover
suffix that disagrees with its block is an error.

**Why steps number per phase.** `F1S1`, `F1S2`, `F2S1`… With one global counter,
inserting a step in F1 renumbered F2's steps, and a claim anchored to `S3` silently
pointed at a different step while still resolving. Per-phase ids plus `§F1#2` anchors
make that class of silent failure impossible.

**Why dependencies and parallelism live in the general DAG.** A phase's step list is
linear. Parallel branches, joins, and bounded retries (`< 3`, `>= 3`) need a parsed
DAG between phases; changing direction uses `run rebase` rather than leaving dead
conditional branches whose unreachable gates prevent `done`. So mermaid between phases,
bullets inside them.

### Project — `riel-project/v1`

```markdown
# Project: contract model
<!-- riel-project/v1 -->

## Objective
Ship the contract model in three tracks.

## Graph
- S1: .riel/shapings/storage.md
- S2: .riel/shapings/verbs.md
- S3: .riel/shapings/docs.md
```

`S#` nodes are shapings. A linear list chains them; a mermaid flowchart branches them.
`project status` marks a node done when a contract bound to that shaping is done,
and names the next one to run. The match is by the contract's `### Shaping`
declaration, not by filename — you name the contract freely.

## How verification actually works

- **Evidence counts only at the current revision.** A rebase bumps the revision,
  refreshes the Scope baseline and REOPENS ALL gates and claims: older evidence is
  retained verbatim for audit but no longer counts, so every gate must be re-run.
- **Frozen gate commands.** Gates declared with `— cmd: <command>` (or backticks) run
  automatically in `riel_note` and refuse substituting a different command; unfrozen
  gates emit a validation warning and still require `command`. The gate command runs
  outside `.run.lock`; `note` refuses with "contract changed while gate was running"
  if the contract moved during the run.
- **A gate passes** iff its command exited 0 and `partial` is not set — purely
  objective verification (there is no `confidence` parameter on `riel_note`).
  `partial=true` logs intermediate evidence without passing the gate or covering
  claims and does not count in failure streaks. Timeout defaults to 120 s (`timeout`
  parameter → live `gate_timeout` setting → `RIEL_NOTE_TIMEOUT` → 120); a timeout
  kills the process group and records exit 124.
- **Transparent failure output, logs, and Stuck Breaker.** `riel_note` reports
  `gate_exit_code`, `gate_passed`, `diff_stat` (warning if test files changed), Focus
  Card lines, and up to 3,000 chars of newline-preserved failure tail; full large or
  failing outputs land in `.riel/logs/<E#>.log`. At 3+ consecutive COMPLETE failures on
  the same gate, `stuck_gates` populates and `STUCK WARNING` urges reassessment or `ASK`.
- **Content `tree_sha`, `dirty_since_evidence`, and baseline scope rules.** In a git
  worktree, `E#` pins `tree:<12hex>` (a pure content hash of tracked + untracked
  non-ignored files outside `.riel/` and `.git/` — no `HEAD`) and `files:<N>`.
  Committing the content that passed a gate does NOT set `dirty_since_evidence`;
  changing content on disk after the last passing evidence does, and blocks `done`
  until re-verified. `scope_violations` is `delta(baseline, current)` filtered by
  `allow:` / `deny:` globs (`*`, `?`, `**`): files already dirty before `activate`
  that nobody touched are clean, committing an out-of-scope file does not launder it,
  reverting it to baseline content (or deleting a new untracked violator) clears it,
  and `rebase` sets a fresh baseline while reopening all gates and claims.
- **Real DAG phase derivation.** `ready_phases` and phase completion follow real DAG
  predecessors (parallel phases become ready together; linear authored order when no
  preamble edges exist). `run validate` validates the linked shaping and its
  sources too (since 5.1).
- **A claim closes** only against passing evidence that names it, at the current revision.
- **`done`** is true when the run has claims, every claim is covered by passing
  evidence, every gate has passed, `scope_violations` is empty, and
  `dirty_since_evidence` is false. Open questions do not block `done`; an empty Open
  section is fine by design.
- **A failed command never covers its claim.** The exit code is captured, not supplied.

## Around the contract

**The gate hook.** `pre_verify` fires after a turn that edited code in a worktree with an
active, non-done contract. It reads `run list --no-todos` once and aggregates across
active contracts: while any track is `stale`, has `dirty_since_evidence`, has
`scope_violations`, or owes claims or gates, it keeps the agent going and prints the
pending gates/claims plus `DO NOT` (and `STUCK WARNING` when stuck). Drafts and done
runs never count. An active run with an open `Q#` is waiting for the owner and is not
nudged; a broken contract is isolated so it does not silence the others. Edits under
`.riel/` are ignored, and the nudge is non-destructive (attribute scope changes before
reverting anyone's work; `rebase` reopens all gates and claims).

**The session checklist.** Riel owns its rows in the session todo list: the goal, phases
as checks, steps as subchecks, gates as checks. Only passing evidence completes them.
With several active contracts the checklist holds them all, each namespaced by slug
(`riel-<slug>-goal`, `riel-<slug>-gate-G1`) and labelled `GOAL [<slug>]: …`, so two tracks
never collide. A contract that cannot be read is reported, not dropped. Your own todos
are untouched. Synchronization happens only after mutating verbs (`note`, `activate`,
`rebase`, `clean`), respects `sync_todos`, and never writes warnings to `stderr`.

**The prompt section.** A small `riel` section (`section.py`) points at the prose: a
fixed HEAD, the live topic list, and the tool door line (noting the tools are deferred
and reached with `tool_search "riel"`), plus the optional `harness_note`. Hermes freezes
prompt sections once per session, so the block is 100% static and carries no worktree
state — read that with `riel_run(verb="status")`.

**The desktop chip and `/riel`.** Three group switches — `gate`, `tools`, `context` —
plus `gate_attempts`, `gate_timeout`, `sync_todos` and an operator note. Prompt/tool
switches apply to the **next** session; gate settings (`/riel on|off gate`,
`/riel timeout N`, `/riel sync on|off`) are read live on the next turn/call.

| Setting | Default | Effect |
|---|---|---|
| `gate` | `true` | Enforce the `pre_verify` gate on active runs (read live per turn) |
| `gate_attempts` | `1` | Nudges per turn (0–10) |
| `gate_timeout` | `120` | Default gate timeout in seconds (read live; overridable per note) |
| `sync_todos` | `true` | Sync the session checklist after mutating verbs |
| `context` | `true` | Publish the `riel` prompt section |
| `tools` | `true` | Expose the `riel_*` tools |
| `harness_note` | `""` | Your own line appended to the section |

## Design principles

These are the rules the engine enforces, and the reason each exists.

**Riel explains and validates; it never authors.** Every `new` verb renders to stdout.
An editor, your project system, an MCP server or a copy-paste writes the bytes. This is
what makes the formats usable from anywhere — and what keeps the engine from inventing
decisions you did not make.

**An unfilled skeleton is not a contract.** `validate` and `activate` refuse a Definition
that still carries `{{placeholder}}` text, and name every field left to author.
`shape validate` does the same. Non-empty sections are not authoring: without this guard
a template would freeze and hash as if it were a decision.

**No legacy support.** Only `riel-shaping/v3` and `riel-run/v1` are read. Old formats are
refused, not converted; there is no converter and no migration verb. `.riel/runs/<slug>.md` is
the only state file, so any other file in `.riel/` is invisible. Compatibility readers
are how a format quietly stops meaning anything.

**Drift is detectable, not assumed.** `definition_sha256` covers the authored half
including the frozen Basis; `shaping_sha256` pins the bound research. Editing either
makes the run stale (exit 3) until an explicit `rebase` — which REOPENS ALL gates and
claims. Editing a *sibling* shaping never makes this run stale. `shape validate`,
`run validate` (since 5.1), `run activate`, `run rebase` and `project validate/status`
verify `— source:` file/line/symbol citations against the worktree (`repo@<rev>` and its
alias `repository@`; a concrete rev is read with `git show`, `HEAD` or none from the
worktree; an out-of-range symbol is a WARN, exit 0). Clause separators accept ` — `,
` -- `, and ` – ` (normalized to ` — ` on write).

**Destructive operations are opt-in and verified.** `riel_clean` wipes everything in
`.riel/` and keeps only the lock and `archive/`. With `archive=true` it copies the tree
into `.riel/archive/<ts>/` and verifies every sha256 **before** removing anything.
Without it there is no way back.

**The engine owns the record.** Comments and prose cannot create checkpoints. State,
Evidence and the runtime `## Scope` baseline below `## Metadata` are written only by the
engine (`activate`, `rebase`, `note`); evidence is append-only.

## Development

```bash
make test        # stdlib regression suite, real subprocess exit codes
make lint        # byte-compile the package, engine, scripts and tests
make validate    # dense-register + graph + mmdc checks on every doc (needs mmdc)
make digest      # the same graph checks without mmdc
```

The product lives in `hermes_plugin/riel/`. There is no build step: edit the package in
place and verify it here. `specs/` holds the design specifications and `tests/` runs the
real CLI in fresh tempdirs so exit codes are the actual process exit codes; the
operational prose the agent reads at run time is `guide/`, served through `riel_guide`.

## How the worktree resolves

With no explicit `worktree`, a tool call resolves in order: the session's recorded
terminal cwd (looked up by `task_id`, then `session_id`, then `session_key`) →
`TERMINAL_CWD` → `os.getcwd()`. It never returns an empty string, but the fallback can
be an unrelated directory — pass an absolute `worktree` for a specific checkout and
always before `riel_clean`.

```
hermes_plugin/riel/
  engine/run.py      the motor: parsing, validation, state, evidence
  engine/params.py   the one declaration of every note flag
  tools.py           the seven handlers
  schemas.py         tool schemas, derived from params.py
  guide/             the prose, read through riel_guide
  templates/         the skeletons that `new` renders
  hooks.py           pre_verify
  todos.py           the session-checklist projection
  section.py         the prompt section
  commands.py        /riel
```

## License

[MIT](LICENSE) — Copyright (c) 2026 Álvaro Lizama.
