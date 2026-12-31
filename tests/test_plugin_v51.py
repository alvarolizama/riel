"""v5.1.0 plugin-layer tests — the new note JSON, settings, gate and todos rules.

Stdlib-only and Hermes-free: the engine is the STUB (`tests/_stub_engine.py`),
the settings reader/writer are faked, and every behavior added in v5.1 has a
real test that drives the production handler/hook/command.
"""

import importlib.machinery
import importlib.util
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
DASHBOARD = PLUGIN / "dashboard"

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))

import _stub_engine as stub  # noqa: E402
from hermes_plugin.riel import (  # noqa: E402
    _load, commands, hooks, schemas, section, settings, todos, tools,
)

stub.install(tools)


def load_module(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    if spec is None:  # pragma: no cover
        raise RuntimeError(f"could not build a module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


WRITES = []


def fake_hermes(values=None, writer=True):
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
            WRITES.append((plugin_id, segments, value))
            live[segments[0]] = value

        setattr(state, "save_plugin_setting", save_plugin_setting)
        setattr(package, "plugins_state", state)
        sys.modules["hermes_cli.plugins_state"] = state
    return live


def drop_fake_hermes():
    for name in list(sys.modules):
        if name.startswith("hermes_cli"):
            sys.modules.pop(name, None)


class ManifestTest(unittest.TestCase):
    def test_manifest_is_5_1_0_with_the_new_settings_and_tools(self):
        text = (PLUGIN / "plugin.yaml").read_text(encoding="utf-8")
        self.assertIn("version: 5.1.0\n", text)
        self.assertIn("gate_timeout: {type: int, default: 120,", text)
        self.assertIn("sync_todos: {type: bool, default: true,", text)
        self.assertIn("waiting for the owner's answer", text)
        self.assertIn("provides_hooks:\n  - pre_verify", text)
        for tool in ("riel_guide", "riel_project", "riel_shape", "riel_run",
                     "riel_note", "riel_clean", "riel_check"):
            self.assertIn(f"  - {tool}\n", text)


class SettingsV51Test(unittest.TestCase):
    def setUp(self):
        WRITES.clear()
        self.live = fake_hermes({})

    def tearDown(self):
        drop_fake_hermes()

    def test_constants_and_group_keys(self):
        self.assertEqual(settings.TIMEOUT_KEY, "gate_timeout")
        self.assertEqual(settings.SYNC_TODOS_KEY, "sync_todos")
        self.assertEqual(settings.GROUP_KEYS, ("gate", "tools", "context"))
        self.assertNotIn(settings.TIMEOUT_KEY, settings.GROUP_KEYS)
        self.assertNotIn(settings.SYNC_TODOS_KEY, settings.GROUP_KEYS)

    def test_validate_gate_timeout_and_sync_todos(self):
        self.assertEqual(settings.validate({"gate_timeout": 1}), {"gate_timeout": 1})
        self.assertEqual(settings.validate({"gate_timeout": 3600}), {"gate_timeout": 3600})
        self.assertEqual(settings.validate({"sync_todos": False}), {"sync_todos": False})
        for bad in ({"gate_timeout": 0}, {"gate_timeout": 3601},
                    {"gate_timeout": True}, {"gate_timeout": "300"},
                    {"sync_todos": "false"}, {"sync_todos": 1}):
            with self.subTest(bad=bad):
                with self.assertRaises(settings.Rejected):
                    settings.validate(bad)

    def test_state_carries_timeout_and_sync_todos(self):
        state = settings.state()
        self.assertEqual(state["gate_timeout"], 120)
        self.assertTrue(state["sync_todos"])
        self.live["gate_timeout"] = 300
        self.live["sync_todos"] = False
        state = settings.state()
        self.assertEqual(state["gate_timeout"], 300)
        self.assertFalse(state["sync_todos"])

    def test_apply_writes_both_through_hermes(self):
        state = settings.apply({"gate_timeout": 45, "sync_todos": False})
        self.assertEqual(state["gate_timeout"], 45)
        self.assertFalse(state["sync_todos"])
        self.assertIn(("riel", ("gate_timeout",), 45), WRITES)
        self.assertIn(("riel", ("sync_todos",), False), WRITES)


class CommandsV51Test(unittest.TestCase):
    def setUp(self):
        WRITES.clear()
        self.live = fake_hermes({})

    def tearDown(self):
        drop_fake_hermes()

    def test_status_prints_timeout_and_sync(self):
        out = commands.handle("status")
        self.assertIn("timeout", out)
        self.assertIn("120s", out)
        self.assertIn("sync", out)
        self.live["gate_timeout"] = 240
        self.live["sync_todos"] = False
        out = commands.handle("status")
        self.assertIn("240s", out)
        self.assertIn("sync     off", out)

    def test_gate_switch_says_next_turn_and_tools_context_next_session(self):
        out = commands.handle("off gate")
        self.assertIn("gate: off", out)
        self.assertIn("Applies from the NEXT turn", out)
        self.assertIn("read live each turn", out)
        for group in ("tools", "context"):
            out = commands.handle(f"off {group}")
            self.assertIn("NEXT session", out, group)

    def test_timeout_command_validates_and_writes(self):
        out = commands.handle("timeout 300")
        self.assertIn("gate_timeout: 300s", out)
        self.assertIn("NEXT turn", out)
        self.assertEqual(self.live["gate_timeout"], 300)
        for bad in ("timeout", "timeout 0", "timeout 3601", "timeout nope"):
            self.assertIn("refused" if bad != "timeout" else "Usage", commands.handle(bad))
        self.assertEqual(self.live["gate_timeout"], 300)

    def test_sync_command_writes_sync_todos(self):
        out = commands.handle("sync off")
        self.assertIn("sync_todos: off", out)
        self.assertFalse(self.live["sync_todos"])
        out = commands.handle("sync on")
        self.assertIn("sync_todos: on", out)
        self.assertTrue(self.live["sync_todos"])
        self.assertIn("Usage", commands.handle("sync maybe"))

    def test_usage_names_the_new_commands(self):
        self.assertIn("timeout", commands.USAGE)
        self.assertIn("sync", commands.USAGE)


class LoadResolverV51Test(unittest.TestCase):
    def setUp(self):
        self.wt = tempfile.mkdtemp(prefix="riel-load-wt-")
        self.other = tempfile.mkdtemp(prefix="riel-load-other-")
        self.addCleanup(shutil.rmtree, self.wt, True)
        self.addCleanup(shutil.rmtree, self.other, True)

    def test_session_cwd_keeps_going_when_recorded_is_missing(self):
        with mock.patch.object(_load, "_recorded", return_value=None):
            with mock.patch.dict(os.environ, {"TERMINAL_CWD": self.wt}, clear=False):
                self.assertEqual(_load.session_cwd("s1"), os.path.abspath(self.wt))
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TERMINAL_CWD", None)
                self.assertEqual(_load.session_cwd("s1"), os.path.abspath(os.getcwd()))

    def test_session_cwd_preferred_wins(self):
        with mock.patch.object(_load, "_recorded", return_value=self.other):
            self.assertEqual(_load.session_cwd("s1", preferred=self.wt),
                             os.path.abspath(self.wt))

    def test_explicit_worktree_wins(self):
        with mock.patch.object(_load, "_recorded", return_value=self.other):
            self.assertEqual(_load.worktree({"task_id": "t"}, explicit=self.wt),
                             os.path.abspath(self.wt))

    def test_worktree_tries_task_id_then_session_id_then_session_key(self):
        mapping = {"t": None, "s": self.wt, "k": self.other}

        def recorded(key):
            return mapping.get(key)

        with mock.patch.object(_load, "_recorded", side_effect=recorded):
            self.assertEqual(_load.worktree({"task_id": "t", "session_id": "s",
                                             "session_key": "k"}),
                             os.path.abspath(self.wt))

            mapping["s"] = None
            self.assertEqual(_load.worktree({"task_id": "t", "session_id": "s",
                                             "session_key": "k"}),
                             os.path.abspath(self.other))

            mapping["k"] = None
            with mock.patch.dict(os.environ, {"TERMINAL_CWD": self.other}, clear=False):
                self.assertEqual(_load.worktree({"task_id": "t", "session_id": "s",
                                                 "session_key": "k"}),
                                 os.path.abspath(self.other))
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TERMINAL_CWD", None)
                self.assertEqual(_load.worktree({"task_id": "t"}), os.getcwd())

    def test_worktree_never_returns_empty(self):
        with mock.patch.object(_load, "_recorded", return_value=None):
            with mock.patch.dict(os.environ, {"TERMINAL_CWD": ""}, clear=False):
                value = _load.worktree({"task_id": "t", "session_id": "s"},
                                       explicit="")
        self.assertTrue(value)
        self.assertEqual(value, os.getcwd())


class NoteJsonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-note-v51-")
        drop_fake_hermes()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        drop_fake_hermes()

    def note(self, **args):
        return json.loads(tools.riel_note({**args, "worktree": self.tmp}))

    def test_gate_note_returns_structured_json_and_no_todos(self):
        stub.seed(self.tmp, claims=["P1"], gates=["G1"])
        payload = self.note(gates=["G1"], command="true", covering="all",
                            claims=["P1"])
        self.assertEqual(payload["exit_code"], 0)
        self.assertTrue(payload["passed"])
        self.assertTrue(payload["note_ok"])
        self.assertEqual(payload["stderr"], "")
        self.assertTrue(payload["stdout"].startswith("noted E1 — "), payload["stdout"])
        self.assertNotIn("{", payload["stdout"].splitlines()[0])
        self.assertEqual(payload["gate_exit_code"], 0)
        self.assertTrue(payload["gate_passed"])
        self.assertEqual(payload["evidence_ids"], ["E1"])
        self.assertEqual(payload["revision"], "r1")
        self.assertTrue(payload["done"])
        self.assertEqual(payload["claims"], {"P1": "covered"})
        self.assertEqual(payload["gates"], {"G1": "passed"})
        self.assertIn("current_phase", payload)
        self.assertIn("next", payload)
        self.assertFalse(payload["dirty_since_evidence"])
        self.assertEqual(payload["scope_violations"], [])
        self.assertEqual(payload["stuck_gates"], {})
        self.assertEqual(payload["open"], {})
        self.assertNotIn("todos", payload, "todos go only to the TodoStore")

    def test_failing_gate_note_is_written_but_not_passed(self):
        stub.seed(self.tmp, claims=["P1"], gates=["G1"])
        payload = self.note(gates=["G1"], command="false", covering="all",
                            claims=["P1"])
        self.assertEqual(payload["exit_code"], 0, "the note was written")
        self.assertTrue(payload["note_ok"])
        self.assertFalse(payload["passed"], "passed mirrors gate_passed")
        self.assertEqual(payload["gate_exit_code"], 1)
        self.assertFalse(payload["gate_passed"])
        self.assertEqual(payload["gates"], {"G1": "pending"})

    def test_partial_gate_does_not_pass(self):
        stub.seed(self.tmp, claims=["P1"], gates=["G1"])
        payload = self.note(gates=["G1"], command="true", covering="wip",
                            claims=["P1"], partial=True)
        self.assertEqual(payload["exit_code"], 0)
        self.assertFalse(payload["passed"])
        self.assertEqual(payload["gate_exit_code"], 0)
        self.assertFalse(payload["gate_passed"])

    def test_core_note_has_no_gate_fields_and_passes(self):
        stub.seed(self.tmp)
        payload = self.note(core="fact — x")
        self.assertEqual(payload["exit_code"], 0)
        self.assertTrue(payload["passed"])
        self.assertTrue(payload["note_ok"])
        self.assertIsNone(payload["gate_exit_code"])
        self.assertIsNone(payload["gate_passed"])
        self.assertTrue(payload["stdout"].startswith("noted "))

    def _spy_engine(self):
        calls = []
        real = tools._engine_call

        def spy(argv, worktree, timeout=tools.TIMEOUT_SECS):
            calls.append(list(argv))
            return real(argv, worktree, timeout=timeout)

        return calls, spy

    def test_note_passes_default_gate_timeout_from_settings(self):
        stub.seed(self.tmp)
        fake = SimpleNamespace(read=lambda k, d=None: 300 if k == "gate_timeout" else d,
                               read_bool=lambda k, d=True: d)
        calls, spy = self._spy_engine()
        with mock.patch.object(tools._load, "settings", return_value=fake), \
                mock.patch.object(tools, "_engine_call", side_effect=spy):
            payload = self.note(core="fact — x")
        self.assertEqual(payload["exit_code"], 0)
        self.assertEqual(calls, [["note", "--core", "fact — x",
                                  "--timeout", "300", "--json"]])

    def test_caller_timeout_overrides_the_setting(self):
        stub.seed(self.tmp)
        fake = SimpleNamespace(read=lambda k, d=None: 300 if k == "gate_timeout" else d,
                               read_bool=lambda k, d=True: d)
        calls, spy = self._spy_engine()
        with mock.patch.object(tools._load, "settings", return_value=fake), \
                mock.patch.object(tools, "_engine_call", side_effect=spy):
            payload = self.note(core="fact — x", timeout=45)
        self.assertEqual(payload["exit_code"], 0)
        argv = calls[0]
        self.assertIn("--timeout", argv)
        self.assertEqual(argv[argv.index("--timeout") + 1], "45")
        self.assertNotIn("300", argv)
        self.assertEqual(argv[-1], "--json")

    def test_note_rejects_bool_timeout_and_non_json_falls_back(self):
        stub.seed(self.tmp)
        bad = self.note(core="fact — x", timeout=True)
        self.assertIn("error", bad)

        fake_envelope = json.dumps({
            "tool": "riel_note", "worktree": self.tmp, "exit_code": 0,
            "passed": True, "stdout": "gate_exit_code: 1 | gate_passed: false\n",
            "stderr": "",
        })
        with mock.patch.object(tools, "_run", return_value=fake_envelope):
            payload = self.note(core="fact — x")
        self.assertTrue(payload["note_ok"])
        self.assertEqual(payload["gate_exit_code"], 1)
        self.assertFalse(payload["gate_passed"])
        self.assertFalse(payload["passed"])

    def test_params_over_max_are_refused_not_truncated(self):
        payload = json.loads(tools.riel_run(
            {"verb": "new", "params": [f"k{i}=v" for i in range(25)],
             "worktree": self.tmp}))
        self.assertEqual(payload["exit_code"], 1)
        self.assertIn("at most 24 entries", payload["error"])


class EngineCallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-enginecall-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_in_process_call_returns_tuple(self):
        stub.seed(self.tmp, claims=["P1"], gates=["G1"])
        code, out, err = tools._engine_call(["run", "list", "--no-todos"], self.tmp)
        self.assertEqual(code, 0, err)
        body = json.loads(out)
        self.assertEqual(body["contracts"][0]["slug"], "run")
        self.assertNotIn("todos", body["contracts"][0])

    def test_engine_exceptions_become_code_and_stderr(self):
        def boom(*args, **kwargs):
            raise RuntimeError("jammed")

        with mock.patch.object(tools, "_engine", return_value=SimpleNamespace(run_verb=boom)):
            code, out, err = tools._engine_call(["run", "list"], self.tmp)
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("RuntimeError: jammed", err)

        def exit2(*args, **kwargs):
            raise SystemExit(2)

        with mock.patch.object(tools, "_engine", return_value=SimpleNamespace(run_verb=exit2)):
            code, _out, _err = tools._engine_call(["bad"], self.tmp)
        self.assertEqual(code, 2)

    def test_subprocess_fallback_uses_timeout_and_never_raises(self):
        proc = SimpleNamespace(returncode=0, stdout="ok", stderr="")
        with mock.patch.object(tools, "_engine", return_value=None), \
                mock.patch.object(tools.subprocess, "run", return_value=proc) as run:
            code, out, err = tools._engine_call(["run", "list"], self.tmp, timeout=7)
        self.assertEqual((code, out, err), (0, "ok", ""))
        args, kwargs = run.call_args
        self.assertEqual(args[0], [sys.executable, str(tools.ENGINE),
                                   "--worktree", self.tmp, "run", "list"])
        self.assertEqual(kwargs["timeout"], 7)

        with mock.patch.object(tools, "_engine", return_value=None), \
                mock.patch.object(tools.subprocess, "run",
                                  side_effect=tools.subprocess.TimeoutExpired("x", 1)):
            code, _out, err = tools._engine_call(["run", "list"], self.tmp, timeout=3)
        self.assertEqual(code, 124)
        self.assertIn("timed out", err)


class RunArgvAndUnknownTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-runv51-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_new_has_no_template_and_status_list_pass_no_todos(self):
        calls = []
        real = tools._engine_call

        def spy(argv, worktree, timeout=tools.TIMEOUT_SECS):
            calls.append(list(argv))
            return real(argv, worktree, timeout=timeout)

        stub.seed(self.tmp, slug="alpha")
        with mock.patch.object(tools, "_engine_call", side_effect=spy):
            tools.riel_run({"verb": "new", "params": ["name=x"], "worktree": self.tmp})
            tools.riel_run({"verb": "status", "run": "alpha", "worktree": self.tmp})
            tools.riel_run({"verb": "list", "run": "alpha", "worktree": self.tmp})
        self.assertEqual(calls[0], ["run", "new", "--param", "name=x"])
        self.assertEqual(calls[1], ["run", "status", "--run", "alpha", "--no-todos"])
        self.assertEqual(calls[2], ["run", "list", "--run", "alpha", "--no-todos"])

    def test_unknown_arguments_are_refused_for_every_tool(self):
        doc = os.path.join(self.tmp, "d.md")
        with open(doc, "w", encoding="utf-8") as fh:
            fh.write("# Doc\n")
        cases = [
            ("riel_project", {"verb": "new", "bogus": 1}),
            ("riel_shape", {"verb": "new", "bogus": 1}),
            ("riel_run", {"verb": "new", "template": "x"}),
            ("riel_note", {"core": "x", "bogus": 1}),
            ("riel_clean", {"bogus": 1}),
            ("riel_check", {"file": doc, "bogus": 1}),
            ("riel_guide", {"bogus": 1}),
        ]
        for tool, args in cases:
            with self.subTest(tool=tool):
                payload = json.loads(tools.HANDLERS[tool](
                    {**args, "worktree": self.tmp}))
                self.assertEqual(payload["exit_code"], 1)
                self.assertIn("unknown parameter", payload["error"])
                self.assertIn("accepted", payload)

    def test_group_off_hint_wording(self):
        fake_hermes({"tools": False})
        try:
            payload = json.loads(tools.HANDLERS["riel_run"](
                {"verb": "status", "worktree": self.tmp}))
        finally:
            drop_fake_hermes()
        self.assertIn(
            "Re-enable it in the Riel chip or with /riel on tools. "
            "The gate switch applies next turn; tool visibility updates on the "
            "next turn's tool catalog.",
            payload["hint"],
        )


class HooksV51Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-hooks-v51-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def seed(self, slug="run", claims=("P1",), gates=("G1",), **extra):
        return stub.seed(self.tmp, claims=list(claims), gates=list(gates),
                         slug=slug, **extra)

    def test_assess_makes_one_list_call_with_no_todos(self):
        self.seed()
        calls = []
        real = hooks.tools._engine_call

        def spy(argv, worktree, timeout=tools.TIMEOUT_SECS):
            calls.append(list(argv))
            return real(argv, worktree, timeout=timeout)

        with mock.patch.object(hooks.tools, "_engine_call", side_effect=spy):
            hooks.assess(self.tmp)
        self.assertEqual(calls, [["run", "list", "--no-todos"]])

    def test_draft_and_done_contracts_never_add_to_counts(self):
        self.seed(slug="active", claims=("P1", "P2"), gates=("G1", "G2"))
        stub.seed(self.tmp, claims=["P3"], gates=["G3"], slug="draft",
                  active=False)
        stub.seed(self.tmp, claims=["P4"], gates=["G4"], slug="finished",
                  done=True)
        facts = hooks.assess(self.tmp)
        self.assertEqual(facts["pending_gates"], 2)
        self.assertEqual(facts["pending_claims"], 2)
        self.assertEqual(facts["gates"], 2, "claims/gates totals over the same set")
        self.assertEqual(facts["claims"], 2)
        message = hooks.nudge_message(self.tmp, facts)
        self.assertIsNotNone(message)
        self.assertIn("2 gate(s)", message)
        self.assertNotIn("3 gate(s)", message)

    def test_broken_contract_is_isolated_and_does_not_abort_the_nudge(self):
        self.seed(slug="active", claims=("P1", "P2"), gates=("G1", "G2"))
        stub.seed(self.tmp, claims=["P3"], gates=["G3"], slug="bad", active=False,
                  error="the bound shaping shp_dead does not exist")
        facts = hooks.assess(self.tmp)
        self.assertEqual(facts["broken_slugs"], ["bad"])
        self.assertIsNone(facts["error"])
        message = hooks.nudge_message(self.tmp, facts)
        self.assertIsNotNone(message)
        self.assertIn("2 gate(s)", message)
        self.assertNotIn("bad", message, "broken_slugs add no noise to the nudge")

    def test_stale_contract_is_reported_without_numeric_counts(self):
        self.seed(slug="auth", claims=("P1",), gates=("G1",),
                  error="stale state: definition changed since r1")
        facts = hooks.assess(self.tmp)
        self.assertTrue(facts["active"])
        self.assertEqual(facts["stale_slugs"], ["auth"])
        self.assertEqual((facts["pending_claims"], facts["pending_gates"]), (0, 0))
        message = hooks.nudge_message(self.tmp, facts)
        self.assertIsNotNone(message)
        self.assertIn("REABRE TODOS", message)

    def test_open_question_waiting_for_owner_silences_the_nudge(self):
        self.seed(slug="wait", claims=("P1",), gates=("G1",),
                  open={"Q1": "open"})
        facts = hooks.assess(self.tmp)
        self.assertEqual(facts["waiting_owner_slugs"], ["wait"])
        self.assertEqual(facts["pending_gates"], 0)
        self.assertTrue(facts["active"])
        self.assertIsNone(hooks.nudge_message(self.tmp, facts))
        # Once the question is closed the same pending gate nudges again.
        self.seed(slug="wait", claims=("P1",), gates=("G1",),
                  open={"Q1": "closed"})
        facts = hooks.assess(self.tmp)
        self.assertEqual(facts["waiting_owner_slugs"], [])
        self.assertIsNotNone(hooks.nudge_message(self.tmp, facts))

    def test_riel_only_changes_never_trigger_the_gate(self):
        self.seed()
        state_file = os.path.join(self.tmp, ".riel", "runs", "run.md")
        self.assertIsNone(hooks.find_worktree([state_file], session_cwd=self.tmp))
        with mock.patch.object(hooks, "_session_cwd", return_value=self.tmp):
            self.assertIsNone(hooks.pre_verify(attempt=0, changed_paths=[state_file]))

    def test_non_riel_change_elsewhere_does_not_fall_back_to_session_cwd(self):
        self.seed()
        other = tempfile.mkdtemp(prefix="riel-other-v51-")
        self.addCleanup(shutil.rmtree, other, True)
        changed = [os.path.join(other, "src", "a.py")]
        self.assertIsNone(hooks.find_worktree(changed, session_cwd=self.tmp))
        with mock.patch.object(hooks, "_session_cwd", return_value=self.tmp):
            self.assertIsNone(hooks.pre_verify(attempt=0, changed_paths=changed))

    def test_code_change_in_the_worktree_nudges(self):
        self.seed()
        changed = [os.path.join(self.tmp, "src", "a.py")]
        self.assertEqual(hooks.find_worktree(changed), os.path.realpath(self.tmp))
        with mock.patch.object(hooks, "_session_cwd", return_value=None):
            result = hooks.pre_verify(attempt=0, changed_paths=changed)
        self.assertIsNotNone(result)
        self.assertEqual(result["action"], "continue")
        self.assertEqual(hooks.find_worktree([], session_cwd=self.tmp),
                         os.path.realpath(self.tmp))

    def test_nudge_texts_are_non_destructive_and_precise(self):
        self.seed(slug="s", claims=("P1",), gates=("G1",),
                  scope_violations=["outside/bad.py"], dirty_since_evidence=True,
                  stale_slugs=[])
        facts = hooks.assess(self.tmp)
        message = hooks.nudge_message(self.tmp, facts)
        self.assertIn("NO reviertas trabajo ajeno", message)
        self.assertIn("ajusta allow: en la Definition", message)
        self.assertNotIn("reviértelos o actualiza", message)
        self.assertIn("la última evidencia aprobada corresponde a otro contenido del árbol",
                      message)
        self.assertIn('riel_note(gates=["G#"], covering="alcance que cubre", claims=["P#"])',
                      message)
        self.assertIn("omite `command`", message)
        self.assertIn("— cmd:", message)
        self.assertIn("`passed`/`gate_passed`", message)
        self.assertNotIn('command: "', message)

        stale_facts = {
            "present": True, "active": True, "error": None,
            "pending_claims": 0, "pending_gates": 0,
            "stale_slugs": ["s"], "dirty_slugs": [], "scope_violations": {},
            "stuck_gates": {}, "pending_details": [], "pending_slugs": [],
            "do_not": [],
        }
        stale_message = hooks.nudge_message(self.tmp, stale_facts)
        self.assertIn('riel_run(verb="rebase", run="s")', stale_message)
        self.assertIn("REABRE TODOS los gates y claims", stale_message)
        self.assertIn("sólo si el cambio de Definition/shaping es intencional",
                      stale_message)


class LedgerV51Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.status = load_module("riel_ledger_v51", DASHBOARD / "ledger_status.py")
        stub.install(cls.status.tools)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-ledger-v51-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_read_runs_uses_no_todos_and_forwards_timeout(self):
        stub.seed(self.tmp, slug="run", claims=["P1"], gates=["G1"])
        calls = []
        real = self.status.tools._engine_call

        def spy(argv, worktree, timeout=tools.TIMEOUT_SECS):
            calls.append((list(argv), timeout))
            return real(argv, worktree, timeout=timeout)

        with mock.patch.object(self.status.tools, "_engine_call", side_effect=spy):
            report = self.status.read_runs(self.tmp, timeout=7)
        self.assertTrue(report["present"])
        self.assertEqual(calls, [(["run", "list", "--no-todos"], 7)])

    def test_read_run_uses_no_todos_and_forwards_timeout(self):
        stub.seed(self.tmp, slug="run", goal="g")
        calls = []
        real = self.status.tools._engine_call

        def spy(argv, worktree, timeout=tools.TIMEOUT_SECS):
            calls.append((list(argv), timeout))
            return real(argv, worktree, timeout=timeout)

        with mock.patch.object(self.status.tools, "_engine_call", side_effect=spy):
            report = self.status.read_run(self.tmp, "run", timeout=9)
        self.assertTrue(report["present"])
        self.assertEqual(calls, [(["run", "status", "--run", "run", "--no-todos"], 9)])

    def test_active_and_pending_consume_only_the_real_shape(self):
        self.assertTrue(self.status._is_active({"status": "active"}))
        self.assertFalse(self.status._is_active({"status": "draft"}))
        self.assertFalse(self.status._is_active({"revision": "r1"}))
        self.assertEqual(self.status._pending({"claims": {"P1": "open",
                                                          "P2": "covered"}},
                                              "claims", "covered"), 1)
        self.assertEqual(self.status._pending({"claims": ["P1"]}, "claims", "covered"), 0)


class TodosV51Test(unittest.TestCase):
    class FakeStore:
        def __init__(self):
            self._items = [{"id": "mine", "content": "u", "status": "pending"}]
            self.revision = 0

        def snapshot(self):
            return {"todos": [dict(r) for r in self._items], "revision": self.revision}

        def write(self, rows):
            self._items = [dict(r) for r in rows]
            self.revision += 1
            return [dict(r) for r in self._items]

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-todos-v51-")
        self.store = self.FakeStore()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_nonempty_unknown_session_never_uses_cli_store(self):
        cli_store = self.FakeStore()
        ctx = SimpleNamespace(_manager=SimpleNamespace(
            _cli_ref=SimpleNamespace(agent=SimpleNamespace(_todo_store=cli_store))))
        server = SimpleNamespace(_sessions={}, _emit=mock.Mock())
        with mock.patch.dict(sys.modules, {"tui_gateway.server": server}):
            self.assertIsNone(todos._store_for(ctx, "absent"))
            self.assertIs(todos._store_for(ctx, ""), cli_store)

    def test_note_sync_keeps_other_contract_and_user_rows(self):
        stub.seed(self.tmp, claims=["P1"], gates=["G1"], slug="alpha")
        stub.seed(self.tmp, claims=["P2"], gates=["G2"], slug="beta",
                  todos=[{"id": "riel-beta-goal", "content": "B", "status": "pending"}])
        with mock.patch.object(todos, "_store_for", return_value=self.store), \
                mock.patch.object(todos, "_publish"):
            json.loads(tools.riel_run({"verb": "activate", "run": "beta",
                                       "worktree": self.tmp}, session_id="s1"))
            before_beta = [dict(r) for r in self.store.snapshot()["todos"]
                           if r["id"].startswith("riel-beta-")]
            payload = json.loads(tools.riel_note(
                {"run": "alpha", "gates": ["G1"], "claims": ["P1"],
                 "command": "true", "covering": "all", "worktree": self.tmp},
                session_id="s1"))
        self.assertEqual(payload["todo_sync"]["status"], "synced")
        rows = {r["id"]: r for r in self.store.snapshot()["todos"]}
        self.assertIn("mine", rows)
        self.assertIn("riel-alpha-goal", rows)
        after_beta = [dict(rows[k]) for k in rows if k.startswith("riel-beta-")]
        self.assertEqual(sorted(after_beta, key=lambda r: r["id"]),
                         sorted(before_beta, key=lambda r: r["id"]))

    def test_attach_never_writes_a_stderr_warning_without_a_store(self):
        payload = {"exit_code": 0, "stdout": "", "stderr": "keep\n"}
        server = SimpleNamespace(_sessions={}, _emit=mock.Mock())
        with mock.patch.dict(sys.modules, {"tui_gateway.server": server}):
            out = todos.attach(payload, items=[], session_id="absent")
        self.assertNotIn("todo_sync", out)
        self.assertEqual(out["stderr"], "keep\n")


class SchemaV51Test(unittest.TestCase):
    def schema(self, name):
        return next(s for s in schemas.SCHEMAS if s["name"] == name)

    def test_worktree_description_is_the_exact_one(self):
        expected = (
            "Absolute path to the worktree whose .riel/ state to use. Omit to "
            "resolve the session's working directory (recorded terminal cwd, "
            "TERMINAL_CWD or process cwd). Pass an absolute path explicitly when "
            "targeting another checkout."
        )
        self.assertEqual(schemas._WORKTREE["description"], expected)
        for schema in schemas.SCHEMAS:
            self.assertEqual(schema["parameters"]["properties"]["worktree"],
                             schemas._WORKTREE, schema["name"])

    def test_every_schema_closes_additional_properties(self):
        for schema in schemas.SCHEMAS:
            self.assertIs(schema["parameters"].get("additionalProperties"), False,
                          schema["name"])

    def test_run_schema_drops_template_and_tells_the_rebase_truth(self):
        run = self.schema("riel_run")
        props = run["parameters"]["properties"]
        self.assertNotIn("template", props)
        self.assertIn("REOPENS ALL gates and claims", run["description"])
        self.assertIn("RUTA.md", run["description"])
        self.assertIn("mi-slug.md", run["description"])
        self.assertEqual(
            props["run"]["description"],
            "Slug in .riel/runs/ (or path). Omit when only one contract matches; "
            "pass on validate/activate/rebase/status/slice when several exist. "
            "Optional filter on list.",
        )

    def test_note_schema_covers_the_v51_contract(self):
        note = self.schema("riel_note")
        props = note["parameters"]["properties"]
        self.assertEqual(props["timeout"]["type"], "integer")
        self.assertEqual(props["claims"]["type"], "array")
        text = note["description"]
        for phrase in ("omit command", "— cmd:", "covering is required",
                       "One note = one kind", "core_slot", "settled_by",
                       "evidence", "timeout", "gate_exit_code 124",
                       "passed == gate_passed"):
            self.assertIn(phrase, text, phrase)
        self.assertLessEqual(len(text.split()), 170)

    def test_shape_clean_check_and_guide_descriptions(self):
        shape = self.schema("riel_shape")["description"]
        self.assertIn("7 sections", shape)
        self.assertIn("— source:", shape)
        self.assertIn("warning, not an error", shape)
        clean = self.schema("riel_clean")["description"]
        self.assertNotIn("run.md", clean)
        self.assertIn(".run.lock and archive/", clean)
        check = self.schema("riel_check")["description"]
        self.assertIn("does NOT replace", check)
        guide = self.schema("riel_guide")["description"]
        self.assertIn("SECTION OUTLINE", guide)
        self.assertIn("full=true", guide)


if __name__ == "__main__":
    unittest.main()
