"""v5.1.0 engine regression tests — content tree_sha, scope attribution,
note --json/timeout/lock, close precision, partial/stuck, core separators,
list/status flags, source verification, template placeholders.

Stdlib-only (unittest); each CLI test runs the real engine in a tempdir.
"""
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ENGINE = os.path.join(REPO, "hermes_plugin", "riel", "engine", "run.py")

LIST_RUN = """# Run: engine v2
<!-- riel-run/v1 -->

## Objective
The engine records evidence against riel-run/v1 contracts.

## Context

### Why
The v1 contract/ledger pair made seams expensive.

### Context keywords
- riel → repo

## Deliverable
engine/run.py rewired.

## Constraints
- stdlib only.

## DO NOT
- touch tools.py.
## Phases

### F1: build parser
- READ the spec
- RUN make test

#### Claims
- P1: the parser reads the phase outline — anchor: §F1#1

#### Gates
- G1: parser tests pass

#### Deliverable
- the parser reads one file

### F2: wire verbs
- EDIT tools.py
- RUN make test

#### Claims
- P2: evidence closes gates — anchor: §F2#2

#### Gates
- G2: verbs wired

#### Deliverable
- tools.py rewired

"""


def run(*argv, cwd=None, env=None):
    proc = subprocess.run([sys.executable, ENGINE] + list(argv),
                          cwd=cwd, capture_output=True, text=True, timeout=120,
                          env=env)
    return proc.returncode, proc.stdout, proc.stderr


def load_engine(name="riel_v51"):
    spec = importlib.util.spec_from_file_location(name, ENGINE)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def shaping_v3(name="engine", uid="shp_0a1b2c3d", findings=None):
    findings = findings if findings is not None else (
        "### F1: the single run.md parse works\n"
        "The cut is `## Metadata`.\n"
        "— source: scratch probe, confidence high\n")
    return """# Shaping: {name}

<!-- riel-shaping/v3 id:{uid} -->

## Question
Does the engine read one state file?

## Answer
In one file, cut at Metadata — supported by F1

## Findings
{findings}
## Facts
- stdlib only.

## Not wanted
- A1: two files — pro: separation / contra: drift — verdict: discarded: drift

## What we want
- We need one file
- Claim seeds: the parser reads it — supported by F1
- Scope: in engine · out ui

## Open
- Q1: does the reader survive a partial write? — settled by: kill -9 mid-rename
""".format(name=name, uid=uid, findings=findings)


def slug_uid(slug):
    return "shp_%08x" % (sum(ord(c) * (i + 1) for i, c in enumerate(slug)) % 0xffffffff)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-engine-v51-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_path(self, slug="engine"):
        return os.path.join(self.tmp, ".riel", "runs", slug + ".md")

    def shaping_path(self, slug="engine"):
        return os.path.join(self.tmp, ".riel", "shapings", slug + ".md")

    def declared(self, text, slug="engine"):
        return text.replace(
            "- riel → repo\n",
            "- riel → repo\n\n### Shaping\n- shaping: .riel/shapings/{}.md\n"
            .format(slug))

    def activate(self, text=LIST_RUN, shaping=None, slug="engine"):
        os.makedirs(os.path.dirname(self.run_path(slug)), exist_ok=True)
        if shaping:
            os.makedirs(os.path.dirname(self.shaping_path(slug)), exist_ok=True)
            with open(self.shaping_path(slug), "w", encoding="utf-8") as fh:
                fh.write(shaping)
            text = self.declared(text, slug)
        with open(self.run_path(slug), "w", encoding="utf-8") as fh:
            fh.write(text)
        rc, out, err = run("run", "activate", "--run", slug, cwd=self.tmp)
        self.assertEqual(rc, 0, err)
        return rc, out, err

    def status(self, slug=None, *extra):
        argv = ["run", "status"] + (["--run", slug] if slug else []) + list(extra)
        rc, out, err = run(*argv, cwd=self.tmp)
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    def read_run(self, slug="engine"):
        with open(self.run_path(slug), encoding="utf-8") as fh:
            return fh.read()

    def note(self, *argv):
        return run("note", *argv, cwd=self.tmp)


