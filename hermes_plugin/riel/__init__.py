"""Riel — Hermes plugin registration.

The package is the whole product: the prose (`guide/`, which lives here — the
tree IS the source, no build step), the engine it documents, the SIX typed
tools (guide/project/shape/run/note/clean), the `pre_verify` gate and the
desktop chip. No command line and no skills.

The prose reaches the agent through ONE door: the `riel_guide` tool reads
`guide/<topic>.md` on demand, and the `riel` prompt section publishes what the
tool catalog cannot — that the prose exists at all and the topic list. The
section is static (Hermes freezes the system prompt per session), so live run
state is read on demand with `riel_run(verb="status")`. Nothing registers a
skill: a plugin skill never enters
`<available_skills>`, so it would need this section anyway to be found.
"""

import logging

from . import _load, commands, hooks, schemas, section, todos, tools

logger = logging.getLogger(__name__)


def _group_check(key: str):
    """`check_fn` for one group: the tool leaves the model's surface while it is off.

    Registered UNCACHED: a config-backed probe must not serve a stale verdict for
    the ~30s TTL (plus the last-good grace window), or turning a group off looks
    like it did nothing. Fail-open — an unreadable config keeps the tool.
    """

    def _enabled() -> bool:
        try:
            return _load.settings().read_bool(key, True)
        except Exception:
            return True

    try:
        from tools.registry import no_cache_check_fn

        return no_cache_check_fn(_enabled)
    except Exception:  # pragma: no cover - Hermes absent (repo suite)
        return _enabled


def register(ctx) -> None:
    """Wire schemas to handlers, the prose, the switches and the gate. Called once at startup."""
    # Install defaults, recorded once: the callbacks read the LIVE value per call
    # (`plugins.entries.riel.settings.*`), so a chip toggle lands on the next turn.
    hooks.SETTINGS["enabled"] = bool(ctx.get_config("gate", default=True))
    hooks.SETTINGS["attempts"] = int(ctx.get_config("gate_attempts", default=1) or 1)
    todos.configure(ctx)

    for schema in schemas.SCHEMAS:
        name = schema["name"]
        ctx.register_tool(
            name=name,
            toolset="riel",
            schema=schema,
            handler=tools.HANDLERS[name],
            check_fn=_group_check("tools"),
        )
    try:
        ctx.register_system_prompt_section(
            section.SECTION_ID,
            section.render,
            position="after_memory",
            max_chars=section.SECTION_MAX_CHARS,
        )
    except Exception as exc:
        logger.warning("riel: could not register the prompt section: %s", exc)
    try:
        ctx.register_command(
            "riel",
            commands.handle,
            description="Riel's switches: status, on/off <gate|tools|context>, note <text>.",
            args_hint="[status|on|off|note] [group|text]",
        )
    except Exception as exc:
        logger.warning("riel: could not register the /riel command: %s", exc)
    ctx.register_hook("pre_verify", hooks.pre_verify)
    logger.debug(
        "riel: registered %d tools and the pre_verify gate (enabled=%s, attempts=%s)",
        len(schemas.SCHEMAS),
        hooks.SETTINGS["enabled"],
        hooks.SETTINGS["attempts"],
    )
