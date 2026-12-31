# Riel — Hermes plugin (v5.1.0)

The package **is** the product: the prose, the engine, the tools, the gate and the
desktop chip. State lives in `.riel/runs/<slug>.md` (`riel-run/v1`), one question's evidence in
`.riel/shapings/<slug>.md` (`riel-shaping/v3`), and the order of several questions in
`.riel/project.md` (`riel-project/v1`). There is no converter and no compatibility with
the v1 tools (`riel_plan`, `riel_seam`).

The user-facing introduction — what Riel is for, the formats and the reason behind each
part — is the repository's root `README.md`. This document is about the package itself.

## The surface is tools, never a command line

Seven typed tools over one engine (stdlib, no dependencies, shipped inside the package):

| Tool | Verbs |
|---|---|
| `riel_guide` | the prose, by topic and section — text in `stdout` only (no duplicate `content`) |
| `riel_project` | `new` · `validate` · `status` |
| `riel_shape` | `new` · `validate` |
| `riel_run` | `new` · `validate` · `activate` · `rebase` · `status` · `list` · `slice` |
| `riel_note` | run gates and write State/Scope/Evidence via the engine |
| `riel_clean` | wipe `.riel/`, optionally archiving first |
| `riel_check` | prose-register and graph digest check; no gate evidence |

No tool takes argv. The `tool` field in a response is provenance — which tool answered —
and `verb` when the tool carries one; neither is an interface. Every response, positive
or negative, speaks the same six-key envelope:

```
tool, worktree, exit_code, passed, stdout, stderr
```

The format has one owner. `schemas.py` derives its properties from `engine/params.py`,
the handler's flag map derives from the same declaration, and so does the engine's
argparse. Every schema sets `additionalProperties: false` and handlers refuse unknown
parameters with the `accepted` list. Two structural rules follow from that: an
engine-owned parameter (`exit_code`) never reaches the model, and a repeatable parameter
reaches it as ONE array (`claims`).

For `riel_note`, `exit_code` is 0 once the NOTE was written — not that the gate passed.
On a gate note `passed` mirrors `gate_passed` and `gate_exit_code` is the engine-captured
command result; non-gate notes (`core`, `open`, `close`) answer `passed: true` on success.
The envelope also carries `note_ok`, `evidence_ids`, `revision`, `done`, `claims`, `gates`,
`current_phase`, `next`, `dirty_since_evidence`, `scope_violations`, `stuck_gates`, `open`,
a human `stdout` line and engine `stderr` only — never `todos`. `riel_run status` and
`list` pass `--no-todos` and likewise never include `todos`.

## The model

- **Riel explains and validates; it never authors.** `project new`, `shape new` and
  `run new` PRINT their skeletons — the editor is the writing path. `run new` renders the
  run template (no template-name option). A project system, an MCP server, an API or a
  copy-paste writes the bytes; `validate` decides whether they are well formed. There is
  no fetch: transport is the producer's business, and the Markdown is the contract.
- **An unfilled skeleton is refused.** `run validate`/`activate` and `shape validate`
  reject any `{{placeholder}}` left in the artifact and name every field still to author.
  Placeholders inside HTML comments are documentation and do not count.
- **One shaping = one question and one answer.** Marker
  `<!-- riel-shaping/v3 id:shp_xxxxxxxx -->`. The uid is the identity (it survives a
  rename), the slug the location, the sha256 the revision. Seven sections in order:
  `Question` (ONE line, ONE `?`) · `Answer` (ONE line, no `?`, with `— supported by F#`
  or `— decided by: owner`) · `Findings` (`### F#` dossiers with body, source and an
  optional `#### Diagram`) · `Facts` · `Not wanted` (what we do NOT want, with the
  reason) · `What we want` (We need · Claim seeds · Scope) · `Open` LAST (the residue,
  each item with its cheapest settling test). The Basis freezes heading + source +
  confidence, never the body. `shape validate`, `run validate` (its bound shaping),
  `activate`, `rebase` and `project validate/status` verify `— source:` references
  against the worktree (`repo@<rev>` and alias `repository@`, local `path:lines#symbol`;
  a concrete rev is read with `git show`, `HEAD` or none from the worktree; a symbol
  outside the cited lines is a WARN, exit 0). `run status`/`list`/`note` do not revalidate
  sources.
