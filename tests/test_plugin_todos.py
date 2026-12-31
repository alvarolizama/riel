"""The run owns the session checklist: mutations synchronize it, reads never do.

Stdlib-only and Hermes-free: the engine call is mocked (`tools._call_engine`)
and the Store is a FakeStore shaped like Hermes' TodoStore. Namespacing is
`riel-<slug>-`; syncing one contract preserves user rows and other contracts'
rows; terminal lifecycles clear that contract's rows; `clean` clears all `riel-`
rows; no store reachable means no warning and no `todo_sync` noise.
"""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))

from hermes_plugin.riel import tools, todos  # noqa: E402


class FakeStore:
    def __init__(self):
        self._items = [{"id": "mine", "content": "user item", "status": "pending"}]
        self.revision = 0

    def snapshot(self):
        return {"todos": [dict(row) for row in self._items], "revision": self.revision}

    def write(self, rows):
        self._items = [dict(row) for row in rows]
        self.revision += 1
        return [dict(row) for row in self._items]


def contract(slug="alpha", lifecycle="active", **fields):
    base = {
        "slug": slug,
        "title": slug,
        "lifecycle": lifecycle,
        "done": lifecycle == "done",
        "rev": 1,
        "claims": {"P1": "open"},
        "gates": {"G1": "pending"},
        "open": {},
        "scope_violations": [],
        "stuck_gates": {},
        "current_phase": "F1",
        "ready_phases": ["F1"],
        "next": "run G1",
        "focus": {"phase": "F1", "pending_gates": [], "open_claims": [], "do_not": []},
    }
    base.update(fields)
    return base


class TodoModuleTest(unittest.TestCase):
    def setUp(self):
        self.store = FakeStore()

    def test_namespacing_and_preserving_user_and_other_slugs(self):
        self.store.write([
            {"id": "mine", "content": "user", "status": "pending"},
            {"id": "riel-beta-goal", "content": "B", "status": "pending"},
        ])
        rows = [
            {"id": "goal", "content": "GOAL", "status": "pending"},
            {"id": "phase-1", "content": "PHASE", "status": "in_progress", "parent": "goal"},
        ]
        result = todos.synchronize(store=self.store, items=rows, slug="alpha")
        self.assertEqual(result["status"], "synced")
        stored = {r["id"]: r for r in self.store.snapshot()["todos"]}
        self.assertIn("mine", stored)
        self.assertIn("riel-beta-goal", stored)
        self.assertIn("riel-alpha-goal", stored)
        self.assertEqual(stored["riel-alpha-phase-1"]["parent"], "riel-alpha-goal")

    def test_clearing_one_slug_keeps_the_rest(self):
        self.store.write([
            {"id": "mine", "content": "user", "status": "pending"},
            {"id": "riel-alpha-goal", "content": "A", "status": "pending"},
            {"id": "riel-beta-goal", "content": "B", "status": "pending"},
        ])
        result = todos.synchronize(store=self.store, items=[], slug="alpha")
        self.assertEqual(result["status"], "synced")
        self.assertEqual([r["id"] for r in self.store.snapshot()["todos"]],
                         ["mine", "riel-beta-goal"])
        todos.synchronize(store=self.store, items=[], run_slug="beta")
        self.assertEqual([r["id"] for r in self.store.snapshot()["todos"]], ["mine"])

    def test_clear_removes_every_riel_row(self):
        self.store.write([
            {"id": "mine", "content": "user", "status": "pending"},
            {"id": "riel-alpha-goal", "content": "A", "status": "pending"},
            {"id": "riel-beta-goal", "content": "B", "status": "pending"},
        ])
        result = todos.synchronize(store=self.store, clear=True)
        self.assertEqual(result["status"], "cleared")
        self.assertEqual([r["id"] for r in self.store.snapshot()["todos"]], ["mine"])

    def test_unknown_nonempty_session_never_falls_back_to_the_cli_agent(self):
        cli_store = FakeStore()
        context = SimpleNamespace(_manager=SimpleNamespace(
            _cli_ref=SimpleNamespace(agent=SimpleNamespace(_todo_store=cli_store))))
        server = SimpleNamespace(_sessions={}, _emit=mock.Mock())
        with mock.patch.dict(sys.modules, {"tui_gateway.server": server}):
            self.assertIsNone(todos._store_for(context, "unknown-session"))
            self.assertIs(todos._store_for(context, ""), cli_store)
            result = todos.synchronize(session_id="unknown-session", items=[])
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("no TodoStore", result["reason"])

    def test_live_session_store_and_emit(self):
        emit = mock.Mock()
        server = SimpleNamespace(
            _sessions={"session-9": {"agent": SimpleNamespace(_todo_store=self.store)}},
            _emit=emit)
        rows = [{"id": "riel-goal", "content": "GOAL: x", "status": "pending"}]
        with mock.patch.dict(sys.modules, {"tui_gateway.server": server}):
            result = todos.synchronize(session_id="session-9", items=rows)
        self.assertEqual(result["status"], "synced")
        self.assertEqual([r["id"] for r in self.store.snapshot()["todos"]],
                         ["mine", "riel-goal"])
        emit.assert_called_once_with("todo.updated", "session-9",
                                     self.store.snapshot())

    def test_attach_omits_todo_sync_without_store_and_keeps_payload(self):
        payload = {"ok": True, "stdout": "", "stderr": "keep\n"}
        server = SimpleNamespace(_sessions={}, _emit=mock.Mock())
        with mock.patch.dict(sys.modules, {"tui_gateway.server": server}):
            out = todos.attach(payload, items=[], session_id="absent")
        self.assertNotIn("todo_sync", out)
        self.assertEqual(out["stderr"], "keep\n")
        self.assertEqual(payload, {"ok": True, "stdout": "", "stderr": "keep\n"})


class HandlerSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-todo-test-")
        self.store = FakeStore()
        self.store.write([
            {"id": "mine", "content": "user", "status": "pending"},
            {"id": "riel-beta-goal", "content": "B", "status": "pending"},
        ])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def call(self, handler, args):
        with mock.patch.object(todos, "_store_for", return_value=self.store), \
                mock.patch.object(todos, "_publish"):
            payload = json.loads(handler({**args, "worktree": self.tmp},
                                         session_id="session-1"))
        self.assertTrue(payload["ok"], payload)
        self.assertNotIn("todo_sync", payload)
        self.assertNotIn("todos", payload)
        return payload

    def rows(self):
        return {row["id"]: row for row in self.store.snapshot()["todos"]}

    def test_note_syncs_from_its_own_engine_call(self):
        rows = [
            {"id": "goal", "content": "GOAL", "status": "pending"},
            {"id": "step-P1", "content": "P1", "status": "completed", "parent": "goal"},
        ]
        res = {
            "ok": True, "passed": True,
            "contract": contract("alpha", todos=rows),
        }
        with mock.patch.object(tools, "_call_engine", return_value=res) as engine:
            payload = self.call(tools.riel_note, {"slug": "alpha", "text": "hi"})
        self.assertEqual(engine.call_count, 1, "note sync must not make a second call")
        self.assertTrue(payload["passed"])
        stored = self.rows()
        self.assertIn("mine", stored)
        self.assertIn("riel-beta-goal", stored)
        self.assertIn("riel-alpha-goal", stored)
        self.assertEqual(stored["riel-alpha-step-P1"]["parent"], "riel-alpha-goal")
        self.assertEqual(stored["riel-alpha-step-P1"]["status"], "completed")

    def test_terminal_lifecycle_clears_only_that_runs_rows(self):
        self.store.write([
            {"id": "mine", "content": "user", "status": "pending"},
            {"id": "riel-alpha-goal", "content": "A", "status": "pending"},
            {"id": "riel-beta-goal", "content": "B", "status": "pending"},
        ])
        res = {
            "ok": True, "passed": True,
            "contract": contract("alpha", lifecycle="done", done=True),
        }
        with mock.patch.object(tools, "_call_engine", return_value=res):
            self.call(tools.riel_note, {"slug": "alpha", "text": "done"})
        stored = self.rows()
        self.assertNotIn("riel-alpha-goal", stored)
        self.assertIn("riel-beta-goal", stored)
        self.assertIn("mine", stored)

    def test_create_draft_leaves_store_untouched(self):
        before = self.store.snapshot()
        res = {
            "ok": True,
            "contract": contract("gamma", lifecycle="draft", done=False),
        }
        with mock.patch.object(tools, "_call_engine", return_value=res):
            self.call(tools.riel_run, {"verb": "create", "slug": "gamma",
                                       "activate": False, "spec": {"objective": "x"}})
        self.assertEqual(self.store.snapshot(), before)

    def test_activate_and_resume_sync_rows(self):
        rows = [{"id": "goal", "content": "GOAL", "status": "pending"}]
        res = {
            "ok": True,
            "contract": contract("alpha", lifecycle="active", todos=rows),
        }
        with mock.patch.object(tools, "_call_engine", return_value=res):
            self.call(tools.riel_run, {"verb": "activate", "slug": "alpha"})
        self.assertIn("riel-alpha-goal", self.rows())
        rows2 = [{"id": "goal", "content": "GOAL2", "status": "in_progress"}]
        res2 = {
            "ok": True,
            "contract": contract("alpha", lifecycle="active", todos=rows2),
        }
        with mock.patch.object(tools, "_call_engine", return_value=res2):
            self.call(tools.riel_run, {"verb": "resume", "slug": "alpha"})
        self.assertEqual(self.rows()["riel-alpha-goal"]["content"], "GOAL2")

    def test_status_and_list_never_touch_the_store(self):
        before = self.store.snapshot()
        status_res = {"ok": True, "contract": contract("alpha")}
        list_res = {"ok": True, "contracts": [contract("alpha")]}
        with mock.patch.object(tools, "_call_engine", return_value=status_res) as engine:
            self.call(tools.riel_run, {"verb": "status", "slug": "alpha"})
            args, kwargs = engine.call_args
            self.assertEqual(args[:2], ("run", "status"))
            self.assertEqual(args[2], {"slug": "alpha"})
        with mock.patch.object(tools, "_call_engine", return_value=list_res) as engine:
            self.call(tools.riel_run, {"verb": "list"})
            args, kwargs = engine.call_args
            self.assertEqual(args[:3], ("run", "list", {}))
        self.assertEqual(self.store.snapshot(), before)

    def test_clean_success_clears_all_riel_rows(self):
        self.store.write([
            {"id": "mine", "content": "user", "status": "pending"},
            {"id": "riel-alpha-goal", "content": "A", "status": "pending"},
            {"id": "riel-beta-goal", "content": "B", "status": "pending"},
        ])
        res = {"ok": True, "cleaned": True, "archived": True,
               "archived_to": ".riel/archive/20260101T000000"}
        with mock.patch.object(tools, "_call_engine", return_value=res):
            self.call(tools.riel_clean, {})
        self.assertEqual([r["id"] for r in self.store.snapshot()["todos"]], ["mine"])

    def test_sync_todos_switch_off_skips_the_store(self):
        before = self.store.snapshot()
        res = {"ok": True, "passed": True, "contract": contract("alpha")}
        fake = SimpleNamespace(read_bool=lambda key, default=True: False
                               if key == "sync_todos" else default,
                               read=lambda key, default=None: default)
        with mock.patch.object(tools._load, "settings", return_value=fake), \
                mock.patch.object(tools, "_call_engine", return_value=res):
            self.call(tools.riel_note, {"slug": "alpha", "text": "hi"})
        self.assertEqual(self.store.snapshot(), before)

    def test_note_without_store_leaves_no_warning_and_no_todo_sync(self):
        res = {"ok": True, "passed": True, "contract": contract("alpha")}
        server = SimpleNamespace(_sessions={}, _emit=mock.Mock())
        with mock.patch.dict(sys.modules, {"tui_gateway.server": server}), \
                mock.patch.object(tools, "_call_engine", return_value=res):
            raw = tools.riel_note(
                {"slug": "alpha", "text": "hi", "worktree": self.tmp},
                session_id="absent")
        payload = json.loads(raw)
        self.assertTrue(payload["ok"])
        self.assertNotIn("todo_sync", payload)
        self.assertNotIn("stderr", payload)
        self.assertNotIn("WARNING", raw)


if __name__ == "__main__":
    unittest.main()
