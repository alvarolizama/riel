"""The group switches — read per call, fail-open, and serious on the write path.

Stdlib-only and Hermes-free: `hermes_cli.config` (the reader) and
`hermes_cli.plugins_state` (the writer) are faked, so these tests drive the
real `settings.py`, the real handler guard, the real `/riel` command and the
gate's live read. The fakes hand over FROZEN mappings
(`types.MappingProxyType`) — a read path that mutates its input fails here.
"""

import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PLUGIN = REPO / "hermes_plugin" / "riel"

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))

from hermes_plugin.riel import commands, hooks, settings, tools  # noqa: E402

WRITES = []


def fake_hermes(values=None, writer=True):
    """Install fake `hermes_cli.config` / `hermes_cli.plugins_state` over *values*."""
    live = dict(values or {})
    module = types.ModuleType("hermes_cli.config")
    setattr(module, "load_config_readonly",
            lambda: MappingProxyType(
                {"plugins": MappingProxyType(
                    {"entries": MappingProxyType(
                        {"riel": MappingProxyType(
                            {"settings": MappingProxyType(live)})})})}))
    package = types.ModuleType("hermes_cli")
    setattr(package, "config", module)
    sys.modules["hermes_cli"] = package
    sys.modules["hermes_cli.config"] = module
    if writer:
        state = types.ModuleType("hermes_cli.plugins_state")

        def save_plugin_setting(plugin_id, segments, value):
            if value == "boom":
                raise PermissionError("settings are administrator-managed")
            WRITES.append((plugin_id, segments, value))
            live[segments[0]] = value

        setattr(state, "save_plugin_setting", save_plugin_setting)
        setattr(package, "plugins_state", state)
        sys.modules["hermes_cli.plugins_state"] = state
    else:
        sys.modules.pop("hermes_cli.plugins_state", None)
        if hasattr(package, "plugins_state"):
            delattr(package, "plugins_state")
    return live


def drop_fake_hermes():
    for name in list(sys.modules):
        if name.startswith("hermes_cli"):
            sys.modules.pop(name, None)


class SettingsTest(unittest.TestCase):
    def setUp(self):
        WRITES.clear()
        self.live = fake_hermes({})

    def tearDown(self):
        drop_fake_hermes()

    def test_reads_the_group_and_fails_open(self):
        self.assertTrue(settings.read_bool("tools"))
        self.live["tools"] = False
        self.assertFalse(settings.read_bool("tools"))
        self.live["gate"] = "false"
        self.assertTrue(settings.read_bool("gate"))
        sys.modules.pop("hermes_cli", None)
        self.assertTrue(settings.read_bool("gate", True))

    def test_note_is_capped_and_typed(self):
        self.live["harness_note"] = "x" * 5000
        self.assertEqual(len(settings.read_note()), settings.NOTE_MAX_CHARS)
        self.live["harness_note"] = ["nope"]
        self.assertEqual(settings.read_note(), "")

    def test_attempts_is_read_as_an_integer(self):
        self.assertEqual(settings.read("gate_attempts", 1), 1)
        self.live["gate_attempts"] = 3
        self.assertEqual(settings.read("gate_attempts", 1), 3)
        self.live["gate_attempts"] = "3"
        self.assertEqual(hooks.gate_attempts(), 3, "a digit string is honoured")
        self.live["gate_attempts"] = "many"
        self.assertEqual(hooks.gate_attempts(), 1, "junk falls back to 1")

    def test_constants_and_group_keys(self):
        self.assertEqual(settings.TIMEOUT_KEY, "gate_timeout")
        self.assertEqual(settings.SYNC_TODOS_KEY, "sync_todos")
        self.assertEqual(settings.GROUP_KEYS, ("gate", "tools", "context"))
        self.assertNotIn(settings.TIMEOUT_KEY, settings.GROUP_KEYS)

    def test_validate_refuses_junk(self):
        for bad in ({}, {"nope": True}, {"tools": "off"}, {"harness_note": 7},
                    {"harness_note": "x" * (settings.NOTE_MAX_CHARS + 1)},
                    {"gate_attempts": "many"}, {"gate_attempts": True},
                    {"gate_attempts": -1},
                    {"gate_attempts": settings.ATTEMPTS_MAX + 1},
                    {"gate_timeout": 0}, {"gate_timeout": 3601},
                    {"gate_timeout": True}, {"gate_timeout": "300"},
                    {"sync_todos": "false"}, {"sync_todos": 1}):
            with self.assertRaises(settings.Rejected, msg=bad):
                settings.validate(bad)

    def test_validate_accepts_valid_values(self):
        self.assertEqual(settings.validate({"gate_attempts": 2}), {"gate_attempts": 2})
        self.assertEqual(settings.validate({"gate_attempts": 0}), {"gate_attempts": 0})
        self.assertEqual(settings.validate({"gate_timeout": 45}), {"gate_timeout": 45})
        self.assertEqual(settings.validate({"sync_todos": False}), {"sync_todos": False})

    def test_state_carries_the_whole_surface(self):
        state = settings.state()
        for key in (*settings.GROUP_KEYS, settings.NOTE_KEY,
                    settings.ATTEMPTS_KEY, settings.TIMEOUT_KEY,
                    settings.SYNC_TODOS_KEY):
            self.assertIn(key, state)
        self.assertEqual(state["gate_timeout"], 120)
        self.assertTrue(state["sync_todos"])

    def test_apply_writes_through_hermes_and_returns_the_state(self):
        state = settings.apply({"tools": False, "harness_note": "deferred tools"})
        self.assertFalse(state["tools"])
        self.assertEqual(state["harness_note"], "deferred tools")
        self.assertEqual(WRITES[0][0], "riel")
        self.assertEqual([segment for _p, segments, _v in WRITES for segment in segments],
                         ["tools", "harness_note"])
        state = settings.apply({"gate_timeout": 45, "sync_todos": False})
        self.assertEqual(state["gate_timeout"], 45)
        self.assertFalse(state["sync_todos"])
        self.assertIn(("riel", ("gate_timeout",), 45), WRITES)
        self.assertIn(("riel", ("sync_todos",), False), WRITES)

    def test_a_refused_write_propagates(self):
        with self.assertRaises(PermissionError):
            settings.write("gate", "boom")


