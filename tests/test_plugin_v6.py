"""Unit tests for the v6 plugin layer — envelope, dispatch calls, aliases.

The real engine is NOT used here: `tools._call_engine` is mocked so these
tests pin the plugin contract exactly (request shape, envelope, flattening,
parameter validation, timeout/settings plumbing). The real engine is exercised
by `test_plugin_v6_integration.py`.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PLUGIN = REPO / "hermes_plugin" / "riel"

sys.path.insert(0, str(REPO))

from hermes_plugin.riel import _load, tools  # noqa: E402

TOOLS = ("riel_guide", "riel_project", "riel_shape", "riel_run", "riel_note",
         "riel_clean")


def settings_stub(gate_timeout=120, sync_todos=True):
    fake = SimpleNamespace()
    fake.read = lambda key, default=None: (
        gate_timeout if key == "gate_timeout" else default)
    fake.read_bool = lambda key, default=True: (
        sync_todos if key == "sync_todos" else default)
    return fake


def status_contract(slug="alpha", lifecycle="active", done=False, **overrides):
    contract = {
        "slug": slug,
        "title": "Title",
        "objective": "Objective",
        "lifecycle": lifecycle,
        "done": done,
        "rev": 1,
        "current_phase": "F1",
        "ready_phases": ["F1"],
        "next": "run G1 (tests)",
        "claims": {"P1": "open"},
        "gates": {"G1": "pending"},
        "open": {},
        "scope_violations": [],
        "stuck_gates": {},
        "evidence": {"total": 1, "counted": 0},
        "shaping": None,
        "shaping_changed": False,
        "focus": {"phase": "F1", "deliverable": "x",
                  "pending_gates": [{"id": "G1", "label": "tests", "cmd": "true"}],
                  "open_claims": [{"id": "P1", "text": "works"}],
                  "do_not": [], "open_questions": []},
        "lifecycle_reason": None,
        "superseded_by": None,
        "path": f".riel/runs/{slug}.json",
    }
    contract.update(overrides)
    return contract


def gate_result(passed=False, gate_passed=False, contract=None, **overrides):
    contract = contract or status_contract(
        claims={"P1": "covered" if passed else "open"},
        gates={"G1": "passed" if passed else "pending"},
        done=passed,
        lifecycle="done" if passed else "active",
    )
    result = {
        "ok": True,
        "passed": passed,
        "gate_passed": gate_passed,
        "exit_code": 0 if passed else 1,
        "evidence_ids": ["E1"],
        "results": [{
            "evidence": "E1",
            "gates": ["G1"],
            "claims": ["P1"] if passed else [],
            "command": "true" if passed else "false",
            "exit_code": 0 if passed else 1,
            "passed": passed,
            "out_tail": "ok" if passed else "boom",
        }],
        "contract": contract,
        "scope_violations": ["outside/bad.py"],
    }
    result.update(overrides)
    return result


def text_result(contract=None, question_id=None, passed=True):
    result = {"ok": True, "passed": passed,
              "contract": contract or status_contract()}
    if question_id is not None:
        result["question_id"] = question_id
    return result


class ScriptTmpTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-v6-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def call(self, handler, args, **kwargs):
        raw = handler({**args, "worktree": self.tmp}, **kwargs)
        self.assertIsInstance(raw, str)
        return json.loads(raw)


class EnvelopeAndUnknownTest(ScriptTmpTestCase):
    def test_every_tool_refuses_unknown_parameters_before_engine(self):
        for name in TOOLS:
            with self.subTest(tool=name):
                with mock.patch.object(tools, "_call_engine",
                                       side_effect=AssertionError("engine touched")):
                    payload = self.call(tools.HANDLERS[name], {"definitely_bogus": 1})
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["tool"], name)
                self.assertEqual(payload["worktree"], self.tmp)
                self.assertIn(
                    f"unknown parameter 'definitely_bogus' for {name} (accepted:",
                    payload["error"])
                self.assertEqual(payload["accepted"], list(tools.ACCEPTED[name]))

    def test_every_engine_failure_becomes_ok_false_without_raising(self):
        cases = {
            "riel_project": {"verb": "status"},
            "riel_shape": {"verb": "list"},
            "riel_run": {"verb": "status", "slug": "a"},
            "riel_note": {"slug": "a", "text": "hi"},
            "riel_clean": {},
        }
        with mock.patch.object(tools, "_call_engine",
                               return_value={"ok": False, "error": "boom"}):
            for name, args in cases.items():
                with self.subTest(tool=name):
                    payload = self.call(tools.HANDLERS[name], args)
                    self.assertEqual(payload, {
                        "tool": name, "worktree": self.tmp,
                        "ok": False, "error": "boom",
                    })

    def test_handler_exception_is_captured_as_ok_false(self):
        with mock.patch.object(tools, "_call_engine",
                               side_effect=RuntimeError("jammed")):
            payload = self.call(tools.riel_run, {"verb": "status", "slug": "a"})
        self.assertFalse(payload["ok"])
        self.assertIn("RuntimeError: jammed", payload["error"])


class NoteHandlerTest(ScriptTmpTestCase):
    def test_gate_note_flattens_contract_and_keeps_ok_and_passed_distinct(self):
        contract = status_contract(
            open={"Q1": "closed"},
            todos=[{"id": "riel-alpha-goal", "content": "x", "status": "pending"}],
        )
        result = gate_result(passed=False, gate_passed=False, contract=contract)
        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(sync_todos=False)), \
                mock.patch.object(tools, "_call_engine", return_value=result) as engine:
            payload = self.call(tools.riel_note, {
                "slug": "alpha", "gates": ["G1"], "worktree": self.tmp,
            })
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["passed"])
        self.assertFalse(payload["gate_passed"])
        self.assertNotIn("view", payload)
        self.assertEqual(payload["evidence_ids"], ["E1"])
        self.assertEqual(payload["results"][0]["evidence"], "E1")
        self.assertNotIn("command", payload["results"][0])
        self.assertFalse(payload["done"])
        self.assertEqual(payload["lifecycle"], "active")
        self.assertEqual(payload["claims"], {"P1": "open"})
        self.assertEqual(payload["gates"], {"G1": "pending"})
        self.assertEqual(payload["open"], {"Q1": "closed"})
        self.assertEqual(payload["scope_violations"], ["outside/bad.py"])
        self.assertEqual(payload["current_phase"], "F1")
        self.assertEqual(payload["next"], "run G1 (tests)")
        self.assertNotIn("todos", payload)
        self.assertNotIn("contract", payload)
        for value in payload.values():
            self.assertFalse(
                isinstance(value, str) and value.strip().startswith("{"),
                "nested JSON strings are forbidden in the envelope",
            )
        args, kwargs = engine.call_args
        self.assertEqual(args[:2], ("note", "write"))
        engine_args = args[2]
        self.assertEqual(engine_args["slug"], "alpha")
        self.assertEqual(engine_args["gates"], ["G1"])
        self.assertEqual(engine_args["default_timeout"], 120)
        self.assertEqual(args[3], self.tmp)
        self.assertEqual(kwargs["timeout"], 150.0)

    def test_gate_note_passing_sets_passed_and_gate_passed_true(self):
        result = gate_result(passed=True, gate_passed=True)
        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(sync_todos=False)), \
                mock.patch.object(tools, "_call_engine", return_value=result):
            payload = self.call(tools.riel_note, {"slug": "alpha", "gates": ["G1"]})
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["passed"])
        self.assertTrue(payload["gate_passed"])
        self.assertTrue(payload["done"])
        self.assertEqual(payload["lifecycle"], "done")

    def test_text_open_close_notes_are_compact_and_return_question_id(self):
        contract = status_contract(open={"Q1": "open"})
        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(sync_todos=False)), \
                mock.patch.object(tools, "_call_engine",
                                  return_value=text_result(contract, question_id="Q1")):
            payload = self.call(tools.riel_note, {"slug": "alpha", "open": "Q?"})
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["passed"])
        self.assertEqual(payload["question_id"], "Q1")
        self.assertEqual(payload["done"], False)
        self.assertEqual(payload["lifecycle"], "active")
        self.assertEqual(payload["open"], {"Q1": "open"})
        self.assertNotIn("contract", payload)
        self.assertNotIn("todos", payload)
        self.assertLess(len(json.dumps(payload, ensure_ascii=False)), 1500)

        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(sync_todos=False)), \
                mock.patch.object(tools, "_call_engine",
                                  return_value=text_result(status_contract())):
            payload = self.call(tools.riel_note, {"slug": "alpha", "text": "hi"})
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["passed"])
        self.assertNotIn("question_id", payload)

    def test_close_and_evidence_integers_are_normalized_to_strings(self):
        res = text_result(status_contract(open={"Q1": "closed"}), question_id="Q1")
        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(sync_todos=False)), \
                mock.patch.object(tools, "_call_engine", return_value=res) as engine:
            payload = self.call(tools.riel_note, {
                "slug": "alpha", "close": 1, "answer": "yes",
            })
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["question_id"], "Q1")
        engine_args = engine.call_args[0][2]
        self.assertEqual(engine_args["close"], "1")
        self.assertIsInstance(engine_args["close"], str)
        self.assertEqual(engine_args["answer"], "yes")

        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(sync_todos=False)), \
                mock.patch.object(tools, "_call_engine", return_value=res) as engine:
            self.call(tools.riel_note, {
                "slug": "alpha", "close": "Q5", "evidence": 5,
            })
        engine_args = engine.call_args[0][2]
        self.assertEqual(engine_args["evidence"], "5")
        self.assertIsInstance(engine_args["evidence"], str)
        self.assertEqual(engine_args["close"], "Q5")

    def test_default_timeout_from_settings_and_caller_override(self):
        res = text_result(status_contract())
        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(gate_timeout=300,
                                                          sync_todos=False)), \
                mock.patch.object(tools, "_call_engine", return_value=res) as engine:
            self.call(tools.riel_note, {"slug": "alpha", "text": "hi"})
        args, kwargs = engine.call_args
        self.assertEqual(args[2]["default_timeout"], 300)
        self.assertNotIn("timeout", args[2])
        self.assertEqual(kwargs["timeout"], 330.0)

        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(gate_timeout=300,
                                                          sync_todos=False)), \
                mock.patch.object(tools, "_call_engine", return_value=res) as engine:
            self.call(tools.riel_note, {"slug": "alpha", "text": "hi", "timeout": 45})
        args, kwargs = engine.call_args
        self.assertEqual(args[2]["timeout"], 45)
        self.assertEqual(args[2]["default_timeout"], 300)
        self.assertEqual(kwargs["timeout"], 75.0)

    def test_run_alias_and_conflict_and_type_errors(self):
        res = text_result(status_contract())
        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(sync_todos=False)), \
                mock.patch.object(tools, "_call_engine", return_value=res) as engine:
            payload = self.call(tools.riel_note, {"run": "alpha", "text": "hi"})
        self.assertTrue(payload["ok"])
        engine_args = engine.call_args[0][2]
        self.assertEqual(engine_args["slug"], "alpha")
        self.assertNotIn("run", engine_args)

        with mock.patch.object(tools, "_call_engine",
                               side_effect=AssertionError("engine touched")):
            conflict = self.call(tools.riel_note, {
                "slug": "alpha", "run": "beta", "text": "hi",
            })
            bad_gates = self.call(tools.riel_note, {"gates": "G1", "slug": "a"})
            bad_timeout = self.call(tools.riel_note, {
                "text": "hi", "timeout": True, "slug": "a",
            })
        self.assertFalse(conflict["ok"])
        self.assertIn("disagree", conflict["error"])
        self.assertIn("array of strings", bad_gates["error"])
        self.assertIn("timeout", bad_timeout["error"])


class RunHandlerTest(ScriptTmpTestCase):
    def test_slug_run_alias_and_conflict(self):
        res = {"ok": True, "contract": status_contract("alpha")}
        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(sync_todos=False)), \
                mock.patch.object(tools, "_call_engine", return_value=res) as engine:
            payload = self.call(tools.riel_run, {"verb": "status", "run": "alpha"})
            self.assertEqual(engine.call_args[0][2], {"slug": "alpha"})
            payload_same = self.call(tools.riel_run, {
                "verb": "status", "slug": "alpha", "run": "alpha",
            })
        self.assertTrue(payload["ok"])
        self.assertTrue(payload_same["ok"])
        with mock.patch.object(tools, "_call_engine",
                               side_effect=AssertionError("engine touched")):
            conflict = self.call(tools.riel_run, {
                "verb": "status", "slug": "alpha", "run": "beta",
            })
        self.assertFalse(conflict["ok"])
        self.assertIn("disagree", conflict["error"])

    def test_create_builds_spec_with_shortcuts_and_strips_todos(self):
        contract = status_contract(
            "demo", todos=[{"id": "riel-demo-goal", "content": "x",
                            "status": "pending"}])
        res = {"ok": True, "contract": contract, "warnings": ["gate unfrozen"]}
        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(sync_todos=False)), \
                mock.patch.object(tools, "_call_engine", return_value=res) as engine:
            payload = self.call(tools.riel_run, {
                "verb": "create", "slug": "demo", "objective": "Obj",
                "title": "Title", "spec": {"context": "ctx"}, "activate": True,
                "force": True,
            })
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["contract"]["slug"], "demo")
        self.assertNotIn("todos", payload["contract"])
        self.assertNotIn("view", payload)
        self.assertNotIn("view", payload["contract"])
        self.assertEqual(payload["warnings"], ["gate unfrozen"])
        engine_args = engine.call_args[0][2]
        self.assertEqual(engine_args["slug"], "demo")
        self.assertTrue(engine_args["activate"])
        self.assertTrue(engine_args["force"])
        self.assertEqual(engine_args["spec"], {
            "context": "ctx", "objective": "Obj", "title": "Title",
        })

    def test_all_twelve_verbs_map_to_engine_args_and_responses(self):
        def fake_engine(resource, action, args, worktree, timeout=60.0):
            if action == "list":
                return {"ok": True, "contracts": [
                    {"slug": "s", "lifecycle": "active",
                     "todos": [{"id": "x"}]}]}
            if action == "validate":
                return {"ok": True, "valid": True, "issues": [],
                        "warnings": ["w"]}
            if action == "slice":
                return {"ok": True, "slice": {"slug": "s",
                                              "phase": {"id": "F1"}}}
            if action == "archive":
                return {"ok": True, "archived_slug": "s",
                        "archived_to": ".riel/archive/20260101T000000"}
            return {"ok": True, "contract": status_contract("s"),
                    "reopened_gates": ["G1"] if action == "update" else []}

        cases = [
            ("create", {"slug": "s", "spec": {"objective": "o"}}),
            ("status", {"slug": "s"}),
            ("list", {}),
            ("validate", {"spec": {"objective": "o"}}),
            ("validate", {"slug": "s"}),
            ("update", {"slug": "s", "spec": {"title": "T"},
                        "activate": True, "reset_baseline": True}),
            ("activate", {"slug": "s"}),
            ("pause", {"slug": "s", "reason": "later"}),
            ("resume", {"slug": "s"}),
            ("supersede", {"slug": "s", "by": "next"}),
            ("abandon", {"slug": "s", "reason": "done"}),
            ("archive", {"slug": "s"}),
            ("slice", {"slug": "s", "phase": "F1"}),
        ]
        with mock.patch.object(tools._load, "settings",
                               return_value=settings_stub(sync_todos=False)), \
                mock.patch.object(tools, "_call_engine", side_effect=fake_engine) as engine:
            for verb, extra in cases:
                with self.subTest(verb=verb, extra=extra):
                    engine.reset_mock()
                    payload = self.call(tools.riel_run, {"verb": verb, **extra})
                    self.assertTrue(payload["ok"], payload)
                    args = engine.call_args[0]
                    self.assertEqual(args[0], "run")
                    self.assertEqual(args[1], verb)
                    engine_args = args[2]
                    if verb == "list":
                        self.assertEqual(engine_args, {})
                        self.assertNotIn("todos", payload["contracts"][0])
                    elif verb == "validate":
                        self.assertTrue(payload["valid"])
                        self.assertEqual(payload["warnings"], ["w"])
                    elif verb == "slice":
                        self.assertEqual(payload["slice"]["phase"]["id"], "F1")
                    elif verb == "archive":
                        self.assertEqual(payload["archived_slug"], "s")
                        self.assertEqual(payload["archived_to"],
                                         ".riel/archive/20260101T000000")
                    else:
                        self.assertIn("contract", payload)
                        self.assertNotIn("todos", payload["contract"])
                        self.assertNotIn("view", payload)
                    self.assertNotIn("view", payload)
                    if verb in ("create", "update", "activate", "resume"):
                        self.assertEqual(engine_args.get("slug"), "s")
                        self.assertTrue(engine_args.get("include_todos"))
                    if verb == "update":
                        self.assertEqual(payload["reopened_gates"], ["G1"])
                        self.assertEqual(engine_args["activate"], True)
                        self.assertEqual(engine_args["reset_baseline"], True)
                    if verb == "pause":
                        self.assertEqual(engine_args, {"slug": "s", "reason": "later"})
                    if verb == "abandon":
                        self.assertEqual(engine_args, {"slug": "s", "reason": "done"})
                    if verb == "supersede":
                        self.assertEqual(engine_args, {"slug": "s", "by": "next"})
                    if verb == "slice":
                        self.assertEqual(engine_args, {"slug": "s", "phase": "F1"})
                    if verb == "status":
                        self.assertEqual(engine_args, {"slug": "s"})
                    if verb == "validate" and "spec" in extra:
                        self.assertEqual(engine_args["spec"], {"objective": "o"})
                    if verb == "validate" and "slug" in extra:
                        self.assertEqual(engine_args, {"slug": "s"})

    def test_invalid_verbs_and_missing_operands_are_clean_errors(self):
        with mock.patch.object(tools, "_call_engine",
                               side_effect=AssertionError("engine touched")):
            rebase = self.call(tools.riel_run, {"verb": "rebase", "slug": "s"})
            no_phase = self.call(tools.riel_run, {"verb": "slice", "slug": "s"})
            no_by = self.call(tools.riel_run, {"verb": "supersede", "slug": "s"})
            no_slug = self.call(tools.riel_run, {"verb": "update", "spec": {}})
        self.assertFalse(rebase["ok"])
        self.assertIn("unsupported verb", rebase["error"])
        self.assertEqual(rebase["allowed"], list(tools.RUN_VERBS))
        self.assertIn("phase", no_phase["error"])
        self.assertIn("by", no_by["error"])
        self.assertIn("slug", no_slug["error"])


class ShapeProjectCleanTest(ScriptTmpTestCase):
    def test_shape_verbs_map_and_unwrap(self):
        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "shape": {"slug": "s"}, "valid": True,
            "warnings": ["w"],
        }) as engine:
            created = self.call(tools.riel_shape, {
                "verb": "create", "slug": "s", "spec": {"decided_by": "owner"},
                "question": "Q?", "answer": "A!", "force": True,
            })
        self.assertTrue(created["ok"])
        self.assertEqual(created["shape"], {"slug": "s"})
        self.assertTrue(created["valid"])
        self.assertNotIn("view", created)
        args = engine.call_args[0]
        self.assertEqual(args[:2], ("shape", "create"))
        self.assertEqual(args[2]["slug"], "s")
        self.assertEqual(args[2]["spec"], {
            "decided_by": "owner", "question": "Q?", "answer": "A!",
        })
        self.assertTrue(args[2]["force"])

        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "shape": {"slug": "s"}, "valid": False,
            "issues": ["bad"], "warnings": [],
        }) as engine:
            updated = self.call(tools.riel_shape, {
                "verb": "update", "slug": "s", "spec": {"answer": "new"},
                "allow_invalid": True,
            })
        self.assertFalse(updated["valid"])
        self.assertEqual(updated["issues"], ["bad"])
        self.assertNotIn("view", updated)
        args = engine.call_args[0]
        self.assertEqual(args[1], "update")
        self.assertTrue(args[2]["allow_invalid"])

        # v6.1: create/update forward `path` when the engine returns it, and
        # NEVER forward a `view` key even if a stale engine still emits one.
        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "shape": {"slug": "s", "path": ".riel/shapings/s.md"},
            "valid": True, "path": ".riel/shapings/s.md", "view": ".riel/x.md",
        }):
            created_path = self.call(tools.riel_shape, {
                "verb": "create", "slug": "s", "spec": {"decided_by": "owner"},
            })
        self.assertEqual(created_path["path"], ".riel/shapings/s.md")
        self.assertNotIn("view", created_path)

        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "valid": False, "issues": ["x"], "warnings": [],
        }) as engine:
            validated = self.call(tools.riel_shape, {"verb": "validate", "slug": "s"})
        self.assertFalse(validated["valid"])
        self.assertEqual(engine.call_args[0][2], {"slug": "s"})

        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "shape": {"slug": "s", "path": ".riel/shapings/s.md"},
            "valid": True, "issues": [], "warnings": [],
            "path": ".riel/shapings/s.md",
            "markdown": "<!-- riel-shape id:shp_1 -->\n# Shaping: s\n",
        }) as engine:
            status = self.call(tools.riel_shape, {"verb": "status", "slug": "s"})
        self.assertEqual(status["path"], ".riel/shapings/s.md")
        self.assertEqual(status["markdown"],
                         "<!-- riel-shape id:shp_1 -->\n# Shaping: s\n")
        self.assertNotIn("view", status)
        self.assertEqual(engine.call_args[0][2], {"slug": "s"})

        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "shapes": [{"slug": "s"}],
        }) as engine:
            listed = self.call(tools.riel_shape, {"verb": "list"})
        self.assertEqual(listed["shapes"], [{"slug": "s"}])
        self.assertEqual(engine.call_args[0][2], {})

        bad = self.call(tools.riel_shape, {"verb": "new"})
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["allowed"], list(tools.SHAPE_VERBS))

    def test_project_verbs_map_and_unwrap(self):
        project = {"title": "P", "done": False, "next": "S1", "nodes": []}
        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "project": project,
        }) as engine:
            created = self.call(tools.riel_project, {
                "verb": "create", "title": "P", "nodes": [{"title": "S1"}],
                "force": True,
            })
        self.assertTrue(created["ok"])
        self.assertEqual(created["project"], project)
        args = engine.call_args[0]
        self.assertEqual(args[:2], ("project", "create"))
        self.assertEqual(args[2]["spec"], {
            "title": "P", "nodes": [{"title": "S1"}],
        })
        self.assertTrue(args[2]["force"])

        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "project": project,
        }) as engine:
            updated = self.call(tools.riel_project, {
                "verb": "update", "title": "P2",
                "spec": {"nodes": [{"title": "S1"}]},
            })
        self.assertTrue(updated["ok"])
        self.assertEqual(engine.call_args[0][2]["title"], "P2")

        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "project": project,
        }) as engine:
            status = self.call(tools.riel_project, {"verb": "status"})
        self.assertEqual(status["project"], project)
        self.assertEqual(engine.call_args[0][2], {})

        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "valid": True, "issues": [], "warnings": ["w"],
        }) as engine:
            validated = self.call(tools.riel_project, {
                "verb": "validate", "spec": {"nodes": [{"title": "S1"}]},
            })
        self.assertTrue(validated["valid"])
        self.assertEqual(engine.call_args[0][2]["spec"],
                         {"nodes": [{"title": "S1"}]})
        bad = self.call(tools.riel_project, {"verb": "new"})
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["allowed"], list(tools.PROJECT_VERBS))

    def test_clean_defaults_to_archive_and_flattens_engine_fields(self):
        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "cleaned": False, "message": "nothing to clean",
            "worktree": self.tmp,
        }) as engine:
            payload = self.call(tools.riel_clean, {})
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["cleaned"])
        self.assertEqual(payload["message"], "nothing to clean")
        self.assertEqual(engine.call_args[0][:2], ("clean", "run"))
        self.assertEqual(engine.call_args[0][2], {"force": False})

        with mock.patch.object(tools, "_call_engine", return_value={
            "ok": True, "cleaned": True, "archived": True,
            "archived_to": ".riel/archive/20260101T000000",
            "restore": "cp -a ...", "worktree": self.tmp,
        }) as engine:
            payload = self.call(tools.riel_clean, {"force": True})
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["cleaned"])
        self.assertTrue(payload["archived"])
        self.assertEqual(payload["archived_to"], ".riel/archive/20260101T000000")
        self.assertEqual(payload["tool"], "riel_clean")
        self.assertEqual(engine.call_args[0][2], {"force": True})


class EngineCallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-engine-call-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.old_module = tools._ENGINE["module"]
        self.old_engine = tools.ENGINE
        tools._ENGINE["module"] = None

    def tearDown(self):
        tools._ENGINE["module"] = self.old_module
        tools.ENGINE = self.old_engine

    def test_in_process_dispatch_request_shape_and_result(self):
        seen = {}

        def dispatch(request, worktree):
            seen["request"] = request
            seen["worktree"] = worktree
            return {"ok": True, "answer": 42}

        tools._ENGINE["module"] = SimpleNamespace(dispatch=dispatch)
        result = tools._call_engine("run", "status", {"slug": "alpha"},
                                    self.tmp, timeout=5)
        self.assertEqual(result, {"ok": True, "answer": 42})
        self.assertEqual(seen["request"], {
            "resource": "run", "action": "status",
            "args": {"slug": "alpha"},
        })
        self.assertEqual(seen["worktree"], self.tmp)

    def test_dispatch_exception_and_non_dict_never_raise(self):
        def boom(request, worktree):
            raise RuntimeError("jammed")

        tools._ENGINE["module"] = SimpleNamespace(dispatch=boom)
        result = tools._call_engine("run", "list", {}, self.tmp)
        self.assertFalse(result["ok"])
        self.assertIn("RuntimeError: jammed", result["error"])

        tools._ENGINE["module"] = SimpleNamespace(dispatch=lambda r, w: ["nope"])
        result = tools._call_engine("run", "list", {}, self.tmp)
        self.assertFalse(result["ok"])
        self.assertIn("object", result["error"])

    def test_subprocess_fallback_uses_json_request_and_timeout(self):
        proc = SimpleNamespace(returncode=0,
                               stdout=json.dumps({"ok": True, "x": 1}),
                               stderr="")
        with mock.patch.object(tools, "_engine", return_value=None), \
                mock.patch.object(tools.subprocess, "run", return_value=proc) as run:
            result = tools._call_engine("run", "status", {"slug": "a"},
                                        self.tmp, timeout=7)
        self.assertEqual(result, {"ok": True, "x": 1})
        args, kwargs = run.call_args
        request = json.dumps({"resource": "run", "action": "status",
                              "args": {"slug": "a"}}, ensure_ascii=False)
        self.assertEqual(args[0], [sys.executable, str(tools.ENGINE),
                                   "--worktree", self.tmp, request])
        self.assertEqual(kwargs["timeout"], 7)
        self.assertEqual(kwargs["cwd"], self.tmp)

    def test_subprocess_fallback_handles_bad_json_timeout_and_errors(self):
        proc = SimpleNamespace(returncode=1, stdout="not json", stderr="bad stuff")
        with mock.patch.object(tools, "_engine", return_value=None), \
                mock.patch.object(tools.subprocess, "run", return_value=proc):
            result = tools._call_engine("run", "list", {}, self.tmp)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "bad stuff")

        with mock.patch.object(tools, "_engine", return_value=None), \
                mock.patch.object(
                    tools.subprocess, "run",
                    side_effect=tools.subprocess.TimeoutExpired("x", 1)):
            result = tools._call_engine("run", "list", {}, self.tmp, timeout=3)
        self.assertFalse(result["ok"])
        self.assertIn("timed out", result["error"])

        with mock.patch.object(tools, "_engine", return_value=None), \
                mock.patch.object(
                    tools.subprocess, "run",
                    side_effect=FileNotFoundError("no python")):
            result = tools._call_engine("run", "list", {}, self.tmp)
        self.assertFalse(result["ok"])
        self.assertIn("FileNotFoundError", result["error"])


class LoadResolverTest(unittest.TestCase):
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

        with mock.patch.object(_load, "_recorded", side_effect=mapping.get):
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


if __name__ == "__main__":
    unittest.main()
