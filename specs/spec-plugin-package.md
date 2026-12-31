# Spec 3 — The Hermes plugin package

Riel 6.1.0 ships as one installed copy of `hermes_plugin/riel/`. The package contains its prose (`guide/`), the stdlib engine (`engine/run.py`), JSON reference templates (`templates/*.spec.json`), typed handlers, the `pre_verify` hook, settings, slash command, dashboard routes and desktop chip. There are no external guides, package symlinks, root skills, PATH entries or generated build copies.

## Product and operational state

Only the package is installed. Task-local `.riel/` remains in its worktree. In the 6.1 layout the engine writes `.riel/runs/slug.json` (JSON only; no generated Markdown view), `.riel/shapings/slug.md` (one plain editable Markdown file; no shaping JSON), `.riel/project.json` (JSON only; no generated Markdown view), logs under `.riel/logs/`, and archive copies under `.riel/archive/`. Legacy v5 files are not read and there is no migration.

## Manifest and registration

`plugin.yaml` declares:

- `name: riel`, `version: 6.1.0`, author, license, homepage and a v6.1 description.
- `provides_tools` exactly, in order: `riel_guide`, `riel_project`, `riel_shape`, `riel_run`, `riel_note`, `riel_clean`. There is no `riel_check`.
- `provides_hooks: [pre_verify]`.
- `config_schema` with exactly seven keys: `gate` (bool, default true), `gate_attempts` (int, default 1, 0–10), `gate_timeout` (int, default 120), `sync_todos` (bool, default true), `context` (bool, default true), `harness_note` (str, default empty) and `tools` (bool, default true).

`__init__.py` registers the six tools from `schemas.SCHEMAS` with `check_fn` for the `tools` switch, registers the `riel` system prompt section (position `after_memory`, max 3000 chars), registers the `riel` command, registers the `pre_verify` hook, and configures TodoStore context. The registration log reports six tools. `schemas.py` holds six schemas in order (`riel_guide`, `riel_project`, `riel_shape`, `riel_run`, `riel_note`, `riel_clean`), each with `additionalProperties: false`; `tools.py` handlers reject unknown parameters with an `ok: false` envelope naming the parameter and accepted list.

## Envelope and concurrency

Every response, success or refusal, is one flat JSON object `{tool, worktree, ok, ...}`. `ok` is the operation outcome; `riel_note` adds `passed` and `gate_passed` for gate command results. `riel_guide` returns `{tool, worktree, ok, topic, section, markdown, bytes}`. `riel_clean` returns `{tool, worktree, ok, cleaned, archived, ...}`. Tool results are serialized with `json.dumps(..., ensure_ascii=False)`.

`tools._call_engine(resource, action, args, worktree, timeout)` calls `engine.dispatch(request, worktree)` in process and returns the dict; on load failure it retries on the next call and falls back to the engine CLI subprocess (`python3 engine/run.py --worktree DIR "json-request"`), parsing one JSON line. `worktree` resolves per call: explicit argument → session recorded cwd by `task_id`, then `session_id`, then `session_key` → `TERMINAL_CWD` → `os.getcwd()`, never empty.

Engine writes are atomic with strict symlink confinement. Activate, pause, resume, supersede, abandon, archive and the evidence write of `note` serialize under `.riel/.run.lock`; gate commands run outside the lock and the write re-checks gate commands under lock. Readers take no lock.

## Prose, prompt and settings

`guide.py` is the one prose reader over five topics: `run`, `shaping`, `project`, `delegate`, `tools`. Each file has frontmatter `topic` (equals stem), `trigger` and `version`; every `##` section is below 2.5 KB and opens with prose. `riel_guide` serves the index without arguments, the section outline with `topic`, one section with `section` (exact, then prefix, then case-insensitive substring), and the full body with `full=true`; the text appears once in `markdown` with its UTF-8 byte count.

The `riel` prompt section is static: HEAD, live topic line, door line naming the six tools (with the `tool_search "riel"` note) and the bounded `harness_note` (400 chars). No Hermes skill is registered. `settings.py` reads live values under `plugins.entries.riel.settings`, validates writes (bool switches, int `gate_attempts` 0–10 and `gate_timeout` 1–3600, bool `sync_todos`, string `harness_note` max 400) and writes only through `hermes_cli.plugins_state.save_plugin_setting`. `GROUP_KEYS` are `gate`, `tools`, `context`. `commands.py` handles `/riel status`, `/riel on` and `/riel off` for those groups, `/riel timeout N`, `/riel sync on|off`, and `/riel note TEXT` (`-` clears).

`todos.py` synchronizes the flat projection rows only after mutations when a live store exists for the session, namespaces by `riel-slug-`, preserves user rows and other contracts, removes a slug's rows on terminal lifecycle and clears all `riel-` rows on `clean`, and never writes warnings to stderr.

## Desktop API and UI

`dashboard/plugin_api.py` mounts an `APIRouter` under `/api/plugins/riel/` with synchronous handlers and these routes:

- `GET /health` → `{ok, engine}`; ok is whether the bundled engine exists. No gateway cwd.
- `GET /run?worktree=...` → listing `{present, worktree, contracts, active, pending, total}`. With `&slug=...` → one contract `{present, worktree, slug, markdown, status}` where `markdown` is rendered in memory by the engine from the canonical `.riel/runs/slug.json` (via the internal `include_markdown` status option; no `.md` file is read or written) and `status` is the engine's run status dict. Missing or empty `worktree` returns `present: false` with an error.
- `GET /settings` → `{ok: true, ...state}` with `gate`, `tools`, `context`, `harness_note`, `gate_attempts`, `gate_timeout`, `sync_todos`.
- `POST /settings` → validates the patch through the single settings writer and returns `{ok: true, ...state}` or `{ok: false, error}`.
- `GET /session_cwd?session_id=...` → `{found, cwd}` for the focused session's stored worktree; missing `session_id` returns `found: false` with an error.

`dashboard/ledger_status.py` reads runs from `.riel/runs/*.json` and returns both the rendered Markdown and the engine status by calling `tools._call_engine("run", "status", {"slug": slug, "include_markdown": True}, root)` and `("run", "list", {})`, without the tool wrapper and without TodoStore; it never opens a `.md` file for a run. `desktop/plugin.js` registers one chip in `statusBar.right`: hidden with no contract, `Riel` at rest, `Riel ● tool-name` while a tool runs; the dialog shows the in-memory rendered Markdown and the chip registers two commands toggling `gate` and `context` through `/settings`.

## Installation

The installer copies the `hermes_plugin/riel` subdirectory into `$HERMES_HOME/plugins/riel`; the repo checkout does not survive. The installed copy has no `.git`, so `hermes plugins update` does not apply: upgrade by reinstalling:

```
hermes plugins install "https://github.com/alvarolizama/riel.git#hermes_plugin/riel" --force --enable --yes-deps
```

A provenance drift notice is expected because the package is installed as a subdirectory rather than a full-repo clone. Plugins are per profile under `$HERMES_HOME/plugins/`. Restart the gateway from outside the gateway process after installing or updating, then start a new session. Validate discovery with `hermes plugins validate hermes_plugin/riel`, and verify the repo with `make test`, `make lint`, `make validate` and `make digest` before publishing.
