"""`/riel` — the switch surface from any surface, not just the desktop chip.

The chip and this command are two doors to the same three switches
(`gate`, `tools`, `context`) and the operator's `harness_note`; the command
exists because the chip does not: a CLI session, a Telegram chat or a bot has
a slash command and no status bar.

The wording is part of the design. A switch written now is a switch the NEXT
session obeys — the prompt and the tool list are frozen when a session starts —
so every reply says what happened and when it lands, and never implies the
running turn changed.
"""

from __future__ import annotations

from typing import List

try:  # a package import when the host loaded us as one …
    from . import _load
except ImportError:  # … and a by-path load when it did not (repo suite, dashboard)
    import importlib.util as _ilu
    import pathlib as _pl

    _spec = _ilu.spec_from_file_location(
        "riel_plugin_load", _pl.Path(__file__).resolve().with_name("_load.py"))
    _load = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_load)

USAGE = (
    "/riel — Riel's switches. Usage: /riel status | /riel on <group> | /riel off <group> "
    "| /riel timeout <seconds> | /riel sync <on|off> "
    "| /riel note <text to append to the prompt section> | /riel note - (clear it). "
    "Groups: gate, tools, context."
)
NEXT_SESSION = "Applies to the NEXT session (this one keeps the prompt and tools it started with)."
NEXT_GATE = "Applies from the NEXT turn (gate settings are read live each turn)."


def _render(snapshot: dict) -> str:
    lines: List[str] = []
    for key in ("gate", "tools", "context"):
        mark = "on " if snapshot.get(key, True) else "off"
        lines.append(f"  {key:8s} {mark}")
    timeout = snapshot.get("gate_timeout", 120)
    lines.append(f"  {'timeout':8s} {timeout}s")
    sync = "on" if snapshot.get("sync_todos", True) else "off"
    lines.append(f"  {'sync':8s} {sync}")
    note = str(snapshot.get("harness_note") or "")
    lines.append(f"  note     {'—' if not note else note}")
    return "\n".join(lines)


def handle(raw_args: str = "", **kwargs) -> str:
    """`/riel …` → a short report. Never raises; a bad write is reported, not hidden."""
    settings = _load.settings()
    parts = str(raw_args or "").split()
    action = parts[0].lower() if parts else "status"
    rest = parts[1:]

    if action in ("status", "state", ""):
        return "Riel settings\n" + _render(settings.state())

    if action in ("on", "off", "toggle"):
        if not rest:
            return USAGE
        group = rest[0].lower()
        if group not in settings.GROUP_KEYS:
            return f"Unknown group '{group}'. Groups: {', '.join(settings.GROUP_KEYS)}."
        current = settings.read_bool(group)
        wanted = {"on": True, "off": False, "toggle": not current}[action]
        try:
            landed = settings.write(group, wanted)
        except Exception as exc:  # PermissionError in a managed install, etc.
            return f"Could not write '{group}': {exc}"
        landing = NEXT_GATE if group == "gate" else NEXT_SESSION
        return f"{group}: {'on' if landed else 'off'}\n{landing}"

    if action == "timeout":
        if not rest:
            return USAGE
        try:
            value = int(rest[0])
        except (TypeError, ValueError):
            return f"timeout refused: expected seconds as an integer, got '{rest[0]}'"
        try:
            settings.validate({settings.TIMEOUT_KEY: value})
            landed = settings.write(settings.TIMEOUT_KEY, value)
        except settings.Rejected as exc:
            return f"timeout refused: {exc}"
        except Exception as exc:
            return f"Could not write the timeout: {exc}"
        return (
            f"gate_timeout: {landed}s\n"
            "Applies from the NEXT turn (gate settings are read per call by riel_note)."
        )

    if action == "sync":
        if not rest or rest[0].lower() not in ("on", "off"):
            return USAGE
        wanted = rest[0].lower() == "on"
        try:
            landed = settings.write(settings.SYNC_TODOS_KEY, wanted)
        except Exception as exc:
            return f"Could not write 'sync_todos': {exc}"
        return (
            f"sync_todos: {'on' if landed else 'off'}\n"
            "Applies to the next mutating tool call (read live per call)."
        )

    if action == "note":
        text = " ".join(rest).strip()
        value = "" if text in ("-", "clear", "none") else text
        try:
            # The same write-side validation the POST /settings route applies:
            # a note the section would render is a note the surface accepts.
            settings.validate({settings.NOTE_KEY: value})
            landed = settings.write(settings.NOTE_KEY, value)
        except settings.Rejected as exc:
            return f"note refused: {exc}"
        except Exception as exc:
            return f"Could not write the note: {exc}"
        return (
            f"note: {'(cleared)' if not landed else landed}\n{NEXT_SESSION}"
        )

    return USAGE


COMMANDS = {"riel": handle}