- **The frame precedes the execution.** The Definition runs Objective · Context ·
  Deliverable · Constraints · DO NOT · Phases: the target and the boundary are
  declared before the how. `Objective` is the result in one sentence; `Deliverable`
  is the concrete artifacts (paths, files) a reviewer can point at.
- **Phases are sections.** `## Phases` carries the general DAG in its preamble (mermaid
  between phases, an arrow list `- F1 → F2`, or the authored heading order), then one
  `### F#: <title>` per phase with its steps and its OWN `#### Claims`, `#### Gates` and
  `#### Deliverable`. Membership is STRUCTURAL: no `— phase:` suffix, no run-global gate.
  Steps number PER PHASE (`F1S1`, `F1S2`…), so inserting a step never renumbers another
  phase's anchors and `§F1#2` is stable. `Constraints` and `DO NOT` are global — one run
  is one shaping is one PR.
- **A run normally executes one shaping.** The Definition declares it under `### Shaping`
  (path or uid). `run validate` and `activate` validate that shaping and its sources;
  `activate` resolves every `shaping:F#` anchor against it, freezes the cited findings
  into `### Basis`, and records path + uid + sha256 in Metadata. Editing the bound
  shaping marks the run stale (exit 3) and asks for `rebase`; editing a sibling shaping
  does not. The engine allows a run with NO shaping (`shaping_sha256: none`) only when no
  claim anchors `shaping:F#`.
- **A project orders shapings.** `.riel/project.md` with `## Objective` and `## Graph`
  (`S#` nodes that are shapings; a linear list or a branching mermaid flowchart).
  `project status` DERIVES progress: a node is done when a contract bound to that
  shaping is done. It writes no state and has no gates of its own.
- **Executed in place.** A contract is authored at `.riel/runs/<slug>.md` and stays
  there — no live file, no archive move, never pruned. SEVERAL may be active at once;
  `run=<slug>` selects one and is required when several match. `run list` enumerates them
  all (`run` is an optional filter there). For real parallel tracks prefer separate
  `git worktree`s: one `.riel/` and isolated build tree per track; contracts in one
  worktree share compilation, git status, scope baselines and the state lock.
- **`riel_note` runs frozen gates.** Gates declare their frozen command (`— cmd: <cmd>`
  or backticks); `riel_note(gates: ["G1"], covering: "<scope>", claims: ["P1"])` executes
  it automatically when `command` is omitted and refuses a different `command`; gates
  without a frozen command require `command`. The ENGINE captures the real exit code and
  exposes `gate_exit_code` / `gate_passed`, prints failure tails (full logs under
  `.riel/logs/<E#>.log`), flags consecutive failures (`STUCK WARNING` at 3+; `partial`
  does not count in the streak), and applies a timeout (per-call `timeout` → live
  `gate_timeout` setting, default 120 s → `RIEL_NOTE_TIMEOUT`; timeout kills the process
  group and records exit 124). The command runs OUTSIDE `.run.lock`; the lock is taken
  only for the brief evidence write, which refuses if the contract changed while the gate
  ran. `partial: true` records intermediate evidence without closing gates or claims;
  subjective `confidence` and caller-supplied exit codes do not exist.
- **Tree and scope are content-based.** `tree_sha` is a pure hash of worktree content
  (tracked + untracked non-ignored, excluding `.riel/`), NOT of `HEAD`: committing passed
  content never sets `dirty_since_evidence`. At `activate`, the engine writes a runtime
  `## Scope` section at the end of the file (after `## Evidence`) holding `baseline_b64`,
  the zlib+base64 JSON of `{path: blob_sha1}`; it is below `## Metadata`, outside the
  hashed Definition, refreshed only by `activate`/`rebase` and preserved unchanged by
  `note`. `scope_violations` is `delta(baseline, current)` filtered by `allow:`/`deny:`
  globs: pre-existing dirty files nobody touched are clean, committing an out-of-scope
  file does not launder it, reverting it to baseline content (or deleting a new untracked
  violator) clears the violation, and `rebase` sets a fresh baseline while reopening all
  gates and claims. Active runs without `## Scope` fall back to `git status` paths.
  Never edit or delete `## Scope` by hand.
