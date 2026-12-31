---
topic: project
trigger: "Use when a project is several questions: .riel/project.json orders shaping nodes and derives node states from the linked runs that prove them."
version: 6.1.0
---
# project — Ordering several questions

A project is an ordered set of shaping nodes and the runs that prove them. It holds no gates, commands or evidence of its own.

## Format and storage

The canonical project file is `.riel/project.json` with `format: "riel-project/v2"`, written only by the engine. A project is JSON only: no Markdown file is generated beside it in `.riel/`. Change it with `riel_project(verb="update")`, never by hand.

The JSON holds `title`, `nodes`, `results`, `created_at` and `updated_at`. Each node has `id`, `title`, `question` (which defaults to the title), optional `shaping` (a shaping slug that must exist), `depends_on` (a list of node ids) and optional `run` (an explicit run slug to bind). `results` is the engine's persistent record of closed nodes, shaped as an object per node id with `run`, `outcome` (`done` or `superseded`), `by` (successor slug or null) and `at` (epoch). It is what keeps a finished node closed after its run is archived or superseded.

A project is optional: a single question needs only its shaping and its run. A project orders shapings; it is not another execution engine.

## Creating a project in one call

`riel_project(verb="create", spec={...})` validates and writes `.riel/project.json` in one call. `nodes` is required and non-empty; `title` is optional. Node ids are auto-assigned `S1..Sn` when omitted and must be unique. `depends_on` must name existing nodes and stay acyclic. Any `shaping` slug must already exist in `.riel/shapings/` as `<slug>.md`, otherwise the call fails. `force: true` overwrites an existing project JSON, which is refused without it.

```json
{
  "verb": "create",
  "spec": {
    "title": "Multi-tenant rollout",
    "nodes": [
      {"id": "S1", "title": "Schema", "question": "How is tenant ownership stored?", "depends_on": []},
      {"id": "S2", "title": "Queries", "question": "Where does tenant filtering live?", "depends_on": ["S1"]}
    ]
  }
}
```

`riel_project(verb="update", ...)` accepts `title`, `nodes` or a full `spec` object with those keys, and writes the merged project. `riel_project(verb="validate")` returns `valid`, `issues` and `warnings` for a supplied `spec` or the stored project. A full reference ships as `templates/project.spec.json`.

## Status, node states and linking

`riel_project(verb="status")` returns `project` with `title`, `done`, `next`, `nodes` and `path` (`.riel/project.json`). If no project JSON exists it returns `ok: false`. Each node in the answer carries `id`, `title`, `question`, `shaping`, `depends_on`, `status`, the linked run slug or null, and `done`.

A node links to runs whose `shaping.slug` equals the node's `shaping`; a node with an explicit `run` slug also links that run. Node status is derived in this order: `done` when `results` records `outcome: "done"` or a linked run is done; a `superseded` result whose successor resolves to done also counts as done; `active` when a linked run is active or paused; `blocked` when any predecessor node is not done; otherwise `pending`. The project `done` is true when every node is done, and `next` is the first `pending` node in topological order (or `done` or `blocked` when none applies). Questions live on the shaping or node, never copied into the project file.

## Results, archive and update

`project.json` results are written by the engine whenever a linked run reaches `done` or `superseded`, and before a run is archived. Archiving a finished run therefore never reopens its node: the proof moved to `.riel/archive/` but the outcome persists in `results`. `supersede` with `by` records the successor slug there too, so traceability survives after the old run is archived.

If `riel_run(verb="update")` reopens a run by changing a gate command, the linked active node can reflect active work again; results are removed only for the specific run that an update reopened. `riel_project(verb="validate")` checks structure, unique ids, acyclic `depends_on`, and that every named shaping exists. `update` and `create` run the same checks before writing, so a broken project or missing shaping is refused rather than stored.
