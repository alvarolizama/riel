---
topic: shaping
trigger: "Use when research must precede execution: .riel/shapings/<slug>.md holds one question and its sourced answer as editable Markdown, and a run may bind one shaping."
version: 6.1.0
---
# shaping — One question, one sourced answer

A shaping is optional research that settles one question before a run commits to execution. In Riel v6.1.0 it is a single plain, editable Markdown file at `.riel/shapings/<slug>.md`; there is no JSON copy. You can create it with `riel_shape` or author and edit the file by hand.

## When to shape

A shaping is optional research that settles one question before you commit to a run. It lives at `.riel/shapings/<slug>.md` and answers a question with sourced findings, rejected options, decisions and open items. Use it when there is real research to do — code to read, a tradeoff to record, facts another session should not have to rediscover. Skip it when the brief is already clear: a small task goes from the brief straight to `riel_run(verb="create")` with no shaping, no templates and no mandatory validation stops.

One shaping answers one question and supports one run. Several shapings coexist; a run binds at most one. If the decision is already settled and you only need to build, create the run directly. If two questions need answering, create two shapings.

## Creating a shaping in one call

`riel_shape(verb="create", slug="checkout-tenant", spec={...})` validates fields and sources and writes the clean Markdown file `.riel/shapings/<slug>.md`; its first line is an HTML comment carrying the `id`, `<!-- riel-shape id:shp_... -->`. `question` and `answer` are required non-empty strings; everything else is optional.

```json
{
  "verb": "create",
  "slug": "checkout-tenant",
  "spec": {
    "question": "How do tenants isolate in checkout?",
    "answer": "By the tenant_id column on orders, decided by the owner",
    "decided_by": "owner",
    "findings": [
      {"title": "orders already has tenant_id", "body": "Read in the schema.", "source": "owner: architecture brief"}
    ],
    "not_wanted": ["One database per tenant, high operational cost"],
    "decisions": ["Composite index on (tenant_id, inserted_at)"],
    "open": []
  }
}
```

`update` takes `slug` and a partial `spec`: it reads the current `.md` from disk (including any manual edits), merges the fields present in `spec` and rewrites the canonical `.md`, keeping the existing `id`. `validate`, `status` and `list` answer validation or summaries. A repeated slug is refused unless you pass `force: true`, which overwrites while preserving the existing `id`. The package ships a full JSON input reference as `templates/shaping.spec.json` (that is the `spec` argument, not the stored format).

## Editing the shaping file by hand

The file is the shaping: edit `.riel/shapings/<slug>.md` with `write_file` or `patch` whenever you prefer Markdown over the tool. The canonical file written by `riel_shape` looks like this:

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

The orders table has a tenant_id column since the first migration.

- source: lib/repo/orders.ex:12-40#list_orders

## Not wanted

- One database per tenant — high operational cost

## Decisions

- Composite index on (tenant_id, inserted_at)

## Open

- Backfill plan for historical rows
```

The parser is tolerant of hand edits: it finds headings `## Question`, `## Answer`, `## Findings`, `## Not wanted`, `## Decisions` and `## Open` case-insensitively and in any order. Inside `## Findings`, each `###` heading starts a finding (`### F1 — title`, `### F1: title` or just `### Title`); its normal paragraphs become `body`, and a `- source: ...` bullet (or a `source: ...` line) sets the source. Bullets `- ...` under Not wanted, Decisions and Open are plain list items. The slug is the file name stem, and a file written by hand without the HTML id comment gets a stable `id` derived from the slug.

## Fields and validation rules

A shaping has `id` (an engine-assigned `shp_` identifier), `slug`, `question`, `answer`, `decided_by`, `findings`, `not_wanted`, `decisions`, `open` and `path` (`.riel/shapings/<slug>.md`). `question` and `answer` must be non-empty strings, and at least one finding or a non-empty `decided_by` is required — a shaping must show evidence or an explicit owner decision. Text fields must not contain unfilled double-brace placeholders.

