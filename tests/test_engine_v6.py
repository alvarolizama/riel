"""Riel v6.1.0 engine tests (dispatch + CLI), stdlib unittest only."""
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE_PATH = os.path.join(REPO_ROOT, "hermes_plugin", "riel", "engine", "run.py")

_spec = importlib.util.spec_from_file_location("riel_engine_v6", ENGINE_PATH)
engine = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(engine)
dispatch = engine.dispatch

PY = sys.executable


def _git(wt, *args):
    return subprocess.run(
        ["git", "-c", "user.email=t@example.com", "-c", "user.name=Tester",
         "-c", "init.defaultBranch=main"] + list(args),
        cwd=wt, capture_output=True, text=True, timeout=10)


def make_worktree(git=True, initial_file=None):
    td = tempfile.TemporaryDirectory()
    wt = td.name
    if git:
        _git(wt, "init", "-q")
        if initial_file:
            p = os.path.join(wt, initial_file)
            os.makedirs(os.path.dirname(p) or wt, exist_ok=True)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("seed\n")
            _git(wt, "add", "-A")
        _git(wt, "commit", "--allow-empty", "-q", "-m", "init")
    return td, wt


def write(wt, rel, text):
    p = os.path.join(wt, rel)
    os.makedirs(os.path.dirname(p) or wt, exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


def read(wt, rel):
    with open(os.path.join(wt, rel), "r", encoding="utf-8") as fh:
        return fh.read()


def basic_spec(objective="Filtrar pedidos por tenant", cmd="true", claim="No mezcla tenants",
               phase_title="Query"):
    return {
        "objective": objective,
        "title": objective,
        "phases": [{
            "title": phase_title,
            "steps": ["Agregar filtro"],
            "claims": [{"text": claim}],
            "gates": [{"label": "tests", "cmd": cmd}],
        }],
    }


class EngineCase(unittest.TestCase):
    git = True

    def setUp(self):
        self.td, self.wt = make_worktree(git=self.git)
        self.cleanups = []

    def tearDown(self):
        self.td.cleanup()

    def call(self, resource, action, args=None):
        res = dispatch({"resource": resource, "action": action, "args": args or {}}, self.wt)
        self.assertIsInstance(res, dict)
        json.dumps(res, ensure_ascii=False)
        return res

    def create_run(self, slug="r1", spec=None, **args):
        a = {"slug": slug, "spec": spec or basic_spec()}
        a.update(args)
        return self.call("run", "create", a)

    def create_shape(self, slug="shp-one", **over):
        spec = {
            "question": "¿Cómo aislar tenants?",
            "answer": "Por tenant_id",
            "decided_by": "",
            "findings": ["orders ya tiene tenant_id"],
        }
        spec.update(over)
        return self.call("shape", "create", {"slug": slug, "spec": spec})


class TestRobustnessAndCli(EngineCase):
    def test_version_constant(self):
        self.assertEqual(engine.VERSION, "6.1.0")

    def test_engine_error_code_default(self):
        exc = engine.EngineError("boom")
        self.assertEqual(exc.code, 2)
        self.assertEqual(str(exc), "boom")

    def test_dispatch_non_dict_request(self):
        for bad in (None, [], "x", 42):
            res = dispatch(bad, self.wt)
            self.assertFalse(res["ok"])
            self.assertIsInstance(res["error"], str)

    def test_dispatch_empty_worktree(self):
        res = dispatch({"resource": "run", "action": "list", "args": {}}, "")
        self.assertFalse(res["ok"])
        self.assertIn("worktree is not a directory", res["error"])

    def test_dispatch_missing_worktree(self):
        res = dispatch({"resource": "run", "action": "list", "args": {}},
                       os.path.join(self.wt, "nope"))
        self.assertFalse(res["ok"])
        self.assertIn("worktree is not a directory", res["error"])

    def test_dispatch_non_string_worktree(self):
        res = dispatch({"resource": "run", "action": "list", "args": {}}, 123)
        self.assertFalse(res["ok"])

    def test_dispatch_args_none_and_bad_type(self):
        res = dispatch({"resource": "run", "action": "list"}, self.wt)
        self.assertTrue(res["ok"])
        res2 = dispatch({"resource": "run", "action": "list", "args": "nope"}, self.wt)
        self.assertFalse(res2["ok"])

    def test_dispatch_unknown_resource(self):
        res = dispatch({"resource": "bogus", "action": "x", "args": {}}, self.wt)
        self.assertFalse(res["ok"])
        self.assertIn("unknown resource", res["error"])

    def test_dispatch_unknown_action(self):
        res = dispatch({"resource": "run", "action": "new", "args": {}}, self.wt)
        self.assertFalse(res["ok"])
        self.assertIn("unknown run action", res["error"])

    def test_dispatch_never_raises_on_garbage(self):
        garbage = [
            {}, {"resource": None}, {"resource": "run"},
            {"resource": "run", "action": "create", "args": {"spec": 3}},
            {"resource": "run", "action": "create", "args": {"spec": {"phases": [None]}}},
            {"resource": "shape", "action": "create", "args": {"spec": []}},
            {"resource": "project", "action": "create", "args": {"spec": {"nodes": [1]}}},
            {"resource": "note", "action": "write", "args": {"gates": 9}},
            {"resource": "clean", "action": "nope", "args": {}},
            {"resource": "note", "action": "write", "args": {"slug": "r1", "close": {}}},
        ]
        for req in garbage:
            res = dispatch(req, self.wt)
            self.assertIsInstance(res, dict)
            self.assertIn("ok", res)
            json.dumps(res, ensure_ascii=False)

    def test_cli_version(self):
        proc = subprocess.run([PY, ENGINE_PATH, "--version"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "6.1.0")

    def test_cli_one_line_json_ok_exit_zero(self):
        req = {"resource": "run", "action": "list", "args": {}}
        proc = subprocess.run([PY, ENGINE_PATH, "--worktree", self.wt, json.dumps(req)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1)
        self.assertTrue(json.loads(lines[0])["ok"])

    def test_cli_error_exit_one(self):
        req = {"resource": "run", "action": "status", "args": {"slug": "nope"}}
        proc = subprocess.run([PY, ENGINE_PATH, "--worktree", self.wt, json.dumps(req)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(json.loads(proc.stdout)["ok"])


class TestRunCreateValidateList(EngineCase):
    def test_create_auto_ids_and_fields(self):
        res = self.create_run(slug="filtros", spec=basic_spec())
        self.assertTrue(res["ok"])
        c = res["contract"]
        self.assertEqual(c["slug"], "filtros")
        self.assertEqual(c["lifecycle"], "active")
        self.assertEqual(set(c["claims"]), {"P1"})
        self.assertEqual(set(c["gates"]), {"G1"})
        self.assertEqual(c["current_phase"], "F1")
        self.assertEqual(c["path"], ".riel/runs/filtros.json")
        self.assertNotIn("view", c)
        self.assertNotIn("view", res)
        doc = json.loads(read(self.wt, ".riel/runs/filtros.json"))
        self.assertEqual(doc["format"], "riel-run/v2")
        self.assertEqual(doc["phases"][0]["id"], "F1")
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/filtros.md")))
        st = self.call("run", "status", {"slug": "filtros", "include_markdown": True})
        md = st["markdown"]
        self.assertIn("Rendered in memory by Riel", md)
        self.assertIn("do not edit" if "do not edit" in md else "edit via riel_run update", md)
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/filtros.md")))

    def test_create_derives_slug(self):
        res = self.call("run", "create", {"spec": basic_spec(objective="Filtrar Pedidos!")})
        self.assertTrue(res["ok"])
        self.assertEqual(res["contract"]["slug"], "filtrar-pedidos")

    def test_create_invalid_slug_rejected(self):
        res = self.create_run(slug="Bad Slug")
        self.assertFalse(res["ok"])

    def test_proves_default_is_phase_claims(self):
        res = self.create_run()
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        gate = doc["phases"][0]["gates"][0]
        self.assertEqual(gate["proves"], ["P1"])

    def test_proves_empty_list_means_none_and_warns(self):
        spec = basic_spec()
        spec["phases"][0]["gates"][0]["proves"] = []
        res = self.create_run(spec=spec)
        self.assertTrue(res["ok"])
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertEqual(doc["phases"][0]["gates"][0]["proves"], [])
        self.assertTrue(any("not proved" in w for w in res["warnings"]))

    def test_proves_unknown_claim_rejected(self):
        spec = basic_spec()
        spec["phases"][0]["gates"][0]["proves"] = ["P9"]
        res = self.create_run(spec=spec)
        self.assertFalse(res["ok"])
        self.assertIn("P9", res["error"])
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/r1.json")))

    def test_create_needs_at_least_one_gate(self):
        spec = {"objective": "x", "phases": [{"title": "A", "claims": [{"text": "c"}], "gates": []}]}
        res = self.create_run(spec=spec)
        self.assertFalse(res["ok"])
        self.assertIn("run needs at least one gate", res["error"])

    def test_create_rejects_placeholder(self):
        spec = basic_spec(objective="{{objective}}")
        res = self.create_run(spec=spec)
        self.assertFalse(res["ok"])
        self.assertIn("placeholder", res["error"])
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/r1.json")))

    def test_create_duplicate_ids_rejected(self):
        spec = {"objective": "x", "phases": [
            {"claims": [{"id": "P1", "text": "a"}], "gates": [{"id": "G1", "cmd": "true"}]},
            {"claims": [{"id": "P1", "text": "b"}], "gates": [{"id": "G2", "cmd": "true"}]},
        ]}
        self.assertFalse(self.create_run(spec=spec)["ok"])
        spec2 = {"objective": "x", "phases": [
            {"gates": [{"id": "G1", "cmd": "true"}]},
            {"gates": [{"id": "G1", "cmd": "true"}]},
        ]}
        self.assertFalse(self.create_run(spec=spec2)["ok"])

    def test_create_depends_on_validation_and_cycle(self):
        base = {"objective": "x", "phases": [
            {"id": "F1", "gates": [{"id": "G1", "cmd": "true"}], "depends_on": ["F9"]}]}
        res = self.create_run(spec=base)
        self.assertFalse(res["ok"])
        self.assertIn("F9", res["error"])
        selfdep = {"objective": "x", "phases": [
            {"id": "F1", "gates": [{"id": "G1", "cmd": "true"}], "depends_on": ["F1"]}]}
        self.assertFalse(self.create_run(spec=selfdep)["ok"])
        cyc = {"objective": "x", "phases": [
            {"id": "F1", "gates": [{"id": "G1", "cmd": "true"}], "depends_on": ["F2"]},
            {"id": "F2", "gates": [{"id": "G2", "cmd": "true"}], "depends_on": ["F1"]}]}
        res = self.create_run(spec=cyc)
        self.assertFalse(res["ok"])
        self.assertIn("cycle", res["error"])

    def test_create_duplicate_slug_and_force_backup(self):
        self.assertTrue(self.create_run()["ok"])
        res2 = self.create_run()
        self.assertFalse(res2["ok"])
        self.assertIn("already exists", res2["error"])
        res3 = self.create_run(force=True)
        self.assertTrue(res3["ok"])
        archive = os.path.join(self.wt, ".riel", "archive")
        backups = []
        for root, _dirs, files in os.walk(archive):
            if "r1.json" in files:
                backups.append(root)
        self.assertTrue(backups)

    def test_create_draft_has_no_baseline_and_activate_sets_it(self):
        res = self.create_run(activate=False)
        self.assertTrue(res["ok"])
        self.assertEqual(res["contract"]["lifecycle"], "draft")
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertIsNone(doc["scope_baseline"])
        act = self.call("run", "activate", {"slug": "r1"})
        self.assertTrue(act["ok"])
        self.assertEqual(act["contract"]["lifecycle"], "active")
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertIsInstance(doc["scope_baseline"], dict)

    def test_create_warnings_unfrozen_and_empty_phase(self):
        spec = {"objective": "x", "phases": [
            {"title": "P", "claims": [{"text": "c"}], "gates": [{"label": "g"}]},
            {"title": "Q", "depends_on": ["F1"]},
        ]}
        res = self.create_run(spec=spec)
        self.assertTrue(res["ok"])
        joined = " ".join(res["warnings"])
        self.assertIn("no frozen cmd", joined)
        self.assertIn("no gates and no claims", joined)

    def test_scope_loose_and_nested(self):
        spec = basic_spec()
        spec["scope"] = {"allow": ["lib/**"], "deny": ["lib/secret/**"]}
        res = self.create_run(spec=spec)
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertEqual(doc["scope"]["allow"], ["lib/**"])
        spec2 = basic_spec()
        spec2["allow"] = ["a/**"]
        spec2["deny"] = ["b/**"]
        res2 = self.call("run", "create", {"slug": "r2", "spec": spec2})
        self.assertTrue(res2["ok"])
        doc2 = json.loads(read(self.wt, ".riel/runs/r2.json"))
        self.assertEqual(doc2["scope"], {"allow": ["a/**"], "deny": ["b/**"]})

    def test_status_no_contracts(self):
        res = self.call("run", "status")
        self.assertFalse(res["ok"])
        self.assertIn("no contracts", res["error"])

    def test_status_several_requires_slug_and_single_autoresolves(self):
        self.create_run(slug="r1")
        res = self.call("run", "status")
        self.assertTrue(res["ok"])
        self.assertEqual(res["contract"]["slug"], "r1")
        self.create_run(slug="r2")
        res = self.call("run", "status")
        self.assertFalse(res["ok"])
        self.assertIn("several contracts", res["error"])
        res = self.call("run", "status", {"slug": "r2"})
        self.assertTrue(res["ok"])
        res = self.call("run", "status", {"run": "r1"})
        self.assertTrue(res["ok"])

    def test_status_rejects_wrong_format(self):
        os.makedirs(os.path.join(self.wt, ".riel/runs"), exist_ok=True)
        write(self.wt, ".riel/runs/bad.json", json.dumps({"format": "riel-run/v1"}))
        res = self.call("run", "status", {"slug": "bad"})
        self.assertFalse(res["ok"])

    def test_list_sorted_and_todos(self):
        self.create_run(slug="b")
        self.create_run(slug="a")
        res = self.call("run", "list")
        self.assertTrue(res["ok"])
        self.assertEqual([c["slug"] for c in res["contracts"]], ["a", "b"])
        self.assertNotIn("todos", res["contracts"][0])
        res2 = self.call("run", "list", {"include_todos": True})
        self.assertIn("todos", res2["contracts"][0])
        self.assertTrue(res2["contracts"][0]["todos"][0]["id"].startswith("riel-"))

    def test_validate_spec_and_slug(self):
        res = self.call("run", "validate", {"spec": basic_spec()})
        self.assertTrue(res["ok"])
        self.assertTrue(res["valid"])
        bad = basic_spec(objective="{{x}}")
        res2 = self.call("run", "validate", {"spec": bad})
        self.assertTrue(res2["ok"])
        self.assertFalse(res2["valid"])
        self.assertTrue(res2["issues"])
        self.create_run()
        res3 = self.call("run", "validate", {"slug": "r1"})
        self.assertTrue(res3["ok"])
        self.assertTrue(res3["valid"])
        res4 = self.call("run", "validate", {"slug": "nope"})
        self.assertFalse(res4["ok"])

    def test_create_shaping_link_requires_existing(self):
        res = self.create_run(spec=dict(basic_spec(), shaping="missing"))
        self.assertFalse(res["ok"])
        self.create_shape(slug="shp1")
        res2 = self.create_run(slug="r2", spec=dict(basic_spec(), shaping="shp1"))
        self.assertTrue(res2["ok"])
        doc = json.loads(read(self.wt, ".riel/runs/r2.json"))
        self.assertEqual(doc["shaping"]["slug"], "shp1")
        self.assertTrue(doc["shaping_sha"])


class TestNoteGates(EngineCase):
    def test_single_gate_pass_covers_claims_and_done(self):
        self.create_run()
        res = self.call("note", "write", {"gates": ["G1"]})
        self.assertTrue(res["ok"])
        self.assertTrue(res["passed"])
        self.assertTrue(res["gate_passed"])
        self.assertEqual(res["exit_code"], 0)
        self.assertEqual(res["evidence_ids"], ["E1"])
        self.assertEqual(res["results"][0]["claims"], ["P1"])
        c = res["contract"]
        self.assertEqual(c["lifecycle"], "done")
        self.assertTrue(c["done"])
        self.assertEqual(c["claims"], {"P1": "covered"})
        self.assertEqual(c["gates"], {"G1": "passed"})
        self.assertIn("todos", c)
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        row = doc["evidence"][0]
        self.assertEqual(row["command"], "true")
        self.assertEqual(row["exit_code"], 0)
        self.assertIsInstance(row["ts"], float)
        self.assertEqual(doc["rev"], 1)

    def test_two_frozen_commands_one_call(self):
        spec = {"objective": "dos", "phases": [{
            "title": "P",
            "claims": [{"text": "uno"}, {"text": "dos"}],
            "gates": [
                {"cmd": "printf one", "proves": ["P1"]},
                {"cmd": "printf two", "proves": ["P2"]},
            ],
        }]}
        self.create_run(spec=spec)
        res = self.call("note", "write", {"gates": ["G1", "G2"]})
        self.assertTrue(res["ok"])
        self.assertTrue(res["passed"])
        self.assertEqual(res["evidence_ids"], ["E1", "E2"])
        self.assertEqual(res["results"][0]["claims"], ["P1"])
        self.assertEqual(res["results"][1]["claims"], ["P2"])
        self.assertEqual(res["contract"]["claims"], {"P1": "covered", "P2": "covered"})
        self.assertEqual(res["contract"]["lifecycle"], "done")

    def test_one_green_one_red_same_note(self):
        spec = {"objective": "mix", "phases": [{
            "title": "P",
            "claims": [{"text": "uno"}, {"text": "dos"}],
            "gates": [
                {"cmd": "printf ok", "proves": ["P1"]},
                {"cmd": "exit 3", "proves": ["P2"]},
            ],
        }]}
        self.create_run(spec=spec)
        res = self.call("note", "write", {"gates": ["G1", "G2"]})
        self.assertTrue(res["ok"])
        self.assertFalse(res["passed"])
        self.assertEqual(res["results"][0]["exit_code"], 0)
        self.assertEqual(res["results"][1]["exit_code"], 3)
        self.assertEqual(res["results"][1]["claims"], [])
        self.assertEqual(res["contract"]["gates"]["G1"], "passed")
        self.assertEqual(res["contract"]["gates"]["G2"], "pending")
        self.assertFalse(res["contract"]["done"])

    def test_partial_does_not_pass_or_cover(self):
        self.create_run()
        res = self.call("note", "write", {"gates": ["G1"], "partial": True})
        self.assertTrue(res["ok"])
        self.assertFalse(res["passed"])
        self.assertEqual(res["results"][0]["claims"], [])
        self.assertEqual(res["contract"]["gates"]["G1"], "pending")
        self.assertEqual(res["contract"]["claims"], {"P1": "open"})
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertTrue(doc["evidence"][0]["partial"])

    def test_claims_filter_not_in_proves_rejected_no_write(self):
        spec = {"objective": "filtro", "phases": [{
            "title": "P", "claims": [{"text": "uno"}, {"text": "dos"}],
            "gates": [{"cmd": "true", "proves": ["P1"]}],
        }]}
        self.create_run(spec=spec)
        path = os.path.join(self.wt, ".riel/runs/r1.json")
        with open(path, "rb") as fh:
            before = fh.read()
        res = self.call("note", "write", {"gates": ["G1"], "claims": ["P2"]})
        self.assertFalse(res["ok"])
        self.assertIn("P2", res["error"])
        with open(path, "rb") as fh:
            after = fh.read()
        self.assertEqual(before, after)

    def test_claims_filter_subset_covers_only_filtered(self):
        spec = {"objective": "filtro", "phases": [{
            "title": "P", "claims": [{"text": "uno"}, {"text": "dos"}],
            "gates": [{"cmd": "true", "proves": ["P1", "P2"]}],
        }]}
        self.create_run(spec=spec)
        res = self.call("note", "write", {"gates": ["G1"], "claims": ["P1"]})
        self.assertTrue(res["passed"])
        self.assertEqual(res["results"][0]["claims"], ["P1"])
        self.assertEqual(res["contract"]["claims"], {"P1": "covered", "P2": "open"})

    def test_frozen_command_mismatch_rejected(self):
        self.create_run()
        res = self.call("note", "write", {"gates": ["G1"], "command": "echo other"})
        self.assertFalse(res["ok"])
        self.assertIn("frozen", res["error"])
        self.assertEqual(self.call("run", "status", {"slug": "r1"})["contract"]["evidence"]["total"], 0)

    def test_unfrozen_gate_requires_and_runs_command(self):
        spec = {"objective": "unfrozen", "phases": [{
            "claims": [{"text": "c"}], "gates": [{"label": "manual"}]}]}
        self.create_run(spec=spec)
        res = self.call("note", "write", {"gates": ["G1"]})
        self.assertFalse(res["ok"])
        self.assertIn("no frozen cmd", res["error"])
        res2 = self.call("note", "write", {"gates": ["G1"], "command": "true"})
        self.assertTrue(res2["ok"])
        self.assertTrue(res2["passed"])
        self.assertEqual(res2["contract"]["lifecycle"], "done")

    def test_mixed_unfrozen_and_frozen(self):
        spec = {"objective": "mixed", "phases": [{
            "claims": [{"text": "a"}, {"text": "b"}],
            "gates": [{"cmd": "true", "proves": ["P1"]}, {"label": "manual", "proves": ["P2"]}],
        }]}
        self.create_run(spec=spec)
        res = self.call("note", "write", {"gates": ["G1", "G2"], "command": "printf manual"})
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["results"]), 2)
        self.assertTrue(res["passed"])
        self.assertEqual(res["contract"]["gates"], {"G1": "passed", "G2": "passed"})

    def test_timeout_kills_grandchild_and_returns_124(self):
        cmd = "sh -c 'sleep 30 & echo $! > child.pid; wait'"
        self.create_run(spec=basic_spec(cmd=cmd))
        start = time.time()
        res = self.call("note", "write", {"gates": ["G1"], "timeout": 1})
        elapsed = time.time() - start
        self.assertLess(elapsed, 5.0)
        self.assertTrue(res["ok"])
        self.assertFalse(res["passed"])
        self.assertEqual(res["results"][0]["exit_code"], 124)
        self.assertIn("timeout", res["results"][0]["out_tail"])
        pid_file = os.path.join(self.wt, "child.pid")
        self.assertTrue(os.path.isfile(pid_file))
        pid = int(read(self.wt, "child.pid").strip())
        alive = False
        for _ in range(20):
            stat_path = "/proc/{}/stat".format(pid)
            if os.path.exists(stat_path):
                try:
                    fields = open(stat_path).read().split()
                    state = fields[2]
                except OSError:
                    state = "gone"
                if state not in ("Z", "X", "gone"):
                    alive = True
                    time.sleep(0.05)
                    continue
            alive = False
            break
        self.assertFalse(alive, "grandchild pid {} survived timeout".format(pid))

    def test_slow_gate_does_not_hold_lock(self):
        self.create_run(slug="slow", spec=basic_spec(cmd="sleep 2"))
        self.create_run(slug="fast")
        out = {}

        def run_slow():
            out["res"] = self.call("note", "write", {"slug": "slow", "gates": ["G1"], "timeout": 10})

        th = threading.Thread(target=run_slow)
        th.start()
        time.sleep(0.15)
        t0 = time.time()
        st = self.call("run", "status", {"slug": "fast"})
        li = self.call("run", "list")
        nt = self.call("note", "write", {"slug": "fast", "text": "hola"})
        elapsed = time.time() - t0
        th.join(timeout=15)
        self.assertTrue(st["ok"])
        self.assertTrue(li["ok"])
        self.assertTrue(nt["ok"])
        self.assertLess(elapsed, 0.8)
        self.assertTrue(out["res"]["ok"])

    def test_note_rejected_per_lifecycle(self):
        self.create_run(activate=False)
        res = self.call("note", "write", {"gates": ["G1"]})
        self.assertFalse(res["ok"])
        self.assertIn("draft", res["error"])
        self.call("run", "activate", {"slug": "r1"})
        self.call("run", "pause", {"slug": "r1"})
        res = self.call("note", "write", {"gates": ["G1"]})
        self.assertFalse(res["ok"])
        self.assertIn("paused", res["error"])
        self.call("run", "resume", {"slug": "r1"})
        self.call("note", "write", {"gates": ["G1"]})
        res = self.call("note", "write", {"gates": ["G1"]})
        self.assertFalse(res["ok"])
        self.assertIn("done", res["error"])

    def test_stuck_gates_counts_full_failures_skipping_partial(self):
        self.create_run(spec=basic_spec(cmd="false"))
        for _ in range(3):
            self.call("note", "write", {"gates": ["G1"]})
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st["stuck_gates"].get("G1"), 3)
        self.call("note", "write", {"gates": ["G1"], "partial": True})
        st2 = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st2["stuck_gates"].get("G1"), 3)
        self.call("note", "write", {"gates": ["G1"]})
        st3 = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st3["stuck_gates"].get("G1"), 4)

    def test_evidence_log_written(self):
        self.create_run(spec=basic_spec(cmd="printf 'hello-log\\n'"))
        res = self.call("note", "write", {"gates": ["G1"]})
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        row = doc["evidence"][0]
        self.assertEqual(row["log"], ".riel/logs/E1.log")
        self.assertIn("hello-log", read(self.wt, ".riel/logs/E1.log"))
        self.assertIn("hello-log", row["out"])

    def test_command_whitespace_normalized(self):
        self.create_run(spec=basic_spec(cmd="true   &&   printf ok"))
        res = self.call("note", "write", {"gates": ["G1"], "command": "true && printf ok"})
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["passed"])
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertEqual(doc["evidence"][0]["command"], "true   &&   printf ok")

    def test_md_view_marks_rows_valid_vs_superseded(self):
        spec = basic_spec()
        spec["phases"].append({"title": "Second", "depends_on": ["F1"],
                               "claims": [{"id": "P2", "text": "c2"}],
                               "gates": [{"id": "G2", "cmd": "printf two", "proves": ["P2"]}]})
        self.create_run(spec=spec)
        self.call("note", "write", {"gates": ["G1", "G2"]})
        md = self.call("run", "status", {"slug": "r1", "include_markdown": True})["markdown"]
        self.assertIn("## Evidence", md)
        self.assertIn("E1", md)
        self.assertIn("valid", md)
        self.assertIn("E2", md)
        spec2 = basic_spec()
        spec2["phases"].append({"title": "Second", "depends_on": ["F1"],
                                "claims": [{"id": "P2", "text": "c2"}],
                                "gates": [{"id": "G2", "cmd": "printf changed", "proves": ["P2"]}]})
        self.call("run", "update", {"slug": "r1", "spec": {"phases": spec2["phases"]}})
        md2 = self.call("run", "status", {"slug": "r1", "include_markdown": True})["markdown"]
        self.assertIn("superseded-by-command-change", md2)

    def test_md_view_distinguishes_failed_rows_from_command_change(self):
        spec = basic_spec()
        spec["phases"][0]["gates"][0]["cmd"] = "test -f src/produced.txt"
        self.create_run(spec=spec)
        self.call("note", "write", {"gates": ["G1"]})  # fails: file does not exist yet
        self.call("note", "write", {"gates": ["G1"], "partial": True})  # partial even if fails
        md = self.call("run", "status", {"slug": "r1", "include_markdown": True})["markdown"]
        self.assertIn("failed (not counted)", md)
        self.assertIn("partial (not counted)", md)
        self.assertNotIn("superseded-by-command-change", md)

    def test_note_contract_includes_todos_always(self):
        self.create_run()
        res = self.call("note", "write", {"gates": ["G1"], "text": None})
        self.assertIn("todos", res["contract"])


