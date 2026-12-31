"""Tool schemas — what the LLM reads to decide when to call these tools.

Machinery only: every task tool delegates to the bundled engine, which is the
sole writer of `.riel/runs/<slug>.md`. Descriptions state when
to use the tool, not how the run is formatted — the format, the rules and the
recipes live in the package's prose, which `riel_guide` serves.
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

_PARAMS = _load.sibling("riel_engine_params", "engine/params.py")

_WORKTREE = {
    "type": "string",
    "description": (
        "Absolute path to the worktree whose .riel/ state to use. Omit to "
        "resolve the session's working directory (recorded terminal cwd, "
        "TERMINAL_CWD or process cwd). Pass an absolute path explicitly when "
        "targeting another checkout."
    ),
}


def _note_properties():
    """`riel_note`'s properties — derived from `engine/params.py`, never re-typed.

    The schema, the handler's flag map and the engine's argparse all derive
    from the one declaration (`_load` owns the structural rule): a repeat
    parameter reaches the model as ONE array (`claims`). `timeout` is part of
    the effective declaration (with a fallback while an older params.py is in
    place).
    """
    props = {}
    for param in _load.note_params(_PARAMS):
        caller_name = _load.note_caller_name(param)
        if caller_name != param["name"]:
            props[caller_name] = {
                "type": "array",
                "items": {"type": "string"},
                "description": param["help"],
            }
        else:
            kind = param.get("kind")
            prop_type = (
                "integer" if kind == "int"
                else "boolean" if kind == "bool"
                else "string"
            )
            props[caller_name] = {
                "type": prop_type,
                "description": param["help"],
            }
    props["worktree"] = _WORKTREE
    return props


RIEL_NOTE = {
    "name": "riel_note",
    "description": (
        "Riel note — write to the Riel run state (.riel/runs/<slug>.md) and run "
        "its gates. For a gate with a frozen command ('— cmd:') omit command "
        "(the engine runs it; another is refused); without one, command is "
        "required. covering is required; claims (array of strings) is optional "
        "— pass only the claims that command exercises. A gate note returns "
        "gate_exit_code and gate_passed, and passed == gate_passed (top-level "
        "exit_code only says the note was written). One note = one kind: gates "
        "(optional partial=true), core, open+settled_by, or close+evidence — "
        "never mixed. core takes 'name — fact' (':' or '-' too; max 2 per run; "
        "1-based core_slot replaces). open needs settled_by; close needs "
        "evidence of a passed E# in this revision. timeout (seconds, int) "
        "overrides gate_timeout (default 120; timeout records gate_exit_code 124)."
    ),
    "parameters": {
        "type": "object",
        "properties": _note_properties(),
        "additionalProperties": False,
    },
}

RIEL_PROJECT = {
    "name": "riel_project",
    "description": (
        "Riel project — the ORDER in which a set of shapings gets executed "
        "(.riel/project.md). verb=new RENDERS the template to stdout (the editor "
        "is the writing path), validate checks the graph (every node is one "
        "shaping in .riel/shapings/, no cycles, no shaping bound twice), status "
        "derives each shaping's progress from the runs' own evidence and names "
        "the next one to run. One shaping = one question = one run = one PR. "
        "Riel explains the format and validates it; it never authors the files."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "verb": {"type": "string",
                     "description": "One of: new, validate, status."},
            "params": {
                "type": "array",
                "items": {"type": "string"},
                "description": 'For verb=new: placeholder values as ["key=value", …].',
            },
            "file": {"type": "string",
                     "description": "For validate/status: the project path (default .riel/project.md)."},
            "worktree": _WORKTREE,
        },
        "required": ["verb"],
        "additionalProperties": False,
    },
}

RIEL_SHAPE = {
    "name": "riel_shape",
    "description": (
        "Riel shaping — ONE question's evidence, in .riel/shapings/<slug>.md. "
        "verb=new RENDERS the template to stdout with a fresh uid (the editor is "
        "the writing path — params as [\"key=value\", …] fill the placeholders); "
        "validate checks structure (7 sections, 1 question, F# with source) AND "
        "the '— source:' references against the worktree (file exists, line "
        "range and symbol; a symbol out of range is a warning, not an error). "
        "With several files in .riel/shapings/, pass file. Riel explains the "
        "format and validates it; it never authors a shaping."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "verb": {"type": "string",
                     "description": "One of: new, validate."},
            "params": {
                "type": "array",
                "items": {"type": "string"},
                "description": 'For verb=new: placeholder values as ["key=value", …].',
            },
            "file": {"type": "string",
                     "description": "For validate: the shaping path (default: the only file in .riel/shapings/; with several, pass one)."},
            "worktree": _WORKTREE,
        },
        "required": ["verb"],
        "additionalProperties": False,
    },
}

RIEL_RUN = {
    "name": "riel_run",
    "description": (
        "Riel run — ONE door for a contract in .riel/runs/<slug>.md, executed "
        "in place. verb=new prints the draft to stdout (you save it in "
        ".riel/runs/RUTA.md or .riel/runs/mi-slug.md); validate checks draft "
        "structure, F# anchors and the linked shaping with its sources; "
        "activate freezes hashes and Basis and opens r1; rebase re-freezes "
        "hashes after editing Definition/shaping — it REOPENS ALL gates and "
        "claims (old evidence stays historical and does not count; every gate "
        "must be rerun); status returns one contract without todos; list "
        "enumerates contracts (optional filter with run); slice extracts one "
        "phase (phase required, active contract). Several may be active at "
        "once: pass run to choose."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "verb": {"type": "string",
                     "description": "One of: new, validate, activate, rebase, status, list, slice."},
            "params": {
                "type": "array",
                "items": {"type": "string"},
                "description": 'For verb=new: placeholder values as ["key=value", …].',
            },
            "file": {"type": "string",
                     "description": "For validate: an explicit contract path."},
            "run": {"type": "string",
                    "description": (
                        "Slug in .riel/runs/ (or path). Omit when only one "
                        "contract matches; pass on validate/activate/rebase/"
                        "status/slice when several exist. Optional filter on list."
                    )},
            "phase": {"type": "string", "description": "For verb=slice: the phase id to extract."},
            "out": {"type": "string",
                    "description": "For verb=slice: packet destination (optional; the packet always prints to stdout)."},
            "worktree": _WORKTREE,
        },
        "required": ["verb"],
        "additionalProperties": False,
    },
}

RIEL_CLEAN = {
    "name": "riel_clean",
    "description": (
        "Riel clean — remove everything inside the worktree's .riel/ except "
        ".run.lock and archive/ (runs/ with its slugs, shapings/, project.md "
        "and any other file) so a new task starts clean. archive=true copies "
        "the tree into .riel/archive/ and verifies every sha256 BEFORE removing "
        "anything; without archive there is no recovery (.riel/ is gitignored). "
        "Ask the user before cleaning a worktree whose state is not yours."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "archive": {
                "type": "boolean",
                "description": (
                    "Keep a verified copy in .riel/archive/ before wiping the "
                    "rest (default false: clean removes without a backup)."
                ),
            },
            "worktree": _WORKTREE,
        },
        "additionalProperties": False,
    },
}

RIEL_CHECK = {
    "name": "riel_check",
    "description": (
        "Riel check — typographic register review and graph digest for ONE "
        "external deliverable: the dense-register markers it must not leak, "
        "plus the text digest of its mermaid graph. It does NOT replace "
        "riel_run(verb='validate') nor gate evidence. Run it before handing a "
        "packet, brief or run to someone else. mermaid=true also parses every "
        "mermaid block with mermaid-cli when installed."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "description": "The file to check, relative to the worktree."},
            "mermaid": {
                "type": "boolean",
                "description": (
                    "Also parse each mermaid block with mmdc (needs mermaid-cli on PATH; "
                    "silently skipped when absent). Use it when the file carries diagrams "
                    "someone else will render."
                ),
            },
            "worktree": _WORKTREE,
        },
        "required": ["file"],
        "additionalProperties": False,
    },
}

RIEL_GUIDE = {
    "name": "riel_guide",
    "description": (
        "Riel guide — read Riel's prose on demand (the only door to it). No "
        "topic lists the index (each topic with when to use it); with a topic "
        "you get that guide's SECTION OUTLINE (not the body); section= reads "
        "one '## heading'; full=true reads the whole body. Read the guide that "
        "matches the work: 'project' before ordering shapings, 'run' before "
        "authoring or executing a contract, 'shaping' before researching a "
        "question's evidence, 'delegate' before delegating, 'tools' for the "
        "tool surface."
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
                    "A '## <heading>' of that guide, matched case-insensitively, "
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

SCHEMAS = (RIEL_GUIDE, RIEL_PROJECT, RIEL_SHAPE, RIEL_RUN, RIEL_NOTE,
           RIEL_CLEAN, RIEL_CHECK)
