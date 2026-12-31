---
topic: delegate
trigger: "Use when splitting a Riel contract across subagents: phase slice briefs with exact allowlists (Mode A) or a whole contract in its own git worktree (Mode B), with parent-side verification."
version: 6.1.0
---
# delegate — Splitting a contract across workers

The parent owns acceptance of proof. Children may edit code or run their own contract in a separate worktree, but a child's summary is never evidence.

## Two ways to delegate

Use one mode per wave and never mix them. Mode A (the default) keeps the contract, its `.riel/` state and `riel_note` in the parent: the child edits files from a phase slice brief and the parent records evidence. Mode B gives a whole contract to a child in its own `git worktree` with its own `.riel/`, so the child can create, run and note; the parent verifies evidence and code seams afterwards. In both modes the parent is the only party that accepts proof: a child's summary is a claim, never evidence.

## Mode A: phase slice brief

Generate a slice with `riel_run(verb="slice", slug="slug", phase="F1")`. It returns a JSON `slice` object with the run's global fields (`slug`, `title`, `objective`, `context`, `deliverable`, `constraints`, `do_not`, `scope`) and one phase (`id`, `title`, `steps`, `depends_on`, `claims`, `gates`). Run state is canonical JSON at `.riel/runs/<slug>.json` (no `.md` view is written in `.riel/runs/`), so the parent alone reads and updates it with `status`/`slice`/`update`. Write the brief to a file under `.riel/` or to an absolute scratch path outside the worktree, and give the child only that absolute path.

The brief must state: the absolute worktree path; the exact file allowlist (and the matching `scope.allow` and `deny` globs); the gates and `proves` claims that will measure the work; what is already implemented; pre-existing failing tests that are not the child's task; and a hard prohibition on calling any `riel_*` tool. The parent owns `.riel/`; a child calling `riel_note` would re-run gates or mutate state under the parent. Tell the child to stop and report when work exceeds the allowlist or needs a design decision.

## Mode A: parent verifies and records

When the child returns, the parent checks `git status --porcelain` and the untracked files against the allowlist before trusting anything. An unexpected untracked directory is a failed wave, not noise. Read the changed diff, confirm the claimed work is present, then run the gates yourself with `riel_note(gates=[...], slug="slug")` — omit `command` for frozen gates, let `proves` cover claims, and read `passed` from the envelope. Only the engine-captured exit code becomes evidence.

## Mode B: whole contract in its own worktree

Give the child its own `git worktree` checkout and have it create and drive the contract there, with its own `.riel/`. Pass the absolute `worktree` argument on every `riel_*` call, because the default resolver can point at the parent's directory or the gateway cwd. You can create the contract in the child worktree with `riel_run(verb="create", worktree="/absolute/child")` from the parent, or let the child create it, but only one owner writes `.riel/` at a time.

The parent verifies before merging: read `riel_run(verb="status", slug="slug", worktree="/absolute/child")` and confirm `done`, gate states and `evidence_ids`; inspect the evidence rows; then inspect the actual code seams (wiring, imports, call sites) with a revert-probe — revert the claimed change locally and confirm the expected test or gate fails, then restore it. Never accept the child's summary or its self-reported results as proof.

## Parallelism rules and change discipline

Only graph-independent work on disjoint files runs in parallel. Two children editing the same compilation module must be serialized or placed in separate worktrees; a shared wiring file (router, registry, entry point) has exactly one owner. Each worktree is its own isolation boundary for build tree, git status, scope baseline and `.riel/`.

While children are writing, do not change frozen gate commands or the shape of the contract they are working against. Changing a gate `cmd` through `riel_run(verb="update")` reopens only that gate (the response lists `reopened_gates`), so it is cheap in Riel, but a running child is still working from the old command and brief. Update the contract between waves, then re-slice if a phase changed.
