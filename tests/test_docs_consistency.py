"""Static consistency guards for Riel's v6 documentation.

Stdlib-only and intentionally free of imports from the engine or the plugin
layer: the docs suite must stay readable while the engine and tool code move.
It reads plugin.yaml, engine/run.py and guide.py as text (guide.py is pure
stdlib and stable) and checks JSON templates with json.load.
"""

import importlib.util
import json
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLUGIN = ROOT / "hermes_plugin" / "riel"
GUIDE_DIR = PLUGIN / "guide"
SPECS_DIR = ROOT / "specs"
TEMPLATES_DIR = PLUGIN / "templates"

SIX_TOOLS = [
    "riel_guide",
    "riel_project",
    "riel_shape",
    "riel_run",
    "riel_note",
    "riel_clean",
]
GUIDE_TOPICS = ["delegate", "project", "run", "shaping", "tools"]
FORBIDDEN_V5 = ("command_b64", "rebase", "riel_check", "definition_sha256")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def manifest_version():
    for line in (PLUGIN / "plugin.yaml").read_text(encoding="utf-8").splitlines():
        if line.startswith("version:"):
            return line.split(":", 1)[1].strip().strip('"').strip("'")
    return None


def manifest_tools():
    tools, in_list = [], False
    for line in (PLUGIN / "plugin.yaml").read_text(encoding="utf-8").splitlines():
        if line.startswith("provides_tools:"):
            in_list = True
            continue
        if in_list:
            if line.startswith("  - "):
                tools.append(line.strip()[2:].strip())
            elif line.strip() and not line.startswith(" "):
                break
    return tools


def makefile_target(name):
    lines = (ROOT / "Makefile").read_text(encoding="utf-8").splitlines()
    out, inside = [], False
    for line in lines:
        match = re.match(r"^([A-Za-z0-9_.-]+)\s*:", line)
        if match:
            inside = match.group(1) == name
            continue
        if inside:
            if line.startswith("\t"):
                out.append(line)
            elif line.strip():
                break
    return "\n".join(out)


class DocsConsistencyTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.guide = load_module("riel_guide_docs", PLUGIN / "guide.py")
        cls.version = manifest_version()
        cls.pkg_readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
        cls.root_readme = (ROOT / "README.md").read_text(encoding="utf-8")
        cls.tools_guide = (GUIDE_DIR / "tools.md").read_text(encoding="utf-8")
        cls.run_guide = (GUIDE_DIR / "run.md").read_text(encoding="utf-8")

    def _guide_texts(self):
        return {p.name: p.read_text(encoding="utf-8") for p in sorted(GUIDE_DIR.glob("*.md"))}

    def test_versions_agree_everywhere(self):
        self.assertEqual(self.version, "6.0.0")
        engine_text = (PLUGIN / "engine" / "run.py").read_text(encoding="utf-8")
        match = re.search(r'^VERSION\s*=\s*"([^"]+)"', engine_text, re.M)
        self.assertIsNotNone(match, "engine/run.py does not declare VERSION as a string")
        self.assertEqual(match.group(1), self.version)
        self.assertIn(f"# Riel — Hermes plugin (v{self.version})", self.pkg_readme)
        self.assertIn(f"all say `{self.version}`", self.pkg_readme)
        self.assertIn(f"version-{self.version}-", self.root_readme)

    def test_manifest_lists_exactly_six_tools_in_order(self):
        self.assertEqual(manifest_tools(), SIX_TOOLS)
        manifest = (PLUGIN / "plugin.yaml").read_text(encoding="utf-8")
        self.assertNotIn("riel_check", manifest)
        self.assertIn("provides_hooks:", manifest)
        self.assertIn("  - pre_verify", manifest)
        for key in ("gate", "gate_attempts", "gate_timeout", "sync_todos",
                    "context", "harness_note", "tools"):
            self.assertRegex(manifest, rf"(?m)^  {key}:", f"plugin.yaml config_schema lacks {key}")

    def test_guide_frontmatter_section_budget_and_prose_openers(self):
        guides = sorted(GUIDE_DIR.glob("*.md"))
        self.assertEqual([p.stem for p in guides], GUIDE_TOPICS)
        for path in guides:
            meta = self.guide._frontmatter(path)
            self.assertEqual(meta.get("topic"), path.stem, path)
            self.assertTrue(meta.get("trigger"), path)
            self.assertRegex(meta.get("version", ""), r"^\d+\.\d+\.\d+$", path)
            text = self.guide._body(path)
            parts = re.split(r"(?m)^## ", text)[1:]
            self.assertTrue(parts, f"{path.name} has no ## sections")
            for part in parts:
                heading, _, rest = part.partition("\n")
                body = rest.rstrip("\n")
                self.assertLessEqual(len(body), 2500,
                                     f"{path.name} section '{heading}' is {len(body)} chars (>2.5 KB)")
                self.assertLessEqual(len(body.encode("utf-8")), 2500,
                                     f"{path.name} section '{heading}' is {len(body.encode('utf-8'))} bytes (>2.5 KB)")
                in_fence, opener = False, ""
                for raw in rest.splitlines():
                    stripped = raw.strip()
                    if not stripped:
                        continue
                    if stripped.startswith("```"):
                        in_fence = not in_fence
                        continue
                    if not in_fence:
                        opener = stripped
                        break
                self.assertTrue(opener, f"{path.name} section '{heading}' has no prose opener")
                self.assertFalse(opener.startswith("|"),
                                 f"{path.name} section '{heading}' opens with a table")

    def test_operational_docs_avoid_v5_concepts(self):
        docs = dict(self._guide_texts())
        docs["README.md"] = self.root_readme
        docs["hermes_plugin/riel/README.md"] = self.pkg_readme
        for name, text in docs.items():
            lowered = text.lower()
            for needle in FORBIDDEN_V5:
                self.assertNotIn(needle, lowered, f"{name} still mentions {needle!r}")

    def test_readmes_and_tools_guide_name_all_six_tools(self):
        for label, text in (("guide/tools.md", self.tools_guide),
                            ("README.md", self.root_readme),
                            ("package README", self.pkg_readme)):
            for tool in SIX_TOOLS:
                self.assertIn(tool, text, f"{label} does not name {tool}")

    def test_timeout_proves_and_answer_are_documented(self):
        for label, text in (("run.md", self.run_guide), ("tools.md", self.tools_guide)):
            self.assertIn("120", text, f"{label} lacks default timeout 120")
            self.assertIn("124", text, f"{label} lacks timeout exit code 124")
            self.assertIn("proves", text, f"{label} lacks proves")
            self.assertIn("answer", text, f"{label} lacks answer on close")

    def test_clean_documents_default_archive_and_force(self):
        text = self.tools_guide
        self.assertIn("force=true", text)
        self.assertIn("force: true", text)
        self.assertIn("by default", text)
        self.assertIn("archive", text)
        self.assertIn("archive/", text)
        self.assertIn(".run.lock", text)

    def test_templates_are_valid_json_specs(self):
        run_spec = json.loads((TEMPLATES_DIR / "run.spec.json").read_text(encoding="utf-8"))
        shaping_spec = json.loads((TEMPLATES_DIR / "shaping.spec.json").read_text(encoding="utf-8"))
        project_spec = json.loads((TEMPLATES_DIR / "project.spec.json").read_text(encoding="utf-8"))
        self.assertTrue(run_spec.get("objective"))
        self.assertTrue(run_spec.get("phases"))
        claims = [c["id"] for phase in run_spec["phases"] for c in phase.get("claims", [])]
        for phase in run_spec["phases"]:
            for gate in phase.get("gates", []):
                for claim in gate.get("proves", []):
                    self.assertIn(claim, claims)
        self.assertTrue(shaping_spec.get("question"))
        self.assertTrue(shaping_spec.get("answer"))
        self.assertTrue(project_spec.get("nodes"))
        self.assertEqual(sorted(p.name for p in TEMPLATES_DIR.glob("*")),
                         ["project.spec.json", "run.spec.json", "shaping.spec.json"])

    def test_makefile_targets_are_v6(self):
        validate = makefile_target("validate")
        self.assertIn("tests.test_docs_consistency", validate)
        self.assertNotIn("engine/run.py", validate)
        self.assertNotIn(" check ", validate)
        digest = makefile_target("digest")
        self.assertTrue("tests.test_docs_consistency" in digest or "digest: validate" in (ROOT / "Makefile").read_text(encoding="utf-8"))
        self.assertIn("scripts/bench-engine.py", makefile_target("bench"))
        self.assertIn("unittest discover", makefile_target("test"))
        self.assertIn("compileall", makefile_target("lint"))

    def test_specs_are_synchronized_to_v6(self):
        spec_run = (SPECS_DIR / "spec-run.md").read_text(encoding="utf-8")
        spec_shape = (SPECS_DIR / "spec-shaping-format.md").read_text(encoding="utf-8")
        spec_project = (SPECS_DIR / "spec-project.md").read_text(encoding="utf-8")
        spec_todo = (SPECS_DIR / "spec-todo-hermes.md").read_text(encoding="utf-8")
        spec_plugin = (SPECS_DIR / "spec-plugin-package.md").read_text(encoding="utf-8")
        self.assertIn("riel-run/v2", spec_run)
        for needle in ("dispatch", "riel_note", "scope_baseline", "stuck_gates", "answer"):
            self.assertIn(needle, spec_run)
        self.assertIn("riel-shape/v4", spec_shape)
        for needle in ("git show", "repository@", "word boundaries", "decided_by"):
            self.assertIn(needle, spec_shape)
        self.assertIn("riel-project/v2", spec_project)
        for needle in ("results", "archive", "supersede", "blocked"):
            self.assertIn(needle, spec_project)
        for needle in ("include_todos", "sync_todos", "_store_for", "stderr", "riel-"):
            self.assertIn(needle, spec_todo)
        self.assertIn("version: 6.0.0", spec_plugin)
        for needle in ("provides_hooks", "pre_verify", "config_schema", "/health",
                       "/run", "/settings", "/session_cwd", "$HERMES_HOME/plugins/riel",
                       "--force --enable --yes-deps", "provenance drift"):
            self.assertIn(needle, spec_plugin)

    def test_changelog_has_6_0_0_entry(self):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(changelog, r"(?m)^## 6\.0\.0$")
        self.assertLess(changelog.index("## 6.0.0"), changelog.index("## 5.1.0"))
        entry = changelog[changelog.index("## 6.0.0"):changelog.index("## 5.1.0")]
        for heading in ("### Added", "### Changed", "### Removed"):
            self.assertIn(heading, entry)
        self.assertIn("BREAKING:", entry)

    def test_root_and_package_readmes_explain_v6_model(self):
        for text, name in ((self.root_readme, "README.md"), (self.pkg_readme, "package README")):
            self.assertIn("JSON", text, name)
            self.assertIn("lifecycle", text, name)
            self.assertIn("pre_verify", text, name)
            self.assertIn("TodoStore", text, name)
        self.assertIn("baseline", self.root_readme)
        self.assertIn("static", self.pkg_readme.lower())
        self.assertNotIn("lists every active contract", self.pkg_readme)
        self.assertIn("markdown", self.tools_guide)
        self.assertIn("once", self.tools_guide.lower())


if __name__ == "__main__":
    unittest.main()
