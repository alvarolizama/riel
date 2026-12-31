# Spec 2 — Shaping format (riel-shape/v4)

A shaping is optional research preceding one run. It asks one question and answers it with sourced findings. In Riel 6.0.0 a shaping lives at `.riel/shapings/slug.json` with `format: "riel-shape/v4"`, with a generated human view at `.riel/shapings/slug.md`. Several shapings coexist; a run binds at most one by slug. Shaping never records execution progress, gates or evidence.

## Canonical JSON and generated view

```json
{
  "format": "riel-shape/v4",
  "id": "shp_1a2b3c4d",
  "slug": "checkout-tenant",
  "question": "How do tenants isolate in checkout?",
  "answer": "By the tenant_id column on orders, decided by the owner",
  "decided_by": "owner",
  "findings": [
    {"id": "F1", "title": "orders already has tenant_id", "body": "free text", "source": "lib/repo/orders.ex:12-40#list_orders"}
  ],
  "not_wanted": ["One database per tenant — high operational cost"],
  "decisions": ["Composite index on (tenant_id, inserted_at)"],
  "open": [],
  "created_at": 1735600000.0,
  "updated_at": 1735600000.0
}
```

The `id` is `shp_` plus a unique token minted on create. On `force: true` overwrite, the existing `id` is preserved so references by id do not break. The `.md` view is generated from the JSON on every write and starts with a comment saying it is generated and must not be edited by hand. The JSON is the truth.

## Fields and validation rules

- `question` and `answer`: required non-empty strings.
- `decided_by`: optional string, default `""`; free text such as `"owner"` or a role.
- `findings`: list; accepts plain strings (normalized to `{id: "F#", title: string, body: "", source: ""}`) or objects `{id?, title?, body?, source?}` with `title` or `body` non-empty. `id` auto-numbers `F1..Fn` when missing and must be unique.
- `not_wanted`, `decisions`, `open`: lists of strings; object entries are normalized to readable strings.
- A valid shaping has non-empty `question` and `answer`, at least one finding OR a non-empty `decided_by`, and no unfilled double-brace placeholders in text fields.
- `create` and `update` validate structure and sources and refuse to save an invalid shaping. `update` accepts `allow_invalid: true` for work-in-progress research. `validate` and `status` report `valid`, `issues` and `warnings`.

## Source formats and verification

A finding `source` is optional and is verified when it looks like a file reference. The file form is:

`[repo@rev:|repository@rev:]path[:L1[-L2]][#symbol]`

- `repository@` is an alias of `repo@`.
- Absolute paths and paths escaping the worktree (`realpath` outside the worktree) are rejected.
- When `rev` is present and is not `HEAD`, the file is read at that commit with `git show rev:path` (five-second timeout). A missing file at that commit is an issue; the content is immutable even if the worktree changes.
- `HEAD` or no revision reads the file from the worktree on disk.
- Line ranges are optional; a range outside `1..len(lines)` is an issue.
- `#symbol` is matched at word boundaries with `re.search(r"(?<![A-Za-z0-9_])" + re.escape(sym) + r"(?![A-Za-z0-9_])", text)`. A missing symbol is an issue; a symbol found in the file but outside the cited lines is a WARN only, leaving `valid: true`.

Non-file prefixes accepted without file checks: `http://`, `https://`, `cmd:`, `owner:`, `decision:`, `note:`. Free text such as `"benchmark: p50 4ms"` or `"PocketBase docs"` is not treated as a file. A value is checked as a file reference only when it starts with `repo@` or `repository@`, has the `path:digits` form, exists as a file in the worktree, or contains `/` without spaces and without a non-file prefix.

## Which actions verify sources

`shape create`, `shape update`, `shape validate` and `shape status` evaluate sources. `run validate` with a stored `slug` validates the linked shaping including its sources; `run validate` with a `spec` checks structure and that a named shaping exists only. `run create` and `run update` require the referenced shaping slug to exist but do not query sources. `run status`, `run list` and `note` never validate shaping sources. `project validate` checks graph structure and shaping existence.

Validation returns `{"ok": true, "valid": bool, "issues": [...], "warnings": [...]}`. `create` validates basic structure and sources before writing and returns `ok: false` listing issues if a source is broken, so false sources are never stored. Generated Markdown is never accepted as input; only JSON is read.

## Actions

- `create`: args `slug` optional, `spec` dict, `force` optional. Refuses a repeated slug unless `force: true`. Returns `shape`, `valid` and `warnings`.
- `update`: args `slug`, `spec` partial (keeps `id` and `created_at`), `allow_invalid` optional. Re-normalizes finding ids preserving explicit ones.
- `validate`: args `slug`; returns `valid`, `issues`, `warnings`.
- `status`: args `slug`; returns `shape`, `valid`, `issues`, `warnings`, `path`, `view`.
- `list`: returns `shapes` summaries with `slug`, `id`, `question`, `answer`, `decided_by`, `findings_count`, `open_count`, `updated_at`.

## Relationship to runs

A run binds a shaping with `spec.shaping = "slug"` (or `{"slug": "slug"}`) on create/update. The run stores `shaping: {"id": ..., "slug": ...}` and `shaping_sha` (a hash of the canonical shaping JSON). A changed shaping makes `status.shaping_changed` true and is refreshed by `run update`, but it never blocks `done`, never invalidates evidence and never forces a plan rewrite. Shaping is optional; a run without one has `shaping: null` and `shaping_changed: false`.

## No legacy support

Only `riel-shape/v4` JSON is read. Markdown shapings from v3 and earlier are refused and not converted; there is no migration path. Write a new shaping with `riel_shape(verb="create")` or author valid JSON directly.