class TestUpdateReopenLifecycle(EngineCase):
    def test_update_prose_does_not_reopen(self):
        self.create_run()
        self.call("note", "write", {"gates": ["G1"]})
        res = self.call("run", "update", {"slug": "r1", "spec": {
            "context": "más contexto", "deliverable": "query + tests",
            "constraints": ["stdlib only"], "do_not": ["no migraciones"]}})
        self.assertTrue(res["ok"])
        self.assertEqual(res["reopened_gates"], [])
        self.assertEqual(res["contract"]["lifecycle"], "done")
        self.assertTrue(res["contract"]["done"])

    def test_update_cmd_reopens_only_that_gate(self):
        spec = {"objective": "db", "phases": [{
            "claims": [{"text": "a"}, {"text": "b"}],
            "gates": [
                {"id": "G1", "cmd": "true", "proves": ["P1"]},
                {"id": "G2", "cmd": "printf b", "proves": ["P2"]},
            ]}]}
        self.create_run(spec=spec)
        self.call("note", "write", {"gates": ["G1", "G2"]})
        self.assertEqual(self.call("run", "status", {"slug": "r1"})["contract"]["lifecycle"], "done")
        new_spec = {"phases": [{
            "claims": [{"text": "a"}, {"text": "b"}],
            "gates": [
                {"id": "G1", "cmd": "true", "proves": ["P1"]},
                {"id": "G2", "cmd": "printf changed", "proves": ["P2"]},
            ]}]}
        res = self.call("run", "update", {"slug": "r1", "spec": new_spec})
        self.assertTrue(res["ok"])
        self.assertEqual(res["reopened_gates"], ["G2"])
        c = res["contract"]
        self.assertEqual(c["lifecycle"], "active")
        self.assertEqual(c["gates"], {"G1": "passed", "G2": "pending"})
        self.assertEqual(c["claims"], {"P1": "covered", "P2": "open"})
        self.assertFalse(c["done"])
        rerun = self.call("note", "write", {"gates": ["G2"]})
        self.assertTrue(rerun["passed"])
        self.assertEqual(rerun["contract"]["lifecycle"], "done")
        self.assertEqual(rerun["contract"]["gates"]["G2"], "passed")

    def test_update_adds_phase_reopens_done(self):
        self.create_run()
        self.call("note", "write", {"gates": ["G1"]})
        spec = basic_spec()
        spec["phases"].append({"title": "More", "claims": [{"id": "P2", "text": "x"}],
                               "gates": [{"id": "G9", "cmd": "true", "proves": ["P2"]}]})
        res = self.call("run", "update", {"slug": "r1", "spec": {"phases": spec["phases"]}})
        self.assertTrue(res["ok"])
        self.assertEqual(res["contract"]["lifecycle"], "active")
        self.assertFalse(res["contract"]["done"])

    def test_git_commit_does_not_alter_done(self):
        self.create_run(spec=dict(basic_spec(), scope={"allow": ["**"], "deny": []}))
        self.call("note", "write", {"gates": ["G1"]})
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertTrue(st["done"])
        write(self.wt, "extra.txt", "new\n")
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", "extra")
        st2 = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertTrue(st2["done"])
        self.assertEqual(st2["lifecycle"], "done")
        self.assertEqual(st2["evidence"]["counted"], 1)

    def test_update_refused_on_terminal(self):
        self.create_run(slug="r1")
        self.create_run(slug="r2")
        self.call("run", "supersede", {"slug": "r1", "by": "r2"})
        res = self.call("run", "update", {"slug": "r1", "spec": {"context": "x"}})
        self.assertFalse(res["ok"])
        self.call("run", "abandon", {"slug": "r2"})
        res2 = self.call("run", "update", {"slug": "r2", "spec": {"context": "x"}})
        self.assertFalse(res2["ok"])

    def test_update_reset_baseline_and_scope_change(self):
        self.create_run(spec=dict(basic_spec(), scope={"allow": ["lib/**"], "deny": []}))
        write(self.wt, "other.txt", "x\n")
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertIn("other.txt", st["scope_violations"])
        res = self.call("run", "update", {"slug": "r1", "spec": {}, "reset_baseline": True})
        self.assertTrue(res["ok"])
        self.assertEqual(res["contract"]["scope_violations"], [])
        write(self.wt, "lib/a.py", "x\n")
        res2 = self.call("run", "update", {"slug": "r1", "spec": {"scope": {"allow": ["**"], "deny": []}}})
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["contract"]["scope_violations"], [])

    def test_update_shaping_sha_no_invalidation(self):
        self.create_shape(slug="shp1")
        self.create_run(spec=dict(basic_spec(), shaping="shp1"))
        self.call("note", "write", {"gates": ["G1"]})
        res = self.call("run", "update", {"slug": "r1", "spec": {"shaping": None}})
        self.assertTrue(res["ok"])
        self.assertIsNone(res["contract"]["shaping"])
        res2 = self.call("run", "update", {"slug": "r1", "spec": {"shaping": "shp1"}})
        self.assertTrue(res2["ok"])
        self.assertTrue(res2["contract"]["done"])
        self.assertEqual(res2["contract"]["evidence"]["counted"], 1)

    def test_activate_idempotent_and_wrong_lifecycle(self):
        self.create_run(activate=False)
        a1 = self.call("run", "activate", {"slug": "r1"})
        self.assertTrue(a1["ok"])
        a2 = self.call("run", "activate", {"slug": "r1"})
        self.assertTrue(a2["ok"])
        self.assertEqual(a2["contract"]["lifecycle"], "active")
        self.call("run", "pause", {"slug": "r1"})
        a3 = self.call("run", "activate", {"slug": "r1"})
        self.assertFalse(a3["ok"])

    def test_pause_resume_and_reason(self):
        self.create_run()
        p = self.call("run", "pause", {"slug": "r1", "reason": "waiting"})
        self.assertTrue(p["ok"])
        self.assertEqual(p["contract"]["lifecycle"], "paused")
        self.assertEqual(p["contract"]["lifecycle_reason"], "waiting")
        self.assertEqual(p["contract"]["next"], "paused")
        r = self.call("run", "resume", {"slug": "r1"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["contract"]["lifecycle"], "active")
        self.assertIsNone(r["contract"]["lifecycle_reason"])
        self.create_run(slug="draft1", activate=False)
        rd = self.call("run", "resume", {"slug": "draft1"})
        self.assertEqual(rd["contract"]["lifecycle"], "active")

    def test_supersede_validation_and_marking(self):
        self.create_run(slug="old")
        res = self.call("run", "supersede", {"slug": "old", "by": "missing"})
        self.assertFalse(res["ok"])
        res = self.call("run", "supersede", {"slug": "old", "by": "old"})
        self.assertFalse(res["ok"])
        self.create_run(slug="new")
        res = self.call("run", "supersede", {"slug": "old", "by": "new", "reason": "replan"})
        self.assertTrue(res["ok"])
        c = res["contract"]
        self.assertEqual(c["lifecycle"], "superseded")
        self.assertEqual(c["superseded_by"], "new")
        self.assertEqual(c["next"], "superseded by new")

    def test_abandon_marks_abandoned(self):
        self.create_run()
        res = self.call("run", "abandon", {"slug": "r1", "reason": "dropped"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["contract"]["lifecycle"], "abandoned")
        self.assertEqual(res["contract"]["next"], "abandoned")

    def test_archive_moves_files(self):
        self.create_run()
        res = self.call("run", "archive", {"slug": "r1"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["archived_slug"], "r1")
        self.assertTrue(res["archived_to"].startswith(".riel/archive/"))
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/r1.json")))
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/r1.md")))
        dest = os.path.join(self.wt, res["archived_to"].replace("/", os.sep), "runs")
        self.assertTrue(os.path.isfile(os.path.join(dest, "r1.json")))
        self.assertFalse(os.path.exists(os.path.join(dest, "r1.md")))
        self.assertNotIn("view", res)

    def test_slice_by_id_and_index(self):
        spec = {"objective": "slice me", "context": "ctx", "phases": [
            {"title": "Uno", "steps": ["s1"], "claims": [{"text": "c1"}],
             "gates": [{"cmd": "true"}]},
            {"title": "Dos", "depends_on": ["F1"], "gates": [{"cmd": "true"}]}]}
        self.create_run(spec=spec)
        res = self.call("run", "slice", {"slug": "r1", "phase": "F2"})
        self.assertTrue(res["ok"])
        sl = res["slice"]
        self.assertEqual(sl["slug"], "r1")
        self.assertEqual(sl["phase"]["id"], "F2")
        self.assertEqual(sl["phase"]["depends_on"], ["F1"])
        res2 = self.call("run", "slice", {"slug": "r1", "phase": 1})
        self.assertEqual(res2["slice"]["phase"]["id"], "F1")
        self.assertEqual(res2["slice"]["phase"]["steps"], ["s1"])
        res3 = self.call("run", "slice", {"slug": "r1", "phase": "F9"})
        self.assertFalse(res3["ok"])

    def test_status_done_after_resume_if_formula(self):
        self.create_run()
        self.call("run", "pause", {"slug": "r1"})
        self.call("run", "resume", {"slug": "r1"})
        self.call("note", "write", {"gates": ["G1"]})
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st["lifecycle"], "done")
        self.assertTrue(st["done"])
        p = self.call("run", "pause", {"slug": "r1"})
        self.assertFalse(p["ok"])


class TestScopeBaseline(EngineCase):
    def test_inherited_dirty_before_activate_ignored(self):
        write(self.wt, "other.txt", "dirty before\n")
        self.create_run(spec=dict(basic_spec(), scope={"allow": ["lib/**"], "deny": []}))
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st["scope_violations"], [])

    def test_violation_detected_and_revert_cleans(self):
        write(self.wt, "lib/ok.txt", "base\n")
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", "lib")
        self.create_run(spec=dict(basic_spec(), scope={"allow": ["lib/**"], "deny": []}))
        write(self.wt, "other.txt", "bad\n")
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st["scope_violations"], ["other.txt"])
        write(self.wt, "lib/ok.txt", "base\n")
        os.remove(os.path.join(self.wt, "other.txt"))
        st2 = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st2["scope_violations"], [])

    def test_commit_does_not_launder_violation(self):
        self.create_run(spec=dict(basic_spec(), scope={"allow": ["lib/**"], "deny": []}))
        write(self.wt, "other.txt", "bad\n")
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertIn("other.txt", st["scope_violations"])
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", "launder")
        st2 = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertIn("other.txt", st2["scope_violations"])

    def test_globs_allow_deny_and_double_star(self):
        self.create_run(spec=dict(basic_spec(), scope={
            "allow": ["lib/**"], "deny": ["**/*.key", "lib/secret/**"]}))
        write(self.wt, "lib/sub/file.py", "a\n")
        write(self.wt, "lib/a.key", "k\n")
        write(self.wt, "lib/secret/x.py", "s\n")
        write(self.wt, "test/t.py", "t\n")
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(sorted(st["scope_violations"]),
                         ["lib/a.key", "lib/secret/x.py", "test/t.py"])

    def test_deny_wins_over_allow(self):
        self.create_run(spec=dict(basic_spec(), scope={"allow": ["**"], "deny": ["secret/**"]}))
        write(self.wt, "secret/a.txt", "x\n")
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st["scope_violations"], ["secret/a.txt"])

    def test_scope_violation_blocks_done(self):
        self.create_run(spec=dict(basic_spec(), scope={"allow": ["lib/**"], "deny": []}))
        write(self.wt, "other.txt", "bad\n")
        res = self.call("note", "write", {"gates": ["G1"]})
        self.assertTrue(res["passed"])
        self.assertFalse(res["contract"]["done"])
        self.assertEqual(res["contract"]["lifecycle"], "active")
        self.assertIn("other.txt", res["scope_violations"])

    def test_riel_dir_never_violates(self):
        self.create_run(spec=dict(basic_spec(), scope={"allow": ["lib/**"], "deny": []}))
        write(self.wt, ".riel/custom.txt", "x\n")
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st["scope_violations"], [])

    def test_untracked_deletion_cleans_violation(self):
        self.create_run(spec=dict(basic_spec(), scope={"allow": ["lib/**"], "deny": []}))
        write(self.wt, "new.txt", "x\n")
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertIn("new.txt", st["scope_violations"])
        os.remove(os.path.join(self.wt, "new.txt"))
        st2 = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st2["scope_violations"], [])


