---
topic: tools
trigger: "Use for Riel's six-tool surface (guide, project, shape, run, note, clean), the response envelope, worktree resolution, settings, /riel and TodoStore sync."
version: 6.1.0
---
# tools — Six doors, one worktree

Riel's surface is six typed tools over one engine. The response envelope, worktree resolution, settings and TodoStore behavior are shared across all of them.

## The six-tool surface

Riel exposes six typed tools over one engine; no tool takes argv. `riel_guide` and `riel_clean` carry no verb, while the other four dispatch named verbs.

| Tool | Verbs | Key parameters | Returns |
|---|---|---|---|
| `riel_guide` | none | `topic`, `section`, `full` | `topic`, `section`, `markdown`, `bytes` |
| `riel_project` | `create`, `update`, `status`, `validate` | `title`, `nodes`, `spec`, `force` | `project` or `valid`/`issues`/`warnings` |
| `riel_shape` | `create`, `update`, `validate`, `status`, `list` | `slug`, `spec`, `force`, `allow_invalid` | `shape`, `shapes` or validation fields |
| `riel_run` | `create`, `update`, `activate`, `pause`, `resume`, `supersede`, `abandon`, `archive`, `status`, `list`, `validate`, `slice` | `slug` (alias `run`), `phase`, `by`, `reason`, `spec`, `activate`, `force`, `reset_baseline` | `contract`, `contracts`, `slice`, `archived_slug`/`archived_to`, validation fields |
| `riel_note` | none | `run` or `slug`, `gates`, `command`, `covering`, `claims`, `partial`, `timeout`, `text`, `decision`, `open`, `settled_by`, `close`, `answer`, `evidence` | `passed`, `gate_passed`, `evidence_ids`, `results` plus flattened state |
| `riel_clean` | none | `force` | `cleaned`, `archived`, `archived_to`, `restore` |

`riel_guide` and `riel_clean` have no verb. Every tool accepts an optional `worktree`. Every schema sets `additionalProperties: false`; an unknown parameter is refused with `ok: false` and an error naming the parameter and the accepted list, without touching the engine.

## Envelope and errors

Every response is one flat JSON object of the form `tool`, `worktree`, `ok` plus tool-specific fields. `ok` means the operation was processed; on failure it is `false` with an `error` string. In `riel_note` with gates, `ok` only says the note was written: `passed` (mirrored by `gate_passed`) is the result of the gate commands, false if any command exited non-zero or `partial` was true. There is no wrapper around stdout or stderr; state fields are flattened at the top level.

Success shapes by tool: `riel_run` `create`/`update`/`activate`/`pause`/`resume`/`supersede`/`abandon` and `status` return `contract`; `list` returns `contracts`; `validate` returns `valid`, `issues`, `warnings`; `slice` returns `slice`; `archive` returns `archived_slug` and `archived_to`. `riel_shape` returns `shape` (plus `valid` on create and update; `status` also returns `path` and `markdown`, the raw Markdown of `.riel/shapings/<slug>.md`), `shapes` on list, or validation fields. `riel_project` returns `project` (with `path` `.riel/project.json`) or validation fields. `riel_guide` returns `topic`, `section`, `markdown` and `bytes`; the text appears once, in `markdown`, with its exact UTF-8 byte count.

State on disk is canonical JSON at `.riel/runs/<slug>.json` and `.riel/project.json`, plus editable Markdown at `.riel/shapings/<slug>.md`. No view files are written; the desktop chip renders run Markdown in memory from the canonical JSON through the engine's internal `include_markdown` status option, which never touches disk.

## Calling run, note and close

Create a contract with `riel_run(verb="create")` and a spec (see the run guide). Record evidence with one gate or several gates in one call; each distinct frozen command runs once and gets its own evidence row. A typical gate call and response:

```json
{"run": "filtros-tenant", "gates": ["G1", "G2"]}
```
```json
{"tool": "riel_note", "worktree": "/repo", "ok": true, "passed": true, "gate_passed": true, "evidence_ids": ["E1", "E2"], "results": [{"evidence": "E1", "gates": ["G1"], "claims": ["P1"], "exit_code": 0, "passed": true, "out_tail": "ok"}], "done": false, "lifecycle": "active", "claims": {"P1": "covered"}, "gates": {"G1": "passed"}, "open": {}, "scope_violations": [], "current_phase": "F2", "next": "run G2 (lint)"}
```

Omit `command` for gates with a frozen `cmd`; pass `command` only for unfrozen gates. `claims` is optional and filters the automatic `proves` coverage. `covering` is optional. `partial: true` records intermediate evidence without passing. Gate commands have a timeout of 120 seconds by default; a timed-out command kills its process group and records exit code 124.

Close a question with the owner's decision in free text:

