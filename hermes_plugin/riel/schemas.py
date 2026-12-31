"""Tool schemas — what the LLM reads to decide when to call these tools.

Machinery only: every task tool delegates to the bundled v6 engine, which is
the sole writer of `.riel/` (runs and the project in canonical JSON; shapings
in editable Markdown). Descriptions state the contract the model needs, not how the engine is
implemented — the full prose lives in the package's guide, which `riel_guide`
serves.

The six schemas in `SCHEMAS` are the product surface, in plugin order:
`riel_guide`, `riel_project`, `riel_shape`, `riel_run`, `riel_note`,
`riel_clean`. Each closes its root parameters with `additionalProperties:
false`; `spec` stays an open object because its shape belongs to the engine
contract and the guide.
"""

from __future__ import annotations

try:  # a package import when the host loaded us as one …
    from . import _load
except ImportError:  # … and a by-path load when it did not (repo suite, dashboard)
    import importlib.util as _ilu
    import pathlib as _pl

    _spec = _ilu.spec_from_file_location(
        "riel_plugin_load", _pl.Path(__file__).resolve().with_name("_load.py"))
    _load = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_load)

_WORKTREE = {
    "type": "string",
    "description": (
        "Absolute path to the worktree whose .riel/ state to use. Omit to "
        "resolve the session's working directory (recorded terminal cwd, "
        "TERMINAL_CWD or process cwd). Pass an absolute path explicitly when "
        "targeting another checkout."
    ),
}

_SPEC = {
    "type": "object",
    "description": (
        "Structured spec fields for the verb (see riel_guide for the exact "
        "shape). Passed through to the engine; optional shortcut fields at the "
        "top level are merged into it."
    ),
}

_NODES = {
    "type": "array",
    "items": {"type": "object"},
    "description": "Project nodes for create/update: each has title, optional id, question, shaping slug and depends_on.",
}

RIEL_GUIDE = {
    "name": "riel_guide",
    "description": (
        "Riel guide — read Riel's prose on demand (the only door to it). No "
        "topic lists the index (each topic with when to use it); with a topic "
        "you get that guide's section outline; section= reads one '## heading'; "
        "full=true reads the whole body. Read the guide that matches the work: "
        "'run' before authoring or executing a contract, 'shaping' before "
        "researching a question's evidence, 'project' before ordering shapings, "
        "'delegate' before delegating, 'tools' for this tool surface."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "topic": {
                "type": "string",
                "description": (
                    "run | shaping | project | delegate | tools. "
                    "Omit for the index."
                ),
            },
            "section": {
                "type": "string",
                "description": (
                    "A '## heading' of that guide, matched case-insensitively, "
                    "e.g. 'State and Evidence' — the slice you need, not the whole body."
                ),
            },
            "full": {
                "type": "boolean",
                "description": (
                    "Read the whole guide body instead of its section outline. "
                    "Only when the task needs all of it."
                ),
            },
            "worktree": _WORKTREE,
        },
        "required": [],
        "additionalProperties": False,
    },
}

RIEL_PROJECT = {
    "name": "riel_project",
    "description": (
        "Riel project — the ORDER in which a set of shapings gets executed "
        "(.riel/project.json, JSON only — no project.md). verb=create writes the project from a spec with "
        "title and nodes (each node: title, optional id, question, shaping slug, "
        "depends_on), update edits it (title/nodes/spec), validate checks the "
        "graph (unique ids, acyclic depends_on, referenced shapings exist), and "
        "status derives each node's state from its linked runs and returns the "
        "next node. force=true overwrites an existing project. Riel explains "
        "and validates; the engine writes."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "verb": {
                "type": "string",
                "enum": ["create", "update", "status", "validate"],
                "description": "One of: create, update, status, validate.",
            },
            "title": {
                "type": "string",
                "description": "Project title (create/update).",
            },
            "nodes": _NODES,
            "spec": {
                "type": "object",
                "description": "Equivalent wrapper for create/update: {title, nodes} (see riel_guide topic='project').",
            },
            "force": {
                "type": "boolean",
                "description": "For create: overwrite an existing .riel/project.json (default false).",
            },
            "worktree": _WORKTREE,
        },
        "required": ["verb"],
        "additionalProperties": False,
    },
}