class TestScopeNoGit(EngineCase):
    git = False

    def test_non_git_scope_empty_and_baseline_none(self):
        self.create_run(spec=dict(basic_spec(), scope={"allow": ["lib/**"], "deny": []}))
        write(self.wt, "other.txt", "x\n")
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st["scope_violations"], [])
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertIsNone(doc["scope_baseline"])
        res = self.call("note", "write", {"gates": ["G1"]})
        self.assertTrue(res["contract"]["done"])


class TestNoteNonGate(EngineCase):
    def test_text_note_and_decision_note(self):
        self.create_run()
        r1 = self.call("note", "write", {"slug": "r1", "text": "hola"})
        self.assertTrue(r1["ok"])
        self.assertTrue(r1["passed"])
        r2 = self.call("note", "write", {"slug": "r1", "decision": "usar índice"})
        self.assertTrue(r2["ok"])
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertEqual([n["kind"] for n in doc["notes"]], ["note", "decision"])
        self.assertEqual(doc["notes"][0]["text"], "hola")

    def test_notes_capped_at_last_100(self):
        self.create_run()
        for i in range(105):
            res = self.call("note", "write", {"slug": "r1", "text": "n{}".format(i)})
            self.assertTrue(res["ok"])
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertEqual(len(doc["notes"]), 100)
        self.assertEqual(doc["notes"][-1]["text"], "n104")
        self.assertEqual(doc["notes"][0]["text"], "n5")

    def test_open_questions_increment_ids(self):
        self.create_run()
        r1 = self.call("note", "write", {"slug": "r1", "open": "¿Qué índice?", "settled_by": "benchmark"})
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["question_id"], "Q1")
        r2 = self.call("note", "write", {"slug": "r1", "open": "¿Otra?"})
        self.assertEqual(r2["question_id"], "Q2")
        self.assertEqual(r2["contract"]["open"], {"Q1": "open", "Q2": "open"})
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertEqual(doc["open"][0]["settled_by"], "benchmark")
        self.assertIsNone(doc["open"][0]["answer"])

    def test_close_with_answer_and_duplicate_error(self):
        self.create_run()
        self.call("note", "write", {"slug": "r1", "open": "¿Q?"})
        res = self.call("note", "write", {"slug": "r1", "close": "Q1", "answer": "sí"})
        self.assertTrue(res["ok"])
        self.assertTrue(res["passed"])
        self.assertEqual(res["contract"]["open"], {"Q1": "closed"})
        res2 = self.call("note", "write", {"slug": "r1", "close": "Q1", "answer": "otra"})
        self.assertFalse(res2["ok"])
        self.assertIn("already closed", res2["error"])

    def test_close_accepts_int_id(self):
        self.create_run()
        self.call("note", "write", {"slug": "r1", "open": "¿Q?"})
        res = self.call("note", "write", {"slug": "r1", "close": 1, "answer": "ok"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["question_id"], "Q1")

    def test_close_with_passing_evidence_int(self):
        self.create_run()
        self.call("note", "write", {"slug": "r1", "open": "¿Q?"})
        self.call("note", "write", {"slug": "r1", "gates": ["G1"]})
        res = self.call("note", "write", {"slug": "r1", "close": "Q1", "evidence": 1})
        self.assertTrue(res["ok"])
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertEqual(doc["open"][0]["evidence"], "E1")

    def test_close_with_red_evidence_rejected(self):
        self.create_run(spec=basic_spec(cmd="false"))
        self.call("note", "write", {"slug": "r1", "open": "¿Q?"})
        self.call("note", "write", {"slug": "r1", "gates": ["G1"]})
        res = self.call("note", "write", {"slug": "r1", "close": "Q1", "evidence": "E1"})
        self.assertFalse(res["ok"])
        self.assertIn("not a passing", res["error"])

    def test_close_with_stale_command_evidence_rejected(self):
        self.create_run()
        self.call("note", "write", {"slug": "r1", "open": "¿Q?"})
        self.call("note", "write", {"slug": "r1", "gates": ["G1"]})
        spec = basic_spec()
        spec["phases"][0]["gates"][0]["id"] = "G1"
        spec["phases"][0]["gates"][0]["cmd"] = "printf new"
        self.call("run", "update", {"slug": "r1", "spec": {"phases": spec["phases"]}})
        res = self.call("note", "write", {"slug": "r1", "close": "Q1", "evidence": "E1"})
        self.assertFalse(res["ok"])
        self.assertIn("stale", res["error"])

    def test_close_answer_in_done_does_not_reopen(self):
        self.create_run()
        self.call("note", "write", {"slug": "r1", "open": "¿Q?"})
        self.call("note", "write", {"slug": "r1", "gates": ["G1"]})
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertEqual(st["lifecycle"], "done")
        res = self.call("note", "write", {"slug": "r1", "close": "Q1", "answer": "listo"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["contract"]["lifecycle"], "done")
        self.assertTrue(res["contract"]["done"])
        self.assertEqual(res["contract"]["open"], {"Q1": "closed"})

    def test_one_note_one_kind_and_empty(self):
        self.create_run()
        res = self.call("note", "write", {"slug": "r1", "text": "x", "open": "q"})
        self.assertFalse(res["ok"])
        self.assertIn("one note, one kind", res["error"])
        res2 = self.call("note", "write", {"slug": "r1"})
        self.assertFalse(res2["ok"])
        self.assertIn("nothing to note", res2["error"])
        res3 = self.call("note", "write", {"slug": "r1", "core": "x"})
        self.assertFalse(res3["ok"])
        self.assertIn("nothing to note", res3["error"])

    def test_invalid_auxiliary_args_rejected(self):
        self.create_run()
        self.assertFalse(self.call("note", "write", {"slug": "r1", "text": "x", "answer": "a"})["ok"])
        self.assertFalse(self.call("note", "write", {"slug": "r1", "text": "x", "evidence": "E1"})["ok"])
        self.assertFalse(self.call("note", "write", {"slug": "r1", "text": "x", "covering": "c"})["ok"])
        self.assertFalse(self.call("note", "write", {"slug": "r1", "text": "x", "partial": True})["ok"])
        self.assertFalse(self.call("note", "write", {"slug": "r1", "text": "x", "command": "true"})["ok"])
        self.assertFalse(self.call("note", "write", {"slug": "r1", "close": "Q1"})["ok"])
        self.assertFalse(self.call("note", "write", {"slug": "r1", "text": "a", "decision": "b"})["ok"])

    def test_note_view_md_lists_notes_and_questions(self):
        self.create_run()
        self.call("note", "write", {"slug": "r1", "text": "nota visible"})
        self.call("note", "write", {"slug": "r1", "open": "¿pregunta?"})
        self.call("note", "write", {"slug": "r1", "close": "Q1", "answer": "respuesta"})
        md = self.call("run", "status", {"slug": "r1", "include_markdown": True})["markdown"]
        self.assertIn("nota visible", md)
        self.assertIn("¿pregunta?", md)
        self.assertIn("respuesta", md)
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/r1.md")))


class TestShape(EngineCase):
    def test_create_auto_findings_and_id(self):
        res = self.create_shape()
        self.assertTrue(res["ok"])
        self.assertTrue(res["valid"])
        shape = res["shape"]
        self.assertEqual(shape["format"], "riel-shape/v4")
        self.assertTrue(shape["id"].startswith("shp_"))
        self.assertEqual(len(shape["id"]), 12)
        self.assertEqual(shape["findings"][0]["id"], "F1")
        self.assertEqual(shape["path"], ".riel/shapings/shp-one.md")
        self.assertNotIn("view", shape)
        self.assertNotIn("view", res)
        self.assertTrue(os.path.isfile(os.path.join(self.wt, ".riel/shapings/shp-one.md")))
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/shapings/shp-one.json")))
        md = read(self.wt, ".riel/shapings/shp-one.md")
        self.assertTrue(md.startswith("<!-- riel-shape id:{} -->".format(shape["id"])))
        self.assertIn("# Shaping: shp-one", md)
        self.assertIn("## Question", md)
        self.assertIn("## Answer", md)
        self.assertIn("## Findings", md)

    def test_create_requires_question_answer(self):
        base = {"question": "", "answer": "a", "findings": ["f"]}
        self.assertFalse(self.call("shape", "create", {"slug": "s1", "spec": base})["ok"])
        base = {"question": "q", "answer": "", "findings": ["f"]}
        self.assertFalse(self.call("shape", "create", {"slug": "s1", "spec": base})["ok"])

    def test_validate_requires_finding_or_decided_by(self):
        res = self.create_shape(slug="s1", findings=[])
        self.assertFalse(res["ok"])
        res2 = self.create_shape(slug="s2", findings=[], decided_by="owner")
        self.assertTrue(res2["ok"])

    def test_placeholder_rejected(self):
        res = self.create_shape(slug="s1", answer="{{answer}}")
        self.assertFalse(res["ok"])
        self.assertIn("placeholder", res["error"])
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/shapings/s1.md")))
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/shapings/s1.json")))

    def test_broken_source_rejected_no_write(self):
        res = self.create_shape(slug="s1", findings=[
            {"title": "x", "source": "lib/missing.ex:1"}])
        self.assertFalse(res["ok"])
        self.assertIn("not found", res["error"])
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/shapings/s1.md")))
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/shapings/s1.json")))

    def test_source_repo_sha_immutable_after_delete(self):
        write(self.wt, "lib/orders.ex", "def list_orders do\n  :ok\nend\n")
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", "orders")
        sha = _git(self.wt, "rev-parse", "HEAD").stdout.strip()
        os.remove(os.path.join(self.wt, "lib/orders.ex"))
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", "delete")
        res = self.create_shape(slug="s1", findings=[
            {"title": "orders", "source": "repo@{}:lib/orders.ex:1-3#list_orders".format(sha)}])
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["valid"])

    def test_source_repository_alias_and_posix_path(self):
        write(self.wt, "lib/a.ex", "def alpha do\nend\n")
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", "a")
        sha = _git(self.wt, "rev-parse", "HEAD").stdout.strip()
        res = self.create_shape(slug="s1", findings=[
            {"title": "a", "source": "repository@{}:lib/a.ex#alpha".format(sha)}])
        self.assertTrue(res["ok"], res)
        res2 = self.create_shape(slug="s2", findings=[
            {"title": "b", "source": "lib/a.ex:1-2#alpha"}])
        self.assertTrue(res2["ok"], res2)

    def test_source_symbol_word_boundary(self):
        write(self.wt, "lib/a.ex", "def list_orders_v2 do\nend\n")
        bad = self.create_shape(slug="s1", findings=[
            {"title": "x", "source": "lib/a.ex#list_orders"}])
        self.assertFalse(bad["ok"])
        self.assertIn("symbol", bad["error"])
        good = self.create_shape(slug="s2", findings=[
            {"title": "x", "source": "lib/a.ex#list_orders_v2"}])
        self.assertTrue(good["ok"], good)

    def test_source_out_of_range_symbol_warns_but_valid(self):
        write(self.wt, "lib/a.ex", "line1\nline2\nline3\ndef alpha do\nend\n")
        res = self.create_shape(slug="s1", findings=[
            {"title": "x", "source": "lib/a.ex:1-2#alpha"}])
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["valid"])
        self.assertTrue(any("outside lines" in w for w in res["warnings"]))

    def test_source_lines_out_of_bounds_issue(self):
        write(self.wt, "lib/a.ex", "line1\n")
        res = self.call("shape", "validate", {"slug": "x"})
        self.assertFalse(res["ok"])
        bad = self.create_shape(slug="s1", findings=[
            {"title": "x", "source": "lib/a.ex:5"}])
        self.assertFalse(bad["ok"])
        self.assertIn("out of bounds", bad["error"])

    def test_source_path_escape_rejected(self):
        outside = os.path.join(os.path.dirname(self.wt), "outside.txt")
        with open(outside, "w", encoding="utf-8") as fh:
            fh.write("x\n")
        try:
            res = self.create_shape(slug="s1", findings=[
                {"title": "x", "source": "../outside.txt:1"}])
            self.assertFalse(res["ok"])
            res2 = self.create_shape(slug="s2", findings=[
                {"title": "x", "source": outside}])
            self.assertFalse(res2["ok"])
        finally:
            os.remove(outside)

    def test_free_text_sources_not_verified(self):
        res = self.create_shape(slug="s1", findings=[
            {"title": "a", "source": "owner decision"},
            {"title": "b", "source": "benchmark: p50 4ms"},
            {"title": "c", "source": "PocketBase docs"},
            {"title": "d", "source": "https://example.com/x"},
            {"title": "e", "source": "cmd: mix test"},
        ])
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["valid"])

    def test_update_preserves_id_created_at_and_allow_invalid(self):
        created = self.create_shape(slug="s1")
        sid = created["shape"]["id"]
        self.assertIsInstance(created["shape"]["created_at"], float)
        self.assertIsInstance(created["shape"]["updated_at"], float)
        res = self.call("shape", "update", {"slug": "s1", "spec": {
            "answer": "nueva respuesta", "decisions": ["d1"]}})
        self.assertTrue(res["ok"])
        self.assertEqual(res["shape"]["id"], sid)
        self.assertIsInstance(res["shape"]["created_at"], float)
        self.assertEqual(res["shape"]["answer"], "nueva respuesta")
        self.assertEqual(res["shape"]["decisions"], ["d1"])
        bad = self.call("shape", "update", {"slug": "s1", "spec": {
            "findings": [{"title": "x", "source": "lib/nope.ex"}]}})
        self.assertFalse(bad["ok"])
        allowed = self.call("shape", "update", {"slug": "s1", "allow_invalid": True, "spec": {
            "findings": [{"title": "x", "source": "lib/nope.ex"}]}})
        self.assertTrue(allowed["ok"])
        self.assertFalse(allowed["valid"])

    def test_duplicate_slug_force_preserves_id(self):
        c1 = self.create_shape(slug="s1")
        c2 = self.create_shape(slug="s1")
        self.assertFalse(c2["ok"])
        c3 = self.call("shape", "create", {
            "slug": "s1", "force": True,
            "spec": {"question": "q2", "answer": "a2", "findings": ["f2"]}})
        self.assertTrue(c3["ok"])
        self.assertEqual(c3["shape"]["id"], c1["shape"]["id"])

    def test_shape_status_list_and_validate(self):
        self.create_shape(slug="s1")
        st = self.call("shape", "status", {"slug": "s1"})
        self.assertTrue(st["ok"])
        self.assertTrue(st["valid"])
        self.assertEqual(st["path"], ".riel/shapings/s1.md")
        self.assertNotIn("view", st)
        self.assertNotIn("view", st["shape"])
        self.assertIn("markdown", st)
        self.assertEqual(st["markdown"], read(self.wt, ".riel/shapings/s1.md"))
        li = self.call("shape", "list")
        self.assertTrue(li["ok"])
        self.assertEqual(len(li["shapes"]), 1)
        row = li["shapes"][0]
        for key in ("slug", "id", "question", "answer", "decided_by",
                    "findings_count", "open_count", "updated_at"):
            self.assertIn(key, row)
        va = self.call("shape", "validate", {"slug": "s1"})
        self.assertTrue(va["ok"])
        self.assertTrue(va["valid"])
        self.assertFalse(self.call("shape", "validate", {"slug": "missing"})["ok"])

    def test_findings_dict_ids_auto_and_strings(self):
        res = self.create_shape(slug="s1", findings=[
            {"title": "uno", "body": "b1", "source": ""},
            {"id": "F7", "title": "siete"},
            {"title": "tres"},
        ])
        self.assertTrue(res["ok"], res)
        ids = [f["id"] for f in res["shape"]["findings"]]
        self.assertEqual(ids, ["F1", "F7", "F3"])