- **`run status`** answers ONE JSON object with the run's state, including `ready_phases`
  (real DAG derivation), `dirty_since_evidence`, `scope_violations`, `stuck_gates`, a
  compact `focus` card, and the bound shaping (`path`, `id`, `sha256`).
- **`riel_clean`** removes EVERYTHING inside `.riel/` (run, project, shapings, runs,
  backups, any other file); only the lock and `archive/` stay. Archiving is opt-in:
  `archive=true` copies the tree into `.riel/archive/<ts>/`, verifies every sha256
  BEFORE removing anything, and that copy survives the wipe. Without it there is no
  way back — `.riel/` is gitignored.
- **No old versions.** Only `riel-shaping/v3` is read; a v1/v2 shaping is refused, not
  converted, and a loose `.riel/shaping.md` is not read at all. A run without
  `definition_sha256` is stale. Upgrading means re-authoring, not migrating.

## The prose ships here, behind one door, by sections

`guide/` holds the topics the index lists: `project`, `run`, `shaping`, `delegate`,
`tools`. With no argument `riel_guide()` returns the index; with `topic` it returns that
guide's **section outline**; with `section` just that slice (exact heading > prefix >
substring); with `full=true` the whole body. The text rides in `stdout` only.

The `riel` prompt section (`section.py`) is **static** — Hermes freezes prompt sections
once per session, so it publishes only the door (HEAD, the live topic list from
`guide/`, and the tool line, including that the tools are deferred and reached with
`tool_search "riel"`) plus the optional `harness_note`. It carries no worktree state,
no Core and no pending counts; read those with `riel_run(verb="status")`. **No skill is
registered**: a plugin skill never enters `<available_skills>`, so registering one would
create two doors and two ways for the prose to fall out of sync.

## Install (user)

```bash
hermes plugins install "git@github.com:alvarolizama/riel.git#hermes_plugin/riel" --enable
hermes plugins update riel
```

The installer clones the repo and **moves only this subdirectory** to
`$HERMES_HOME/plugins/riel` — the checkout does not survive. That is why the package is
self-contained: `guide/`, `engine/` and `templates/` travel inside and **are the source**.
There is no copy and no build step. Edit them here; `tests/test_plugin_vendor.py`
verifies that no duplicate tree reappears and that manifest, README and engine all say
`5.1.0`.

## Install (development)

```bash
HERMES_HOME=~/.hermes/profiles/coder hermes plugins install \
  "file://$(pwd)#hermes_plugin/riel" --enable
```

Plugins are **per profile** (`$HERMES_HOME/plugins/`) and an install is always a copy of
a commit: there is no symlink, not even in development.

## How the worktree resolves

Each call resolves the root in this order, and never returns the empty string:

1. the tool's explicit `worktree` argument,
2. the session's recorded terminal cwd (looked up by `task_id`, then `session_id`,
   then `session_key` — filled when a `cd` happened in a terminal session),
3. `TERMINAL_CWD` when it is a non-empty string,
4. the process cwd (`os.getcwd()`).

Because the fallback can be the gateway process cwd or an unrelated workspace directory,
pass an absolute `worktree` when targeting a specific checkout — and always before
destructive calls such as `riel_clean`.

The engine then runs **in the same process** via
`run_verb(argv, worktree=…, out=…, err=…)`: explicit text sinks per call (never a global
redirect), no shared chdir between concurrent sessions. Only when the engine cannot load
in that interpreter does it fall back to a subprocess with `--worktree <worktree>` — and
a failed load does not poison the loader: the next call retries it.

## Desktop half — a chip in the status bar

