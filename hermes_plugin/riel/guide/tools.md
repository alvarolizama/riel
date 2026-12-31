---
topic: tools
trigger: "Use for Riel's seven-tool surface: guide, project, shape, run, note, clean and check, all operating explicitly on the session worktree."
version: 3.3.0
---
# tools — Seven doors, one worktree

The public interface is typed tools, not command construction. Every operation
runs against an explicit session worktree with per-call output sinks (never a
process-global redirect). Every schema sets `additionalProperties: false`, and
handlers refuse unknown parameters with an envelope naming `accepted`.

## Surface

Riel exposes seven typed tools over one engine; no tool takes argv.

| Tool | Operations |
|---|---|
| `riel_guide` | prose index, topic outline, one section or full body |
| `riel_project` | project `new`, `validate`, `status` |
| `riel_shape` | shaping `new`, `validate` |
| `riel_run` | `new`, `validate`, `activate`, `rebase`, `status`, `list`, `slice` |
| `riel_note` | run gates and write State/Scope/Evidence via the engine |
| `riel_clean` | remove everything inside `.riel/`; `archive=true` keeps a verified copy |
| `riel_check` | dense-register and graph digest; optional Mermaid parsing |

`run new`, `shape new` and `project new` render their template to stdout and
write nothing (`params` fills placeholders; `run new` has no template-name
option). Writing and activation stay distinct. `riel_run` takes `run` as a
selector on validate/activate/rebase/status/slice (optional when one contract
matches) and as an optional filter on `list`; `status` and `list` through the
tool pass `--no-todos`, so their envelope never carries `todos`. `slice` needs
an active contract and `phase`. `riel_guide` returns text in `stdout` only —
there is no duplicate `content` field: with no `topic` it lists topics; with
`topic` it returns the `##` section outline (sizes and first lines); `section`
matches exact heading > prefix > substring, case-insensitive; `full=true`
returns the body.

## Evidence call

Gate recording names references, not status prose. Tool parameters:
`gates` (array of `G#`), `covering` (required), `claims` (optional array of
`P#` — pass only claims that command truly exercises; a gate with no claims
passes but covers none), `command` (only when the gate has no frozen command),
`partial` (bool), `timeout` (int seconds), and `run` when several active
contracts exist. A frozen gate (`— cmd: ...` or backticks in `#### Gates`) runs
automatically when `command` is omitted; passing a different command is
refused (edit the Definition and `rebase` to change it). There is no `revision`
parameter: `note` stamps the current revision and refuses a stale contract
(exit 3). Exit codes cannot be supplied by the model.

Example gate call:

```json
{
  "gates": ["G1"],
  "claims": ["P1"],
  "covering": "parser unit tests",
  "run": "storage"
}
```

The command executes OUTSIDE `.run.lock`: a slow gate never blocks notes on
another contract. When it finishes, the engine re-reads the contract and
refuses with "contract changed while gate was running — re-run the gate" if the
revision or hashes moved, writing nothing.

## Partial, timeout and Core

Verification is objective: evidence passes iff `exit_code == 0` and not
`partial`. `partial=true` records intermediate evidence (`partial:true`)
without passing the gate or covering claims, and does not count in failure
streaks. Timeout defaults to 120 s: per-call `timeout` → `gate_timeout` setting
editable live with `/riel timeout N` (no gateway restart) → `RIEL_NOTE_TIMEOUT`
env read by the engine → 120 s. A timed-out command has its whole process group
killed and records `gate_exit_code` 124. At 3+ consecutive complete failures on
the same gate in the current revision, `stuck_gates` populates and
`STUCK WARNING` is printed. Full large or failing output lands in
`.riel/logs/<E#>.log`; failure tails up to 3,000 chars are printed.

`core` takes one `name — fact` string (`—`, `–`, `--`, ` - ` and `:` normalize
to ` — `), at most 2 per run (1-based `core_slot` replaces or appends).
`open` needs `settled_by`; `close` (number N of `Q<N>`) needs `evidence` (number
N of `E<N>`) that exists, belongs to the current revision and PASSED. One note
= one kind: gates, `core`, `open`/`settled_by`, or `close`/`evidence` — never
mixed. Removed forever: `confidence`, `goal`, `next`, `phase` as note fields,
`template` on `run new`, `scope` on `clean`.

## Envelope and scope

Every response, errors included, speaks
`{tool, worktree, exit_code, passed, stdout, stderr}` plus `verb` where the tool
has one and tool-specific keys. `tool` is provenance, not an argument.

For `riel_note` the envelope distinguishes writing from passing: top-level
`exit_code` is 0 once the note was written; for a gate note `passed` mirrors
`gate_passed` (`gate_exit_code` is the command's real exit); for `core`/`open`/
`close` notes `passed` is true on success. Extra fields: `note_ok`,
`evidence_ids` (created `E#`), `revision`, `done`, `claims`, `gates`,
`current_phase`, `next`, `dirty_since_evidence`, `scope_violations`,
`stuck_gates`, `open`; `stdout` carries the human `noted …` line and `stderr`
only engine errors (never TodoStore warnings). It contains no `todos`.

`worktree` resolution when omitted: an explicit `worktree` argument → the
session's recorded terminal cwd (looked up by `task_id`, then `session_id`,
then `session_key`) → `TERMINAL_CWD` → the process cwd. It never returns an
empty string. Pass an absolute `worktree` when working in a specific checkout
or before destructive calls such as `riel_clean`, since in an ambiguous context
the fallback can be the gateway process cwd or another workspace directory.

`clean` removes EVERY entry inside `.riel/` except `.run.lock` and `archive/`
(contracts, project, shapings, logs, backups, anything else). Archiving is
opt-in: `archive=true` (CLI `--archive`) copies the tree into
`.riel/archive/<ts>/`, verifies every sha256 BEFORE removing anything, and that
copy survives the wipe. Without it removal is not recoverable (`.riel/` is
gitignored). When only the lock/archive remain it answers `nothing to clean`.

Settings are read live: `gate`, `tools`, `context`, `harness_note`,
`gate_attempts` (default 1, 0–10), `gate_timeout` (default 120 s), and
`sync_todos` (default true). TodoStore synchronization happens only after
mutating verbs (`note`, `activate`/`rebase`, `clean`), respects `sync_todos`,
replaces only that contract's `riel-<slug>-` rows and leaves other rows alone;
when no store is reachable it writes no warning to stderr.

## Verification

`riel_check(file=…)` runs the dense-register and graph-digest half on the file
that will ship — it does not replace `run validate` and is not gate evidence; it
never touches a `.riel/` contract (source validation belongs to `shape
validate` / `run validate`). `mermaid=true` adds mmdc parsing when installed.

A draft validates structurally; only an activated, revision-bound run records
Evidence. Edits to worktree content outside `.riel/` after the last passing
evidence set `dirty_since_evidence: true` and block `done` until re-verified
(a `git commit` of the same content does not). `allow:` / `deny:` globs are
diffed against the run's fixed Scope baseline (see the run guide): commit does
not launder a violation, reverting to baseline clears it, `rebase` refreshes
baseline and reopens all gates. `pre_verify` catches `stale`,
`dirty_since_evidence`, `scope_violations` and pending work. Read status
(including `ready_phases` and `focus`) from `run`, not the todo UI: the latter
is a projection.