class GuardTest(unittest.TestCase):
    """The check_fn hides; the handler must refuse — and never touch the engine."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-guard-test-")
        self.live = fake_hermes({})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        drop_fake_hermes()

    def test_tools_off_refuses_without_running_the_engine(self):
        self.live["tools"] = False
        with mock.patch.object(tools, "_call_engine",
                               side_effect=AssertionError("engine touched")):
            payload = json.loads(tools.HANDLERS["riel_note"](
                {"text": "must not run", "worktree": self.tmp}))
        self.assertFalse(payload["ok"])
        self.assertIn("the 'tools' group is off", payload["error"])
        self.assertEqual(payload["group"], "tools")
        self.assertEqual(payload["tool"], "riel_note")
        self.assertFalse((Path(self.tmp) / ".riel").exists(),
                         "the engine ran while the group was off")

    def test_every_registered_tool_is_guarded(self):
        self.live["tools"] = False
        self.assertEqual(len(tools.HANDLERS), 6)
        for name, handler in tools.HANDLERS.items():
            payload = json.loads(handler({"worktree": self.tmp}))
            self.assertFalse(payload["ok"], name)
            self.assertIn("group is off", payload.get("error", ""), name)
            self.assertEqual(payload["tool"], name)
        self.assertIn(
            "Re-enable it in the Riel chip or with /riel on tools. "
            "The gate switch applies next turn; tool visibility updates on the "
            "next turn's tool catalog.",
            payload["hint"],
        )

    def test_tools_on_runs_the_real_handler(self):
        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True,
            "contracts": [{"slug": "run", "lifecycle": "active"}],
        }) as engine:
            payload = json.loads(tools.HANDLERS["riel_run"](
                {"verb": "list", "worktree": self.tmp}))
        self.assertTrue(payload["ok"], payload)
        self.assertEqual(payload["contracts"][0]["slug"], "run")
        engine.assert_called_once()

    def test_the_gate_reads_its_switch_per_call(self):
        self.assertTrue(hooks.gate_enabled())
        self.live["gate"] = False
        self.assertFalse(hooks.gate_enabled())

    def test_the_gate_stands_down_when_off(self):
        hooks.SETTINGS["enabled"] = True
        self.live["gate"] = False
        self.assertIsNone(hooks.pre_verify(session_id="s1", attempt=0))
        self.live["gate"] = True
        self.live["tools"] = False
        self.assertIsNone(hooks.pre_verify(session_id="s1", attempt=0))


class CommandTest(unittest.TestCase):
    def setUp(self):
        WRITES.clear()
        self.live = fake_hermes({})

    def tearDown(self):
        drop_fake_hermes()

    def test_status_prints_the_three_groups(self):
        out = commands.handle("")
        for group in settings.GROUP_KEYS:
            self.assertIn(group, out)
        self.assertIn("timeout", out)
        self.assertIn("sync", out)

    def test_off_writes_and_says_when_it_lands(self):
        out = commands.handle("off tools")
        self.assertIn("tools: off", out)
        self.assertIn("NEXT session", out)
        self.assertFalse(self.live["tools"])
        out = commands.handle("off gate")
        self.assertIn("gate: off", out)
        self.assertIn("NEXT turn", out)

    def test_unknown_group_is_reported(self):
        self.assertIn("Unknown group", commands.handle("off nope"))

    def test_note_and_clear(self):
        self.assertIn("deferred tools", commands.handle("note deferred tools"))
        self.assertEqual(self.live["harness_note"], "deferred tools")
        commands.handle("note -")
        self.assertEqual(self.live["harness_note"], "")

    def test_note_over_the_cap_is_refused_not_truncated(self):
        out = commands.handle("note " + "x" * (settings.NOTE_MAX_CHARS + 1))
        self.assertIn("note refused", out)
        self.assertNotIn("harness_note", self.live)

    def test_timeout_and_sync_commands(self):
        out = commands.handle("timeout 300")
        self.assertIn("gate_timeout: 300s", out)
        self.assertEqual(self.live["gate_timeout"], 300)
        self.assertIn("refused", commands.handle("timeout 0"))
        self.assertIn("Usage", commands.handle("timeout"))
        out = commands.handle("sync off")
        self.assertIn("sync_todos: off", out)
        self.assertFalse(self.live["sync_todos"])
        self.assertIn("sync_todos: on", commands.handle("sync on"))
        self.assertIn("Usage", commands.handle("sync maybe"))

    def test_usage_names_the_commands(self):
        for phrase in ("timeout", "sync", "note", "status"):
            self.assertIn(phrase, commands.USAGE)

    def test_a_refused_write_is_reported_not_hidden(self):
        fake_hermes({}, writer=False)
        self.assertIn("Could not write", commands.handle("on gate"))


if __name__ == "__main__":
    unittest.main()