class GitTreeTests(Base):
    def init_git(self):
        subprocess.run(["git", "init"], cwd=self.tmp, check=True,
                       capture_output=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"],
                       cwd=self.tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "T"],
                       cwd=self.tmp, check=True, capture_output=True)
        os.makedirs(os.path.join(self.tmp, "src"), exist_ok=True)
        with open(os.path.join(self.tmp, "README.md"), "w", encoding="utf-8") as fh:
            fh.write("# repo\n")
        with open(os.path.join(self.tmp, "src", "app.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        subprocess.run(["git", "add", "README.md", "src/app.py"],
                       cwd=self.tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=self.tmp,
                       check=True, capture_output=True)

    def scoped_run(self):
        return LIST_RUN.replace(
            "- stdlib only.",
            "- stdlib only.\n- allow: src/**, tests/**"
        ).replace(
            "- touch tools.py.",
            "- touch tools.py.\n- deny: src/secret.txt"
        )

    def test_commit_and_empty_commit_do_not_make_evidence_dirty(self):
        self.init_git()
        self.activate(text=self.scoped_run())
        with open(os.path.join(self.tmp, "src", "app.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 2\n")
        for gate, claim in (("G1", "P1"), ("G2", "P2")):
            rc, _out, err = self.note(
                "--gate", gate, "--claim", claim, "--command", "true",
                "--covering", claim)
            self.assertEqual(rc, 0, err)
        st = self.status()
        self.assertTrue(st["done"], st)
        self.assertFalse(st["dirty_since_evidence"])

        subprocess.run(["git", "add", "src/app.py"], cwd=self.tmp, check=True,
                       capture_output=True)
        subprocess.run(["git", "commit", "-m", "work done"], cwd=self.tmp,
                       check=True, capture_output=True)
        st = self.status()
        self.assertFalse(st["dirty_since_evidence"],
                         "committing the same content must not change tree_sha")
        self.assertTrue(st["done"])

        subprocess.run(["git", "commit", "--allow-empty", "-m", "empty"],
                       cwd=self.tmp, check=True, capture_output=True)
        st = self.status()
        self.assertFalse(st["dirty_since_evidence"])
        self.assertTrue(st["done"])

    def test_content_edit_and_new_untracked_mark_dirty(self):
        self.init_git()
        self.activate(text=self.scoped_run())
        for gate, claim in (("G1", "P1"), ("G2", "P2")):
            rc, _out, err = self.note(
                "--gate", gate, "--claim", claim, "--command", "true",
                "--covering", claim)
            self.assertEqual(rc, 0, err)
        self.assertTrue(self.status()["done"])

        with open(os.path.join(self.tmp, "README.md"), "a", encoding="utf-8") as fh:
            fh.write("changed\n")
        st = self.status()
        self.assertTrue(st["dirty_since_evidence"])
        self.assertFalse(st["done"])

    def test_untracked_file_marks_dirty(self):
        self.init_git()
        self.activate(text=self.scoped_run())
        for gate, claim in (("G1", "P1"), ("G2", "P2")):
            rc, _out, err = self.note(
                "--gate", gate, "--claim", claim, "--command", "true",
                "--covering", claim)
            self.assertEqual(rc, 0, err)
        with open(os.path.join(self.tmp, "extra.txt"), "w", encoding="utf-8") as fh:
            fh.write("new\n")
        st = self.status()
        self.assertTrue(st["dirty_since_evidence"])
        self.assertFalse(st["done"])

    def test_git_state_uses_at_most_three_git_processes(self):
        self.init_git()
        eng = load_engine("riel_v51_git")
        seen = []
        real_run = eng.subprocess.run

        def counting(cmd, *args, **kwargs):
            if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "git":
                seen.append(list(cmd))
            return real_run(cmd, *args, **kwargs)

        with mock.patch.object(eng.subprocess, "run", side_effect=counting):
            info = eng._git_state(self.tmp)
        self.assertIsNotNone(info)
        self.assertLessEqual(len(seen), 3, seen)
        self.assertGreaterEqual(len(seen), 1)

    def test_files_stays_changed_only_while_blobs_cover_tracked(self):
        self.init_git()
        eng = load_engine("riel_v51_files")
        info = eng._git_state(self.tmp)
        self.assertEqual(info["files"], [])
        self.assertIn("README.md", info["blobs"])
        self.assertIn("src/app.py", info["blobs"])
        with open(os.path.join(self.tmp, "src", "app.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 9\n")
        info = eng._git_state(self.tmp)
        self.assertEqual(info["files"], ["src/app.py"])


class ScopeAttributionTests(Base):
    def init_git(self):
        subprocess.run(["git", "init"], cwd=self.tmp, check=True,
                       capture_output=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"],
                       cwd=self.tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "T"],
                       cwd=self.tmp, check=True, capture_output=True)
        os.makedirs(os.path.join(self.tmp, "src"), exist_ok=True)
        with open(os.path.join(self.tmp, "README.md"), "w", encoding="utf-8") as fh:
            fh.write("# repo\n")
        with open(os.path.join(self.tmp, "src", "app.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        subprocess.run(["git", "add", "README.md", "src/app.py"],
                       cwd=self.tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=self.tmp,
                       check=True, capture_output=True)

    def scoped_run(self):
        return LIST_RUN.replace(
            "- stdlib only.",
            "- stdlib only.\n- allow: src/**, tests/**"
        ).replace(
            "- touch tools.py.",
            "- touch tools.py.\n- deny: src/secret.txt"
        )

    def finish(self):
        for gate, claim in (("G1", "P1"), ("G2", "P2")):
            rc, _out, err = self.note(
                "--gate", gate, "--claim", claim, "--command", "true",
                "--covering", claim)
            self.assertEqual(rc, 0, err)

    def test_foreign_dirty_before_activate_is_not_attributed(self):
        self.init_git()
        # Dirty files OUTSIDE allow exist BEFORE activation; nobody touches them.
        with open(os.path.join(self.tmp, "README.md"), "w", encoding="utf-8") as fh:
            fh.write("# foreign change\n")
        with open(os.path.join(self.tmp, "NOTES.md"), "w", encoding="utf-8") as fh:
            fh.write("foreign untracked\n")
        self.activate(text=self.scoped_run())
        st = self.status()
        self.assertEqual(st["scope_violations"], [])
        self.finish()
        st = self.status()
        self.assertEqual(st["scope_violations"], [])
        self.assertTrue(st["done"])

    def test_allowed_change_after_activate_keeps_done(self):
        self.init_git()
        self.activate(text=self.scoped_run())
        with open(os.path.join(self.tmp, "src", "app.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 2\n")
        self.finish()
        st = self.status()
        self.assertEqual(st["scope_violations"], [])
        self.assertTrue(st["done"])

    def test_change_after_activate_is_attributed_and_commit_does_not_wash(self):
        self.init_git()
        self.activate(text=self.scoped_run())
        with open(os.path.join(self.tmp, "README.md"), "a", encoding="utf-8") as fh:
            fh.write("edited by run\n")
        st = self.status()
        self.assertEqual(st["scope_violations"], ["README.md"])
        rc, out, err = self.note(
            "--gate", "G1", "--claim", "P1", "--command", "true",
            "--covering", "p1")
        self.assertEqual(rc, 0, err)
        self.assertIn("SCOPE VIOLATION: README.md", out)
        st = self.status()
        self.assertEqual(st["scope_violations"], ["README.md"])
        self.assertFalse(st["done"])
        # A commit of that exact content must NOT wash the attribution.
        subprocess.run(["git", "add", "README.md"], cwd=self.tmp, check=True,
                       capture_output=True)
        subprocess.run(["git", "commit", "-m", "commit violation"],
                       cwd=self.tmp, check=True, capture_output=True)
        st = self.status()
        self.assertEqual(st["scope_violations"], ["README.md"])
        self.assertFalse(st["done"])
        rc, _out, err = self.note(
            "--gate", "G2", "--claim", "P2", "--command", "true",
            "--covering", "p2")
        self.assertEqual(rc, 0, err)
        st = self.status()
        self.assertEqual(st["scope_violations"], ["README.md"])
        self.assertFalse(st["done"])

    def test_attribution_survives_scope_section_not_changing_definition_hash(self):
        self.init_git()
        self.activate(text=self.scoped_run())
        body_before = self.read_run()
        self.assertIn("## Scope", body_before)
        with open(os.path.join(self.tmp, "src", "app.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 5\n")
        rc, _out, err = self.note(
            "--gate", "G1", "--claim", "P1", "--command", "true",
            "--covering", "p1")
        self.assertEqual(rc, 0, err)  # must not be stale state
        self.assertIn("## Scope", self.read_run())

    def test_reverting_out_of_scope_edit_clears_violation_without_hand_editing(self):
        self.init_git()
        self.activate(text=self.scoped_run())
        with open(os.path.join(self.tmp, "README.md"), "w", encoding="utf-8") as fh:
            fh.write("# repo\nviolated\n")
        self.assertEqual(self.status()["scope_violations"], ["README.md"])
        self.finish()
        st = self.status()
        self.assertEqual(st["scope_violations"], ["README.md"])
        self.assertFalse(st["done"])

        # Revert file content to the exact baseline blob: delta disappears.
        with open(os.path.join(self.tmp, "README.md"), "w", encoding="utf-8") as fh:
            fh.write("# repo\n")
        self.assertEqual(self.status()["scope_violations"], [])
        self.finish()
        st = self.status()
        self.assertEqual(st["scope_violations"], [])
        self.assertTrue(st["done"])

    def test_removing_new_untracked_out_of_scope_file_clears_violation(self):
        self.init_git()
        self.activate(text=self.scoped_run())
        stray = os.path.join(self.tmp, "stray.txt")
        with open(stray, "w", encoding="utf-8") as fh:
            fh.write("oops\n")
        self.assertEqual(self.status()["scope_violations"], ["stray.txt"])
        os.remove(stray)
        self.assertEqual(self.status()["scope_violations"], [])

    def test_rebase_after_owner_widens_allow_resets_scope_baseline(self):
        self.init_git()
        self.activate(text=self.scoped_run())
        with open(os.path.join(self.tmp, "README.md"), "w", encoding="utf-8") as fh:
            fh.write("# repo\nwidened by owner\n")
        self.assertEqual(self.status()["scope_violations"], ["README.md"])

        # Edit ONLY the Definition line (leave engine State/Scope sections intact).
        body = self.read_run().replace(
            "- allow: src/**, tests/**",
            "- allow: src/**, tests/**, README.md")
        with open(self.run_path(), "w", encoding="utf-8") as fh:
            fh.write(body)
        rc, _out, err = run("run", "rebase", "--run", "engine", cwd=self.tmp)
        self.assertEqual(rc, 0, err)
        st = self.status()
        self.assertEqual(st["scope_violations"], [])
        self.assertEqual(st["revision"], "r2")

        # New baseline took the current tree as starting point: new dirt IS caught.
        with open(os.path.join(self.tmp, "NOTES.md"), "w", encoding="utf-8") as fh:
            fh.write("post-rebase out of scope\n")
        self.assertEqual(self.status()["scope_violations"], ["NOTES.md"])


class NoteJsonTests(Base):
    def test_json_payload_has_exact_keys_and_values(self):
        self.activate()
        rc, out, err = self.note(
            "--gate", "G1", "--claim", "P1", "--command", "true",
            "--covering", "parser", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.count("\n"), 1)
        payload = json.loads(out)
        expected = {
            "ok", "message", "evidence", "revision", "slug",
            "gate_exit_code", "gate_passed", "claims", "gates",
            "claims_covered", "claims_total", "done", "current_phase",
            "next", "dirty_since_evidence", "scope_violations", "stuck_gates",
            "open", "test_files", "todos",
        }
        self.assertEqual(set(payload), expected)
        self.assertIs(payload["ok"], True)
        self.assertTrue(payload["message"].startswith(
            "noted E1 — revision r1 |"), payload["message"])
        self.assertEqual(payload["evidence"], ["E1"])
        self.assertEqual(payload["revision"], "r1")
        self.assertEqual(payload["slug"], "engine")
        self.assertEqual(payload["gate_exit_code"], 0)
        self.assertIs(payload["gate_passed"], True)
        self.assertEqual(payload["claims"], {"P1": "covered", "P2": "open"})
        self.assertEqual(payload["gates"], {"G1": "passed", "G2": "pending"})
        self.assertEqual(payload["claims_covered"], 1)
        self.assertEqual(payload["claims_total"], 2)
        self.assertIs(payload["done"], False)
        self.assertEqual(payload["current_phase"], "F2")
        self.assertIsNotNone(payload["next"])
        self.assertIs(payload["dirty_since_evidence"], False)
        self.assertEqual(payload["scope_violations"], [])
        self.assertEqual(payload["stuck_gates"], {})
        self.assertEqual(payload["open"], {})
        self.assertEqual(payload["test_files"], [])
        self.assertIsInstance(payload["todos"], list)
        self.assertEqual(payload["todos"][0]["id"], "riel-engine-goal")

    def test_json_partial_records_gate_passed_false(self):
        self.activate()
        rc, out, err = self.note(
            "--gate", "G1", "--claim", "P1", "--command", "true",
            "--covering", "wip", "--partial", "--json")
        self.assertEqual(rc, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["gate_exit_code"], 0)
        self.assertIs(payload["gate_passed"], False)
        self.assertEqual(payload["evidence"], ["E1"])
        self.assertEqual(payload["gates"], {"G1": "pending", "G2": "pending"})

    def test_json_errors_go_to_stderr_with_empty_stdout(self):
        self.activate()
        rc, out, err = self.note(
            "--gate", "G9", "--command", "true", "--covering", "x", "--json")
        self.assertEqual(rc, 2)
        self.assertEqual(out, "")
        self.assertIn("unknown gate", err)

    def test_json_core_and_open_include_maps(self):
        self.activate()
        rc, out, err = self.note("--open", "is it open?", "--settled-by", "test",
                                 "--json")
        self.assertEqual(rc, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["evidence"], [])
        self.assertIsNone(payload["gate_exit_code"])
        self.assertIsNone(payload["gate_passed"])
        self.assertEqual(payload["open"], {"Q1": "open"})


class TimeoutTests(Base):
    def test_timeout_kills_process_group_and_records_124(self):
        self.activate()
        marker = "late.txt"
        cmd = "(sleep 2; touch {}) & sleep 10".format(marker)
        rc, out, err = self.note(
            "--gate", "G1", "--command", cmd, "--covering", "timeout",
            "--timeout", "1")
        self.assertEqual(rc, 0, err)
        self.assertIn("gate_exit_code: 124 | gate_passed: false", out)
        body = self.read_run()
        self.assertIn("exit_code:124", body)
        self.assertIn("[timeout after 1s]", body)
        eng = load_engine("riel_v51_timeout")
        st = eng.load_state(self.tmp, require_active=True)
        self.assertEqual(st["evidence"][0]["exit_code"], 124)
        self.assertEqual(self.status()["gates"]["G1"], "pending")
        time.sleep(2.5)
        self.assertFalse(
            os.path.exists(os.path.join(self.tmp, marker)),
            "the background grandchild must die with the process group")

    def test_timeout_priority_flag_env_per_call_default(self):
        eng = load_engine("riel_v51_timeout_prio")
        args = types.SimpleNamespace(timeout=None)
        saved = os.environ.get("RIEL_NOTE_TIMEOUT")
        try:
            os.environ.pop("RIEL_NOTE_TIMEOUT", None)
            self.assertEqual(eng._resolve_note_timeout(args), 120.0)
            os.environ["RIEL_NOTE_TIMEOUT"] = "7"
            self.assertEqual(eng._resolve_note_timeout(args), 7.0)
            os.environ["RIEL_NOTE_TIMEOUT"] = "9"
            self.assertEqual(eng._resolve_note_timeout(args), 9.0)
            args.timeout = 3
            self.assertEqual(eng._resolve_note_timeout(args), 3.0)
        finally:
            if saved is None:
                os.environ.pop("RIEL_NOTE_TIMEOUT", None)
            else:
                os.environ["RIEL_NOTE_TIMEOUT"] = saved


class LockConcurrencyTests(Base):
    def test_slow_gate_does_not_block_note_on_another_contract(self):
        self.activate(slug="a")
        self.activate(slug="b")
        slow = subprocess.Popen(
            [sys.executable, ENGINE, "note", "--run", "a", "--gate", "G1",
             "--claim", "P1", "--command", "sleep 2", "--covering", "slow"],
            cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True)
        time.sleep(0.4)
        started = time.monotonic()
        rc, _out, err = self.note("--run", "b", "--core", "fast — note")
        elapsed = time.monotonic() - started
        self.assertEqual(rc, 0, err)
        self.assertLess(elapsed, 1.2,
                        "a slow gate must not hold the lock for 2s")
        slow_out, slow_err = slow.communicate(timeout=30)
        self.assertEqual(slow.returncode, 0, slow_out + slow_err)

    def test_contract_changed_during_gate_is_refused_with_exit_2(self):
        self.activate()
        body = self.read_run()
        proc = subprocess.Popen(
            [sys.executable, ENGINE, "note", "--gate", "G1", "--claim", "P1",
             "--command", "sleep 1.2", "--covering", "slow"],
            cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True)
        time.sleep(0.5)
        changed = body.replace(
            "The engine records evidence against riel-run/v1 contracts.",
            "The engine records evidence against riel-run/v1 contracts! EDITED")
        with open(self.run_path(), "w", encoding="utf-8") as fh:
            fh.write(changed)
        out, err = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 2, out + err)
        self.assertIn("contract changed while gate was running", err)
        eng = load_engine("riel_v51_changed")
        st = eng.load_state(self.tmp, require_active=True)
        self.assertEqual(st["evidence"], [])


class ClosePrecisionTests(Base):
    def test_close_refuses_failed_evidence(self):
        self.activate()
        rc, _out, err = self.note("--gate", "G1", "--command", "false",
                                  "--covering", "fail")
        self.assertEqual(rc, 0, err)
        rc, _out, err = self.note("--open", "is it settled?",
                                  "--settled-by", "test")
        self.assertEqual(rc, 0, err)
        rc, _out, err = self.note("--close", "1", "--evidence", "1")
        self.assertEqual(rc, 2)
        self.assertIn("did not pass", err)
        self.assertNotIn("closed by: E1", self.read_run())

    def test_close_refuses_reserved_evidence_and_accepts_current_pass(self):
        shaping = shaping_v3()
        self.activate(shaping=shaping)
        rc, _out, err = self.note("--gate", "G1", "--claim", "P1",
                                  "--command", "true", "--covering", "p1")
        self.assertEqual(rc, 0, err)
        rc, _out, err = self.note("--open", "is it settled?",
                                  "--settled-by", "test")
        self.assertEqual(rc, 0, err)
        with open(self.shaping_path(), "a", encoding="utf-8") as fh:
            fh.write("\n<!-- edited -->\n")
        rc, _out, err = run("run", "rebase", cwd=self.tmp)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.status()["revision"], "r2")
        rc, _out, err = self.note("--close", "1", "--evidence", "1")
        self.assertEqual(rc, 2)
        self.assertIn("reserved", err)
        self.assertNotIn("closed by: E1", self.read_run())
        # r2 passing evidence is accepted
        rc, _out, err = self.note("--gate", "G1", "--claim", "P1",
                                  "--command", "true", "--covering", "p1")
        self.assertEqual(rc, 0, err)
        rc, _out, err = self.note("--close", "1", "--evidence", "2")
        self.assertEqual(rc, 0, err)
        self.assertIn("closed by: E2", self.read_run())
        self.assertEqual(self.status()["open"], {"Q1": "closed"})


class SemanticsTests(Base):
    def test_partial_does_not_reset_or_extend_stuck_streak(self):
        self.activate()
        for i in range(3):
            rc, _out, err = self.note("--gate", "G1", "--command", "false",
                                      "--covering", "try {}".format(i))
            self.assertEqual(rc, 0, err)
        self.assertEqual(self.status()["stuck_gates"], {"G1": 3})
        rc, _out, err = self.note("--gate", "G1", "--command", "true",
                                  "--covering", "partial ok", "--partial")
        self.assertEqual(rc, 0, err)
        st = self.status()
        self.assertEqual(st["stuck_gates"], {"G1": 3})
        self.assertEqual(st["gates"]["G1"], "pending")
        rc, _out, err = self.note("--gate", "G1", "--command", "false",
                                  "--covering", "partial fail", "--partial")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.status()["stuck_gates"], {"G1": 3})
        rc, _out, err = self.note("--gate", "G1", "--command", "true",
                                  "--covering", "real pass")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.status()["stuck_gates"], {})

    def test_one_note_one_kind_rejects_every_mix(self):
        self.activate()
        mixes = [
            ["--gate", "G1", "--command", "true", "--covering", "x",
             "--core", "a — b"],
            ["--core", "a — b", "--open", "q?", "--settled-by", "t"],
            ["--core", "a — b", "--close", "1", "--evidence", "1"],
            ["--open", "q?", "--settled-by", "t", "--close", "1",
             "--evidence", "1"],
            ["--gate", "G1", "--command", "true", "--covering", "x",
             "--open", "q?", "--settled-by", "t"],
            ["--gate", "G1", "--command", "true", "--covering", "x",
             "--close", "1", "--evidence", "1"],
        ]
        before = self.read_run()
        for argv in mixes:
            rc, _out, err = self.note(*argv)
            self.assertEqual(rc, 2, argv)
            self.assertIn("one note, one kind: cannot mix", err, argv)
        self.assertEqual(self.read_run(), before)

    def test_core_flexible_separators_and_cap(self):
        self.activate()
        rc, _out, err = self.note("--core", "build - pasa")
        self.assertEqual(rc, 0, err)
        rc, _out, err = self.note("--core", "timeout: 120s")
        self.assertEqual(rc, 0, err)
        body = self.read_run()
        self.assertIn("- 1. build — pasa", body)
        self.assertIn("- 2. timeout — 120s", body)
        rc, _out, err = self.note("--core", "a—b")
        self.assertEqual(rc, 2)
        self.assertIn("Core is full (2/2)", err)
        rc, _out, err = self.note("--core", "c - d", "--core-slot", "1")
        self.assertEqual(rc, 0, err)
        rc, _out, err = self.note("--core", "x: y", "--core-slot", "3")
        self.assertEqual(rc, 2)
        self.assertIn("Core is full (2/2)", err)
        rc, _out, err = self.note("--core", "eta: 5s", "--core-slot", "2")
        self.assertEqual(rc, 0, err)
        body = self.read_run()
        self.assertIn("- 1. c — d", body)
        self.assertIn("- 2. eta — 5s", body)

    def test_normalize_core_units(self):
        eng = load_engine("riel_v51_core")
        self.assertEqual(eng._normalize_core("a—b"), "a — b")
        self.assertEqual(eng._normalize_core("a – b"), "a — b")
        self.assertEqual(eng._normalize_core("a -- b"), "a — b")
        self.assertEqual(eng._normalize_core("build - pasa"), "build — pasa")
        self.assertEqual(eng._normalize_core("timeout: 120s"), "timeout — 120s")
        self.assertEqual(eng._normalize_core("a: b - c"), "a — b - c")
        self.assertIsNone(eng._normalize_core("noseparator"))
        self.assertIsNone(eng._normalize_core(": fact"))


class ListStatusFlagsTests(Base):
    def test_no_todos_and_run_filter(self):
        self.activate(slug="a")
        self.activate(slug="b")
        st = self.status("a")
        self.assertIn("todos", st)
        st = self.status("a", "--no-todos")
        self.assertNotIn("todos", st)
        rc, out, err = run("run", "list", cwd=self.tmp)
        self.assertEqual(rc, 0, err)
        rows = json.loads(out)["contracts"]
        self.assertTrue(all("todos" in row for row in rows))
        rc, out, err = run("run", "list", "--no-todos", cwd=self.tmp)
        self.assertEqual(rc, 0, err)
        rows = json.loads(out)["contracts"]
        self.assertTrue(all("todos" not in row for row in rows))
        rc, out, err = run("run", "list", "--run", "a", cwd=self.tmp)
        self.assertEqual(rc, 0, err)
        rows = json.loads(out)["contracts"]
        self.assertEqual([r["slug"] for r in rows], ["a"])
        rc, out, err = run("run", "list", "--run", "nope", cwd=self.tmp)
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out),
                         {"format": "riel-run/v1", "contracts": []})

    def test_run_list_single_git_capture_and_zero_shaping_validations(self):
        self.activate(shaping=shaping_v3(name="a", uid=slug_uid("a")), slug="a")
        self.activate(shaping=shaping_v3(name="b", uid=slug_uid("b")), slug="b")
        eng = load_engine("riel_v51_list")
        git_calls = []
        shape_calls = []
        real_git = eng._git_state
        real_validate = eng.validate_shaping

        def count_git(worktree):
            git_calls.append(worktree)
            return real_git(worktree)

        def count_validate(*args, **kwargs):
            shape_calls.append(args)
            return real_validate(*args, **kwargs)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(eng, "_git_state", side_effect=count_git), \
                mock.patch.object(eng, "validate_shaping",
                                  side_effect=count_validate):
            code = eng.run_verb(["run", "list"], worktree=self.tmp,
                                out=out, err=err)
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(len(git_calls), 1)
        self.assertEqual(len(shape_calls), 0)
        self.assertEqual(len(json.loads(out.getvalue())["contracts"]), 2)

    def test_note_git_captures_at_most_two(self):
        self.activate()
        eng = load_engine("riel_v51_note_git")
        git_calls = []
        real_git = eng._git_state

        def count_git(worktree):
            git_calls.append(worktree)
            return real_git(worktree)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(eng, "_git_state", side_effect=count_git):
            code = eng.run_verb(
                ["note", "--gate", "G1", "--command", "true",
                 "--covering", "x"], worktree=self.tmp, out=out, err=err)
        self.assertEqual(code, 0, err.getvalue())
        self.assertLessEqual(len(git_calls), 2, git_calls)
        git_calls.clear()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(eng, "_git_state", side_effect=count_git):
            code = eng.run_verb(
                ["note", "--core", "a — b"], worktree=self.tmp,
                out=out, err=err)
        self.assertEqual(code, 0, err.getvalue())
        self.assertLessEqual(len(git_calls), 2, git_calls)


