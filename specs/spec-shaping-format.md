# Spec 2 — Shaping format (editable Markdown, `riel-shape/v4` fields)

A shaping is optional research preceding one run. It asks one question and answers it with sourced findings. In Riel 6.1.0 a shaping lives in one plain, editable Markdown file at `.riel/shapings/slug.md`; there is no shaping `.json`. The logical content shape keeps the `riel-shape/v4` field set. Several shapings coexist; a run binds at most one by slug or binds an external `.md` context file. Shaping never records execution progress, gates or evidence.

## Canonical Markdown and round-trip

`shape create` / `shape update` write this canonical, clean file:

```markdown
<!-- riel-shape id:shp_1a2b3c4d -->
# Shaping: checkout-tenant

## Question

How do tenants isolate in checkout?

## Answer

By the tenant_id column on orders, decided by the owner.

- decided_by: owner

## Findings

### F1 — orders already carries tenant_id

free text

- source: lib/repo/orders.ex:12-40#list_orders

## Not wanted

- One database per tenant — high operational cost

## Decisions

- Composite index on (tenant_id, inserted_at)

## Open

- Backfill plan for historical rows
```

The `id` is `shp_` plus a unique token minted on create (`uuid4().hex[:8]`); on `force: true` overwrite and on `update` the existing `id` is preserved. The first HTML comment carries it. Round-trip is exact: `parse(render(shape))` preserves `id`, `slug`, `question`, `answer`, `decided_by`, `findings` (`id`, `title`, `body`, `source`), `not_wanted`, `decisions` and `open`.

The `- decided_by: ...` line is written only when `decided_by` is non-empty, after the Answer paragraph; the parser separates it from `answer`. Empty optional sections are omitted.

## Parser tolerant of hand edits

A human or agent may edit `.riel/shapings/slug.md` with `write_file`/`patch`. The parser:

- Finds sections by `^## <Name>` headings **case-insensitively and in any order**: `Question`, `Answer`, `Findings`, `Not wanted`, `Decisions`, `Open` (common Spanish/English aliases may be accepted; the English names above are exact). Leading/trailing blank lines are trimmed. HTML comments and the initial `# Shaping:` heading are ignored when building fields.
- Takes `slug` from the file name stem (`<slug>.md`), never from the H1.
- In `## Findings`, each `###` heading opens a finding: accepting `### F1 — title`, `### F1: title` and `### Title` without an id. The `id` comes from the `F<num>` prefix or auto-numbers `F1..Fn` sequentially. `title` is the text after the separator. Normal paragraphs in the block (not `- source:` and not another `- ` bullet) join with `\n` into `body`. A `- source: <x>` or `source: <x>` line sets `source` (first value wins for validation; render writes a single `- source:` when non-empty).
- Reads bullets `- ...` in `## Not wanted`, `## Decisions` and `## Open` as lists of strings.
- If a hand-written file has no `<!-- riel-shape id:... -->` comment, `parse` assigns a stable id derived from the slug: `"shp_" + sha256(slug)[:8]`.

## Fields and validation rules

The shaping dict carries `id`, `slug`, `question`, `answer`, `decided_by`, `findings`, `not_wanted`, `decisions`, `open` and `path` (`.riel/shapings/<slug>.md`). `created_at`/`updated_at` and the old `format` key are not part of the HTTP/tool payload.

- `question` and `answer`: required non-empty strings. There are no line-format rules (no «one line with one `?`», no `— supported by F#`) and no fixed section order.
- `decided_by`: optional string, default `""`; free text such as `"owner"` or a role.
- `findings`: list; accepts plain strings (normalized to `{id: "F#", title: string, body: "", source: ""}`) or objects `{id?, title?, body?, source?}` with `title` or `body` non-empty. `id` auto-numbers `F1..Fn` when missing and must be unique. `source` is optional per finding.
- `not_wanted`, `decisions`, `open`: lists of strings; object entries are normalized to readable strings.
- A valid shaping has non-empty `question` and `answer`, at least one finding OR a non-empty `decided_by`, and no unfilled double-brace placeholders in text fields.
- `create` and `update` validate structure and sources and refuse to save an invalid shaping. `update` accepts `allow_invalid: true` for work-in-progress research. `validate` and `status` report `valid`, `issues` and `warnings`.

## Source formats and verification

A finding `source` is optional and is verified when it looks like a file reference. Any `- source: ...` or `Source: ...` line inside `## Findings` is considered. In a hand-written file a finding that only mentions `path:line` in prose without a `- source:` line does not fail, because `source` is optional per finding. The file form is:

