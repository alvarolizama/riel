"""Regression tests for the `pre_verify` gate (Riel v6 semantics).

Stdlib-only and Hermes-free: `tools._call_engine` is mocked to return the
engine's `run list` response shape, and the hook is driven through the public
functions. A contract counts only when `lifecycle == "active"` and `done` is
false; a run with an open question waits for its owner; messages never mention
`rebase`, `stale` or `reviértelos`.
"""

import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import MappingProxyType
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PLUGIN = REPO / "hermes_plugin" / "riel"

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))

from hermes_plugin.riel import hooks  # noqa: E402


def fake_hermes(values=None):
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
    return live


def drop_fake_hermes():
    for name in list(sys.modules):
        if name.startswith("hermes_cli"):
            sys.modules.pop(name, None)


def contract(slug="demo", lifecycle="active", done=False, claims=None, gates=None,
             open_=None, scope=None, stuck=None, focus=None, error=None):
    data = {
        "slug": slug,
        "lifecycle": lifecycle,
        "done": done,
        "rev": 1,
        "claims": claims if claims is not None else {"P1": "open"},
        "gates": gates if gates is not None else {"G1": "pending"},
        "open": open_ if open_ is not None else {},
        "scope_violations": scope or [],
        "stuck_gates": stuck or {},
        "current_phase": "F1",
        "ready_phases": ["F1"],
        "next": "run G1",
        "focus": focus if focus is not None else {
            "phase": "F1", "pending_gates": [], "open_claims": [], "do_not": [],
        },
    }
    if error is not None:
        data["error"] = error
    return data


def listing(*contracts):
    return {"ok": True, "contracts": list(contracts)}