`desktop/plugin.js` registers one chip in `statusBar.right`, and it is the only one:

- **It exists only when there is a run**: an active or draft `.riel/runs/<slug>.md` in the
  focused worktree. With no run, the status bar shows nothing.
- **At rest**: `Riel` — the run exists; one click opens a modal with the run rendered
  (Streamdown draws the sections and the mermaid graph).
- **During a turn**: `Riel ● <tool>` — the dot pulses in the accent colour and names the
  live tool of the focused chat (e.g. `Riel ● riel_note`).

Detailed run state does not live in the bar: the model re-reads it with `riel_run status`
and the gate enforces it. The two facts arrive by different paths:

| Fact | Path |
|---|---|
| Run | `host.state.cwd` / `session.info` → `GET /api/plugins/riel/run?worktree=<cwd>` (on open, on focus change, and immediately when a tool completes) |
| Execution | `host.onEvent('tool.start' \| 'tool.complete')` — the gateway tap — plus `host.state.busy` for the turn in flight |

Routes under `/api/plugins/riel/`: `GET /health`; `GET /run?worktree=<cwd>` returns the
listing `{present, worktree, contracts, active, pending, total}`, and adding `&slug=<slug>`
returns one contract `{present, worktree, slug, markdown, status}` (verbatim markdown,
bounded, symlink-resolved, plus the `run status` JSON); `GET`/`POST /settings` read and
validate the switch surface; `GET /session_cwd?session_id=…` returns the focused session's
stored worktree. The old routes (`/ledger`, `/contract`) no longer exist, and `/health`
does not leak the gateway's cwd. Every route is a sync `def`: FastAPI runs them in its
threadpool, so a bounded engine call never blocks the event loop. The chip polls
`run list --no-todos` directly (no TodoStore side effect).

The switches remain available as ⌘K commands: `Riel: turn the gate on/off` and
`… the prompt block`. Settings live under `plugins.entries.riel.settings`: `gate`,
`tools`, `context`, `gate_attempts`, `gate_timeout`, `sync_todos`, `harness_note`.

## The gate (`pre_verify`)

While an ACTIVE, non-done contract exists in the edited worktree, the turn does not
close with claims or gates pending: the plugin reads `run list --no-todos` ONCE
(in-process through `tools._engine_call`, with the subprocess fallback only if the engine
cannot load) and returns `{"action": "continue", …}`. The nudge is non-destructive: it
asks to attribute scope changes before reverting anyone's work, and warns that `rebase`
reopens ALL gates and claims.

| Limit | How |
|---|---|
| Opt-in per worktree | no `.riel/runs/<slug>.md` above the edited files → no nudge; an old state file alone does NOT enable the gate |
| Active, non-done only | drafts and `done` runs never add pending counts or nudge; `.riel/` paths are ignored, and a turn that only edited `.riel/` returns `None` |
| Waiting for the owner | an active run with an `Open` `Q#` still `"open"` is waiting for the owner's answer and is not nudged |
| Isolated failures | a broken contract lands in `broken_slugs` and does not silence other active runs; `facts.error` is only for a failed global read |
| Session cwd fallback | only when the turn had no edited paths outside `.riel/`; edits elsewhere never fall back to pester about an unrelated run |
| One nudge per turn | `gate_attempts` (int, 0–10, default 1); Hermes also caps at `agent.max_verify_nudges` (3) |
| Never blocks | any failure (no run, no engine, unreadable state) returns `None` and the turn closes |
| Switchable | `plugins.entries.riel.settings.gate: false` (read live each turn) |
| Timeout and todos | `gate_timeout` (default 120 s, live) and `sync_todos` (default true) are read per call; TodoStore sync happens only after mutations and never writes warnings to stderr |

## Verification

```bash
make test          # includes tests/test_plugin_*.py (package + handlers + chip)
make lint          # byte-compile engine, package, scripts and tests
make validate      # dense-register + graph + mmdc over README, specs, guides, templates
hermes plugins validate hermes_plugin/riel   # the same discovery/registration Hermes uses
```
