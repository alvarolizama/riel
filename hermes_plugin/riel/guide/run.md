---
topic: run
trigger: "Use when authoring and executing a contract with Riel: one .riel/runs/<slug>.md holds the Definition, the engine-managed State/Evidence and the runtime Scope baseline."
version: 1.5.0
---
# run — A contract and its evidence

A run is the execution of a **Contract** at `.riel/runs/<slug>.md`,
authored there and EXECUTED there — no live copy, no archive move. The Contract
has three authored/engine parts: the **Definition** (frozen at activation,
hashed), the **State** (revision, Core, Open) and the **Evidence** (one `E#` per
gate execution). Edits below `## Metadata` are the engine's, never yours.

## Lifecycle and files

A contract moves draft → active once (`run activate`) and then only revision to
revision (`run rebase`). `status` is always `"active"` or `"draft"`; there is no
paused or archived state — a finished run stays active with `done: true`.

1. Shape the question first when research is needed (`riel_guide` topic
   `shaping`). With a project, `riel_project(verb="status")` names the next
   shaping.
2. `riel_run(verb="new")` renders the **run** template (no template-name option;
   `params` fills `{{placeholder}}` names). Save it as `.riel/runs/<slug>.md`,
   fill every field, declare its shaping under `### Shaping` when it has one.
3. `riel_run(verb="validate")` then `riel_run(verb="activate")`. Activation
   freezes the Definition, copies cited findings into `### Basis`, hashes
   `definition_sha256` and `shaping_sha256`, records the Scope baseline, and
   opens revision `r1`.
4. Execute the phases; record gates with `riel_note` (one note = one kind).
5. Re-read `riel_run(verb="status")` (pass `run=<slug>` when several contracts
   exist). Repeat until the engine computes `done: true`.

Several contracts may share a worktree and `run=<slug>` selects one (required
when several match). For real parallel tracks use **separate `git worktree`s**:
one `.riel/` and isolated build tree per track. Parallel contracts in the same
worktree share compilation, git status, scope baselines and the state lock.
`riel_run(verb="list")` enumerates contracts; `run=<slug>` is an optional filter
there. Contracts are never pruned: a project derives node proof from them.

## Authoring a draft

Activation is explicit: writing or validating a draft never activates it.
`run validate [FILE] [--run <slug>]` and `run activate` REFUSE a Definition that
still carries any `{{placeholder}}` outside HTML comments, listing every field
left to author.

`validate` checks structure, anchors, stale hashes (if active) and — since 5.1 —
the **linked shaping**, including its `— source:` references against the
worktree. Run it before `activate`: activation re-validates and refuses invalid
shapings the same way. A draft is not a contract until activated.

## Definition and phases

The Definition is `# Run: <title>`, the standalone marker `<!-- riel-run/v1 -->`
before the first `## `, then six sections in this order:
`Objective` · `Context` · `Deliverable` · `Constraints` · `DO NOT` · `Phases`.
The flat `## Claims`, `## Graph` and `## Gates` sections are REFUSED.

`## Context` conventionally carries `### Why` (surviving rationale) and
`### Context keywords` (`- term → source`). Neither is validator-required, but
`### Context keywords` feeds `run slice` and `### Shaping` is where a run
declares its one shaping (path or uid `shp_xxxxxxxx`). `### Basis` is inserted
and refreshed by the engine at activation/rebase — never author it. A run may
omit `### Shaping` ONLY if no claim anchors `shaping:F#`.

`## Phases` holds the phase DAG in its preamble, then one `### F#: <title>`
(also `W#`) per phase. Each phase needs steps and non-empty `#### Claims`,
`#### Gates`, `#### Deliverable`. Step bullets START with a closed verb
(`READ`, `EDIT`, `CREATE`, `RUN`, `VERIFY`, `ASK`); the engine numbers them per
phase (`F1S1`, `F1S2`…), so never write step ids by hand.

The preamble graph comes from a mermaid flowchart, an arrow list `- F1 → F2`, or
nothing — then the heading order of the `### F#` phases is the order (the
engine chains consecutive headings automatically). In mermaid,
bracketed non-phase nodes must start with a closed verb; an `ASK` node must
quote its trigger: `ASK[irreversible]`, `ASK[outside-claims]` or
`ASK[goal-changing]`. A decision node `{...}` needs a label on every outgoing
edge. No `<br/>`, no `style`. A loop needs a bounded counter guard (`< 3`,
`>= 3`) or validation warns.

## Claims and anchors