RIEL_SHAPE = {
    "name": "riel_shape",
    "description": (
        "Riel shaping — ONE question's evidence, kept as editable Markdown at "
        ".riel/shapings/<slug>.md (edit the file by hand; validate and status "
        "read the .md live). verb=create needs spec with question, answer and "
        "at least one finding or decided_by (findings may be strings or "
        "{id,title,body,source}; source references are verified against the "
        "worktree, and broken sources reject create). update edits fields "
        "(allow_invalid=true saves work in progress), validate checks "
        "structure and sources, status reads one and returns the file's "
        "markdown, list summarizes all. Shapings are optional for clear "
        "briefs. Riel explains the format and validates it; the engine "
        "writes it."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "verb": {
                "type": "string",
                "enum": ["create", "update", "validate", "status", "list"],
                "description": "One of: create, update, validate, status, list.",
            },
            "slug": {
                "type": "string",
                "description": "Shaping slug (required for update/status/validate when not using spec; optional on create).",
            },
            "spec": _SPEC,
            "question": {
                "type": "string",
                "description": "Shortcut merged into spec.question (create/update).",
            },
            "answer": {
                "type": "string",
                "description": "Shortcut merged into spec.answer (create/update).",
            },
            "force": {
                "type": "boolean",
                "description": "For create: overwrite an existing shaping with the same slug (default false).",
            },
            "allow_invalid": {
                "type": "boolean",
                "description": "For update: save even when structure/source validation has issues (default false).",
            },
            "worktree": _WORKTREE,
        },
        "required": ["verb"],
        "additionalProperties": False,
    },
}

RIEL_RUN = {
    "name": "riel_run",
    "description": (
        "Riel run — ONE door for a contract in .riel/runs/<slug>.json "
        "(canonical JSON only — no .md on disk; edit via verb=update), "
        "executed in place. Twelve verbs: "
        "create (spec with objective, phases of claims/gates, scope; gates "
        "default proves to their own phase's claims), update (partial spec; "
        "reports reopened_gates when a changed gate cmd invalidates evidence), "
        "activate, pause, resume, supersede (by=successor slug), abandon, "
        "archive, status, list, validate and slice (phase id). Evidence is "
        "valid by gate command, so editing prose never reopens gates. Accepts "
        "slug or alias run; objective/title shortcuts merge into spec. Lifecycle "
        "is draft/active/paused/done/superseded/abandoned."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "verb": {
                "type": "string",
                "enum": [
                    "create", "status", "list", "validate", "update",
                    "activate", "pause", "resume", "supersede", "abandon",
                    "archive", "slice",
                ],
                "description": (
                    "One of: create, status, list, validate, update, activate, "
                    "pause, resume, supersede, abandon, archive, slice."
                ),
            },
            "slug": {
                "type": "string",
                "description": "Contract slug in .riel/runs/. Omit on status/list when one contract exists; required for mutations.",
            },
            "run": {
                "type": "string",
                "description": "Alias for slug (v5 muscle memory); slug wins when both agree.",
            },
            "phase": {
                "type": "string",
                "description": "For verb=slice: the phase id (or 1-based phase index).",
            },
            "by": {
                "type": "string",
                "description": "For verb=supersede: slug of the successor run (must exist and differ).",
            },
            "reason": {
                "type": "string",
                "description": "For verb=pause or abandon: short lifecycle reason.",
            },
            "spec": {
                "type": "object",
                "description": (
                    "For create/update/validate: objective, title, context, "
                    "deliverable, constraints, do_not, scope {allow, deny}, "
                    "shaping (optional shaping slug, or a worktree-relative "
                    ".md context file), phases [{id, title, steps, "
                    "depends_on, claims [{id, text}], gates [{id, label, cmd, "
                    "timeout, proves}]}] (see riel_guide topic='run')."
                ),
            },
            "objective": {
                "type": "string",
                "description": "Shortcut merged into spec.objective (create/update/validate).",
            },
            "title": {
                "type": "string",
                "description": "Shortcut merged into spec.title (create/update/validate).",
            },
            "activate": {
                "type": "boolean",
                "description": "For create: activate immediately (default true; false creates a draft). For update: activate a draft.",
            },
            "force": {
                "type": "boolean",
                "description": "For create: overwrite an existing contract with the same slug (default false).",
            },
            "reset_baseline": {
                "type": "boolean",
                "description": "For update: refresh scope_baseline from current git blobs (default false).",
            },
            "worktree": _WORKTREE,
        },
        "required": ["verb"],
        "additionalProperties": False,
    },
}