class RunValidateShapingTests(Base):
    def write_run(self, text):
        os.makedirs(os.path.dirname(self.run_path()), exist_ok=True)
        with open(self.run_path(), "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_run_validate_validates_bound_shaping_sources(self):
        os.makedirs(os.path.join(self.tmp, "src"), exist_ok=True)
        with open(os.path.join(self.tmp, "src", "mod.py"), "w", encoding="utf-8") as fh:
            fh.write("def alpha():\n    return 1\n")
        broken = shaping_v3(findings=(
            "### F1: claim\nSupport.\n— source: src/missing.py:1, confidence high\n"))
        os.makedirs(os.path.dirname(self.shaping_path()), exist_ok=True)
        with open(self.shaping_path(), "w", encoding="utf-8") as fh:
            fh.write(broken)
        self.write_run(self.declared(LIST_RUN))
        rc, out, err = run("run", "validate", cwd=self.tmp)
        self.assertEqual(rc, 1, out + err)
        self.assertIn("source file not found", out)
        fixed = shaping_v3(findings=(
            "### F1: claim\nSupport.\n— source: src/mod.py:1#alpha, confidence high\n"))
        with open(self.shaping_path(), "w", encoding="utf-8") as fh:
            fh.write(fixed)
        rc, out, err = run("run", "validate", cwd=self.tmp)
        self.assertEqual(rc, 0, out + err)

    def test_run_validate_keeps_shaping_warnings_as_warnings(self):
        os.makedirs(os.path.join(self.tmp, "src"), exist_ok=True)
        with open(os.path.join(self.tmp, "src", "mod.py"), "w", encoding="utf-8") as fh:
            fh.write("def alpha():\n    return 1\n\ndef beta():\n    return 2\n")
        sh = shaping_v3(findings=(
            "### F1: claim\nSupport.\n— source: src/mod.py:1#beta, confidence high\n"))
        os.makedirs(os.path.dirname(self.shaping_path()), exist_ok=True)
        with open(self.shaping_path(), "w", encoding="utf-8") as fh:
            fh.write(sh)
        self.write_run(self.declared(LIST_RUN))
        rc, out, err = run("run", "validate", cwd=self.tmp)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("WARN:", err)
        self.assertIn("outside lines 1-1", err)


class SourceVerificationV51Tests(Base):
    def write_shaping(self, source_line):
        findings = ("### F1: claim text\nSupport.\n— source: {}\n"
                    .format(source_line))
        path = self.shaping_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(shaping_v3(findings=findings))
        return path

    def init_git(self):
        subprocess.run(["git", "init"], cwd=self.tmp, check=True,
                       capture_output=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"],
                       cwd=self.tmp, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "T"],
                       cwd=self.tmp, check=True, capture_output=True)

    def test_repository_prefix_is_recognized_and_missing_file_fails(self):
        path = self.write_shaping("repository@HEAD:src/missing.py:1")
        rc, out, _err = run("shape", "validate", path, cwd=self.tmp)
        self.assertEqual(rc, 1, "repository@ must not be ignored by validate")
        self.assertIn("source file not found", out)

    def test_concrete_rev_reads_git_show_not_worktree(self):
        self.init_git()
        os.makedirs(os.path.join(self.tmp, "src"), exist_ok=True)
        mod = os.path.join(self.tmp, "src", "mod.py")
        with open(mod, "w", encoding="utf-8") as fh:
            fh.write("def alpha():\n    return 1\n")
        subprocess.run(["git", "add", "src/mod.py"], cwd=self.tmp, check=True,
                       capture_output=True)
        subprocess.run(["git", "commit", "-m", "old"], cwd=self.tmp,
                       check=True, capture_output=True)
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.tmp,
                             check=True, capture_output=True, text=True).stdout.strip()
        # Worktree now differs: 5 lines, beta present, alpha gone.
        with open(mod, "w", encoding="utf-8") as fh:
            fh.write("#1\n#2\n#3\n#4\ndef beta():\n    return 2\n")

        path = self.write_shaping("repo@{}:src/mod.py:1#alpha".format(sha))
        rc, out, err = run("shape", "validate", path, cwd=self.tmp)
        self.assertEqual(rc, 0, out + err)

        path = self.write_shaping("repository@{}:src/mod.py:5".format(sha))
        rc, out, _err = run("shape", "validate", path, cwd=self.tmp)
        self.assertEqual(rc, 1)
        self.assertIn("out of bounds", out)

        path = self.write_shaping("repo@{}:src/mod.py:1#beta".format(sha))
        rc, out, _err = run("shape", "validate", path, cwd=self.tmp)
        self.assertEqual(rc, 1)
        self.assertIn("symbol #beta not found", out)

        path = self.write_shaping("src/mod.py:4#beta")
        rc, out, err = run("shape", "validate", path, cwd=self.tmp)
        self.assertEqual(rc, 0, out + err)

    def test_symbol_check_honors_word_boundaries(self):
        os.makedirs(os.path.join(self.tmp, "src"), exist_ok=True)
        with open(os.path.join(self.tmp, "src", "mod.py"), "w", encoding="utf-8") as fh:
            fh.write("def run_verb():\n    return 1\n")
        path = self.write_shaping("src/mod.py:1#run")
        rc, out, _err = run("shape", "validate", path, cwd=self.tmp)
        self.assertEqual(rc, 1)
        self.assertIn("symbol #run not found", out)
        path = self.write_shaping("src/mod.py:1#run_verb")
        rc, out, err = run("shape", "validate", path, cwd=self.tmp)
        self.assertEqual(rc, 0, out + err)

    def test_git_show_reads_are_cached_within_validate(self):
        self.init_git()
        os.makedirs(os.path.join(self.tmp, "src"), exist_ok=True)
        with open(os.path.join(self.tmp, "src", "mod.py"), "w", encoding="utf-8") as fh:
            fh.write("def alpha():\n    return 1\n")
        subprocess.run(["git", "add", "src/mod.py"], cwd=self.tmp, check=True,
                       capture_output=True)
        subprocess.run(["git", "commit", "-m", "old"], cwd=self.tmp,
                       check=True, capture_output=True)
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.tmp,
                             check=True, capture_output=True, text=True).stdout.strip()
        findings = (
            "### F1: first\nSupport.\n"
            "— source: repo@{}:src/mod.py:1#alpha, confidence high\n\n"
            "### F2: second\nSupport.\n"
            "— source: repo@{}:src/mod.py:1#alpha, confidence high\n"
            .format(sha, sha))
        path = self.shaping_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(shaping_v3(findings=findings))
        eng = load_engine("riel_v51_cache")
        calls = []
        real_run = eng.subprocess.run

        def counting(cmd, *args, **kwargs):
            if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "git" \
                    and len(cmd) > 1 and cmd[1] == "show":
                calls.append(cmd)
            return real_run(cmd, *args, **kwargs)

        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        with mock.patch.object(eng.subprocess, "run", side_effect=counting):
            issues, _warnings = eng.validate_shaping(text, worktree=self.tmp)
        self.assertEqual(issues, [])
        self.assertEqual(len(calls), 1, calls)


