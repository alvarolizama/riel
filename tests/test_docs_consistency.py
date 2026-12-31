"""Static consistency guards for Riel's prose (v5.1.0).

These pin the invariants that previously drifted silently: the version contract,
guide frontmatter and section budget, the note-parameter shape, timeout/rebase
warnings, and the dense-register (`ship`) half the Makefile's digest/validate
targets rely on. Fast and stdlib-only.
"""

import importlib.util
import os
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLUGIN = ROOT / "hermes_plugin" / "riel"
GUIDE_DIR = PLUGIN / "guide"
SPECS_DIR = ROOT / "specs"
TEMPLATES_DIR = PLUGIN / "templates"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _manifest_version():
    for line in (PLUGIN / "plugin.yaml").read_text(encoding="utf-8").splitlines():
        if line.startswith("version:"):
            return line.split(":", 1)[1].strip().strip('"')
    return None


def _doc_paths():
    return ([ROOT / "README.md"]
            + sorted(SPECS_DIR.glob("*.md"))
            + sorted(GUIDE_DIR.glob("*.md"))
            + sorted(TEMPLATES_DIR.glob("*.md")))


class DocsConsistencyTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.engine = load_module("riel_engine_docs", PLUGIN / "engine" / "run.py")
        cls.guide = load_module("riel_guide_docs", PLUGIN / "guide.py")
        cls.version = _manifest_version()
        cls.pkg_readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
        cls.root_readme = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_versions_agree_everywhere(self):
        self.assertEqual(self.version, "5.1.0")
        self.assertEqual(self.engine.VERSION, self.version)
        self.assertIn(f"# Riel — Hermes plugin (v{self.version})", self.pkg_readme)
        self.assertIn(f"all say\n`{self.version}`", self.pkg_readme)
        self.assertIn(f"version-{self.version}-", self.root_readme)

    def test_guide_frontmatter_and_section_budget(self):
        guides = sorted(GUIDE_DIR.glob("*.md"))
        self.assertEqual(len(guides), 5)
        for path in guides:
            meta = self.guide._frontmatter(path)
            self.assertEqual(meta.get("topic"), path.stem, path)
            self.assertTrue(meta.get("trigger"), path)
            self.assertRegex(meta.get("version", ""), r"^\d+\.\d+\.\d+$", path)
            text = self.guide._body(path)
            sections = self.guide.sections(text)
            self.assertTrue(sections, f"{path} has no ## sections")
            for heading, _summary, size in sections:
                self.assertLessEqual(
                    size, 2500,
                    f"{path.name} section '{heading}' is {size} bytes (>2.5 KB)")

    def test_no_stale_note_shapes_or_removed_syntax(self):
        stale = ('core[]', 'open[]', 'settled_by[]', 'template="run"',
                 'run new --template', 'shape [PATH]')
        docs = [ROOT / "README.md"] + sorted(SPECS_DIR.glob("*.md"))
        for path in docs:
            text = path.read_text(encoding="utf-8")
            for needle in stale:
                self.assertNotIn(needle, text, f"{path.name} still says {needle!r}")

    def test_timeout_and_rebase_warnings_are_documented(self):
        for name in ("run.md", "tools.md"):
            text = (GUIDE_DIR / name).read_text(encoding="utf-8")
            self.assertIn("120", text, f"{name} lacks the default timeout")
            self.assertIn("124", text, f"{name} lacks the timeout exit code")
            self.assertIn("reopens all", text.lower(),
                          f"{name} does not warn that rebase reopens all gates")
        run_text = (GUIDE_DIR / "run.md").read_text(encoding="utf-8").lower()
        self.assertIn("commit", run_text)
        self.assertIn("baseline", run_text)
        self.assertIn("## scope", run_text)

    def test_every_doc_passes_the_ship_half(self):
        for path in _doc_paths():
            passed, report = self.engine._dense_report(str(path))
            self.assertTrue(passed, report)

    def test_guide_root_readmes_do_not_overpromise_guide_or_prompt_state(self):
        tools_text = (GUIDE_DIR / "tools.md").read_text(encoding="utf-8")
        self.assertIn("no duplicate `content`", tools_text)
        self.assertIn("no duplicate `content`", self.pkg_readme)
        self.assertNotIn("plus the worktree's state", self.pkg_readme)
        self.assertIn("static", self.pkg_readme.lower())
        # The prompt section is documented as carrying no worktree state.
        self.assertNotIn("lists every active contract", self.root_readme)
        self.assertNotIn("lists every active contract", self.pkg_readme)

    def test_activate_does_not_claim_to_write_shaping(self):
        spec = (SPECS_DIR / "spec-run.md").read_text(encoding="utf-8")
        self.assertNotIn("shaping declaration is written into the Definition", spec)
        self.assertIn("`run validate [FILE] [--run SLUG]`", spec)
        self.assertIn("`shape validate [PATH]`", spec)

    def test_todo_projection_is_flat_and_tool_omits_todos(self):
        spec = (SPECS_DIR / "spec-todo-hermes.md").read_text(encoding="utf-8")
        self.assertIn("{id, content, status, parent}", spec)
        self.assertIn("--no-todos", spec)
        self.assertIn("sync_todos", spec)
        self.assertIn("broken_slugs", spec)

    def test_scope_model_is_baseline_based_not_attributed(self):
        for path in (ROOT / "README.md", PLUGIN / "README.md",
                     SPECS_DIR / "spec-run.md", GUIDE_DIR / "run.md"):
            text = path.read_text(encoding="utf-8")
            self.assertIn("baseline", text, path)
            self.assertNotIn("attributed_paths", text, path)
            self.assertNotIn("scope_attributed", text, path)


if __name__ == "__main__":
    unittest.main()
