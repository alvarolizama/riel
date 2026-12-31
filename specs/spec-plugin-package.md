# Spec 3 — The Hermes plugin package

Riel 5.1 ships as one installed copy of `hermes_plugin/riel/`. The package
contains its prose (`guide/`), engine (`engine/run.py`, `engine/params.py`),
three artifact templates (`run.md`, `shaping.md`, `project.md`), typed handlers,
the `pre_verify` hook, settings, slash command and desktop integration. There are
no external guides, package symlinks, root skills, PATH entries or generated
build copies.

## Product and operational state

Only the package is installed. Task-local `.riel/` remains in its worktree and
outside the package. The engine exclusively writes `.riel/runs/<slug>.md` (and
its runtime `## Scope` section), reads `.riel/shapings/<slug>.md`, and derives
`.riel/project.md` progress. The previous contract and ledger files are
unsupported as inputs or state, without migration; state resolution cannot
silently fall back to them or to another session's cwd.

Seven tools are registered in `provides_tools`: `riel_guide`, `riel_project`,
`riel_shape`, `riel_run`, `riel_note`, `riel_clean` and `riel_check`.
`provides_hooks` lists `pre_verify`. Every tool returns the common
`{tool, worktree, exit_code, passed, stdout, stderr}` envelope, including invalid
input and disabled-group refusals; every schema sets
`additionalProperties: false` and handlers reject unknown parameters with the
accepted list. Internal engine argv never reaches callers.

## Hot paths and concurrency

All in-process calls receive their own output and error sinks. They never
redirect process-global stdout, chdir, inherit mutable task state or cache a
transient loader failure permanently. Storage paths are explicit and resolved
per session (explicit `worktree` → recorded session cwd by
`task_id`/`session_id`/`session_key` → `TERMINAL_CWD` → process cwd), and the
resolver never returns the empty string. Environment cwd is not worktree
identity in multiplexed sessions. A failed engine load yields a retry on the next
call, not an invisible permanent quality reduction.

Engine writes use an atomic replacement and strict symlink confinement. State
does not follow symlinks outside the worktree. Activate/rebase and the brief
evidence-write phase of `note` serialize under a file lock; the gate command
itself runs outside the lock, and `note` refuses if the contract changed while
the command ran. Readers take no lock and observe either complete revisions or
explicit errors, never a blank truncate-then-write state.

## Prose and prompt

`guide.py` is the one prose reader. Each of project, run, shaping, delegate and
tools has frontmatter `topic`, `trigger` and `version`; `riel_guide` serves the
topic index with no argument, a guide's section outline with `topic`, one
`## heading` with `section` (exact > prefix > substring, case-insensitive), and
the body only with `full=true`. The served text appears once, in `stdout`; there
is no duplicate `content` field. No Hermes skill is registered beside these
sources.

The `riel` prompt section is static: HEAD, the live topic line, the door line
listing the seven tools (noting they are deferred and reached with
`tool_search "riel"`), and the bounded `harness_note` operator slot. It never
carries volatile worktree or run state, because Hermes freezes prompt sections
once per session.

`plugin.yaml` `config_schema` declares exactly:

- group switches: `gate` (bool, default true), `tools` (bool, default true),
  `context` (bool, default true);
- extras: `gate_attempts` (int, default 1, 0–10; Hermes also caps at
  `agent.max_verify_nudges` = 3), `gate_timeout` (int, default 120 s, live-read
  by `riel_note`), `sync_todos` (bool, default true), `harness_note` (str,
  default `""`).

`settings.py` reads the live values per call and validates writes; `GROUP_KEYS`
covers the three switches while `/riel timeout N` and `/riel sync on|off` write
`gate_timeout` and `sync_todos` through the same validated surface. The
`pre_verify` gate reads structured `run list --no-todos` status instead of
counting arbitrary verified lines. It is bounded, switchable, reads settings live
per turn (gate on/off applies next turn) and ignores drafts, done runs, owner-
waiting runs and `.riel/`-only edits.

## Desktop API and UI

The desktop client reads `/api/plugins/riel/` routes:

- `GET /health` → `{ok, engine}` (no gateway cwd).
- `GET /run?worktree=<cwd>` → the listing `{present, worktree, contracts,
  active, pending, total}`; with `&slug=<slug>` → one contract
  `{present, worktree, slug, markdown, status}` with bounded, symlink-confined
  Markdown plus the engine's `run status` object.
- `GET /settings` → `{ok: true, …state}`; `POST /settings` validates a patch
  through the single writer and returns the new state or `{ok: false, error}`.
- `GET /session_cwd?session_id=…` → the focused session's stored worktree.

The worktree parameter is not arbitrary filesystem authority: the target remains
exactly `.riel/runs/<slug>.md` without symlink escapes. Responses are bounded and
carry explicit missing/error states. Synchronous routes let FastAPI use its
threadpool instead of blocking the event loop. The chip polls `run list
--no-todos` through `tools._engine_call` once per request (no TodoStore side
effect) and never reimplements validation.

## Installation

`hermes plugins install` copies the `hermes_plugin/riel` subdirectory into
`$HERMES_HOME/plugins/riel` (the repo checkout does not survive). The package
tree is the source, not a copyable intermediate tree. Uncommitted changes do not
travel through the commit installer. Desktop and gateway loading follow their
next-session/reload rules after updating Riel. Plugins are per profile.

Verify with the real suite and Mermaid checks (`make test`, `make lint`,
`make digest`, `make validate`) before publishing the installable commit.