class TestProject(EngineCase):
    def make_project(self, nodes=None, slug_shape="shp1"):
        if slug_shape:
            self.create_shape(slug=slug_shape)
        nodes = nodes or [{"title": "Schema", "shaping": slug_shape}]
        return self.call("project", "create", {"spec": {"title": "Rollout", "nodes": nodes}})

    def test_create_auto_ids_and_status_pending_blocked(self):
        self.create_shape(slug="shp1")
        res = self.call("project", "create", {"spec": {"title": "P", "nodes": [
            {"title": "Uno", "shaping": "shp1"},
            {"title": "Dos", "depends_on": ["S1"]},
        ]}})
        self.assertTrue(res["ok"])
        proj = res["project"]
        self.assertFalse(proj["done"])
        self.assertEqual(proj["nodes"][0]["id"], "S1")
        self.assertEqual(proj["nodes"][0]["status"], "pending")
        self.assertEqual(proj["nodes"][1]["status"], "blocked")
        self.assertEqual(proj["next"], "S1")
        self.assertNotIn("view", proj)
        self.assertNotIn("view", res)
        self.assertTrue(os.path.isfile(os.path.join(self.wt, ".riel/project.json")))
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/project.md")))

    def test_create_duplicate_without_force_and_force(self):
        self.assertTrue(self.make_project(slug_shape=None)["ok"])
        res2 = self.call("project", "create", {"spec": {"nodes": [{"title": "X"}]}})
        self.assertFalse(res2["ok"])
        res3 = self.call("project", "create", {"force": True,
                                               "spec": {"nodes": [{"title": "X"}]}})
        self.assertTrue(res3["ok"])

    def test_validate_unknown_shaping_and_cycle(self):
        res = self.call("project", "validate", {"spec": {"nodes": [
            {"title": "A", "shaping": "nope"}]}})
        self.assertTrue(res["ok"])
        self.assertFalse(res["valid"])
        res2 = self.call("project", "validate", {"spec": {"nodes": [
            {"id": "S1", "title": "A", "depends_on": ["S2"]},
            {"id": "S2", "title": "B", "depends_on": ["S1"]}]}})
        self.assertFalse(res2["valid"])
        res3 = self.call("project", "validate", {"spec": {"nodes": [
            {"id": "S1", "title": "A", "depends_on": ["S1"]}]}})
        self.assertFalse(res3["valid"])

    def test_status_missing_file(self):
        res = self.call("project", "status")
        self.assertFalse(res["ok"])
        self.assertIn("no project file", res["error"])

    def test_validate_saved_project(self):
        self.assertTrue(self.make_project()["ok"])
        res = self.call("project", "validate")
        self.assertTrue(res["ok"])
        self.assertTrue(res["valid"])

    def test_linked_run_by_shaping_active_then_done_then_archive(self):
        self.create_shape(slug="shp1")
        self.call("project", "create", {"spec": {"title": "P", "nodes": [
            {"id": "S1", "title": "Schema", "shaping": "shp1"}]}})
        self.create_run(slug="run-one", spec=dict(basic_spec(), shaping="shp1"))
        st = self.call("project", "status")["project"]
        self.assertEqual(st["nodes"][0]["status"], "active")
        self.assertEqual(st["nodes"][0]["run"], "run-one")
        self.assertFalse(st["nodes"][0]["done"])
        self.call("note", "write", {"slug": "run-one", "gates": ["G1"]})
        st2 = self.call("project", "status")["project"]
        self.assertEqual(st2["nodes"][0]["status"], "done")
        self.assertTrue(st2["done"])
        self.assertEqual(st2["next"], "done")
        arch = self.call("run", "archive", {"slug": "run-one"})
        self.assertTrue(arch["ok"])
        st3 = self.call("project", "status")["project"]
        self.assertEqual(st3["nodes"][0]["status"], "done")
        self.assertTrue(st3["done"])

    def test_archive_done_run_persists_result_without_status_first(self):
        self.create_shape(slug="shp1")
        self.call("project", "create", {"spec": {"title": "P", "nodes": [
            {"id": "S1", "title": "Schema", "shaping": "shp1"}]}})
        self.create_run(slug="run-one", spec=dict(basic_spec(), shaping="shp1"))
        self.call("note", "write", {"slug": "run-one", "gates": ["G1"]})
        self.call("run", "archive", {"slug": "run-one"})
        doc = json.loads(read(self.wt, ".riel/project.json"))
        self.assertEqual(doc["results"]["S1"]["outcome"], "done")
        st = self.call("project", "status")["project"]
        self.assertEqual(st["nodes"][0]["status"], "done")

    def test_supersede_resolved_by_successor_done(self):
        self.create_shape(slug="shp1")
        self.call("project", "create", {"spec": {"title": "P", "nodes": [
            {"id": "S1", "title": "A", "run": "run-a", "shaping": "shp1"}]}})
        self.create_run(slug="run-a", spec=dict(basic_spec(), shaping="shp1"))
        self.create_run(slug="run-b", spec=dict(basic_spec(), shaping="shp1"))
        self.call("run", "supersede", {"slug": "run-a", "by": "run-b"})
        st = self.call("project", "status")["project"]
        self.assertEqual(st["nodes"][0]["status"], "active")
        self.call("note", "write", {"slug": "run-b", "gates": ["G1"]})
        st2 = self.call("project", "status")["project"]
        self.assertEqual(st2["nodes"][0]["status"], "done")
        self.assertTrue(st2["done"])

    def test_project_update_title_and_nodes(self):
        self.make_project(slug_shape=None)
        res = self.call("project", "update", {"spec": {
            "title": "Nuevo", "nodes": [{"title": "A"}, {"title": "B", "depends_on": ["S1"]}]}})
        self.assertTrue(res["ok"])
        self.assertEqual(res["project"]["title"], "Nuevo")
        self.assertEqual(len(res["project"]["nodes"]), 2)
        res2 = self.call("project", "update", {"title": "Otro"})
        self.assertEqual(res2["project"]["title"], "Otro")

    def test_project_status_paths_and_fields(self):
        self.make_project()
        st = self.call("project", "status")["project"]
        self.assertEqual(st["path"], ".riel/project.json")
        self.assertNotIn("view", st)
        for key in ("title", "done", "next", "nodes"):
            self.assertIn(key, st)
        node = st["nodes"][0]
        for key in ("id", "title", "question", "shaping", "depends_on", "status", "run", "done"):
            self.assertIn(key, node)