There are no line-format rules (no «one line with one `?`», no `— supported by F#`) and no fixed section order. `findings` accepts plain strings (stored as objects with auto id, title, empty body and empty source) or objects with `id`, `title`, `body` and `source`. `id` is auto-assigned `F1..Fn` when omitted and must be unique; `title` or `body` must be non-empty. `decided_by` is free text such as `"owner"` or a role. `not_wanted`, `decisions` and `open` are lists of strings; objects passed there are normalized to readable strings.

Validation returns `valid`, `issues` and `warnings`. `create` refuses to write a shaping whose structure or sources fail. `update` also validates by default; pass `allow_invalid: true` to save work-in-progress research that does not yet pass. `shape validate` is the explicit verifier and never writes.

## Source formats

A finding's `source` is optional and is verified when it looks like a file reference. The file form is `[repo@rev:|repository@rev:]path[:L1[-L2]][#symbol]`, where `repository@` is an alias of `repo@`. Absolute paths and paths escaping the worktree are rejected. When `rev` is present and is not `HEAD`, the engine reads the file at that commit with `git show rev:path` (five-second timeout), so a cited commit is immutable even if the worktree moves; a missing file at that commit is an issue. `HEAD` or no revision reads the file from the worktree. Line ranges are optional, and symbols are matched at word boundaries (`run` never matches `run_verb`).

A missing or unreadable file, a line range outside the file, or a missing symbol is an issue and fails validation. A symbol that exists in the file but outside the cited lines is a warning only: `valid` stays true. Prefixed non-file sources are accepted without file checks: `http://`, `https://`, `cmd:`, `owner:`, `decision:` and `note:`. Free text such as `"benchmark: p50 4ms"` or `"PocketBase docs"` is treated as non-file and left alone. In a hand-edited file a finding that only mentions `path:line` in its prose without `- source:` does not fail, because `source` is optional per finding.

## Which verbs verify sources

Source checking happens where validation is asked for, and not on hot read paths. `riel_shape(verb="validate")` is the explicit verifier, and `riel_shape(verb="status")` reads and parses `.riel/shapings/<slug>.md` live from disk on every call, so a manual edit is reflected immediately with its `valid`, `issues` and `warnings`. `riel_shape(verb="create")` and `riel_shape(verb="update")` validate sources before writing and refuse broken references (except `update` with `allow_invalid: true`).

`riel_run(verb="validate")` with a stored `slug` validates that run and its linked shaping in `.riel/shapings/`, including the shaping's sources; an external `.md` context file is only checked for existence. With a `spec` it validates the spec and only requires that a referenced shaping slug or context path exists. `riel_run(verb="create")` and `riel_run(verb="update")` resolve the shaping in `spec.shaping` and fail if it does not exist, but they do not run source queries. `riel_run(verb="status")` and `list` never validate sources. `riel_project(verb="validate")` checks the project graph and that each named shaping slug exists.

Run `riel_shape(verb="validate", slug="slug")` before linking a new or edited shaping when you want a source veto; `create` already gives you one on the way in.

## Linking a shaping to a run

A run binds a shaping through `spec.shaping` on `riel_run(verb="create")` or `update` (also accepted as the object `{"slug": "checkout-tenant"}`). It can be a slug — resolved to `.riel/shapings/<slug>.md`, which must exist — or an existing `.md` path relative to the worktree used as free context, for example `docs/decisiones-checkout.md`. A context file must end in `.md` and stay inside the worktree; the Riel shaping format and its source checks are not applied to it.

The run stores `shaping` with `slug`, `path` and `id` (`id` is null for an external context file) plus `shaping_sha`, the sha256 of the linked `.md` bytes. Because the shaping is context for the contract, the run's own definition and evidence are what execution measures.

When the linked file changes, `status` reports `shaping_changed: true`, and `update` refreshes the recorded hash. That flag is informational: it never invalidates gates, never reopens a `done` run and never forces a plan rewrite. If the change affects what the run must prove, edit the run's phases, claims or gates with `riel_run(verb="update")`; otherwise keep going.

A project node links runs whose `run["shaping"]["slug"]` equals the node's `shaping` slug. A shaping is optional: run without one when the brief is unambiguous; the run's `shaping` field stays null and status reports `shaping_changed: false`.
