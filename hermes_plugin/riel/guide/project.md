---
topic: project
trigger: "Use when a project is several questions: .riel/project.md orders the shapings, and each shaping runs once and delivers one PR."
version: 1.3.0
---
# project — The order of the questions

A project is a set of shapings and the order in which they get answered. It is
not another execution engine: it holds no gates, no commands and no evidence of
its own. `.riel/project.md` is optional — a single question needs only its
shaping and its run.

## Format

`riel-project/v1`: the title `# Project: <name>`, the marker
`<!-- riel-project/v1 -->`, then `## Objective` (one sentence: what the whole
project produces) and `## Graph` (the shapings and their dependencies). Every
node is ONE shaping; its label is the shaping's path (worktree-relative or a
bare filename), its uid or its slug:

    ## Graph
    - S1: .riel/shapings/storage.md
    - S2: .riel/shapings/api.md

The list register chains linearly. Use mermaid when tracks branch or run in
parallel (node ids `S1`, `S2`, …):

```mermaid
flowchart TD
  S1["shapings/storage.md"] --> S2["shapings/api.md"]
  S1 --> S3["shapings/cli.md"]
```

Questions are never copied here: they live in each shaping's `## Question`, and
`project status` reads them from there.

## What validation enforces

`project validate [FILE]` (default `.riel/project.md`) refuses: missing marker,
a title that is not `# Project: <name>`, an empty Objective, leftover
`{{placeholder}}` text, no graph, a node id outside `S#`, a node that resolves
to no file in `.riel/shapings/`, a referenced shaping that fails `shape
validate` (including its `— source:` file/line/symbol checks against the
worktree, reported against the node), the same shaping bound by two nodes,
an edge naming an unknown node, and a cycle.

`project status [FILE]` re-runs that same validation. If any shaping or the
project is invalid it prints `INVALID project` with the issues and exits 1
instead of inventing progress; fix the shaping (or re-anchor its `— source:`
lines) and run it again. A valid project prints one JSON object.

## Progress is derived, never written

Progress comes from the contracts' own evidence, never from a declaration.
Contracts are matched to a node by their `### Shaping` declaration (path or
uid), not by filename. Node status precedence:

- `done` — a contract bound to that shaping has `done: true`;
- `active` — a bound contract is activated and not done;
- `blocked` — any predecessor node is not done;
- `pending` — otherwise (all predecessors done, no live contract).

`order` is the dependency order (Kahn, authored order breaking ties). `next` is
the first `pending` node in that order; every `pending` node is ready to start.
`done` is true when every node is done. Each node reports shaping path, uid,
slug, question, status, the proving run file and its revision. Deleting a
contract reopens its node — the proof was the file. Contracts are never pruned.

## Executing a project

A node with no live contract starts by authoring `.riel/runs/<slug>.md` with
`### Shaping` pointing at that shaping. For real parallel tracks use **separate
`git worktree`s** per track: one `.riel/` and isolated build/status per track.
Several contracts in one worktree remain supported but share compilation, git
status, scope baselines and the state lock. `run=<slug>` selects a contract when
several exist and is optional with one match; `run list` accepts `run` as an
optional filter too.

1. `project status` names `next`; independent `pending` nodes may start
   together.
2. Write the contract declaring that shaping, `run validate`, `run activate`.
3. Work the phase DAG and record gates with `note`.
4. When the contract's evidence makes it `done`, the node is `done`; nothing
   moves and nothing prunes.
5. Repeat until every node is done. One shaping is still one PR.

## Authoring outside Riel

Riel explains this format and validates it; it never writes the file.
`riel_project(verb="new")` prints the skeleton (with `params` for placeholder
values) — a project system, an MCP server, an API or a copy-paste writes the
bytes, then `project validate` decides whether the graph is well formed.
