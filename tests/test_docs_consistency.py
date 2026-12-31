"""Static consistency guards for Riel's v6.1 documentation.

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


def top_sections(text):
    """Split a guide body on `## ` headings that are NOT inside fenced code.

    Guides may show a real Markdown example of the shaping file (with its own
    `## Question` headings); those belong to the example, not to the outline.
    """
    parts, current, in_fence = [], None, False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            if current is not None:
                parts.append(current)
            current = [line]
        elif current is not None:
            current.append(line)
    if current is not None:
        parts.append(current)
    return ["\n".join(part) for part in parts]


class DocsConsistencyTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.guide = load_module("riel_guide_docs", PLUGIN / "guide.py")
        cls.version = manifest_version()
        cls.manifest = (PLUGIN / "plugin.yaml").read_text(encoding="utf-8")
        cls.pkg_readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
        cls.root_readme = (ROOT / "README.md").read_text(encoding="utf-8")
        cls.tools_guide = (GUIDE_DIR / "tools.md").read_text(encoding="utf-8")
        cls.run_guide = (GUIDE_DIR / "run.md").read_text(encoding="utf-8")
        cls.shaping_guide = (GUIDE_DIR / "shaping.md").read_text(encoding="utf-8")

    def _guide_texts(self):
        return {p.name: p.read_text(encoding="utf-8") for p in sorted(GUIDE_DIR.glob("*.md"))}

    def test_versions_agree_everywhere(self):
        self.assertEqual(self.version, "6.1.0")
        engine_text = (PLUGIN / "engine" / "run.py").read_text(encoding="utf-8")
        match = re.search(r'^VERSION\s*=\s*"([^"]+)"', engine_text, re.M)
        self.assertIsNotNone(match, "engine/run.py does not declare VERSION as a string")
        self.assertEqual(match.group(1), self.version)
        self.assertTrue(self.pkg_readme.startswith(f"# Riel — Hermes plugin (v{self.version})\n"),
                        "package README first line must carry the version")
        self.assertIn(f"all say `{self.version}`", self.pkg_readme)
        self.assertIn(f"version-{self.version}-", self.root_readme)

    def test_manifest_lists_exactly_six_tools_in_order(self):
        self.assertEqual(manifest_tools(), SIX_TOOLS)
        self.assertNotIn("riel_check", self.manifest)
        self.assertIn("provides_hooks:", self.manifest)
        self.assertIn("  - pre_verify", self.manifest)
        for key in ("gate", "gate_attempts", "gate_timeout", "sync_todos",
                    "context", "harness_note", "tools"):
            self.assertRegex(self.manifest, rf"(?m)^  {key}:", f"plugin.yaml config_schema lacks {key}")
        lowered = self.manifest.lower()
        self.assertIn("editable markdown", lowered)
        self.assertNotIn("markdown view", lowered)
        self.assertNotIn("shapings/slug.json", lowered)

    def test_guide_frontmatter_section_budget_and_prose_openers(self):
        guides = sorted(GUIDE_DIR.glob("*.md"))
        self.assertEqual([p.stem for p in guides], GUIDE_TOPICS)
        for path in guides:
            meta = self.guide._frontmatter(path)
            self.assertEqual(meta.get("topic"), path.stem, path)
            self.assertTrue(meta.get("trigger"), path)
            self.assertEqual(meta.get("version"), self.version, path)
            text = self.guide._body(path)
            parts = top_sections(text)
            self.assertTrue(parts, f"{path.name} has no ## sections")
            for part in parts:
                heading, _, rest = part.partition("\n")
                heading = heading[3:].strip()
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

    def test_docs_describe_v61_layout_without_view_files(self):
        docs = dict(self._guide_texts())
        docs["README.md"] = self.root_readme
        docs["hermes_plugin/riel/README.md"] = self.pkg_readme
        for name, text in docs.items():
            self.assertNotIn("project.md", text, f"{name} still names a project Markdown view file")
            self.assertNotRegex(text, r"runs/(?:slug|<slug>)\.md",
                                f"{name} promises a generated run .md file on disk")
            self.assertNotIn("`view`", text, f"{name} still documents the removed view key")
            self.assertNotIn('`"view"`', text, f"{name} still documents the removed view key")
            self.assertNotIn('"view"', text, f"{name} still carries a JSON view key")

    def test_shaping_guide_documents_the_editable_markdown_file(self):
        text = self.shaping_guide
        self.assertIn(".riel/shapings/<slug>.md", text)
        self.assertIn("## Findings", text)
        self.assertIn("### ", text)
        self.assertIn("source:", text)
        self.assertIn("write_file", text)
        self.assertIn("patch", text)
        self.assertIn("by hand", text)
        self.assertIn("decided_by", text)

    def test_run_and_tools_guides_document_path_markdown_and_no_view_files(self):
        for label, text in (("run.md", self.run_guide), ("tools.md", self.tools_guide)):
            self.assertIn("`path`", text, f"{label} lacks path in response shapes")
            self.assertIn("include_markdown", text, f"{label} lacks include_markdown note")
            self.assertIn(".riel/runs/", text, f"{label} lacks the canonical run path")
            self.assertTrue("slug.json" in text or "<slug>.json" in text,
                            f"{label} lacks the canonical run path")
        self.assertIn(".riel/shapings/", self.shaping_guide)
        self.assertIn("markdown", self.tools_guide)
        self.assertIn("shape", self.tools_guide)
        self.assertRegex(self.tools_guide, r"status`? also returns `path` and `markdown`|`path` and `markdown`")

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
        self.assertTrue(shaping_spec.get("findings"))
        self.assertEqual(shaping_spec["findings"][0].get("source"), "owner: architecture brief")
        self.assertTrue(project_spec.get("nodes"))
        self.assertTrue(project_spec["nodes"][0].get("id"))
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

    def test_specs_are_synchronized_to_v61(self):
        spec_run = (SPECS_DIR / "spec-run.md").read_text(encoding="utf-8")
        spec_shape = (SPECS_DIR / "spec-shaping-format.md").read_text(encoding="utf-8")
        spec_project = (SPECS_DIR / "spec-project.md").read_text(encoding="utf-8")
        spec_todo = (SPECS_DIR / "spec-todo-hermes.md").read_text(encoding="utf-8")
        spec_plugin = (SPECS_DIR / "spec-plugin-package.md").read_text(encoding="utf-8")
        contract = (SPECS_DIR / "v6-contract.md").read_text(encoding="utf-8")
        self.assertIn("riel-run/v2", spec_run)
        self.assertIn("6.1.0", spec_run)
        self.assertIn("include_markdown", spec_run)
        for needle in ("dispatch", "riel_note", "scope_baseline", "stuck_gates", "answer"):
            self.assertIn(needle, spec_run)
        self.assertIn("riel-shape/v4", spec_shape)
        self.assertIn("6.1.0", spec_shape)
        self.assertIn("## Findings", spec_shape)
        self.assertIn("source:", spec_shape)
        for needle in ("git show", "repository@", "word boundaries", "decided_by",
                       "round-trip", "tolerant"):
            self.assertIn(needle, spec_shape)
        self.assertIn("riel-project/v2", spec_project)
        self.assertIn("6.1.0", spec_project)
        self.assertIn(".riel/project.json", spec_project)
        for needle in ("results", "archive", "supersede", "blocked"):
            self.assertIn(needle, spec_project)
        for needle in ("include_todos", "sync_todos", "_store_for", "stderr", "riel-"):
            self.assertIn(needle, spec_todo)
        self.assertIn("version: 6.1.0", spec_plugin)
        self.assertIn("editable Markdown", spec_plugin)
        self.assertIn("include_markdown", spec_plugin)
        for needle in ("provides_hooks", "pre_verify", "config_schema", "/health",
                       "/run", "/settings", "/session_cwd", "$HERMES_HOME/plugins/riel",
                       "--force --enable --yes-deps", "provenance drift"):
            self.assertIn(needle, spec_plugin)
        self.assertIn("v6.1-layout.md", contract)
        self.assertIn("6.1.0", contract)

    def test_changelog_has_6_1_0_and_6_0_0_entries(self):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(changelog, r"(?m)^## 6\.1\.0$")
        self.assertRegex(changelog, r"(?m)^## 6\.0\.0$")
        self.assertLess(changelog.index("## 6.1.0"), changelog.index("## 6.0.0"))
        self.assertLess(changelog.index("## 6.0.0"), changelog.index("## 5.1.0"))
        entry = changelog[changelog.index("## 6.1.0"):changelog.index("## 6.0.0")]
        for heading in ("### Changed", "### Removed"):
            self.assertIn(heading, entry)
        self.assertIn("BREAKING", entry)
        entry_6 = changelog[changelog.index("## 6.0.0"):changelog.index("## 5.1.0")]
        for heading in ("### Added", "### Changed", "### Removed"):
            self.assertIn(heading, entry_6)
        self.assertIn("BREAKING:", entry_6)

    def test_root_and_package_readmes_explain_v6_model(self):
        for text, name in ((self.root_readme, "README.md"), (self.pkg_readme, "package README")):
            self.assertIn("JSON", text, name)
            self.assertIn("lifecycle", text, name)
            self.assertIn("pre_verify", text, name)
            self.assertIn("TodoStore", text, name)
            self.assertIn("editable Markdown", text, name)
            self.assertIn("6.1.0", text, name)
        self.assertIn("baseline", self.root_readme)
        self.assertIn("static", self.pkg_readme.lower())
        self.assertNotIn("lists every active contract", self.pkg_readme)
        self.assertIn("markdown", self.tools_guide)
        self.assertIn("once", self.tools_guide.lower())
        self.assertIn("No view files are written to disk", self.root_readme)


if __name__ == "__main__":
    unittest.main()