class GateTestCase(unittest.TestCase):
    def setUp(self):
        self.live = fake_hermes({})
        hooks.SETTINGS.update({"enabled": True, "attempts": 1})
        self.tmp = tempfile.mkdtemp(prefix="riel-gate-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def tearDown(self):
        drop_fake_hermes()

    def make_worktree(self):
        root = tempfile.mkdtemp(prefix="riel-gate-wt-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        runs = Path(root) / ".riel" / "runs"
        runs.mkdir(parents=True)
        (runs / "demo.json").write_text('{"slug": "demo"}', encoding="utf-8")
        return root

    def engine(self, result):
        return mock.patch.object(hooks.tools, "_call_engine", return_value=result)

    def assert_safe_message(self, message):
        lowered = message.lower()
        for word in ("rebase", "stale", "reviértelos"):
            self.assertNotIn(word, lowered, message)


class FindWorktreeTest(GateTestCase):
    def test_walks_up_from_an_edited_file(self):
        root = self.make_worktree()
        nested = Path(root) / "lib" / "nested" / "file.ex"
        worktree = hooks.find_worktree([str(nested)])
        self.assertEqual(worktree, os.path.realpath(root))

    def test_no_run_anywhere_returns_none(self):
        other = tempfile.mkdtemp(prefix="riel-untracked-")
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        self.assertIsNone(hooks.find_worktree([str(Path(other) / "a.py")]))

    def test_a_worktree_without_runs_is_never_gated(self):
        ledger = Path(self.tmp) / ".riel" / "ledger.md"
        ledger.parent.mkdir(parents=True)
        ledger.write_text("# old ledger\n", encoding="utf-8")
        self.assertIsNone(hooks.find_worktree([str(Path(self.tmp) / "a.py")]))

    def test_session_cwd_is_used_when_it_carries_a_run(self):
        root = self.make_worktree()
        self.assertEqual(hooks.find_worktree([], session_cwd=root), os.path.realpath(root))

    def test_edited_files_win_over_the_session_cwd(self):
        mine = self.make_worktree()
        other = self.make_worktree()
        worktree = hooks.find_worktree(
            [str(Path(other) / "lib" / "a.ex")], session_cwd=mine)
        self.assertEqual(worktree, os.path.realpath(other))

    def test_junk_inputs_never_raise(self):
        for changed, cwd in ((None, None), ([], ""), ([None, 1], None), ([""], "   ")):
            with self.subTest(changed=changed, cwd=cwd):
                self.assertIsNone(hooks.find_worktree(changed, session_cwd=cwd))

    def test_riel_paths_are_ignored(self):
        root = self.make_worktree()
        state_file = str(Path(root) / ".riel" / "runs" / "demo.json")
        self.assertIsNone(hooks.find_worktree([state_file], session_cwd=root))


class AssessTest(GateTestCase):
    def test_one_list_call_counts_active_pending_contracts(self):
        root = self.make_worktree()
        result = listing(contract(claims={"P1": "open", "P2": "open"},
                                  gates={"G1": "pending"}))
        with self.engine(result) as engine:
            facts = hooks.assess(root)
        engine.assert_called_once_with("run", "list", {}, os.path.realpath(root))
        self.assertTrue(facts["present"])
        self.assertTrue(facts["active"])
        self.assertEqual(facts["claims"], 2)
        self.assertEqual(facts["gates"], 1)
        self.assertEqual(facts["pending_claims"], 2)
        self.assertEqual(facts["pending_gates"], 1)
        self.assertEqual(facts["pending_slugs"], ["demo"])
        self.assertEqual(facts["contracts"], 1)
        self.assertIsNone(facts["error"])

    def test_passing_gate_closes_claims_and_clears_nudge(self):
        root = self.make_worktree()
        result = listing(contract(claims={"P1": "covered"}, gates={"G1": "passed"}))
        with self.engine(result):
            facts = hooks.assess(root)
        self.assertEqual((facts["pending_claims"], facts["pending_gates"]), (0, 0))
        self.assertIsNone(hooks.nudge_message(root, facts))

    def test_draft_paused_done_terminal_and_done_active_never_count(self):
        root = self.make_worktree()
        result = listing(
            contract(slug="active", claims={"P1": "open"}, gates={"G1": "pending"}),
            contract(slug="draft", lifecycle="draft"),
            contract(slug="paused", lifecycle="paused"),
            contract(slug="done", lifecycle="done", done=True),
            contract(slug="superseded", lifecycle="superseded", done=True),
            contract(slug="abandoned", lifecycle="abandoned", done=True),
            contract(slug="active-done", done=True),
        )
        with self.engine(result):
            facts = hooks.assess(root)
        self.assertEqual(facts["pending_gates"], 1)
        self.assertEqual(facts["pending_claims"], 1)
        self.assertEqual(facts["gates"], 1, "totals cover only active non-done runs")
        self.assertEqual(facts["claims"], 1)
        self.assertEqual(facts["pending_slugs"], ["active"])
        self.assertEqual(facts["contracts"], 7)
        message = hooks.nudge_message(root, facts)
        self.assertIn("1 gate(s)", message)
        self.assertNotIn("draft", message)

    def test_waiting_owner_silences_the_nudge(self):
        root = self.make_worktree()
        with self.engine(listing(contract(slug="wait", open_={"Q1": "open"}))):
            facts = hooks.assess(root)
        self.assertEqual(facts["waiting_owner_slugs"], ["wait"])
        self.assertEqual(facts["pending_gates"], 0)
        self.assertEqual(facts["pending_claims"], 0)
        self.assertTrue(facts["active"])
        self.assertIsNone(hooks.nudge_message(root, facts))
        with self.engine(listing(contract(slug="wait", open_={"Q1": "closed"}))):
            facts = hooks.assess(root)
        self.assertEqual(facts["waiting_owner_slugs"], [])
        self.assertIsNotNone(hooks.nudge_message(root, facts))

    def test_broken_contract_is_isolated_and_does_not_abort_the_nudge(self):
        root = self.make_worktree()
        result = listing(
            contract(slug="active", claims={"P1": "open", "P2": "open"},
                     gates={"G1": "pending", "G2": "pending"}),
            {"slug": "bad", "error": "shaping missing"},
            "not-a-dict",
        )
        with self.engine(result):
            facts = hooks.assess(root)
        self.assertEqual(facts["broken_slugs"], ["bad"])
        self.assertIsNone(facts["error"])
        message = hooks.nudge_message(root, facts)
        self.assertIsNotNone(message)
        self.assertIn("2 gate(s)", message)
        self.assertNotIn("bad", message)
        self.assert_safe_message(message)

    def test_global_engine_error_and_exception_are_reported_without_nudge(self):
        root = self.make_worktree()
        with self.engine({"ok": False, "error": "engine exploded"}):
            facts = hooks.assess(root)
        self.assertEqual(facts["error"], "engine exploded")
        self.assertIsNone(hooks.nudge_message(root, facts))
        with mock.patch.object(hooks.tools, "_call_engine",
                               side_effect=RuntimeError("jam")):
            facts = hooks.assess(root)
        self.assertIn("could not read the run state", facts["error"])
        self.assertIsNone(hooks.nudge_message(root, facts))

    def test_scope_stuck_focus_and_do_not_are_extracted(self):
        root = self.make_worktree()
        result = listing(contract(
            slug="run",
            scope=["secret/key.txt"],
            stuck={"G1": 3},
            focus={
                "phase": "F1",
                "pending_gates": [{"id": "G1", "label": "tests", "cmd": "pytest -q"}],
                "open_claims": [{"id": "P1", "text": "works"}],
                "do_not": ["never touch prod", "never skip tests"],
            },
        ))
        with self.engine(result):
            facts = hooks.assess(root)
        self.assertEqual(facts["scope_violations"], {"run": ["secret/key.txt"]})
        self.assertEqual(facts["stuck_gates"], {"run": {"G1": 3}})
        self.assertEqual(facts["pending_details"][0]["pending_gates"],
                         [{"id": "G1", "cmd": "pytest -q"}])
        self.assertEqual(facts["pending_details"][0]["open_claims"], ["P1"])
        self.assertEqual(facts["do_not"], ["never touch prod", "never skip tests"])

    def test_absent_and_junk_worktrees_never_raise_or_call_engine(self):
        for value in ("", "/dev/null", "\x00", None, self.tmp):
            with self.subTest(value=value):
                with mock.patch.object(hooks.tools, "_call_engine",
                                       side_effect=AssertionError("engine called")):
                    facts = hooks.assess(value)
                self.assertFalse(facts["present"])
                self.assertIsNone(facts["error"])


class NudgeMessageTest(GateTestCase):
    def facts(self, **overrides):
        base = {
            "present": True,
            "active": True,
            "claims": 1,
            "gates": 1,
            "pending_claims": 1,
            "pending_gates": 1,
            "contracts": 1,
            "pending_slugs": ["demo"],
            "scope_violations": {},
            "stuck_gates": {},
            "pending_details": [],
            "waiting_owner_slugs": [],
            "broken_slugs": [],
            "do_not": [],
            "error": None,
        }
        base.update(overrides)
        return base

    def test_pending_claims_and_gates_nudge_with_closure_example(self):
        message = hooks.nudge_message(self.tmp, self.facts())
        self.assertIsNotNone(message)
        self.assertIn("1 gate(s)", message)
        self.assertIn("1 claim(s)", message)
        self.assertIn('riel_note(gates=["G#"], run="demo")', message)
        self.assertIn("omite `command`", message)
        self.assertIn("`passed`", message)
        self.assertIn(self.tmp, message)
        self.assert_safe_message(message)

    def test_no_pending_work_returns_none(self):
        message = hooks.nudge_message(self.tmp, self.facts(
            pending_claims=0, pending_gates=0, pending_slugs=[]))
        self.assertIsNone(message)

    def test_inactive_or_error_facts_never_nudge(self):
        self.assertIsNone(hooks.nudge_message(self.tmp, self.facts(active=False)))
        self.assertIsNone(hooks.nudge_message(self.tmp, self.facts(present=False)))
        self.assertIsNone(hooks.nudge_message(self.tmp, self.facts(error="boom")))

    def test_scope_violations_name_paths_and_never_ask_for_revert_of_others(self):
        message = hooks.nudge_message(self.tmp, self.facts(
            scope_violations={"demo": ["outside/bad.py"]}))
        self.assertIsNotNone(message)
        self.assertIn("outside/bad.py", message)
        self.assertIn("NO reviertas trabajo ajeno", message)
        self.assertIn("atribuye primero", message)
        self.assertIn("baseline", message)
        self.assertIn('riel_run(verb="update")', message)
        self.assert_safe_message(message)

    def test_details_stuck_and_do_not_appear_in_nudge(self):
        facts = self.facts(
            pending_details=[{
                "slug": "demo",
                "pending_gates": [{"id": "G1", "cmd": "make test"}],
                "open_claims": ["P1"],
            }],
            stuck_gates={"demo": {"G1": 3}},
            do_not=["never delete logs"],
        )
        message = hooks.nudge_message(self.tmp, facts)
        self.assertIn("G1", message)
        self.assertIn("make test", message)
        self.assertIn("P1", message)
        self.assertIn("DO NOT: never delete logs", message)
        self.assertIn("3 fallos", message)
        self.assert_safe_message(message)

    def test_multiple_pending_runs_name_the_selector(self):
        facts = self.facts(
            pending_slugs=["alpha", "beta"], pending_gates=2, pending_claims=0)
        message = hooks.nudge_message(self.tmp, facts)
        self.assertIn('run="alpha"', message)
        self.assertIn("`beta`", message)
        self.assert_safe_message(message)


class PreVerifyCallbackTest(GateTestCase):
    def setUp(self):
        super().setUp()
        self.root = self.make_worktree()
        self.other = tempfile.mkdtemp(prefix="riel-gate-other-")
        self.addCleanup(shutil.rmtree, self.other, ignore_errors=True)

    def paths(self):
        return [str(Path(self.root) / "lib" / "a.ex")]

    def test_continues_the_turn_while_the_active_run_has_pending_work(self):
        with self.engine(listing(contract())):
            result = hooks.pre_verify(
                session_id="s1", platform="desktop", model="m", coding=True,
                attempt=0, final_response="listo", changed_paths=self.paths())
        self.assertEqual(result["action"], "continue")
        self.assertIn(os.path.realpath(self.root), result["message"])
        self.assert_safe_message(result["message"])

    def test_allows_the_turn_to_close_once_gates_and_claims_pass(self):
        with self.engine(listing(contract(claims={"P1": "covered"},
                                          gates={"G1": "passed"}))):
            self.assertIsNone(hooks.pre_verify(attempt=0, changed_paths=self.paths()))

    def test_self_throttles_and_reads_attempts_per_call(self):
        with self.engine(listing(contract())):
            self.assertIsNotNone(hooks.pre_verify(attempt=0, changed_paths=self.paths()))
            self.assertIsNone(hooks.pre_verify(attempt=1, changed_paths=self.paths()))
            self.live["gate_attempts"] = 2
            self.assertIsNotNone(hooks.pre_verify(attempt=1, changed_paths=self.paths()))

    def test_respects_the_gate_and_tools_switches(self):
        with self.engine(listing(contract())):
            self.live["gate"] = False
            self.assertIsNone(hooks.pre_verify(attempt=0, changed_paths=self.paths()))
            self.live["gate"] = True
            self.live["tools"] = False
            self.assertIsNone(hooks.pre_verify(attempt=0, changed_paths=self.paths()))

    def test_untracked_worktree_is_never_gated(self):
        with mock.patch.object(hooks.tools, "_call_engine",
                               side_effect=AssertionError("engine called")):
            result = hooks.pre_verify(
                attempt=0, changed_paths=[str(Path(self.other) / "a.py")])
        self.assertIsNone(result)

    def test_no_changed_paths_and_no_session_record_declines(self):
        with mock.patch.object(hooks, "_session_cwd", return_value=None), \
                self.engine(listing(contract())):
            self.assertIsNone(hooks.pre_verify(attempt=0, changed_paths=[]))

    def test_riel_only_changes_never_trigger_the_gate(self):
        state_file = str(Path(self.root) / ".riel" / "runs" / "demo.json")
        with mock.patch.object(hooks, "_session_cwd", return_value=self.root), \
                mock.patch.object(hooks.tools, "_call_engine",
                                  side_effect=AssertionError("engine called")):
            self.assertIsNone(hooks.pre_verify(attempt=0, changed_paths=[state_file]))

    def test_non_riel_change_elsewhere_does_not_fall_back_to_session_cwd(self):
        changed = [str(Path(self.other) / "src" / "a.py")]
        self.assertIsNone(hooks.find_worktree(changed, session_cwd=self.root))
        with mock.patch.object(hooks, "_session_cwd", return_value=self.root), \
                mock.patch.object(hooks.tools, "_call_engine",
                                  side_effect=AssertionError("engine called")):
            self.assertIsNone(hooks.pre_verify(attempt=0, changed_paths=changed))

    def test_code_change_in_the_worktree_nudges(self):
        with self.engine(listing(contract())):
            result = hooks.pre_verify(attempt=0, changed_paths=self.paths())
        self.assertEqual(result["action"], "continue")

    def test_draft_only_worktree_never_nudges(self):
        draft_root = self.make_worktree()
        with self.engine(listing(contract(slug="draft", lifecycle="draft"))):
            result = hooks.pre_verify(
                attempt=0, changed_paths=[str(Path(draft_root) / "lib" / "a.ex")])
        self.assertIsNone(result)

    def test_unknown_payload_fields_are_tolerated(self):
        with self.engine(listing(contract())):
            result = hooks.pre_verify(
                attempt=0, changed_paths=self.paths(),
                something_new_in_a_later_release={"a": 1}, coding=False)
        self.assertEqual(result["action"], "continue")


if __name__ == "__main__":
    unittest.main()