Claims are `P#` bullets inside their phase's `#### Claims`; gates are `G#`
bullets inside `#### Gates`. Both ids are unique across the run because evidence
rows reference them. `P#` owns its phase structurally; no `— phase:` suffix.

A claim's anchor names where its support lives: `§F1#2` (step 2 of phase F1),
`§<Section>#n` against a section's bullets, a graph node id, or `shaping:F#` (a
finding in the bound shaping). A missing anchor is a warning; an anchor that
does not resolve is an error. Every `shaping:F#` anchor is resolved against the
bound shaping at activation/rebase and its heading, source and confidence are
copied into the frozen `### Basis` inside `## Context`, so slices need no
external shaping file.

`### Shaping` accepts a worktree-relative path or the uid. Editing the bound
shaping marks the run stale (exit 3); editing a sibling shaping does not.

## Frozen gates and scope globs

Freeze each gate's command inside its phase's `#### Gates` with `— cmd: <cmd>`
(also `-- cmd:` or `– cmd:`) or leading backticks:
`- G1: parser tests pass — cmd: make test` or ``- G1: `make test` ``. A gate
without a frozen command emits a validation WARN and still requires `command`
on `note`. `note` runs a frozen command automatically and REFUSES a different
`command`; change it by editing the Definition and running `run rebase`.

Optional path rules live as bullets in `## Constraints` and `## DO NOT`:
`- allow: src/**, tests/**` and `- deny: assets/**` (also `allow_paths:` /
`deny_paths:`; comma-separated; backticks stripped). Globs support `*`, `?` and
`**`; `ext/**` matches subdirectories. `.riel/` is always ignored. Rules are
evaluated against the run's content diff, not against raw `git status` — see
`## Scope and done`.

## Running gates and note

`riel_note` for a gate takes `gates: ["G1"]` and `covering: "<what it covers>"`
(both mandatory for evidence). Omit `command` when the gate has a frozen
command — the engine runs it; pass `command` only for a gate with none. Several
gates in one note without `command` must share the same frozen command.
`claims` is optional: pass only the `P#` ids that command truly exercises; a
gate with no claims still passes the gate but covers no claims.

`partial: true` runs the command and records `E#` with `partial:true`, but does
not pass the gate, covers no claims, and does not reset or extend a failure
streak. Evidence passes iff `exit_code == 0` and not `partial`.

The command runs with NO lock held: a slow gate never blocks notes on another
contract. Before writing, the engine re-reads the contract; if the revision or
hashes changed while the gate ran it refuses with "contract changed while gate
was running — re-run the gate" and writes nothing.

The tool envelope's `exit_code` is 0 once the NOTE was written — not that the
gate passed. For a gate note, `passed` mirrors `gate_passed`; `gate_exit_code`
is the real command exit. Non-gate notes (`core`, `open`, `close`) answer
`passed: true` on success. The response also carries `note_ok`, `evidence_ids`,
`revision`, `done`, `claims`, `gates`, `current_phase`, `next`,
`dirty_since_evidence`, `scope_violations`, `stuck_gates`, `open`, a human
`stdout` line and engine `stderr` only; it never includes `todos`.

## Timeout and failure feedback

Timeout defaults to **120 s**, resolved per call in this order: the `timeout`
parameter (integer seconds) → the `gate_timeout` setting (`/riel timeout N` or
`POST /settings`, read live without restarting the gateway) → env
`RIEL_NOTE_TIMEOUT` (read by the engine per call) → 120 s. A timeout kills the
whole process group (`start_new_session` + `killpg`) and records gate
`exit_code` **124**.

On every gate run the engine reports `gate_exit_code`, `gate_passed`,
`diff_stat` (warning when test files were modified), any `SCOPE VIOLATION`, the
focus card (`phase`, `deliverable`, `pending_gates`, `open_claims`, `do_not`,
`core`), and failure output up to 3,000 chars; large or failing output lands in
`.riel/logs/<E#>.log`. Consecutive failures on the same gate in the current
revision are tracked: at 3 or more (`STUCK_THRESHOLD`), `stuck_gates` populates
and `note` / `pre_verify` emit `STUCK WARNING`. Only complete (non-`partial`)
failed evidence extends the streak.

## Core and open questions

One note = one kind, enforced: gates (with or without `partial`), `core`,
`open`+`settled_by`, or `close`+`evidence`. Mixing any two is refused.

`core` writes `## Core` as `name — fact` (separators `—`, `–`, `--`, ` - ` or
`:` normalize to ` — `). Core is PER RUN and holds at most 2 entries
(`CORE_MAX = 2`). `core_slot` is 1-based against that run's entries: an
existing slot is replaced, slot `len+1` appends until full; with 2 filled a new
slot is refused with `Core is full (2/2)`.

