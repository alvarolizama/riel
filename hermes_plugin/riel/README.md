# Riel — Hermes plugin (v6.1.0)

The package **is** the product: the prose, the engine, the six tools, the `pre_verify` gate and the desktop chip. In the v6.1 layout a run lives as canonical JSON at `.riel/runs/slug.json` (`riel-run/v2`) with no Markdown file written beside it; a shaping lives as one plain, editable Markdown file at `.riel/shapings/slug.md` (no shaping JSON); and a project lives as canonical JSON at `.riel/project.json` (`riel-project/v2`, JSON only). There is no converter and no compatibility with v5 contract files.

The user-facing introduction — what Riel is for, the formats and the reason behind each part — is the repository's root `README.md`. This document is about the package itself. The manifest, README and engine all say `6.1.0`.

## The surface is six tools, never a command line

Six typed tools over one engine (stdlib only, shipped inside the package):

| Tool | Verbs | What it is for |
|---|---|---|
| `riel_guide` | none | The prose by topic and section; text once in `markdown` with its `bytes` count |
| `riel_project` | `create` · `update` · `status` · `validate` | Order shaping nodes and derive their states |
| `riel_shape` | `create` · `update` · `validate` · `status` · `list` | Create and validate one question's sourced answer |
| `riel_run` | `create` · `update` · `activate` · `pause` · `resume` · `supersede` · `abandon` · `archive` · `status` · `list` · `validate` · `slice` | The contract's whole lifecycle |
| `riel_note` | none | Run gates, record evidence, close questions, write notes |
| `riel_clean` | none | Archive and clean `.riel/`; `force=true` wipes without a new archive |

No tool takes argv. The envelope is one flat JSON object: `{tool, worktree, ok, ...}`. `ok` says the operation was processed; for a gate note `passed` (mirrored by `gate_passed`) is the result of the commands the engine ran. Every schema sets `additionalProperties: false`, and an unknown parameter is refused with `ok: false` and an `error` naming the parameter and the accepted list.

## The model in v6

