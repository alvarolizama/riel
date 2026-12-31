"""Shared plumbing: one loader, one worktree resolver, one envelope.

Every sibling module in this package used to carry its own copy of three things:

  * a loader dance to load a neighbour *by path* — the
    host may import this package under any name, and the repo suite imports it
    directly, so a plain relative import is not guaranteed to be the loader the
    host picked;
  * a worktree resolver (session cwd → ``TERMINAL_CWD`` → process cwd) that
    existed in ``tools.py``, ``hooks.py`` and ``section.py`` with three
    slightly different orderings;
  * a hand-built result dict, so four tools invented their own envelope and a
    consumer had to know which tool answered to know which keys to read.

This module owns all three. It imports nothing from its siblings, so it is
itself loadable by path from ``dashboard/plugin_api.py`` (which runs outside
the package's import context).

Stdlib only, no Hermes import at module level.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import Any, Dict, Optional

PLUGIN_DIR = Path(__file__).resolve().parent
ENGINE = PLUGIN_DIR / "engine" / "run.py"

_LOADED: Dict[str, Any] = {}


def sibling(name: str, filename: str) -> Any:
    """Load ``PLUGIN_DIR/<filename>`` as module *name*, once per process.

    Cached by path: the gate runs on every turn and the prompt section renders
    once per session, and both read ``settings.py``. Re-executing that module on
    every call was waste, not isolation — it holds no mutable state.
    """
    path = PLUGIN_DIR / filename
    key = str(path)
    if key not in _LOADED:
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:  # pragma: no cover - defensive
            raise RuntimeError(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _LOADED[key] = module
    return _LOADED[key]


def settings():
    """The package's ``settings.py`` — the live half of the group switches."""
    return sibling("riel_plugin_settings", "settings.py")


def guide():
    """The package's ``guide.py`` — the prose index and its sections."""
    return sibling("riel_plugin_guide", "guide.py")


def _recorded(key: Optional[str]) -> Optional[str]:
    """The session's recorded cwd (the terminal tool's record), when Hermes is around.

    The import is lazy and defensive on purpose: internal module paths move
    between Hermes releases and a plugin must never fail to load because of it.
    """
    try:
        from tools.terminal_tool import get_session_cwd  # internal, may move

        recorded = get_session_cwd(key)
        return str(recorded) if recorded else None
    except Exception:
        return None


def session_cwd(key: Optional[str] = None, preferred: Optional[str] = None,
                recorded: bool = True) -> Optional[str]:
    """The session's worktree, the exact order resolved per call.

    Order: an explicit caller *preferred* value (the prompt section's payload)
    → the session's recorded cwd (``get_session_cwd(key)`` when ``recorded`` and
    *key* is present, else ``get_session_cwd(None)``) → ``TERMINAL_CWD`` → the
    process cwd (``os.getcwd()``). A missing recorded value never short-circuits
    the chain: the env var and finally the process cwd are still tried. Blank
    and relative values are normalized to absolute paths so a subprocess never
    resolves them against its own cwd.

    ``recorded=False`` skips the session store: for a payload that already
    carries its own cwd, a `get_session_cwd(None)` in a multiplexed gateway
    could answer for whichever session happens to be focused.
    """
    sources = [preferred]
    if recorded:
        sources.append(_recorded(key) if key else _recorded(None))
    sources.append(os.environ.get("TERMINAL_CWD"))
    sources.append(os.getcwd())
    for raw in sources:
        text = str(raw or "").strip()
        if text:
            return os.path.abspath(os.path.expanduser(text))
    return os.path.abspath(os.getcwd())


def worktree(kwargs: Optional[dict] = None, explicit: Optional[str] = None,
             preferred: Optional[str] = None) -> str:
    """The worktree a call belongs to; NEVER the empty string.

    Order: an explicit caller value wins → *preferred* → the recorded session
    cwd looked up by each identifier Hermes puts on the call, in order
    ``task_id``, ``session_id``, ``session_key`` (the first non-empty cwd wins;
    `task_id` often has no recorded cwd while `session_id` does) →
    ``TERMINAL_CWD`` when it is a non-empty string → the process cwd
    (``os.getcwd()``).
    """
    text = str(explicit or "").strip()
    if text:
        return os.path.abspath(os.path.expanduser(text))
    preferred_text = str(preferred or "").strip()
    if preferred_text:
        return os.path.abspath(os.path.expanduser(preferred_text))
    kwargs = kwargs or {}
    for ident in ("task_id", "session_id", "session_key"):
        key = kwargs.get(ident)
        if key is None:
            continue
        key_text = str(key).strip()
        if not key_text:
            continue
        value = _recorded(key_text)
        resolved = str(value or "").strip()
        if resolved:
            return os.path.abspath(os.path.expanduser(resolved))
    env_cwd = os.environ.get("TERMINAL_CWD")
    if isinstance(env_cwd, str) and env_cwd.strip():
        return os.path.abspath(os.path.expanduser(env_cwd))
    return os.getcwd()


def envelope(tool: str, worktree: str = "", exit_code: int = 0,
             stdout: str = "", stderr: str = "", **fields) -> dict:
    """The ONE result shape every tool answers with.

    ``{tool, worktree, exit_code, passed, stdout, stderr}`` plus the tool's own
    keys. ``passed`` is derived, never passed in — a caller that folds tools
    reads the same two keys from all of them.
    """
    payload = {
        "tool": tool,
        "worktree": worktree,
        "exit_code": exit_code,
        "passed": exit_code == 0,
        "stdout": stdout,
        "stderr": stderr,
    }
    payload.update(fields)
    return payload


def error(message: str, tool: str = "", worktree: str = "", **fields) -> dict:
    """The one refusal shape — the shared envelope at ``exit_code`` 1 + ``error``.

    A negative answer speaks the same six keys as a positive one (a caller
    folds tools without asking which failure it hit); ``error`` carries the
    reason for the callers that read only that.
    """
    payload = envelope(tool, worktree, exit_code=1, stdout="", stderr=str(message))
    payload["error"] = message
    payload.update(fields)
    return payload


# `riel_note`'s parameters are declared once in ``engine/params.py`` and reach
# the tool as-is (a ``repeat: True`` entry becomes ONE array under the plural
# name: ``claim`` → ``claims``, ``gate`` → ``gates``).
def note_params(params_module=None) -> list:
    """The declared `riel_note` parameters, straight from ``params.py``."""
    module = params_module or sibling("riel_engine_params", "engine/params.py")
    return list(module.NOTE_PARAMS)


def note_caller_name(param: dict) -> str:
    """The tool-parameter name a caller uses for the params.py entry *param*."""
    return param["name"] + "s" if param.get("repeat") else param["name"]