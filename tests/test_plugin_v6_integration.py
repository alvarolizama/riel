"""End-to-end plugin tests against the REAL v6 engine (`engine/run.py`).

No mocks here: the handlers call `tools._call_engine` -> real `dispatch` in a
temporary git worktree. The session id is deliberately absent from any live
TodoStore so the checklist synchronization is harmless. Models the user flows:
create -> note gates without command/claims -> done, red gate, pre_verify
nudges, open/close question, clean archive/force.
"""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DASHBOARD = REPO / "hermes_plugin" / "riel" / "dashboard"

sys.path.insert(0, str(REPO))

from hermes_plugin.riel import hooks, tools  # noqa: E402


def load_module(name, path):
    """Load a module from an arbitrary path (no package import)."""
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    if spec is None:  # pragma: no cover - SourceFileLoader always yields a spec
        raise RuntimeError(f"could not build a module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def run_spec(phase_count=1, cmd="true"):
    phases = []
    for index in range(phase_count):
        phase_id = f"F{index + 1}"
        claim_id = f"P{index + 1}"
        gate_id = f"G{index + 1}"
        gate = {"id": gate_id, "label": f"gate {index + 1}", "cmd": cmd}
        if index > 0:
            gate["proves"] = [claim_id]
        phases.append({
            "id": phase_id,
            "title": f"Phase {index + 1}",
            "steps": [f"do step {index + 1}"],
            "depends_on": [f"F{index}"] if index > 0 else [],
            "claims": [{"id": claim_id, "text": f"claim {index + 1}"}],
            "gates": [gate],
        })
    return {
        "objective": "Integration flow objective",
        "title": "Integration flow",
        "context": "task context",
        "deliverable": "working artifact",
        "constraints": ["stdlib only"],
        "do_not": ["write outside the worktree"],
        "phases": phases,
    }


class IntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        engine_file = Path(tools.ENGINE)
        if not engine_file.is_file():
            raise unittest.SkipTest("the bundled engine is not present")
        tools._ENGINE["module"] = None  # always load the real engine from disk
        cls.ledger_status = load_module(
            "riel_dashboard_ledger_status_v61", DASHBOARD / "ledger_status.py")
        cls.ledger_status.tools._ENGINE["module"] = None  # real engine on disk

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-integration-v6-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sid = "riel-integration-unknown-session"
        self._init_git(self.tmp)
        hooks.SETTINGS.update({"enabled": True, "attempts": 1})

    def _init_git(self, root):
        src = Path(root) / "src"
        src.mkdir(parents=True, exist_ok=True)
        (src / "app.py").write_text("def hello():\n    return 'hi'\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=root, check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True,
                       capture_output=True, text=True)
        subprocess.run(
            ["git", "-c", "user.email=t@example.com", "-c", "user.name=t",
             "commit", "-q", "-m", "init"],
            cwd=root, check=True, capture_output=True, text=True,
        )

    def call(self, name, args, worktree=None, **kwargs):
        target = worktree or self.tmp
        raw = tools.HANDLERS[name]({**args, "worktree": target},
                                   session_id=self.sid, **kwargs)
        self.assertIsInstance(raw, str)
        return json.loads(raw)

    def test_create_two_phases_then_note_gates_without_command_or_claims_done(self):
        created = self.call("riel_run", {
            "verb": "create", "slug": "flow", "spec": run_spec(phase_count=2),
        })
        self.assertTrue(created["ok"], created)
        contract = created["contract"]
        self.assertEqual(contract["slug"], "flow")
        self.assertEqual(contract["lifecycle"], "active")
        self.assertFalse(contract["done"])
        self.assertEqual(contract["gates"], {"G1": "pending", "G2": "pending"})
        self.assertEqual(contract["claims"], {"P1": "open", "P2": "open"})
        self.assertNotIn("todos", contract)
        self.assertNotIn("view", contract)
        self.assertNotIn("view", created)
        self.assertTrue((Path(self.tmp) / ".riel" / "runs" / "flow.json").is_file())
        self.assertFalse(
            (Path(self.tmp) / ".riel" / "runs" / "flow.md").exists(),
            "v6.1 writes runs as canonical .json only — no .md view on disk")

        first = self.call("riel_note", {"gates": ["G1"], "slug": "flow"})
        self.assertTrue(first["ok"], first)
        self.assertTrue(first["passed"], first)
        self.assertTrue(first["gate_passed"], first)
        self.assertEqual(first["evidence_ids"], ["E1"])
        self.assertEqual(first["results"][0]["gates"], ["G1"])
        self.assertIn("P1", first["results"][0]["claims"])
        self.assertEqual(first["gates"]["G1"], "passed")
        self.assertEqual(first["gates"]["G2"], "pending")
        self.assertEqual(first["claims"]["P1"], "covered")
        self.assertEqual(first["claims"]["P2"], "open")
        self.assertFalse(first["done"])
        self.assertEqual(first["lifecycle"], "active")
        self.assertNotIn("contract", first)
        self.assertNotIn("todos", first)

        second = self.call("riel_note", {"gates": ["G2"], "slug": "flow"})
        self.assertTrue(second["ok"], second)
        self.assertTrue(second["passed"], second)
        self.assertEqual(second["evidence_ids"], ["E2"])
        self.assertEqual(second["gates"], {"G1": "passed", "G2": "passed"})
        self.assertEqual(second["claims"], {"P1": "covered", "P2": "covered"})
        self.assertTrue(second["done"], second)
        self.assertEqual(second["lifecycle"], "done")

    def test_red_gate_is_ok_true_passed_false(self):
        created = self.call("riel_run", {
            "verb": "create", "slug": "red", "spec": run_spec(cmd="false"),
        })
        self.assertTrue(created["ok"], created)
        noted = self.call("riel_note", {"gates": ["G1"], "slug": "red"})
        self.assertTrue(noted["ok"], noted)
        self.assertFalse(noted["passed"])
        self.assertFalse(noted["gate_passed"])
        self.assertEqual(noted["evidence_ids"], ["E1"])
        self.assertNotEqual(noted["results"][0]["exit_code"], 0)
        self.assertFalse(noted["results"][0]["passed"])
        self.assertEqual(noted["gates"], {"G1": "pending"})
        self.assertEqual(noted["claims"], {"P1": "open"})
        self.assertFalse(noted["done"])
        self.assertEqual(noted["lifecycle"], "active")

    def test_hook_nudges_active_pending_and_stays_silent_when_done_or_draft(self):
        self.call("riel_run", {
            "verb": "create", "slug": "hook", "spec": run_spec(),
        })
        changed = [str(Path(self.tmp) / "src" / "app.py")]
        result = hooks.pre_verify(
            session_id=self.sid, attempt=0, changed_paths=changed)
        self.assertIsNotNone(result)
        self.assertEqual(result["action"], "continue")
        self.assertIn("hook", result["message"])
        lowered = result["message"].lower()
        for word in ("rebase", "stale", "reviértelos"):
            self.assertNotIn(word, lowered)

        noted = self.call("riel_note", {"gates": ["G1"], "slug": "hook"})
        self.assertTrue(noted["passed"], noted)
        self.assertTrue(noted["done"], noted)
        self.assertIsNone(hooks.pre_verify(
            session_id=self.sid, attempt=0, changed_paths=changed))

        # A draft run never nudges, even in a worktree with no active run.
        draft_root = tempfile.mkdtemp(prefix="riel-integration-draft-")
        self.addCleanup(shutil.rmtree, draft_root, True)
        self._init_git(draft_root)
        draft = self.call("riel_run", {
            "verb": "create", "slug": "draft", "activate": False,
            "spec": run_spec(),
        }, worktree=draft_root)
        self.assertTrue(draft["ok"], draft)
        self.assertEqual(draft["contract"]["lifecycle"], "draft")
        draft_changed = [str(Path(draft_root) / "src" / "app.py")]
        self.assertIsNone(hooks.pre_verify(
            session_id=self.sid, attempt=0, changed_paths=draft_changed))

    def test_note_open_and_close_with_answer_manages_questions(self):
        created = self.call("riel_run", {
            "verb": "create", "slug": "qa", "spec": run_spec(),
        })
        self.assertTrue(created["ok"], created)
        opened = self.call("riel_note", {
            "slug": "qa", "open": "¿Se puede cerrar?", "settled_by": "owner",
        })
        self.assertTrue(opened["ok"], opened)
        self.assertTrue(opened["passed"])
        self.assertEqual(opened["question_id"], "Q1")
        self.assertEqual(opened["open"], {"Q1": "open"})
        self.assertFalse(opened["done"])
        self.assertEqual(opened["lifecycle"], "active")

        closed = self.call("riel_note", {
            "slug": "qa", "close": "Q1", "answer": "sí, adelante",
        })
        self.assertTrue(closed["ok"], closed)
        self.assertTrue(closed["passed"])
        self.assertEqual(closed["question_id"], "Q1")
        self.assertEqual(closed["open"], {"Q1": "closed"})
        self.assertFalse(closed["done"])
        self.assertEqual(closed["lifecycle"], "active")

    def test_clean_without_force_archives_and_leaves_no_runs(self):
        created = self.call("riel_run", {
            "verb": "create", "slug": "gone", "spec": run_spec(),
        })
        self.assertTrue(created["ok"], created)
        cleaned = self.call("riel_clean", {})
        self.assertTrue(cleaned["ok"], cleaned)
        self.assertTrue(cleaned["cleaned"])
        self.assertTrue(cleaned["archived"])
        archived_to = cleaned["archived_to"]
        self.assertTrue(archived_to.startswith(".riel/archive/"), archived_to)
        self.assertTrue((Path(self.tmp) / archived_to).is_dir())
        self.assertIn("restore", cleaned)
        self.assertFalse((Path(self.tmp) / ".riel" / "runs" / "gone.json").exists())
        archived_runs = list((Path(self.tmp) / ".riel" / "archive").glob("*/runs/gone.*"))
        self.assertTrue(archived_runs, "the archive holds the run files")

        listing = self.call("riel_run", {"verb": "list"})
        self.assertTrue(listing["ok"], listing)
        self.assertEqual(listing["contracts"], [])

    def test_shape_create_writes_md_only_and_manual_edit_is_read_live(self):
        """v6.1: shapings are ONE editable `.md`; no `.json` exists for them."""
        created = self.call("riel_shape", {
            "verb": "create", "slug": "shapeflow",
            "spec": {
                "question": "¿Se guarda el shaping como .md editable?",
                "answer": "Respuesta original",
                "decided_by": "owner",
                "findings": [{
                    "id": "F1", "title": "Hallazgo",
                    "body": "cuerpo del hallazgo",
                    "source": "src/app.py:1-2",
                }],
            },
        })
        self.assertTrue(created["ok"], created)
        md_path = Path(self.tmp) / ".riel" / "shapings" / "shapeflow.md"
        json_path = Path(self.tmp) / ".riel" / "shapings" / "shapeflow.json"
        self.assertTrue(md_path.is_file(),
                        "a shaping lives in .riel/shapings/<slug>.md")
        self.assertFalse(json_path.exists(),
                         "v6.1 writes NO .json for shapings")
        self.assertEqual(created["shape"]["path"], ".riel/shapings/shapeflow.md")
        self.assertNotIn("view", created)

        # Edit the .md by hand: validate and status read it live from disk.
        text = md_path.read_text(encoding="utf-8")
        self.assertIn("Respuesta original", text)
        md_path.write_text(
            text.replace("Respuesta original", "Respuesta editada a mano"),
            encoding="utf-8")

        validated = self.call("riel_shape", {"verb": "validate", "slug": "shapeflow"})
        self.assertTrue(validated["ok"], validated)
        self.assertTrue(validated["valid"], validated)

        status = self.call("riel_shape", {"verb": "status", "slug": "shapeflow"})
        self.assertTrue(status["ok"], status)
        self.assertEqual(status["path"], ".riel/shapings/shapeflow.md")
        self.assertNotIn("view", status)
        self.assertEqual(status["markdown"], md_path.read_text(encoding="utf-8"))
        self.assertIn("Respuesta editada a mano", status["markdown"])
        self.assertNotIn("Respuesta original", status["markdown"])
        self.assertIn("Respuesta editada a mano", status["shape"]["answer"])
        self.assertFalse(json_path.exists())

    def test_chip_read_run_renders_markdown_without_any_md_file(self):
        """The chip gets the markdown from the engine — no `.md` on disk."""
        created = self.call("riel_run", {
            "verb": "create", "slug": "chip", "spec": run_spec(),
        })
        self.assertTrue(created["ok"], created)
        runs_dir = Path(self.tmp) / ".riel" / "runs"
        self.assertTrue((runs_dir / "chip.json").is_file())
        self.assertFalse((runs_dir / "chip.md").exists())

        report = self.ledger_status.read_run(self.tmp, "chip")
        self.assertFalse((runs_dir / "chip.md").exists(),
                         "reading the chip must never write a .md view")
        self.assertTrue(report["present"], report)
        self.assertIsInstance(report["markdown"], str)
        self.assertTrue(report["markdown"].strip())
        self.assertIn("Integration flow", report["markdown"])
        self.assertIn("Integration flow objective", report["markdown"])
        self.assertEqual(report["chars"], len(report["markdown"]))
        self.assertEqual(report["status"]["slug"], "chip")
        self.assertEqual(report["status"]["lifecycle"], "active")
        self.assertNotIn("view", report["status"])

    def test_chip_read_run_ignores_a_decoy_md_and_tracks_the_engine_state(self):
        """A garbage `.md` bait is never read; the engine's render is."""
        created = self.call("riel_run", {
            "verb": "create", "slug": "chips", "spec": run_spec(),
        })
        self.assertTrue(created["ok"], created)
        noted = self.call("riel_note", {"slug": "chips", "gates": ["G1"]})
        self.assertTrue(noted["passed"], noted)
        runs_dir = Path(self.tmp) / ".riel" / "runs"
        self.assertTrue((runs_dir / "chips.json").is_file())
        self.assertFalse((runs_dir / "chips.md").exists())
        (runs_dir / "chips.md").write_text("BAIT GARBAGE\n", encoding="utf-8")

        report = self.ledger_status.read_run(self.tmp, "chips")
        self.assertTrue(report["present"], report)
        self.assertNotIn("BAIT GARBAGE", report["markdown"])
        self.assertIn("Integration flow objective", report["markdown"])
        self.assertEqual(report["chars"], len(report["markdown"]))
        self.assertTrue(report["status"]["done"])
        self.assertEqual(report["status"]["lifecycle"], "done")
        self.assertNotIn("view", report["status"])

        absent = self.ledger_status.read_run(self.tmp, "no-such-run")
        self.assertFalse(absent["present"])
        self.assertEqual(absent["markdown"], "")
        self.assertIsNone(absent["status"])

    def test_clean_force_deletes_without_writing_a_new_archive(self):
        created = self.call("riel_run", {
            "verb": "create", "slug": "gone", "spec": run_spec(),
        })
        self.assertTrue(created["ok"], created)
        cleaned = self.call("riel_clean", {"force": True})
        self.assertTrue(cleaned["ok"], cleaned)
        self.assertTrue(cleaned["cleaned"])
        self.assertFalse(cleaned["archived"])
        self.assertIn("force=true", cleaned["message"])
        archive_dir = Path(self.tmp) / ".riel" / "archive"
        self.assertFalse(archive_dir.exists() and any(archive_dir.iterdir()),
                         "force=true must not write a new archive")
        listing = self.call("riel_run", {"verb": "list"})
        self.assertTrue(listing["ok"], listing)
        self.assertEqual(listing["contracts"], [])


if __name__ == "__main__":
    unittest.main()