- **Input by lane, no mandatory shaping tax.** A small task needs no Riel. A clear brief goes straight to `riel_run(verb="create", spec={...})` in one call: `create` validates and activates by default (`activate: true`); `activate: false` creates a `draft` to review. A run needs at least one gate and a non-empty `objective` and `phases`. Shaping is optional research created in one call with `riel_shape(verb="create", slug=..., spec={...})`; the tool writes the clean editable Markdown file `.riel/shapings/slug.md`, and you can also edit that file directly in its section format (`## Question`, `## Answer`, `## Findings` with `###` findings and `- source:`, `## Not wanted`, `## Decisions`, `## Open`).
- **Structured contract, no diagram parsing.** Phase dependencies are lists of ids in `depends_on`. Each gate carries `label`, `cmd` (frozen command or null), `timeout` and `proves`. When `proves` is omitted a gate proves every claim of its own phase; `proves: []` proves none; an explicit list must name existing claims. Validation returns `valid`, `issues` and `warnings`, flagging unfrozen gates, unproved claims and phases without gates or claims.
- **JSON is truth; shapings are editable Markdown.** Runs (`.riel/runs/slug.json`) and project (`.riel/project.json`) are canonical JSON only — no view files are written to disk; the desktop chip renders the contract view in memory on request. Change a run's plan with `riel_run(verb="update")`, never by editing the JSON. Shapings live only in `.riel/shapings/slug.md`, read live from disk, so there is no JSON mirror to go stale. Gate logs live in `.riel/logs/E#.log`; the short write lock is `.riel/.run.lock`; archives live under `.riel/archive/timestamp/`.
- **Evidence is valid by command.** A gate is passed when a non-partial row with `exit_code == 0` names it and its normalized command equals the gate's current `cmd` (an unfrozen gate accepts any passing row for it). Editing prose never reopens a gate; changing one gate's `cmd` reopens only that gate and returns the exact `reopened_gates` list. Commits and unrelated files do not invalidate evidence. The `tree` hash on a row is audit only and never blocks `done`.
- **Cheap changes during execution.** Record evidence with `riel_note(gates=["G1"], run="slug")`: omit `command` for frozen gates; one call may name several gates with different commands, each distinct command running once and producing one `E#` row. `claims` is an optional filter over `proves`; `covering` is optional. `passed` is the gate outcome and `ok` only says the note was written; per-command detail is in `results` and `evidence_ids`. `partial: true` records a row without passing the gate or covering claims.
- **Questions close with a free-text answer.** An `open` note creates a `Q#` with optional `settled_by`. A `close` note carries `answer` (the owner's decision in chat, no evidence id required) or optional `evidence` that must be a passing row still valid for its command. Plain notes and decisions use `text` or `decision`. One note has one kind only: gates, text/decision, open or close. Closing works on active, paused or done runs and never reopens a finished run.
- **Scope is a baseline delta.** Activation snapshots the worktree's content blobs into `scope_baseline`; `update` refreshes it when `scope` changes or `reset_baseline: true`. Violations are the difference between that baseline and the current blobs, filtered by `allow` and `deny` globs (`*`, `?`, `**`; `deny` wins; `.riel/` ignored). Pre-existing dirty files are clean, committing an out-of-scope file does not launder it, reverting to baseline clears it, and any violation blocks `done`.
- **Lifecycle is explicit.** A run is `draft`, `active`, `paused`, `done`, `superseded` or `abandoned`; a finished run carries `lifecycle: "done"`, never an active run with a flag. Mutations move an active run to `done` automatically when every claim is covered, every gate passed and scope is clean; `update` returns a `done` run to `active` if its change breaks that formula. `pause`/`resume` handle waiting on an external event or the owner; `supersede` with `by` replaces a contract without losing traceability; `archive` moves one contract to `.riel/archive/` without touching the project, and `project.json` results keep finished nodes closed.
- **Clean archives by default.** `riel_clean` copies every entry except `archive/` and `.run.lock` into a fresh `.riel/archive/timestamp/`, verifies the copy, then removes the originals. `force=true` deletes entries without a new archive; old archives stay and current state becomes unrecoverable.

## The prose ships here, behind one door, by sections

`guide/` holds the topics the index lists: `project`, `run`, `shaping`, `delegate`, `tools`. Each file has frontmatter `topic`, `trigger` and `version`; every `##` section stays under 2.5 KB and opens with a sentence. With no argument `riel_guide()` returns the index; with `topic` it returns that guide's section outline with sizes and first lines; with `section` just that slice (exact heading, then prefix, then case-insensitive substring); with `full=true` the whole body. The text rides once in `markdown`.

The `riel` prompt section (`section.py`) is **static**: Hermes freezes prompt sections once per session, so it publishes only a short v6 HEAD, the live topic list from `guide/`, the door line naming the six tools (including that deferred tools are reached with `tool_search "riel"`), and the optional `harness_note`. It carries no worktree state, no contract list, no pending counts and no todo projection; read those with `riel_run(verb="status")`. **No skill is registered**: the prose reaches the model only through `riel_guide` and the prompt section.

## The gate (`pre_verify`)

After a turn that edited code in a worktree with an **active** contract, the turn does not close while that contract has pending claims or gates, unless it is waiting on the owner. The hook reads `tools._call_engine("run", "list", {}, worktree)` once per assessment (never the tool wrapper), considers only `lifecycle == "active"` contracts with `done` false, and nags in short Spanish messages asking to run the real gates with `riel_note(gates=["G#"], run="slug")` (omitting `command` for frozen gates and reading `passed`), attribute out-of-scope changes first, or open a question when blocked.

| Limit | How |
|---|---|
| Opt-in per worktree | no `.riel/runs/` directory with contracts above the edited files → no nudge |
| Active, non-done only | draft, paused, done, superseded, abandoned and done-flag runs never add pending counts |
| Waiting for the owner | an active contract with any `open` entry still `"open"` is in `waiting_owner_slugs` and not nudged |
| Isolated failures | a broken contract goes to `broken_slugs` and does not silence other active runs |
| `.riel/` edits ignored | a turn that only touched `.riel/` returns `None`; paths outside the worktree never fall back to the session cwd |
| One nudge per turn | `gate_attempts` (int, default 1, 0–10); Hermes also caps at `agent.max_verify_nudges` (3) |
| Never blocks | any failure returns `None` and the turn closes |
| Switchable | `plugins.entries.riel.settings.gate: false`, read live each turn |

`gate_timeout` (default 120 s, live) and `sync_todos` (default true) are read per call; TodoStore sync happens only after mutations and never writes warnings to stderr.

## Settings and `/riel`

Settings live under `plugins.entries.riel.settings` and are read live: `gate`, `tools` and `context` (bool, default true), `gate_attempts` (int, default 1, 0–10), `gate_timeout` (int seconds, default 120, 1–3600), `sync_todos` (bool, default true) and `harness_note` (string, capped at 400 chars). `/riel` exposes the same surface from any chat: `/riel status`, `/riel on gate|tools|context`, `/riel off gate|tools|context`, `/riel timeout N`, `/riel sync on|off`, `/riel note "text"` (and `/riel note -` to clear). Switches apply to the next session; `gate` and `gate_timeout` apply from the next turn.

TodoStore sync writes the engine's flat projection `{id, content, status, parent}` namespaced `riel-slug-...`, replacing only that contract's rows after `create`, `update`, `activate`, `resume`, `note` and `clean`; reads (`status`, `list`), the chip and the hook never touch the store. A terminal run removes its rows, `clean` clears every `riel-` row, and without a reachable store for the calling session nothing is written and no warning goes to stderr.

## Desktop half — a chip in the status bar

`desktop/plugin.js` registers one chip in `statusBar.right`: **Riel** at rest when the focused worktree has a contract, and **Riel ● tool-name** while a tool runs. One click opens a dialog with the contract's Markdown, rendered in memory by the engine from the canonical JSON (never read from a view file on disk, because none is written); the model re-reads detailed state with `riel_run(verb="status")`. The chip follows the focused session: `host.state.cwd` and `session.info` give the worktree, `host.onEvent('tool.start' | 'tool.complete')` tracks execution, and the settings switch group is read and written through the API.

Routes under `/api/plugins/riel/` (all synchronous `def` handlers so FastAPI uses its threadpool):

| Route | Query / body | Answer |
|---|---|---|
| `GET /health` | none | `{ok, engine}` — backend up and bundled engine present |
| `GET /run` | `worktree` required; optional `slug` | without `slug`: `{present, worktree, contracts, active, pending, total}`; with `slug`: `{present, worktree, slug, markdown, status}` (`markdown` rendered in memory from the canonical JSON plus engine status) |
| `GET /settings` | none | `{ok: true, ...state}` with the switches, note, attempts, timeout and sync |
| `POST /settings` | JSON patch | validates through the single writer; `{ok: true, ...state}` or `{ok: false, error}` |
| `GET /session_cwd` | `session_id` required | `{found, cwd}` for the focused session's stored worktree |

The worktree query is confined to reading `.riel/runs/*.json` and `.riel/shapings/*.md`; it is not arbitrary filesystem authority. The chip also registers the ⌘K commands `Riel: turn the gate on/off` and `Riel: turn the prompt section on/off`.

## Install (user)

```bash
hermes plugins install "https://github.com/alvarolizama/riel.git#hermes_plugin/riel" --force --enable --yes-deps
hermes plugins validate hermes_plugin/riel
```

The installer copies only the `hermes_plugin/riel` subdirectory into `$HERMES_HOME/plugins/riel`; the checkout does not survive and there is no `.git` inside the installed copy, so `hermes plugins update` does not apply — reinstall with the install command above (force enabled) to upgrade. Expect a provenance drift notice from the vendor check because the package is installed as a subdirectory rather than a whole-repo clone. Plugins are **per profile** under `$HERMES_HOME/plugins/`; the desktop integration lives under Capabilities → Plugins → riel. Restart the gateway **from outside the gateway process** after installing or updating, then start a new session.

For a local checkout during development:

```bash
hermes plugins install "file://$(pwd)#hermes_plugin/riel" --force --enable --yes-deps
```

## Upgrading from v5 (and from 6.0.0)

Riel v6 does not read v5 contract files (v5 kept state in `.md` bullets; v6 keeps canonical `.json`). Reinstall the v6.1 package, confirm `version: 6.1.0` in `$HERMES_HOME/plugins/riel/plugin.yaml`, and restart the gateway from outside the gateway process before starting a new session. For any repository whose `.riel/` was written by v5 or by the 6.0.0 layout (shaping `.json` files and generated view `.md` files beside runs and project), call `riel_clean` once with the absolute `worktree` and no `force`; it archives everything under `.riel/archive/<timestamp>/` (returning `archived_to` and a `restore` command) and leaves `.riel/` clean for the v6.1 layout. A second `clean` reports `nothing to clean`; `force=true` deletes without writing a new archive.

## How the worktree resolves

Each call resolves the root in this order and never returns an empty string:

1. the tool's explicit `worktree` argument,
2. the session's recorded terminal cwd, looked up by `task_id`, then `session_id`, then `session_key`,
3. `TERMINAL_CWD` when it is a non-empty string,
4. the process cwd (`os.getcwd()`).

Because the fallback can be the gateway process cwd or another workspace directory, pass an absolute `worktree` when targeting a specific checkout — and always before destructive calls such as `riel_clean`. The engine then runs in the same process through `dispatch(request, worktree)`; only when it cannot load does the tool fall back to a subprocess (`python3 engine/run.py --worktree ... "json-request"`), and a failed load is retried on the next call.

## Verification

```bash
make test          # includes tests/test_plugin_*.py (package, handlers, hooks, chip)
make lint          # byte-compile engine, package, scripts and tests
make validate      # static docs consistency for v6
make digest        # alias of validate
hermes plugins validate hermes_plugin/riel   # the same discovery/registration Hermes uses
```

The manifest, README and engine all say `6.1.0`; `tests/test_docs_consistency.py` pins the docs side and `tests/test_plugin_vendor.py` pins the package side.