```json
{"run": "filtros-tenant", "close": "Q1", "answer": "Use the tenant_id column on orders"}
```

The compact response carries `ok: true`, `passed: true`, `question_id`, `done`, `lifecycle`, `open` and `notes_count`. `close` accepts `Q1` or `1`; `evidence` (for example `E3`) is optional and must be a passing row still valid for its command. Use `text` or `decision` for plain notes. One note has one kind only.

## Clean archives by default

`riel_clean` (no verb) archives everything in `.riel/` by default and wipes only after verifying the copy. Without `force`, it copies every entry except `archive/` and `.run.lock` into a new `.riel/archive/timestamp/` folder, verifies sizes or hashes, and only then removes the originals. The archive survives and can be restored:

```json
{"tool": "riel_clean", "worktree": "/repo", "ok": true, "cleaned": true, "archived": true, "archived_to": ".riel/archive/20260101T120000", "restore": "cp -a .riel/archive/20260101T120000/. /repo/.riel/"}
```

When `.riel/` has only the lock or archive (or nothing), it answers `ok: true, cleaned: false, message: "nothing to clean"`. Pass `force: true` only when you explicitly want destruction with no new archive:

```json
{"tool": "riel_clean", "worktree": "/repo", "ok": true, "cleaned": true, "archived": false, "message": "wiped .riel/ (force=true; no new archive written)"}
```

`force=true` deletes entries except `archive/` and `.run.lock` without creating a new copy; old archives stay, and the current state is unrecoverable. Always pass an absolute `worktree` before `riel_clean`, because in an ambiguous session the resolver can fall back to another directory. A successful clean clears the session's `riel-` TodoStore rows.

## Worktree resolution

Every tool accepts an optional `worktree` string. When omitted, the root resolves in this order and never returns an empty string:

1. the explicit `worktree` argument;
2. the session's recorded terminal cwd, looked up by `task_id`, then `session_id`, then `session_key`;
3. `TERMINAL_CWD` when non-empty;
4. the process cwd (`os.getcwd()`).

In a multiplexed gateway or an ambiguous context, the fallback can be the gateway process cwd or another workspace directory. Pass an absolute `worktree` when targeting a specific checkout, and always before destructive calls such as `riel_clean`. A `worktree` that is not an existing directory fails with `worktree is not a directory: ...`; create actions never create the worktree itself, only `.riel/` inside it. `riel_guide` reads packaged prose rather than task state, so its result carries the resolved worktree only for envelope uniformity.

## Settings, /riel and TodoStore

Settings live under `plugins.entries.riel.settings` and are read live per call: `gate` (bool, default true, the `pre_verify` gate), `tools` (bool, default true, expose tools and let handlers run), `context` (bool, default true, publish the `riel` prompt section), `gate_attempts` (int, default 1, 0 to 10), `gate_timeout` (int seconds, default 120), `sync_todos` (bool, default true) and `harness_note` (string, capped at 400 chars, appended to the prompt section). The gate reads `gate` and `gate_attempts` each turn; `gate_timeout` and `sync_todos` are read per mutating call.

The `/riel` command is the same switch surface from any chat surface: `/riel status`, `/riel on gate|tools|context`, `/riel off gate|tools|context`, `/riel timeout N`, `/riel sync on|off`, and `/riel note "text"`; `/riel note -` clears the note. Switches apply to the next session except `gate` and `gate_timeout`, which apply from the next turn.

TodoStore sync happens only after mutations (`create`, `update`, `activate`, `resume`, `note`, and `clean`), never on `status` or `list`, and only when a real store exists for the calling session. Rows are the flat projection `id`, `content`, `status`, `parent` namespaced `riel-slug-...`; syncing replaces only that slug's rows, preserving user rows and other contracts. When a run reaches a terminal lifecycle (`done`, `superseded`, `abandoned`) its rows are removed; `clean` clears every `riel-` row. Without a reachable store nothing is written and no warning goes to stderr.

## Prompt section and guide reading

The `riel` prompt section is static: Hermes freezes system prompt sections once per session, so the section publishes only a short v6 HEAD, the live topic list from `guide/`, the door line naming the six tools (deferred tools reached with `tool_search "riel"`), and the optional `harness_note` operator line. It carries no live worktree state, no contract list, no pending counts and no todo projection; read those with `riel_run(verb="status")`. Setting `context: false` renders an empty section and Hermes drops it.

`riel_guide()` with no argument lists the topics; with `topic` it returns that guide's section outline with sizes and first lines; `section` returns one `##` section (exact heading, then prefix, then case-insensitive substring); `full: true` returns the whole body. The text travels once in `markdown`. Read one section for a rule you need instead of the whole guide, and do not re-read unchanged guides at every boundary. The topics are `run`, `shaping`, `project`, `delegate` and `tools`.
