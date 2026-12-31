# Spec 9 — The project format (riel-project/v2)

A project is an ordering of shaping nodes. It is optional: one question needs only its shaping and its run. A project holds no gates, commands or evidence of its own; its progress is derived from linked runs and persisted results.

## Canonical JSON only

`.riel/project.json` has `format: "riel-project/v2"`:

```json
{
  "format": "riel-project/v2",
  "title": "Multi-tenant rollout",
  "nodes": [
    {"id": "S1", "title": "Schema", "question": "How is it stored?", "shaping": "checkout-tenant", "depends_on": []}
  ],
  "results": {},
  "created_at": 1735600000.0,
  "updated_at": 1735600000.0
}
```

A project is JSON only: in Riel 6.1.0 the engine writes `.riel/project.json` and no Markdown view file beside it. The engine is the only writer; change it with `riel_project(verb="update")`.

Each node has `id` (unique; auto `S1..Sn` when omitted), `title` (required), `question` (defaults to `title`), optional `shaping` (a shaping slug that must exist as `.riel/shapings/<slug>.md`), `depends_on` (list of node ids, acyclic and valid), and optional `run` (an explicit run slug that links the node). Duplicate ids, unknown edges, cycles and missing shaping slugs are validation issues; `create` refuses them and writes nothing.

## Results persistence

`project["results"]` is an object keyed by node id:

```json
{"S1": {"run": "schema-run", "outcome": "done", "by": null, "at": 1735600000.0}}
```

The engine writes results whenever a linked run reaches `done` or `superseded`, and before a run is archived. `outcome` is `"done"` or `"superseded"`; `by` holds the successor run slug for a superseded node or null. Because results persist in `project.json`, archiving a finished run or moving its file to `.riel/archive/` never reopens its node. `supersede` records the successor slug there so traceability survives. Results are removed only for a specific run that an `update` reopened (for example a changed gate command turning a done run back to active); other closed nodes stay closed.

## Status derivation and `next`

`project status` returns:

```
title, done: bool, next: str,
nodes: [{id, title, question, shaping, depends_on, status, run, done}],
path: ".riel/project.json"
```

No rendered-Markdown key is returned (the project has no view file on disk).

A node links to runs whose `run["shaping"]["slug"] == node["shaping"]`; if the node defines an explicit `run` slug, that run also links it. Node `status` precedence:

1. `done` when `results[node_id].outcome == "done"`, or a linked run has `done: true`, or a `superseded` result points to a successor that resolves recursively to done.
2. `active` when a linked run has `lifecycle` in `("active", "paused")`.
3. `blocked` when any predecessor in `depends_on` is not `done`.
4. `pending` otherwise.

The project `done` bool is true when every node is `done`. `next` is the id of the first `pending` node in topological order, or `done` when all nodes are done, or `blocked` when none is pending and some node is blocked. Runs linked to missing files that are already recorded in `results` remain done from the recorded result.

## Actions

- `create`: args `spec` (`title` optional, `nodes` required non-empty, `force` bool default false). Validates unique ids, DAG, and existing shaping slugs (`.riel/shapings/<slug>.md`). Refuses an existing `project.json` without `force`. Writes JSON only (no view file); returns `project` status with `path`.
- `update`: args `title` and/or `nodes` and/or `spec` (`{title, nodes}`), also accepts direct fields. Rewrites JSON only; returns `project` status with `path`.
- `validate`: optional `spec` or the stored project; returns `ok: true` with `valid`, `issues`, `warnings`.
- `status`: no args. Missing `project.json` returns `ok: false` (`no project file at .riel/project.json`). Reads `.riel/runs/*.json`, derives states, syncs `results` for linked done runs, and returns `project` status with `path`.

`riel_clean` archives or removes `project.json` along with the rest of `.riel/`, resetting the project; `archive` of a single run leaves project state in place.