`[repo@rev:|repository@rev:]path[:L1[-L2]][#symbol]`

- `repository@` is an alias of `repo@`.
- Absolute paths and paths escaping the worktree (`realpath` outside the worktree) are rejected.
- When `rev` is present and is not `HEAD`, the file is read at that commit with `git show rev:path` (five-second timeout). A missing file at that commit is an issue; the content is immutable even if the worktree changes.
- `HEAD` or no revision reads the file from the worktree on disk.
- Line ranges are optional; a range outside `1..len(lines)` is an issue.
- `#symbol` is matched at word boundaries with `re.search(r"(?<![A-Za-z0-9_])" + re.escape(sym) + r"(?![A-Za-z0-9_])", text)`. A missing symbol is an issue; a symbol found in the file but outside the cited lines is a WARN only, leaving `valid: true`.

Non-file prefixes accepted without file checks: `http://`, `https://`, `cmd:`, `owner:`, `decision:`, `note:`. Free text such as `"benchmark: p50 4ms"` or `"PocketBase docs"` is not treated as a file. A value is checked as a file reference only when it starts with `repo@` or `repository@`, has the `path:digits` form, exists as a file in the worktree, or contains `/` without spaces and without a non-file prefix.

## Which actions verify sources

`shape validate` is the explicit verifier and never writes. `shape status` reads and parses `.riel/shapings/<slug>.md` live from disk on every call (so manual edits are reflected immediately) and reports `valid`, `issues` and `warnings`. `shape create` and `shape update` validate structure and sources before writing and refuse broken references (except `update` with `allow_invalid: true`). `run validate` with a stored `slug` validates the linked shaping when it lives in `.riel/shapings/`, including its sources; an external `.md` context file is not format-checked or source-checked, only checked for existence. `run create` and `run update` require the referenced shaping to exist but do not query sources. `run status`, `run list` and `note` never validate shaping sources. `project validate` checks graph structure and shaping existence.

Validation returns `{"ok": true, "valid": bool, "issues": [...], "warnings": [...]}`. Stored shapings are never parsed from JSON; leftover `.riel/shapings/<slug>.json` files from 6.0.0 are ignored by `shape list`/`status`/`create`.

## Actions

- `create`: args `slug` optional, `spec` dict (JSON input as in v6: `question`, `answer`, `decided_by`, `findings`, `not_wanted`, `decisions`, `open`), `force` optional. Refuses a repeated slug unless `force: true` (with `force: true` the previous `id` is kept). Writes only `.riel/shapings/<slug>.md` and returns `shape`, `valid` and `warnings`.
- `update`: args `slug`, `spec` partial, `allow_invalid` optional. Reads the current `.md` from disk (including manual edits), applies the fields present in `spec`, re-renders the canonical `.md` keeping `id` and re-normalizes finding ids preserving explicit ones.
- `validate`: args `slug`; reads the `.md` live and returns `valid`, `issues`, `warnings`.
- `status`: args `slug`; reads the `.md` live and returns `shape`, `valid`, `issues`, `warnings`, `path` (`.riel/shapings/<slug>.md`) and `markdown` (raw text of the file).
- `list`: lists `*.md` in `.riel/shapings/` and returns `shapes` summaries with `slug`, `id`, `question`, `answer`, `decided_by`, `findings_count`, `open_count` (parsed in memory without validating sources, to stay fast).

## Relationship to runs

A run binds a shaping with `spec.shaping = "slug"` (or `{"slug": "slug"}`) on create/update, resolved to `.riel/shapings/<slug>.md`. It may also name an existing relative `.md` file in the worktree as free context (for example `"docs/decisiones-checkout.md"`); that file must end in `.md`, stay inside the worktree and exist, and no Riel format or source validation is applied to it. The run stores `shaping: {"slug": ..., "path": ..., "id": ...}` (`id` null for an external context file) and `shaping_sha`, the sha256 of the linked `.md` bytes. A changed file makes `status.shaping_changed` true and is refreshed by `run update`, but it is informational only: it never blocks `done`, never invalidates evidence and never forces a plan rewrite. Shaping is optional; a run without one has `shaping: null` and `shaping_changed: false`. In a project, `node.shaping` matches `run["shaping"]["slug"]`.

## No legacy support

Only the editable Markdown shaping at `.riel/shapings/<slug>.md` is read. Markdown shapings from v3 and earlier and shaping `.json` files from 6.0.0 are refused/ignored and not converted; there is no migration path. Write a shaping with `riel_shape(verb="create")` or author the Markdown directly and run `riel_shape(verb="validate")`.
