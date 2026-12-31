# Spec 9 — The project format (`riel-project/v1`)

A project is an ORDERING of shapings. It is optional: one question needs only
its shaping and its run. The project holds no gates, no commands and no evidence
of its own, and it never writes state.

## Role and location

`.riel/project.md` in the worktree's gitignored `.riel/`. Each node is one
shaping from `.riel/shapings/`; each shaping runs once and delivers one PR.
Independent nodes — a branch in the graph — may execute in parallel. Separate
`git worktree`s per track are the recommended isolation (its own `.riel/`, build
tree and git status); several runs in one worktree remain supported and share
compilation, git status, scope baselines and the state lock. Every run verb
takes `run=<slug>` to pick one contract; `run list` takes `--run` as an optional
filter.

## File anatomy

    # Project: <name>
    <!-- riel-project/v1 -->

    ## Objective
    ## Graph

The marker is a standalone line before the first `## ` heading. `## Objective`
is one sentence: what the whole project produces. `## Graph` carries the
shapings and their dependencies, in either register:

    - S1: .riel/shapings/storage.md
    - S2: .riel/shapings/api.md

or a mermaid flowchart whose node labels are shaping references:

```mermaid
flowchart TD
  S1["shapings/storage.md"] --> S2["shapings/api.md"]
  S1 --> S3["shapings/cli.md"]
```

Node ids are `S1`, `S2`, … A label is the shaping's path (worktree-relative or
a bare filename), its uid (`shp_xxxxxxxx`) or its slug. The list register chains nodes
linearly in authored order; mermaid expresses branches and parallel tracks.

Questions are never copied into the project: they live in each shaping's
`## Question`, and status reads them from there.

## Validation

`project validate [FILE]` (default `.riel/project.md`) refuses:

- a missing marker, a title that is not `# Project: <name>`, an empty Objective,
  leftover `{{placeholder}}` text;
- no graph, or a node id outside `S#`;
- a node whose reference resolves to no shaping in `.riel/shapings/`;
- a referenced shaping that fails `shape validate` — including its local and
  repository `— source:` file/line/symbol checks against the worktree, reported
  against the node;
- the same shaping bound by two nodes — one shaping is one run and one PR;
- an edge naming an unknown node;
- a cycle: a project orders work, it does not loop.

`project status [FILE]` runs the same validation through the validated shaping
index. If the project or any referenced shaping/source is invalid it prints
`INVALID project` with the issues and exits 1 rather than inventing progress;
fix the shaping (re-anchor its `— source:` lines) and re-run. A valid project
prints one JSON object.

## Derivation (status, next, done)

Progress is computed from the runs' own evidence, never declared:

- a node is `done` when a contract in `.riel/runs/` binds that shaping and its
  `done` is true — its claims covered and its gates passed, computed by the engine;
- a node is `active` when a contract binds that shaping, is activated and is not
  yet done;
- a node is `blocked` when any predecessor node is not done;
- otherwise it is `pending`.

Precedence is exactly that order: `done`, then `active`, then `blocked`, then
`pending`. `order` is the dependency order (Kahn, authored order breaking ties).
`next` is the first `pending` node in that order (every `pending` node is ready
to start). The project's `done` is true when every node is done. Each node
reports its shaping path, uid, slug, question, status, the run file that proves
it and that run's revision.

Contracts are matched to nodes by their `### Shaping` declaration (path or uid),
NOT by filename: the author names the contract freely. When several contracts
bind the same shaping, a `done` one is preferred as the proof. Deleting a
contract reopens its node — the proof was the file, not a checkpoint. Contracts
are never pruned.

## Verbs

- `project new` — render the template to STDOUT with `--param k=v`; writes
  nothing and takes no `run` selector. An editor or a project system is the
  writing path.
- `project validate [FILE]` — the structural and source rules above (default
  `.riel/project.md`).
- `project status [FILE]` — the derived JSON; an invalid project or shaping
  reports its issues and exits 1 rather than inventing progress.

## Relationship to the other artifacts

    project.md   orders the shapings
    shapings/    one question each, with sourced findings
    runs/        one contract per track, executed in place, holding its evidence

A contract is authored in `runs/` and stays there; its evidence is what the project
reads. `clean` removes `.riel/project.md` along with everything else in `.riel/`
(archiving opt-in), which resets the project too.
