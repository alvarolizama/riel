"""The ONE declaration of `riel_note`'s parameters (riel-run/v1).

Three places encode this set: the JSON schema the model reads, the flag
mapping the handler applies, and the argparse parser the engine builds.
This file is the single source; the three consumers derive from it.

Each record is:

    name    — the tool parameter and the schema property
    flag    — the engine's CLI flag
    kind    — "str" | "int" | "bool" (the type both the schema and argparse use)
    repeat  — True when the flag may repeat (argparse action="append")
    help    — the schema description AND the argparse help, one text

The surface is deliberately SMALL: `note` is the only state writer, and
it can NOT create goals, nexts, phases or claims; it can not self-supply an
exit code (the engine runs `command` and captures the real one); there is
no verify_with, check, by, from_contract or source — those were v1 concepts
and riel 2.0 has no converter.

Stdlib only, no imports: the engine loads it as a sibling script and the
package loads it by path.
"""

NOTE_PARAMS = (
    {
        # A SELECTOR, not a state entry: which contract in .riel/runs/ this
        # note writes. With several active contracts it is required.
        "name": "run",
        "flag": "--run",
        "kind": "str",
        "help": (
            "Contract slug in .riel/runs/ this note writes "
            "(default: the only active contract; several require it)."
        ),
    },
    {
        "name": "gate",
        "flag": "--gate",
        "kind": "str",
        "repeat": True,
        "help": (
            "Gate ids (G#) this evidence completes; repeatable (array gates). "
            "Requires covering; command is optional when the gate declares a "
            "frozen '— cmd:' command."
        ),
    },
    {
        "name": "claim",
        "flag": "--claim",
        "kind": "str",
        "repeat": True,
        "help": (
            "Existing claim ids (P#) the evidence covers; repeatable (array "
            "claims). Claims are created in the definition, never by note."
        ),
    },
    {
        "name": "command",
        "flag": "--command",
        "kind": "str",
        "help": (
            "Shell command the engine executes in the worktree to produce "
            "the evidence; the real exit code is captured, never supplied. "
            "Frozen gate commands ('— cmd:') run automatically and mismatches "
            "are refused."
        ),
    },
    {
        "name": "covering",
        "flag": "--covering",
        "kind": "str",
        "help": "What scope the command actually covers.",
    },
    {
        "name": "partial",
        "flag": "--partial",
        "kind": "bool",
        "help": "Record intermediate evidence without passing the gate or covering claims.",
    },
    {
        "name": "timeout",
        "flag": "--timeout",
        "kind": "int",
        "help": (
            "Seconds before a gate command is killed (default: gate_timeout "
            "setting or 120). Timeout records exit 124."
        ),
    },
    {
        "name": "core",
        "flag": "--core",
        "kind": "str",
        "help": (
            "A load-bearing fact the receiver must know, as 'name — fact' "
            "(em-dash, en-dash, double hyphen, ' - ' or ':' accepted); at "
            "most 2."
        ),
    },
    {
        "name": "core_slot",
        "flag": "--core-slot",
        "kind": "int",
        "help": "Which Core slot to write (1-BASED); omit to append.",
    },
    {
        "name": "open",
        "flag": "--open",
        "kind": "str",
        "help": "An open question, used with settled_by.",
    },
    {
        "name": "settled_by",
        "flag": "--settled-by",
        "kind": "str",
        "help": "The cheapest test that would settle the open question.",
    },
    {
        "name": "close",
        "flag": "--close",
        "kind": "int",
        "help": "Number N of Q<N> to close (requires evidence N).",
    },
    {
        "name": "evidence",
        "flag": "--evidence",
        "kind": "int",
        "help": "Number N of E<N> that settles the question closed by close N.",
    },
)

PARAM_NAMES = tuple(param["name"] for param in NOTE_PARAMS)