class TestClean(EngineCase):
    def test_clean_no_riel(self):
        res = self.call("clean", "run")
        self.assertTrue(res["ok"])
        self.assertFalse(res["cleaned"])
        self.assertEqual(res["message"], "nothing to clean")
        self.assertEqual(res["worktree"], self.wt)

    def test_clean_only_lock_and_archive_is_nothing(self):
        os.makedirs(os.path.join(self.wt, ".riel/archive/old"), exist_ok=True)
        write(self.wt, ".riel/.run.lock", "")
        res = self.call("clean", "run")
        self.assertFalse(res["cleaned"])
        self.assertEqual(res["message"], "nothing to clean")

    def test_clean_archives_by_default_and_keeps_archive_and_lock(self):
        self.create_run()
        self.create_shape(slug="shp1")
        res = self.call("clean", "run")
        self.assertTrue(res["ok"])
        self.assertTrue(res["cleaned"])
        self.assertTrue(res["archived"])
        self.assertTrue(res["archived_to"].startswith(".riel/archive/"))
        self.assertIn("cp -a", res["restore"])
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/r1.json")))
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/shapings/shp1.json")))
        arch = os.path.join(self.wt, res["archived_to"].replace("/", os.sep))
        self.assertTrue(os.path.isfile(os.path.join(arch, "runs", "r1.json")))
        self.assertFalse(os.path.exists(os.path.join(arch, "runs", "r1.md")))
        self.assertTrue(os.path.isfile(os.path.join(arch, "shapings", "shp1.md")))
        self.assertFalse(os.path.exists(os.path.join(arch, "shapings", "shp1.json")))
        self.assertTrue(os.path.isdir(os.path.join(self.wt, ".riel/archive")))
        self.assertTrue(os.path.isfile(os.path.join(self.wt, ".riel/.run.lock")))

    def test_second_clean_nothing_to_clean(self):
        self.create_run()
        res = self.call("clean", "run")
        self.assertTrue(res["cleaned"])
        res2 = self.call("clean", "run")
        self.assertTrue(res2["ok"])
        self.assertFalse(res2["cleaned"])
        self.assertEqual(res2["message"], "nothing to clean")

    def test_clean_force_wipes_without_new_archive(self):
        self.create_run()
        self.call("clean", "run")
        first_archives = os.listdir(os.path.join(self.wt, ".riel/archive"))
        self.assertEqual(len(first_archives), 1)
        self.create_run(slug="r2")
        res = self.call("clean", "run", {"force": True})
        self.assertTrue(res["cleaned"])
        self.assertFalse(res["archived"])
        self.assertIn("wiped", res["message"])
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/r2.json")))
        second_archives = os.listdir(os.path.join(self.wt, ".riel/archive"))
        self.assertEqual(len(second_archives), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.wt, ".riel/.run.lock")))

    def test_clean_decoy_outside_intact(self):
        self.create_run()
        write(self.wt, "decoy.txt", "keep me\n")
        res = self.call("clean", "run")
        self.assertTrue(res["cleaned"])
        self.assertEqual(read(self.wt, "decoy.txt"), "keep me\n")

    def test_clean_does_not_follow_symlink_outside(self):
        outside_td, outside = make_worktree(git=False)
        try:
            write(outside, "precious.txt", "precious\n")
            os.makedirs(os.path.join(self.wt, ".riel"), exist_ok=True)
            os.symlink(outside, os.path.join(self.wt, ".riel/evil"))
            self.create_run()
            res = self.call("clean", "run")
            self.assertTrue(res["ok"])
            self.assertTrue(os.path.isfile(os.path.join(outside, "precious.txt")))
            self.assertFalse(os.path.lexists(os.path.join(self.wt, ".riel/evil")))
        finally:
            outside_td.cleanup()

    def test_clean_archive_unique_timestamps(self):
        self.create_run()
        res1 = self.call("clean", "run")
        self.create_run(slug="r2")
        res2 = self.call("clean", "run")
        self.assertNotEqual(res1["archived_to"], res2["archived_to"])
        self.assertEqual(len(os.listdir(os.path.join(self.wt, ".riel/archive"))), 2)