`open` opens a new numbered `Q#` and REQUIRES `settled_by` (the cheapest
refuting test) on the same line. `close` takes the number `N` of `Q<N>` plus
`evidence: N` of `E<N>`; that evidence must exist, belong to the CURRENT
revision (not reserved), and have PASSED (`exit_code == 0` and not `partial`).
Closing against a failed, partial or old-revision `E#` is refused.

`note` also refuses stale state: if the Definition or bound shaping bytes no
longer match the activated hashes, it exits 3; run `run rebase`.

## State and Evidence

The engine is the only writer of State and Evidence (`activate`, `rebase`,
`note`). Evidence is `## Evidence`, one line per `E#`:
`- E1 gate:G1 claims:P1 revision:r1 command_b64:… exit_code:0 covering:… tree:<12hex> files:<N>`
plus an indented `out:` snippet. `command_b64` is the exact UTF-8 command.
Inside git, `tree` is the content hash and `files` the changed-file count.

`tree_sha` is a PURE hash of worktree CONTENT: tracked files' working-tree
blobs (else index blobs) plus untracked files not ignored, excluding `.riel/`
and `.git/` — it does NOT include `HEAD`. A `git commit` (even empty) of the
content that passed a gate therefore does NOT set `dirty_since_evidence` and
does not reopen `done`. `dirty_since_evidence` is true when the current tree
content differs from the latest passing counted evidence's `tree`; it blocks
`done` until a gate is re-run on the current tree.

Phase completion and `ready_phases` follow DAG predecessors plus each phase's
own gates; `current_phase` is the first ready phase, `next` its first step.
A claim is covered only by passing counted evidence that names it in the
current revision. `done` requires: at least one claim, every claim covered,
every gate passed, `scope_violations` empty AND `dirty_since_evidence` false.
Open questions do not block `done`.

## Scope and done

At `activate` the engine records a baseline of the worktree's content blobs
(`{path: blob_sha1}`) in a runtime `## Scope` section at the end of the file,
after `## Evidence`. It is written and refreshed by `activate` and `rebase`
and preserved unchanged by `note`. It sits below `## Metadata`, outside the
hashed Definition, so `definition_sha256` never changes; never edit or delete
it by hand. Deleting it switches the run to the legacy `git status` fallback.

`scope_violations` is the delta between that FIXED baseline and the current
tree content (`delta(baseline, current)`), filtered by `allow:` / `deny:`.
Consequences: files already dirty before `activate` that nobody touched are
not violations; committing an out-of-scope file does NOT launder it (its
content blob is unchanged); reverting the file to its exact baseline content —
or deleting a new out-of-scope untracked file — removes it from the delta and
clears the violation with no hand-editing and no rebase. `rebase` records a
FRESH baseline from the current tree (so an owner-approved `allow:` widening
starts clean) and reopens all gates and claims of the new revision.
`scope_violations` blocks `done`. Outside git, scope and `dirty_since_evidence`
do not apply.

## Revision and recovery

Editing the Definition or the bound shaping requires explicit `rebase`.
`rebase` re-validates the Definition and the bound shaping (including its
sources), re-freezes `### Basis`, recomputes both hashes, refreshes the Scope
baseline, and bumps `rN` → `rN+1`. It **REOPENS ALL GATES AND CLAIMS**: old
evidence stays in the file as history but carries an old `revision` and does
not count (`counted_evidence` is current-revision rows only). Every gate must
be re-run. With no effective change, rebase says `nothing to rebase`.
A sibling shaping never makes a run stale.

After a gap, read status and the active Contract. Continue from the derived
cursor (`current_phase`, `ready_phases`, `focus`), not conversation memory.
Never rewrite a failed claim into what the code happens to do: change the
Definition in a new reviewed revision or refute the claim.

## Read exactly enough

`riel_run(verb="status")` (and `list`) through the tool passes `--no-todos` and
returns state WITHOUT `todos`; direct engine CLI includes `todos` unless
`--no-todos` is passed. Status carries `status` (`active`/`draft`), `revision`,
`current_phase`, `ready_phases`, `next`, `claims`, `gates`, `open`, `evidence`
(`total`/`counted`), `done`, `dirty_since_evidence`, `scope_violations`,
`stuck_gates`, `focus` and `shaping`. `slice` needs an ACTIVE contract and a
`phase` (positional). `run status`/`list`/`note` do not re-validate shaping
sources in their hot path. Do not re-read unchanged guides or every historical
Evidence row at every boundary.
