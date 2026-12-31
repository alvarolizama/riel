"""The run owns the session checklist: activation and evidence synchronize it.

Every test runs against the STUB engine (the plugin layer, not the engine's
format) and a FakeStore shaped like Hermes' TodoStore. The projection is
slug-namespaced; syncing one contract replaces ONLY that contract's rows,
preserving user rows and other contracts' rows.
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
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))

import _stub_engine as stub  # noqa: E402
from hermes_plugin.riel import tools, todos  # noqa: E402

stub.install(tools)


class FakeStore:
    """The subset of Hermes TodoStore Riel uses, with its real shape."""

    def __init__(self):
        self._items = [{"id": "mine", "content": "user item", "status": "pending"}]
        self.revision = 0

    def snapshot(self):
        return {"todos": [dict(row) for row in self._items], "revision": self.revision}

    def write(self, rows):
        self._items = [dict(row) for row in rows]
        self.revision += 1
        return [dict(row) for row in self._items]


class RunOwnsTodoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-todo-test-")
        self.store = FakeStore()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def seed(self, slug="engine", claims=("P1",), gates=("G1",), **extra):
        return stub.seed(self.tmp, claims=list(claims), gates=list(gates),
                         slug=slug, goal="stay in sync", **extra)

    def call(self, tool, **args):
        with mock.patch.object(todos, "_store_for", return_value=self.store), \
                mock.patch.object(todos, "_publish"):
            return json.loads(tool({**args, "worktree": self.tmp},
                                   session_id="session-1"))

    def rows(self):
        return {row["id"]: row for row in self.store.snapshot()["todos"]}

    def test_activation_publishes_checks_and_keeps_user_rows(self):
        self.seed()
        payload = self.call(tools.riel_run, verb="activate")
        self.assertTrue(payload["passed"], payload)
        self.assertEqual(payload["todo_sync"]["status"], "synced")
        rows = self.rows()
        self.assertIn("mine", rows, "a non-Riel item survives the sync")
        self.assertIn("riel-engine-goal", rows)
        self.assertIn("riel-engine-phase-P", rows)
        self.assertEqual(rows["riel-engine-phase-P"]["parent"], "riel-engine-goal")

    def test_note_syncs_from_its_json_response_without_extra_engine_call(self):
        self.seed()
        self.call(tools.riel_run, verb="activate")
        calls = []
        real = tools._engine_call

        def spy(argv, worktree, timeout=tools.TIMEOUT_SECS):
            calls.append(list(argv))
            return real(argv, worktree, timeout=timeout)

        with mock.patch.object(tools, "_engine_call", side_effect=spy):
            payload = self.call(tools.riel_note, gates=["G1"], claims=["P1"],
                                command="true", covering="all")
        self.assertEqual(payload["todo_sync"]["status"], "synced")
        self.assertEqual(len(calls), 1, "note sync must not make a second engine call")
        self.assertIn("--json", calls[0])
        self.assertEqual(self.rows()["riel-engine-step-P1"]["status"], "completed")

    def test_note_passing_evidence_updates_rows_and_failed_evidence_does_not(self):
        self.seed()
        self.call(tools.riel_run, verb="activate")
        self.call(tools.riel_note, gates=["G1"], claims=["P1"],
                  command="true", covering="all")
        self.assertEqual(self.rows()["riel-engine-step-P1"]["status"], "completed")
        self.call(tools.riel_note, gates=["G1"], claims=["P1"],
                  command="false", covering="all")
        self.assertEqual(self.rows()["riel-engine-step-P1"]["status"], "in_progress")
        status = self.call(tools.riel_run, verb="status")
        self.assertFalse(json.loads(status["stdout"])["done"])

    def test_two_active_contracts_sync_independently(self):
        self.seed(slug="engine")
        self.seed(slug="other")
        self.call(tools.riel_run, verb="activate", run="engine")
        self.call(tools.riel_run, verb="activate", run="other")
        rows = self.rows()
        self.assertIn("riel-engine-goal", rows)
        self.assertIn("riel-other-goal", rows)
        engine_before = {k: dict(v) for k, v in rows.items() if k.startswith("riel-engine-")}
        self.call(tools.riel_note, run="other", gates=["G1"], claims=["P1"],
                  command="true", covering="other scope")
        rows = self.rows()
        self.assertEqual(rows["riel-other-step-P1"]["status"], "completed")
        after_engine = {k: dict(v) for k, v in rows.items() if k.startswith("riel-engine-")}
        self.assertEqual(after_engine, engine_before,
                         "a note on one contract must leave the other contract's rows intact")
        self.assertIn("mine", rows)
        self.assertEqual(len(rows), len(self.store.snapshot()["todos"]),
                         "slug namespaces keep every id unique")

    def test_status_and_list_never_touch_the_todo_store_and_use_no_todos(self):
        self.seed()
        self.call(tools.riel_run, verb="activate")
        before = self.store.snapshot()
        calls = []
        real = tools._engine_call

        def spy(argv, worktree, timeout=tools.TIMEOUT_SECS):
            calls.append(list(argv))
            return real(argv, worktree, timeout=timeout)

        with mock.patch.object(tools, "_engine_call", side_effect=spy):
            status = self.call(tools.riel_run, verb="status")
            listing = self.call(tools.riel_run, verb="list")
        self.assertNotIn("todo_sync", status)
        self.assertNotIn("todo_sync", listing)
        self.assertEqual(self.store.snapshot(), before)
        self.assertTrue(all("--no-todos" in argv for argv in calls), calls)
        self.assertEqual(calls, [["run", "status", "--no-todos"],
                                 ["run", "list", "--no-todos"]])

    def test_list_passes_run_filter_and_no_todos(self):
        self.seed(slug="engine")
        self.seed(slug="other")
        calls = []
        real = tools._engine_call

        def spy(argv, worktree, timeout=tools.TIMEOUT_SECS):
            calls.append(list(argv))
            return real(argv, worktree, timeout=timeout)

        with mock.patch.object(tools, "_engine_call", side_effect=spy):
            payload = self.call(tools.riel_run, verb="list", run="other")
        self.assertEqual(calls, [["run", "list", "--run", "other", "--no-todos"]])
        body = json.loads(payload["stdout"])
        self.assertEqual([c["slug"] for c in body["contracts"]], ["other"])

    def test_clean_removes_only_riel_rows(self):
        self.seed()
        self.call(tools.riel_run, verb="activate")
        payload = self.call(tools.riel_clean)
        self.assertEqual(payload["todo_sync"]["status"], "cleared")
        self.assertEqual(list(self.rows()), ["mine"])

    def test_sync_todos_switch_off_skips_the_store(self):
        self.seed()
        self.call(tools.riel_run, verb="activate")
        before = self.store.snapshot()
        fake = SimpleNamespace(read_bool=lambda key, default=True: False
                               if key == "sync_todos" else default,
                               read=lambda key, default=None: default)
        with mock.patch.object(tools._load, "settings", return_value=fake):
            payload = self.call(tools.riel_note, gates=["G1"], claims=["P1"],
                                command="true", covering="all")
        self.assertNotIn("todo_sync", payload)
        self.assertEqual(self.store.snapshot(), before)
        self.assertEqual(payload["stderr"], "")

    def test_engine_ids_without_prefix_are_namespaced_by_slug(self):
        rows = [
            {"id": "goal", "content": "GOAL", "status": "pending"},
            {"id": "phase-1", "content": "PHASE", "status": "in_progress", "parent": "goal"},
        ]
        self.seed(slug="alpha", todos=rows)
        payload = self.call(tools.riel_note, core="fact — x", run="alpha")
        self.assertEqual(payload["todo_sync"]["status"], "synced")
        stored = self.rows()
        self.assertIn("riel-alpha-goal", stored)
        self.assertIn("riel-alpha-phase-1", stored)
        self.assertEqual(stored["riel-alpha-phase-1"]["parent"], "riel-alpha-goal")

    def test_note_without_store_leaves_stderr_clean_and_omits_todo_sync(self):
        self.seed()
        server = SimpleNamespace(_sessions={}, _emit=mock.Mock())
        with mock.patch.dict(sys.modules, {"tui_gateway.server": server}):
            payload = json.loads(tools.riel_note(
                {"gates": ["G1"], "command": "true", "covering": "all",
                 "worktree": self.tmp}, session_id="absent"))
        self.assertEqual(payload["exit_code"], 0, payload)
        self.assertEqual(payload["stderr"], "")
        self.assertNotIn("todo_sync", payload)
        self.assertNotIn("WARNING", payload["stdout"])

    def test_resolves_the_live_session_store_and_emits_the_update(self):
        emit = mock.Mock()
        server = SimpleNamespace(
            _sessions={"session-9": {"agent": SimpleNamespace(_todo_store=self.store)}},
            _emit=emit)
        rows = [{"id": "riel-goal", "content": "GOAL: x", "status": "pending"}]
        with mock.patch.dict(sys.modules, {"tui_gateway.server": server}):
            result = todos.synchronize(session_id="session-9", items=rows)
        self.assertEqual(result["status"], "synced")
        self.assertEqual(list(self.rows()), ["mine", "riel-goal"])
        emit.assert_called_once_with("todo.updated", "session-9",
                                     self.store.snapshot())

    def test_an_unknown_session_is_reported_not_silently_dropped(self):
        with mock.patch.dict(sys.modules, {"tui_gateway.server": SimpleNamespace(
                _sessions={}, _emit=mock.Mock())}):
            result = todos.synchronize(session_id="absent", items=[])
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("no TodoStore", result["reason"])

    def test_unknown_nonempty_session_never_falls_back_to_the_cli_agent(self):
        cli_store = FakeStore()
        context = SimpleNamespace(_manager=SimpleNamespace(
            _cli_ref=SimpleNamespace(agent=SimpleNamespace(_todo_store=cli_store))))
        server = SimpleNamespace(_sessions={}, _emit=mock.Mock())
        with mock.patch.dict(sys.modules, {"tui_gateway.server": server}):
            self.assertIsNone(todos._store_for(context, "unknown-session"))
            self.assertIs(todos._store_for(context, ""), cli_store)

    def test_attach_omits_todo_sync_when_no_store_is_reachable(self):
        payload = {"exit_code": 0, "stdout": "", "stderr": "engine line\n"}
        server = SimpleNamespace(_sessions={}, _emit=mock.Mock())
        with mock.patch.dict(sys.modules, {"tui_gateway.server": server}):
            out = todos.attach(payload, items=[], session_id="absent")
        self.assertNotIn("todo_sync", out)
        self.assertEqual(out["stderr"], "engine line\n")


if __name__ == "__main__":
    unittest.main()
