---
topic: shaping
trigger: "Use when research must precede execution: .riel/shapings/slug.json holds one question and its sourced answer, and a run may bind one shaping."
version: 6.0.0
---
# shaping — One question, one sourced answer

A shaping is optional research that settles one question before a run commits to execution. The engine writes its canonical JSON and a generated Markdown view; you create and validate it with `riel_shape`.

## When to shape

A shaping is optional research that settles one question before you commit to a run. It lives at `.riel/shapings/slug.json` with a generated `.md` view, and answers a question with sourced findings, rejected options, decisions and open items. Use it when there is real research to do — code to read, a tradeoff to record, facts another session should not have to rediscover. Skip it when the brief is already clear: a small task goes from the brief straight to `riel_run(verb="create")` with no shaping, no templates and no mandatory validation stops.

One shaping answers one question and supports one run. Several shapings coexist; a run binds at most one. If the decision is already settled and you only need to build, create the run directly. If two questions need answering, create two shapings.

## Creating a shaping in one call

`riel_shape(verb="create", slug="checkout-tenant", spec={...})` validates fields and sources, writes `.riel/shapings/slug.json`, and regenerates the `.md` view in the same pass. No skeleton rendering or manual file authoring is needed. `question` and `answer` are required non-empty strings; everything else is optional.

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

`update` takes `slug` and a partial `spec` and keeps `id` and `created_at`. `validate`, `status` and `list` answer validation or summaries. A repeated slug is refused unless you pass `force: true`, which overwrites while preserving the existing `id`. The package ships a full reference as `templates/shaping.spec.json`.

## Fields and validation rules

A shaping has `id` (an engine-assigned identifier starting with `shp_`), `slug`, `question`, `answer`, `decided_by`, `findings`, `not_wanted`, `decisions`, `open`, `created_at` and `updated_at`. `question` and `answer` must be non-empty strings. At least one finding is required unless `decided_by` is non-empty; a shaping must show evidence or an explicit owner decision. Text fields must not contain unfilled double-brace placeholders.

`findings` accepts plain strings (stored as objects with auto id, title, empty body and empty source) or objects with `id`, `title`, `body` and `source`. `id` is auto-assigned `F1..Fn` when omitted and must be unique; `title` or `body` must be non-empty. `decided_by` is free text such as `"owner"` or a role. `not_wanted`, `decisions` and `open` are lists of strings; objects passed there are normalized to readable strings.

Validation returns `valid`, `issues` and `warnings`. `create` refuses to write a shaping whose structure or sources fail. `update` also validates by default; pass `allow_invalid: true` to save work-in-progress research that does not yet pass. `shape validate` is the explicit verifier and never writes.

## Source formats

A finding's `source` is optional and is verified when it looks like a file reference. The file form is `[repo@rev:|repository@rev:]path[:L1[-L2]][#symbol]`, where `repository@` is an alias of `repo@`. Absolute paths and paths escaping the worktree are rejected. When `rev` is present and is not `HEAD`, the engine reads the file at that commit with `git show rev:path` (five-second timeout), so a cited commit is immutable even if the worktree moves; a missing file at that commit is an issue. `HEAD` or no revision reads the file from the worktree. Line ranges are optional, and symbols are matched at word boundaries (`run` never matches `run_verb`).

A missing or unreadable file, a line range outside the file, or a missing symbol is an issue and fails validation. A symbol that exists in the file but outside the cited lines is a warning only: `valid` stays true. Prefixed non-file sources are accepted without file checks: `http://`, `https://`, `cmd:`, `owner:`, `decision:` and `note:`. Free text such as `"benchmark: p50 4ms"` or `"PocketBase docs"` is treated as non-file and left alone; a value is verified as a file only if it starts with `repo@` or `repository@`, has the `path:digits` form, exists as a file in the worktree, or contains `/` without spaces and without a non-file prefix.

## Which verbs verify sources

Source checking happens where validation is asked for, and not on hot read paths. `riel_shape(verb="validate")` is the explicit verifier. `riel_shape(verb="create")` and `riel_shape(verb="update")` validate sources before writing and refuse broken references (except `update` with `allow_invalid: true`). `riel_shape(verb="status")` reports `valid`, `issues` and `warnings` for the stored shaping.

`riel_run(verb="validate")` with a stored `slug` validates that run and its linked shaping, including the shaping's sources; with a `spec` it validates the spec and only requires that a referenced shaping slug exists. `riel_run(verb="create")` and `riel_run(verb="update")` resolve the shaping slug given in `spec.shaping` and fail if it does not exist, but they do not run source queries. `riel_run(verb="status")` and `list` never validate sources. `riel_project(verb="validate")` checks the project graph and that each named shaping exists.

Run `riel_shape(verb="validate", slug="slug")` before linking a new or edited shaping when you want a source veto; `create` already gives you one on the way in.

## Linking a shaping to a run

A run binds a shaping by passing its slug: `spec.shaping: "checkout-tenant"` in `riel_run(verb="create")`, or the object `{"slug": "checkout-tenant"}` in `spec` and through `update`. The slug must exist in `.riel/shapings/`. The run stores `shaping` with `id` and `slug` plus a hash of the canonical shaping JSON. The shaping stays editable research; the run's own definition and evidence are what execution measures.

When the linked shaping changes, the run reports `shaping_changed: true` in status and `update` refreshes the recorded hash. That flag is informational: it never blocks `done`, never invalidates gate evidence and never forces a plan rewrite. If the change affects what the run must prove, edit the run's phases, claims or gates with `riel_run(verb="update")`; otherwise keep going.

A shaping is optional. Run without one when the brief is unambiguous; the run's `shaping` field stays null and status reports `shaping_changed: false`.