class TestLayoutV61(EngineCase):
    def _md_files(self, rel):
        root = os.path.join(self.wt, rel)
        if not os.path.isdir(root):
            return []
        return sorted(f for f in os.listdir(root) if f.endswith(".md"))

    def test_01_no_md_runs_no_project_md_no_view_key(self):
        res = self.create_run(slug="r1")
        self.assertTrue(res["ok"])
        self.assertNotIn("view", res)
        self.assertNotIn("view", res["contract"])
        nt = self.call("note", "write", {"slug": "r1", "text": "hola"})
        self.assertNotIn("view", nt["contract"])
        up = self.call("run", "update", {"slug": "r1", "spec": {"context": "ctx"}})
        self.assertTrue(up["ok"])
        self.assertNotIn("view", up["contract"])
        pa = self.call("run", "pause", {"slug": "r1"})
        self.assertTrue(pa["ok"])
        self.assertNotIn("view", pa["contract"])
        re = self.call("run", "resume", {"slug": "r1"})
        self.assertTrue(re["ok"])
        self.assertNotIn("view", re["contract"])
        self.assertEqual(self._md_files(".riel/runs"), [])
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/project.md")))
        self.create_shape(slug="shp1")
        self.call("project", "create", {"spec": {"nodes": [
            {"title": "A", "shaping": "shp1"}]}})
        self.assertNotIn("view", self.call("project", "status")["project"])
        self.assertNotIn("view", self.call("project", "update", {"title": "B"})["project"])
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/project.md")))
        li = self.call("run", "list")
        for c in li["contracts"]:
            self.assertNotIn("view", c)

    def test_02_shaping_markdown_roundtrip_exact(self):
        shape = {
            "id": "shp_1a2b3c4d",
            "slug": "checkout-tenant",
            "question": "¿Cómo aislar tenants?\n¿Por tenant_id?",
            "answer": "Por tenant_id.\nSegunda línea con ñ y acentos.",
            "decided_by": "",
            "findings": [
                {"id": "F1", "title": "Tabla con tilde — ¿otra?",
                 "body": "Primer párrafo con ñ.\n\nSegundo párrafo: ¿sigue?",
                 "source": "repo@deadbeef1234:lib/a.ex:1-3#alpha"},
                {"id": "F2", "title": "Sin body", "body": "", "source": ""},
                {"id": "F3", "title": "Solo body",
                 "body": "Línea uno\nlínea dos", "source": "note: libre"},
            ],
            "not_wanted": ["algo descartado — motivo", "otra cosa"],
            "decisions": ["decisión registrada"],
            "open": ["¿pregunta pendiente?"],
        }
        text = engine.render_shaping_markdown(shape)
        self.assertTrue(text.startswith("<!-- riel-shape id:shp_1a2b3c4d -->\n"))
        self.assertIn("\n# Shaping: checkout-tenant\n", text)
        self.assertNotIn("decided_by:", text)
        back = engine.parse_shaping_markdown(text, "checkout-tenant")
        for key in ("id", "slug", "question", "answer", "decided_by",
                    "findings", "not_wanted", "decisions", "open"):
            self.assertEqual(back[key], shape[key], key)
        shape2 = dict(shape, decided_by="owner")
        back2 = engine.parse_shaping_markdown(
            engine.render_shaping_markdown(shape2), "checkout-tenant")
        self.assertEqual(back2["decided_by"], "owner")
        self.assertEqual(back2, shape2)

    def test_03_manual_shaping_edit_reflected_hot_in_status_and_validate(self):
        write(self.wt, "lib/a.ex", "line1 alpha\nline2 beta\nline3\n")
        res = self.create_shape(slug="manual", findings=[
            {"title": "uno", "body": "cuerpo", "source": "lib/a.ex:1-2#alpha"}])
        self.assertTrue(res["ok"], res)
        sid = res["shape"]["id"]
        path = ".riel/shapings/manual.md"
        text = read(self.wt, path)
        text = text.replace("Por tenant_id", "Respuesta editada a mano")
        text = text.replace("- source: lib/a.ex:1-2#alpha", "- source: lib/a.ex:2#beta")
        text += (
            "\n### F5 — extra\n\n"
            "Hallazgo agregado a mano.\n\n"
            "- source: lib/a.ex:1#alpha\n")
        write(self.wt, path, text)
        st = self.call("shape", "status", {"slug": "manual"})
        self.assertTrue(st["ok"])
        self.assertTrue(st["valid"], st)
        self.assertEqual(st["shape"]["answer"], "Respuesta editada a mano")
        self.assertEqual(st["shape"]["id"], sid)
        self.assertEqual(len(st["shape"]["findings"]), 2)
        self.assertEqual(st["shape"]["findings"][0]["source"], "lib/a.ex:2#beta")
        self.assertEqual(st["shape"]["findings"][1]["id"], "F5")
        self.assertEqual(st["shape"]["findings"][1]["title"], "extra")
        self.assertEqual(st["shape"]["findings"][1]["body"], "Hallazgo agregado a mano.")
        va = self.call("shape", "validate", {"slug": "manual"})
        self.assertTrue(va["ok"])
        self.assertTrue(va["valid"])
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/shapings/manual.json")))
        # breaking a source by hand shows valid False but status still ok True
        write(self.wt, path, read(self.wt, path).replace(
            "- source: lib/a.ex:2#beta", "- source: lib/missing.ex:1"))
        st2 = self.call("shape", "status", {"slug": "manual"})
        self.assertTrue(st2["ok"])
        self.assertFalse(st2["valid"])
        self.assertTrue(any("not found" in i for i in st2["issues"]))
        va2 = self.call("shape", "validate", {"slug": "manual"})
        self.assertTrue(va2["ok"])
        self.assertFalse(va2["valid"])

    def test_04_shape_update_partial_preserves_manual_edits_and_id(self):
        res = self.create_shape(slug="s1")
        sid = res["shape"]["id"]
        path = ".riel/shapings/s1.md"
        text = read(self.wt, path)
        text = text.replace("Por tenant_id", "Editado a mano por el dueño")
        text += "\n### F4 — manual extra\n\ncuerpo manual\n"
        write(self.wt, path, text)
        up = self.call("shape", "update", {"slug": "s1", "spec": {
            "question": "¿Pregunta nueva?"}})
        self.assertTrue(up["ok"], up)
        self.assertEqual(up["shape"]["id"], sid)
        self.assertEqual(up["shape"]["question"], "¿Pregunta nueva?")
        self.assertEqual(up["shape"]["answer"], "Editado a mano por el dueño")
        self.assertEqual(len(up["shape"]["findings"]), 2)
        self.assertEqual(up["shape"]["findings"][1]["id"], "F4")
        self.assertEqual(up["shape"]["findings"][1]["title"], "manual extra")
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/shapings/s1.json")))
        st = self.call("shape", "status", {"slug": "s1"})
        self.assertEqual(st["shape"]["answer"], "Editado a mano por el dueño")
        self.assertEqual(st["shape"]["id"], sid)

    def test_05_shape_list_ignores_legacy_json(self):
        self.create_shape(slug="new-md")
        write(self.wt, ".riel/shapings/old.json", json.dumps({
            "format": "riel-shape/v4", "id": "shp_old00000", "slug": "old",
            "question": "q", "answer": "a", "findings": [{"id": "F1", "title": "x"}]}))
        li = self.call("shape", "list")
        self.assertTrue(li["ok"])
        self.assertEqual([r["slug"] for r in li["shapes"]], ["new-md"])
        self.assertEqual(li["shapes"][0]["id"][:4], "shp_")
        self.assertFalse(self.call("shape", "status", {"slug": "old"})["ok"])
        self.assertFalse(self.call("shape", "validate", {"slug": "old"})["ok"])
        res = self.create_shape(slug="old")
        self.assertTrue(res["ok"], res)
        self.assertTrue(os.path.isfile(os.path.join(self.wt, ".riel/shapings/old.md")))

    def test_06_shaping_changed_informative_never_invalidates_done(self):
        self.create_shape(slug="shp1")
        res = self.create_run(spec=dict(basic_spec(), shaping="shp1"))
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["contract"]["shaping"]["slug"], "shp1")
        self.assertEqual(res["contract"]["shaping"]["path"], ".riel/shapings/shp1.md")
        self.assertTrue(res["contract"]["shaping"]["id"].startswith("shp_"))
        self.assertFalse(res["contract"]["shaping_changed"])
        nt = self.call("note", "write", {"gates": ["G1"]})
        self.assertEqual(nt["contract"]["lifecycle"], "done")
        self.assertFalse(nt["contract"]["shaping_changed"])
        write(self.wt, ".riel/shapings/shp1.md",
              read(self.wt, ".riel/shapings/shp1.md").replace(
                  "Por tenant_id", "Cambiado después de done"))
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertTrue(st["shaping_changed"])
        self.assertTrue(st["done"])
        self.assertEqual(st["lifecycle"], "done")
        self.assertEqual(st["gates"], {"G1": "passed"})
        self.assertEqual(st["evidence"]["counted"], 1)
        os.remove(os.path.join(self.wt, ".riel/shapings/shp1.md"))
        st2 = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertTrue(st2["shaping_changed"])
        self.assertTrue(st2["done"])
        self.assertEqual(st2["lifecycle"], "done")

    def test_07_external_context_md_binding_and_path_rejection(self):
        write(self.wt, "docs/contexto.md", "# Contexto libre\n\nSin secciones Riel.\n")
        res = self.create_run(spec=dict(basic_spec(), shaping="docs/contexto.md"))
        self.assertTrue(res["ok"], res)
        shp = res["contract"]["shaping"]
        self.assertEqual(shp, {"slug": "docs/contexto.md", "path": "docs/contexto.md", "id": None})
        doc = json.loads(read(self.wt, ".riel/runs/r1.json"))
        self.assertTrue(doc["shaping_sha"])
        nt = self.call("note", "write", {"gates": ["G1"]})
        self.assertEqual(nt["contract"]["lifecycle"], "done")
        write(self.wt, "docs/contexto.md", "# Contexto libre\n\nCambiado.\n")
        st = self.call("run", "status", {"slug": "r1"})["contract"]
        self.assertTrue(st["shaping_changed"])
        self.assertTrue(st["done"])
        self.assertEqual(st["gates"], {"G1": "passed"})
        self.assertEqual(self.call("run", "validate", {"slug": "r1"})["valid"], True)
        bad1 = self.create_run(slug="r2", spec=dict(basic_spec(), shaping="../fuera.md"))
        self.assertFalse(bad1["ok"])
        bad2 = self.create_run(slug="r3", spec=dict(basic_spec(), shaping="/etc/passwd.md"))
        self.assertFalse(bad2["ok"])
        bad3 = self.create_run(slug="r4", spec=dict(basic_spec(), shaping="missing.md"))
        self.assertFalse(bad3["ok"])

    def test_08_run_status_include_markdown_in_memory_only(self):
        self.create_run()
        no_flag = self.call("run", "status", {"slug": "r1"})
        self.assertNotIn("markdown", no_flag)
        false_flag = self.call("run", "status", {"slug": "r1", "include_markdown": False})
        self.assertNotIn("markdown", false_flag)
        yes = self.call("run", "status", {"slug": "r1", "include_markdown": True})
        self.assertTrue(yes["ok"])
        self.assertIsInstance(yes["markdown"], str)
        self.assertIn("# Run:", yes["markdown"])
        self.assertIn("## Objective", yes["markdown"])
        self.assertIn("Filtrar pedidos por tenant", yes["markdown"])
        self.assertEqual(self._md_files(".riel/runs"), [])
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/r1.md")))

    def test_09_parser_accepts_handwritten_md_without_comment(self):
        write(self.wt, "lib/a.ex", "line1 alpha\nline2 beta\nline3\n")
        slug = "libre"
        write(self.wt, ".riel/shapings/libre.md", (
            "# Shaping: libre\n\n"
            "## Answer\n\n"
            "Respuesta libre con ? y markdown.\n\n"
            "- decided_by: owner\n\n"
            "## Findings\n\n"
            "### Finding sin número\n\n"
            "Describe el hallazgo a mano.\n\n"
            "source: lib/a.ex:1-2#alpha\n\n"
            "### F2: con dos puntos\n\n"
            "Otro cuerpo.\n\n"
            "source: owner decision\n\n"
            "## Question\n\n"
            "¿Pregunta al final?\n\n"
            "## Open\n\n"
            "- algo pendiente\n"
        ))
        expected_id = "shp_" + hashlib.sha256(slug.encode("utf-8")).hexdigest()[:8]
        st = self.call("shape", "status", {"slug": slug})
        self.assertTrue(st["ok"], st)
        self.assertTrue(st["valid"], st)
        self.assertEqual(st["shape"]["id"], expected_id)
        self.assertEqual(st["shape"]["slug"], slug)
        self.assertEqual(st["shape"]["question"], "¿Pregunta al final?")
        self.assertEqual(st["shape"]["answer"], "Respuesta libre con ? y markdown.")
        self.assertEqual(st["shape"]["decided_by"], "owner")
        self.assertEqual(len(st["shape"]["findings"]), 2)
        self.assertEqual(st["shape"]["findings"][0]["id"], "F1")
        self.assertEqual(st["shape"]["findings"][0]["title"], "Finding sin número")
        self.assertEqual(st["shape"]["findings"][0]["body"], "Describe el hallazgo a mano.")
        self.assertEqual(st["shape"]["findings"][0]["source"], "lib/a.ex:1-2#alpha")
        self.assertEqual(st["shape"]["findings"][1]["id"], "F2")
        self.assertEqual(st["shape"]["findings"][1]["title"], "con dos puntos")
        self.assertEqual(st["shape"]["findings"][1]["source"], "owner decision")
        self.assertEqual(st["shape"]["open"], ["algo pendiente"])
        va = self.call("shape", "validate", {"slug": slug})
        self.assertTrue(va["ok"])
        self.assertTrue(va["valid"])
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/shapings/libre.json")))

    def test_10_archive_moves_orphan_md_but_never_creates_one(self):
        self.create_run()
        write(self.wt, ".riel/runs/r1.md", "legacy orphan\n")
        res = self.call("run", "archive", {"slug": "r1"})
        self.assertTrue(res["ok"])
        self.assertNotIn("view", res)
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/r1.json")))
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".riel/runs/r1.md")))
        dest = os.path.join(self.wt, res["archived_to"].replace("/", os.sep), "runs")
        self.assertTrue(os.path.isfile(os.path.join(dest, "r1.json")))
        self.assertTrue(os.path.isfile(os.path.join(dest, "r1.md")))
        self.create_run()
        self.assertEqual(self._md_files(".riel/runs"), [])

    def test_11_shape_create_force_preserves_id_and_only_md(self):
        c1 = self.create_shape(slug="s1")
        self.assertTrue(c1["ok"])
        sid = c1["shape"]["id"]
        c2 = self.create_shape(slug="s1")
        self.assertFalse(c2["ok"])
        c3 = self.call("shape", "create", {"slug": "s1", "force": True, "spec": {
            "question": "q2", "answer": "a2", "findings": ["f2"]}})
        self.assertTrue(c3["ok"], c3)
        self.assertEqual(c3["shape"]["id"], sid)
        dir_files = sorted(os.listdir(os.path.join(self.wt, ".riel/shapings")))
        self.assertEqual(dir_files, ["s1.md"])
        md = read(self.wt, ".riel/shapings/s1.md")
        self.assertTrue(md.startswith("<!-- riel-shape id:{} -->".format(sid)))

    def test_12_shape_update_findings_replaces_keeps_given_ids(self):
        res = self.create_shape(slug="s1", findings=[
            {"id": "F7", "title": "siete"}, {"title": "uno"}])
        self.assertTrue(res["ok"], res)
        up = self.call("shape", "update", {"slug": "s1", "spec": {"findings": [
            {"id": "F9", "title": "nueve"}, {"title": "auto"}, {"id": "F3", "title": "tres"}]}})
        self.assertTrue(up["ok"], up)
        self.assertEqual([f["id"] for f in up["shape"]["findings"]], ["F9", "F2", "F3"])
        self.assertEqual(up["shape"]["findings"][0]["title"], "nueve")
        st = self.call("shape", "status", {"slug": "s1"})
        self.assertEqual([f["id"] for f in st["shape"]["findings"]], ["F9", "F2", "F3"])

    def test_13_run_validate_sources_for_shapings_folder_only(self):
        write(self.wt, "lib/a.ex", "def alpha do\nend\n")
        self.create_shape(slug="shp1", findings=[
            {"title": "x", "source": "lib/a.ex#alpha"}])
        self.create_run(spec=dict(basic_spec(), shaping="shp1"))
        ok = self.call("run", "validate", {"slug": "r1"})
        self.assertTrue(ok["ok"])
        self.assertTrue(ok["valid"], ok)
        write(self.wt, ".riel/shapings/shp1.md", read(self.wt, ".riel/shapings/shp1.md").replace(
            "- source: lib/a.ex#alpha", "- source: lib/nope.ex:1"))
        bad = self.call("run", "validate", {"slug": "r1"})
        self.assertTrue(bad["ok"])
        self.assertFalse(bad["valid"])
        self.assertTrue(any("not found" in i for i in bad["issues"]))
        spec_bad = dict(basic_spec(), shaping="shp1")
        vb = self.call("run", "validate", {"spec": spec_bad})
        self.assertTrue(vb["ok"])
        self.assertFalse(vb["valid"])
        # external free context md is never shape-validated
        write(self.wt, "docs/notas.md", "texto libre con lib/nope.ex:1 en prosa\n")
        spec_ext = dict(basic_spec(), shaping="docs/notas.md")
        ve = self.call("run", "validate", {"spec": spec_ext})
        self.assertTrue(ve["ok"])
        self.assertTrue(ve["valid"], ve)

    def test_14_project_links_run_by_shaping_slug_md(self):
        self.create_shape(slug="shp1")
        self.call("project", "create", {"spec": {"title": "P", "nodes": [
            {"id": "S1", "title": "Schema", "shaping": "shp1"}]}})
        self.create_run(slug="run-one", spec=dict(basic_spec(), shaping="shp1"))
        st = self.call("project", "status")["project"]
        self.assertEqual(st["nodes"][0]["status"], "active")
        self.call("note", "write", {"slug": "run-one", "gates": ["G1"]})
        st2 = self.call("project", "status")["project"]
        self.assertEqual(st2["nodes"][0]["status"], "done")
        self.assertTrue(st2["done"])
        self.assertNotIn("view", st2)


if __name__ == "__main__":
    unittest.main()
