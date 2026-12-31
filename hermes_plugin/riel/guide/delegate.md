---
topic: delegate
trigger: "Use when splitting a Riel run into subagents: immutable run slices, isolated worktrees, candidate JSON results and parent-side re-verification before Evidence."
version: 2.4.0
---
# delegate — One run, several workers

The parent owns `.riel/runs/<slug>.md` and is its only writer. Children receive
`run slices`: immutable packets carrying the global sections (Objective, Context
with Basis/Why/Context keywords, Deliverable, Constraints, DO NOT) plus ONE
`### F#: <title>` block copied verbatim — its steps, its `#### Claims`, its
`#### Gates`, its `#### Deliverable`. No other phase travels. They do not
receive mutable State, Evidence, the Scope section or the whole shaping.

## Dispatch

Only graph-independent work with disjoint files may execute in parallel. Give
each child its own `git worktree`, an exact file allowlist and one structured
return schema — a separate worktree is the real isolation (its own `.riel/`,
build tree and git status); sibling children in one worktree share all three.
The parent re-checks the current contract is active and notes its revision
before dispatch; work outside those constraints is escalated instead of
reinterpreted.

Every path a brief hands a child is absolute, and inside a worktree NOTHING may
live outside `.riel/`: a relative `backup-runs/<slug>.bak.md` resolves against
the child's cwd — the worktree root — and drops an untracked directory there.
Session artifacts go under `.riel/` (`.riel/backups/<slug>.bak.md`) or to an
absolute scratch path outside any worktree, never beside `.riel/` and never at
its root. After every child require `git status --porcelain` to show only the
allowlisted files: an unexpected `?? <dir>/` is a failed wave, not noise.

A slice is generated with `riel_run(verb="slice", phase="F2", run="<slug>")`
(`phase` is REQUIRED and positional; the contract must be ACTIVE — slicing a
draft is refused). `run` is required when several contracts are active. The
packet is self-validating: its `§F1#2` anchors and `shaping:F#` resolve against
its own copied block and frozen Basis, with no external shaping file. Use it
after the phase's DAG predecessors pass (`ready_phases` lists all phases whose
predecessors are complete, so parallel branches become ready together). The
child must know the `run_revision`, gate and claim IDs, the command runner
(including frozen gate commands and `allow`/`deny` globs in Constraints/DO NOT)
and the expected output. Inherited slices do not activate new runs.

## Return

A child returns candidate observations such as files changed, command, exit
code, `covering`, and which declared claims and gate it addressed. Those claims
are not durable evidence yet. A self-reported `passed: true` is never enough.

The parent integrates the diff and calls `riel_note` with the specific gate,
claims, `covering`, and — only when the gate has no frozen command — `command`.
When the gate declares `— cmd:` (or backticks), omit `command`: the engine runs
the frozen command itself and refuses any different one. Riel executes the
command in the parent worktree and records its actual exit code, `diff_stat`
(warning if test files were modified), and any `SCOPE VIOLATION`. The parent
reads the tool envelope: `passed` equals `gate_passed`, `gate_exit_code` is the
real command result, and `exit_code: 0` only means the note was written.
`partial=true` never satisfies a gate or claim; any content change after passing
evidence sets `dirty_since_evidence` until re-verified. Only then is Evidence
appended and the next DAG work enabled.

## Failure and revision

If the work exceeds scope, changes intent or requires unregistered files, the
child stops with the exact conflict. If a gate fails, return failure and the
relevant log; do not rewrite the claim or the Definition. An unresolved design
question returns to shaping without pretending the existing evidence covers it.

A `run rebase` bumps the revision and **reopens ALL gates and claims** of the
run: older evidence stays as history with an old `revision` and does not count,
so every gate must be re-run. Treat rebase as expensive: do not trigger it for
trivial edits without weighing the full re-verification cost. Never merge stale
proof into a new revision; re-slice and rerun the required gates. Editing a
sibling shaping does not stale this run.

## State surfaces

Only the parent calls `riel_note`, `riel_clean`, `activate` or `rebase`. After a
successful mutation it reads run status and refreshes the session checks
through `riel_run` (the tool syncs the TodoStore only after mutations: `note`
from its own JSON, `activate`/`rebase` with one auxiliary status call; reads
never touch it). Intermediate notes, chat transcripts and child worktrees are
not durable finished state.
