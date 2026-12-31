"""The `riel` prompt section — what the agent knows about Riel before it asks.

One block, rendered once per session and frozen into the prompt by Hermes
(`ctx.register_system_prompt_section`, position `after_memory`). Hermes writes
the system prompt ONCE per session, so this block MUST be static: volatile
worktree state would go stale the moment it is frozen. Live state is read on
demand through the `riel_*` tools.

The rules that keep it honest:

  * **No engine call, no state read.** The block never touches `.riel/`; it
    only names the door (`riel_guide`), the six tools and the topics that
    exist right now.
  * **The files are the truth.** The topic list comes from `guide/*.md` at
    render time, so the block cannot drift from the prose.
  * **Never over budget.** The operator's note yields first; nothing is ever
    cut mid-sentence into a lie.
  * **Adaptation is the operator's slot.** The model-specific half is
    `harness_note`, read per render; there is no per-model table here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

try:  # a package import when the host loaded us as one …
    from . import _load
except ImportError:  # … and a by-path load when it did not (repo suite, dashboard)
    import importlib.util as _ilu
    import pathlib as _pl

    _spec = _ilu.spec_from_file_location(
        "riel_plugin_load", _pl.Path(__file__).resolve().with_name("_load.py"))
    _load = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_load)

SECTION_ID = "riel"
SECTION_MAX_CHARS = 3_000

# Module-level handles, resolved through the one loader: the tests (and any
# caller that wants the prose's topic list without a worktree) read them here.
guide = _load.guide()
settings = _load.settings()

PLUGIN_DIR = Path(__file__).resolve().parent

HEAD = (
    "Riel — steering for long tasks: externalized state (.riel/runs/slug.json "
    "canonical JSON with a generated markdown view: the contract's definition, "
    "execution state, typed gate evidence) fed by the shaping. The prose ships "
    "with this plugin and is read through the riel_guide tool."
)


def index_line() -> str:
    """One line: the door to the prose plus the topics that exist right now."""
    topics = _load.guide().topics()
    if not topics:
        return "Prose: riel_guide() — the package ships no guide/ prose yet."
    return (
        "Prose: riel_guide() lists the topics ("
        + ", ".join(topics)
        + '); riel_guide(topic="run") lists that guide\'s sections by size, '
        "section= reads just one, full=true reads the whole body."
    )


def _door_line() -> str:
    return (
        "Door: everything Riel does is a tool — riel_guide, riel_project "
        "(create|update|status|validate), riel_shape (create|update|validate|"
        "status|list), riel_run (create|status|list|validate|update|activate|"
        "pause|resume|supersede|abandon|archive|slice), riel_note, riel_clean "
        "(deferred: reach them with tool_search \"riel\"). No command line, no PATH."
    )


def render(session_info: Any = None) -> str:
    """The static block, or `""` when the `context` group is off or nothing fits.

    `session_info` is accepted for the registration signature but ignored: the
    section carries no volatile worktree state (Hermes freezes it per session).
    """
    if not _load.settings().read_bool("context", default=True):
        return ""

    core = [HEAD, index_line(), "", _door_line()]
    used = sum(len(line) + 1 for line in core)
    if used > SECTION_MAX_CHARS:
        return ""  # not even the door fits: empty beats a lie

    lines = list(core)
    # The operator's line is appended last, and yields first.
    note = _load.settings().read_note()
    if note and used + len(note) + 1 <= SECTION_MAX_CHARS:
        lines.append(note)
        used += len(note) + 1

    block = "\n".join(lines)
    return block if len(block) <= SECTION_MAX_CHARS else ""
