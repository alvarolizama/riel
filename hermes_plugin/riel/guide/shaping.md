---
topic: shaping
trigger: "Use when research must precede execution: .riel/shapings/<slug>.md asks ONE question and answers it with sourced findings, and a run binds exactly one shaping."
version: 3.2.0
---
# shaping — One question, one answer

A shaping is a separate editable research artifact at `.riel/shapings/<slug>.md`.
It asks ONE question and answers it. It is not a Definition, contains no
execution cursor and never records task progress. A task whose decision is
already settled skips it. Several shapings coexist; a run normally binds exactly
one of them (the engine's one exception is under `Handoff`).

## Format

`riel-shaping/v3`: the title `# Shaping: <name>`, the marker carrying its uid
`<!-- riel-shaping/v3 id:shp_xxxxxxxx -->` before any `##`, then seven sections
in this fixed order: `Question`, `Answer`, `Findings`, `Facts`, `Not wanted`,
`What we want`, `Open`. Open goes last because it is the residue — what remains
after the answer, the evidence and the commission.

The uid is the shaping's identity: it survives a rename, and a run binds by
uid + path + sha256. `shape new` mints a fresh uid when rendering the skeleton;
a project system may supply its own with `params=["id=shp_…"]`. Two files
sharing one uid are refused: an id identifies one question.

## Authoring guard

`shape validate` REFUSES a shaping that still carries `{{placeholder}}` text
(the template's names include `{{question}}`, `{{answer}}`, `{{source_ref}}`,
`{{confidence}}`) and names every field left to author. Placeholders inside
HTML comments are documentation and do not count. A skeleton is not research:
fill it, or no run can bind to it. Frontmatter is not part of a shaping; use
the marker line.

## Question and Answer

`## Question` is ONE line with ONE question mark. Two questions are two
shapings — one run delivers one PR. `## Answer` is ONE line, no `?`, and must
cite its backing: `— supported by F1` (a finding that exists) or
`— decided by: owner`. An answer with neither is an opinion and fails
validation. Whether the answer truly addresses the question is a review
judgment, not something a validator decides. The Answer is the resolution, not
the deliverable — what must be built goes in `## What we want`.

## Findings and sources

Each finding is a `### F#` dossier: the heading is the citable claim on ONE
line, the body is its support, and `— source: …, confidence …` names the
evidence (`confidence` is free text such as `high`, `med`, `low`). A finding may
carry its own `#### Diagram`. The frozen Basis copies heading, source and
confidence — never the body or diagram. Facts derive constraints and never
create competing `F#` ids; HTML comments are documentation, never findings.
Clause separators accept ` — `, ` -- ` and ` – `.

Source formats verified against the worktree:

- `repo@<rev>:<path>:<lines>#<symbol>` — `repository@` is an alias (both verify).
  A concrete `<rev>` (not `HEAD`, e.g. a commit sha) is read with
  `git show <rev>:<path>`, immutable even if the worktree changes; `HEAD` or no
  rev reads the current worktree. Line range is optional.
- local `<path>:<line>[-<line>][#<symbol>]` — worktree-relative, reads the
  worktree; paths escaping the worktree fail.
- non-file sources are accepted without file checks: URLs (`http:`, `https:`,
  `ftp:`, anything containing `://`) and prefixes `cmd:`, `command:`,
  `benchmark:`, `bench:`, `url:`, `issue:`, `pr:`, `note:`, `env:`, `doc:`,
  `docs:`, `spec:`, `rfc:`, `test:`, `log:`, `mailto:`.

A missing file, worktree escape, out-of-range line or missing `#symbol` (matched
at word boundaries: `run` does not match `run_verb`) is an ERROR. A symbol found
in the file but outside the cited line window is a WARN (exit 0). A finding
without any `— source:` is an error.

## What gets verified where

Which verbs check the sources depends on the verb:

| Verb | Verifies `— source:` |
|---|---|
| `shape validate [PATH]` | yes |
| `run validate` (its bound shaping) | yes, since 5.1.0 |
| `run activate` / `run rebase` | yes |
| `project validate` / `project status` | yes (every node's shaping; invalid shaping fails the command) |
| `run status` / `run list` / `note` | no — hot paths only resolve the bound shaping by index |

Pin repository evidence to the observed commit; before activation, re-read the
reference against current HEAD. A passed benchmark with command and output
belongs here; an assertion about future implementation belongs in the Contract's
Claims.

## Not wanted, and what stays open

`## Not wanted` records kept, discarded and deferred options with reasons
(`- A1: … — verdict: kept | discarded: <why> | deferred: <why>`). Only the
surviving rationale reaches the Contract's `### Why`; rejected options stay
here so the next session does not re-litigate them. `## Open` is the residue:
each item names the cheapest test that settles it on the SAME line
(`— settled by:`). The handoff must resolve it, transfer it to the Contract's
Open with `riel_note`, or put it out of scope — the engine does not transfer it
automatically.

## Handoff into the Contract

`## Answer` feeds the Objective's rationale (`### Why`); `## What we want`
supplies `We need` (seeds Objective), `Claim seeds` (become `P#`) and `Scope`
(becomes Constraints and DO NOT). Authoring the exact Definition stays
deliberate: no generator invents nodes, paths or gates from prose.

The run declares its shaping under `## Context`:

    ### Shaping
    - shaping: .riel/shapings/storage.md

A uid (`- shaping: shp_xxxxxxxx`) works too. At activation Riel validates that
shaping (including sources), resolves every `shaping:F#` anchor against it,
copies the referenced findings into the frozen `### Basis`, and records path,
uid and sha256 in Metadata. Delegated slices receive those frozen findings.

**Exception — a run with no shaping.** The engine allows activating a run with
no `### Shaping` — `shaping_sha256: none` — ONLY when no claim anchors
`shaping:F#`. If a claim anchors `shaping:F#` and no shaping is bound,
activation refuses. A node of a project still needs a shaping, because project
nodes are shapings.

Editing the bound shaping marks the run stale (exit 3) and requires `rebase`,
which REOPENS ALL gates and claims. Editing a sibling shaping does not — it is
another track's evidence.

## Authoring outside Riel

Riel explains the format and validates it; it never authors a shaping.
`riel_shape(verb="new")` RENDERS the skeleton to stdout. The writing path is an
editor, a project system, an MCP server, an API or a copy-paste: render/copy
the skeleton (keep the marker and uid), write `.riel/shapings/<slug>.md` in the
target worktree, `riel_shape(verb="validate", file=…)`, declare it in the run.

## No legacy support

Only `riel-shaping/v3` is read. A v1 or v2 shaping is refused, not converted;
there is no converter and no migration path. A loose `.riel/shaping.md` is not
read at all — shapings live in `.riel/shapings/`. Re-author the source in v3:
Answer, `Not wanted`, `What we want` and findings are authored decisions.