RIEL_NOTE = {
    "name": "riel_note",
    "description": (
        "Riel note — write to the Riel run state and run its gates. One note = "
        "one kind: gates (run evidence), text/decision (a note), open (a "
        "question for the owner, with settled_by) or close (a Q# with answer "
        "or evidence). For gates, proves coverage is automatic: claims covered "
        "come from the gate's proves list, so omit claims unless filtering. "
        "Omit command for gates with a frozen cmd (the engine runs it; another "
        "is refused); pass command only for gates without one. ok says the "
        "note was written; passed is the gate result (true only when every "
        "command ran and passed non-partial); gate_passed mirrors it. timeout "
        "(seconds, int) overrides gate_timeout (default 120). close accepts "
        "'Q1' or 1; evidence accepts 'E5' or 5."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "run": {
                "type": "string",
                "description": "Contract slug selector (alias of slug); omit when only one contract exists.",
            },
            "slug": {
                "type": "string",
                "description": "Contract slug selector (preferred spelling; run works identically).",
            },
            "gates": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Gate ids to run and record as evidence, e.g. [\"G1\"].",
            },
            "command": {
                "type": "string",
                "description": "Command for gates without a frozen cmd; omit for gates that already have cmd.",
            },
            "covering": {
                "type": "string",
                "description": "Optional short description of what the gate run covers.",
            },
            "claims": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional filter over the gates' automatic proves list; omit to cover all proved claims.",
            },
            "partial": {
                "type": "boolean",
                "description": "Mark the run as partial evidence: it never passes the gate or covers claims.",
            },
            "timeout": {
                "type": "integer",
                "description": "Timeout in seconds for gate commands (overrides the frozen gate timeout and gate_timeout setting).",
            },
            "text": {
                "type": "string",
                "description": "Plain note text appended to the run notes.",
            },
            "decision": {
                "type": "string",
                "description": "Decision text appended to the run notes (kind decision).",
            },
            "open": {
                "type": "string",
                "description": "Open a question for the owner; returns question_id like \"Q1\".",
            },
            "settled_by": {
                "type": "string",
                "description": "Who can settle an open question (with open).",
            },
            "close": {
                "type": "string",
                "description": "Close a question by id: \"Q1\" or 1 (an integer is normalized to the same Q#).",
            },
            "answer": {
                "type": "string",
                "description": "Answer text for close.",
            },
            "evidence": {
                "type": "string",
                "description": "Evidence id supporting close: \"E5\" or 5 (an integer is normalized to the same E#).",
            },
            "worktree": _WORKTREE,
        },
        "required": [],
        "additionalProperties": False,
    },
}

RIEL_CLEAN = {
    "name": "riel_clean",
    "description": (
        "Riel clean — clear the worktree's .riel/ state (runs, shapings, "
        "project, logs) so a new task starts clean. It archives by default: "
        "copies every entry except .run.lock and archive/ into a new "
        "timestamped .riel/archive folder, verifies every copy, then removes "
        "the originals and returns archived_to plus a restore command. "
        "force=true deletes without writing a new archive. It never takes a "
        "scope or file: clean clears all of .riel/. Ask the user before "
        "cleaning a worktree whose state is not yours."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "force": {
                "type": "boolean",
                "description": "Delete without writing a new archive (default false: archive first).",
            },
            "worktree": _WORKTREE,
        },
        "required": [],
        "additionalProperties": False,
    },
}

SCHEMAS = (RIEL_GUIDE, RIEL_PROJECT, RIEL_SHAPE, RIEL_RUN, RIEL_NOTE, RIEL_CLEAN)