TEMPLATE_PLACEHOLDER_RE = re.compile(
    r"note: unfilled placeholder \{\{(.+?)\}\}")


def template_placeholders(err):
    return TEMPLATE_PLACEHOLDER_RE.findall(err)


class TemplatePlaceholderTests(Base):
    def test_shaping_template_end_to_end(self):
        rc, out, err = run("shape", "new", cwd=self.tmp)
        self.assertEqual(rc, 0, err)
        names = template_placeholders(err)
        mapped = {
            "name": "demo",
            "question": "Does the template render cleanly?",
            "answer": "Yes",
            "why": "the placeholders are filled",
            "support_finding": "F1",
            "finding": "the template renders",
            "evidence": "probe",
            "source_ref": "scratch probe",
            "confidence": "high",
            "fact": "stdlib only.",
            "option": "one file",
            "pro": "simple",
            "contra": "limited",
            "reason": "simplicity wins",
            "what_done_produces": "one valid shaping",
            "what_will_be_true": "the shaping validates",
            "claim_support": "F1",
            "in": "engine",
            "out": "ui",
            "open_question": "is anything still open?",
            "settling_test": "run validate",
        }
        self.assertEqual(set(names), set(mapped), names)
        raw_path = os.path.join(self.tmp, "raw-shaping.md")
        with open(raw_path, "w", encoding="utf-8") as fh:
            fh.write(out)
        rc, val_out, _err = run("shape", "validate", raw_path, cwd=self.tmp)
        self.assertEqual(rc, 1, val_out)
        self.assertIn("unfilled placeholder", val_out)
        filled = out
        for key, value in mapped.items():
            filled = filled.replace("{{" + key + "}}", value)
        path = self.shaping_path("demo")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(filled)
        rc, val_out, err = run("shape", "validate", path, cwd=self.tmp)
        self.assertEqual(rc, 0, val_out + err)

    def test_run_template_end_to_end(self):
        # A valid bound shaping the filled contract can declare.
        spath = self.shaping_path("demo")
        os.makedirs(os.path.dirname(spath), exist_ok=True)
        with open(spath, "w", encoding="utf-8") as fh:
            fh.write(shaping_v3(name="demo", uid="shp_00000001"))

        rc, out, err = run("run", "new", cwd=self.tmp)
        self.assertEqual(rc, 0, err)
        names = set(template_placeholders(err))
        mapped = {
            "title": "demo",
            "objective": "Ship the demo.",
            "why": "Because it matters.",
            "term": "demo",
            "source": "repo",
            "shaping": ".riel/shapings/demo.md",
            "deliverable": "the demo artifact.",
            "constraint": "stdlib only.",
            "do_not": "touch tools.py.",
            "phase": "build",
            "step": "the spec",
            "target": "x.py",
            "gate_command": "true",
            "claim": "the build holds",
            "anchor": "§F1#1",
            "gate": "build passes",
            "phase_deliverable": "the built thing",
            "next_phase": "verify",
            "verify_command": "true",
            "next_claim": "the verify holds",
            "next_gate": "verify passes",
            "next_phase_deliverable": "the verified thing",
        }
        self.assertEqual(names, set(mapped), names)
        raw_path = os.path.join(self.tmp, "raw-run.md")
        with open(raw_path, "w", encoding="utf-8") as fh:
            fh.write(out)
        rc, val_out, _err = run("run", "validate", raw_path, cwd=self.tmp)
        self.assertEqual(rc, 1, val_out)
        self.assertIn("unfilled placeholder", val_out)
        filled = out
        for key, value in mapped.items():
            filled = filled.replace("{{" + key + "}}", value)
        os.makedirs(os.path.dirname(self.run_path("demo")), exist_ok=True)
        with open(self.run_path("demo"), "w", encoding="utf-8") as fh:
            fh.write(filled)
        rc, val_out, err = run("run", "validate", ".riel/runs/demo.md",
                               cwd=self.tmp)
        self.assertEqual(rc, 0, val_out + err)

    def test_project_template_end_to_end(self):
        spath = self.shaping_path("demo")
        os.makedirs(os.path.dirname(spath), exist_ok=True)
        with open(spath, "w", encoding="utf-8") as fh:
            fh.write(shaping_v3(name="demo", uid="shp_00000001"))

        rc, out, err = run("project", "new", cwd=self.tmp)
        self.assertEqual(rc, 0, err)
        names = set(template_placeholders(err))
        mapped = {"name": "demo", "objective": "Ship the demo.",
                  "slug": "demo"}
        self.assertEqual(names, set(mapped), names)
        raw_path = os.path.join(self.tmp, "raw-project.md")
        with open(raw_path, "w", encoding="utf-8") as fh:
            fh.write(out)
        rc, val_out, _err = run("project", "validate", raw_path,
                                cwd=self.tmp)
        self.assertEqual(rc, 1, val_out)
        self.assertIn("unfilled placeholder", val_out)
        filled = out
        for key, value in mapped.items():
            filled = filled.replace("{{" + key + "}}", value)
        path = os.path.join(self.tmp, ".riel", "project.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(filled)
        rc, val_out, err = run("project", "validate", cwd=self.tmp)
        self.assertEqual(rc, 0, val_out + err)


class ParamsAndDeadCodeTests(Base):
    def params(self):
        spec = importlib.util.spec_from_file_location(
            "riel_params_v51",
            os.path.join(REPO, "hermes_plugin", "riel", "engine", "params.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_params_contract_no_section_timeout_and_tool_wording(self):
        params = self.params()
        for param in params.NOTE_PARAMS:
            self.assertNotIn("section", param, param)
        by_name = {p["name"]: p for p in params.NOTE_PARAMS}
        timeout = by_name["timeout"]
        self.assertEqual(timeout["flag"], "--timeout")
        self.assertEqual(timeout["kind"], "int")
        self.assertNotIn("repeat", timeout)
        self.assertEqual(
            timeout["help"],
            "Seconds before a gate command is killed (default: gate_timeout "
            "setting or 120). Timeout records exit 124.")
        for param in params.NOTE_PARAMS:
            for flag in ("--covering", "--command", "--evidence", "--close",
                         "--gate", "--claim"):
                self.assertNotIn(flag, param["help"], param["name"])
        self.assertIn("Gate ids", by_name["gate"]["help"])
        self.assertIn("claim ids", by_name["claim"]["help"])

    def test_dead_code_is_removed(self):
        eng = load_engine("riel_v51_dead")
        for name in ("shaping_answer", "shaping_title", "slugify",
                     "_declare_shaping"):
            self.assertFalse(hasattr(eng, name), name)


if __name__ == "__main__":
    unittest.main()
