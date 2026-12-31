"""Regression tests for the Hermes plugin package layout and wiring (v6).

Stdlib-only and Hermes-free. Package/wiring tests run against the REAL package
files: tree layout, manifest, the 6.0.0 version contract, schemas vs handlers,
and the loader retry. Handler behavior lives in `test_plugin_v6.py` (with the
engine mocked); end-to-end behavior with the real engine lives in
`test_plugin_v6_integration.py`.
"""

import hashlib
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PLUGIN = REPO / "hermes_plugin" / "riel"

sys.path.insert(0, str(REPO))

MANIFEST = PLUGIN / "plugin.yaml"
VERSION = "6.0.0"
TOOLS = (
    "riel_guide", "riel_project", "riel_shape", "riel_run", "riel_note",
    "riel_clean",
)
PARTS = ("guide", "engine", "templates")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_module(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    if spec is None:  # pragma: no cover
        raise RuntimeError(f"could not build a module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def _manifest_field(field):
    with open(MANIFEST, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith(f"{field}:"):
                return line.split(":", 1)[1].strip().strip('"')
    return None


def _manifest_tools():
    tools, in_list = [], False
    with open(MANIFEST, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("provides_tools:"):
                in_list = True
                continue
            if in_list:
                if line.startswith("  - "):
                    tools.append(line.strip()[2:].strip())
                elif line.strip() and not line.startswith(" "):
                    break
    return tools


def _tree(root):
    files = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for name in sorted(filenames):
            if name.endswith(".pyc"):
                continue
            full = os.path.join(dirpath, name)
            files[os.path.relpath(full, root)] = sha256(full)
    return files


def _frontmatter(path):
    meta, lines, inside = {}, [], False
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.rstrip("\n")
            if line.strip() == "---":
                if inside:
                    break
                inside = True
                continue
            if inside:
                lines.append(line)
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip().strip('"').strip("'")
    return meta


class PackageTest(unittest.TestCase):
    """One tree: the package owns its sources — nothing to rebuild, nothing to drift."""

    def test_every_part_is_there_and_edit_in_place(self):
        for part in PARTS:
            bundled = PLUGIN / part
            self.assertTrue(bundled.is_dir(), f"{part}/ is missing from the package")
            self.assertTrue(_tree(bundled), f"{part}/ is empty")
            self.assertFalse((REPO / part).exists(),
                             f"{part}/ reappeared at the repo root: the package owns it")

    def test_the_prose_ships_with_its_frontmatter(self):
        guide_dir = PLUGIN / "guide"
        guides = sorted(guide_dir.glob("*.md"))
        self.assertTrue(guides, "the package ships no guide/ prose")
        for path in guides:
            meta = _frontmatter(path)
            self.assertEqual(meta.get("topic"), path.stem, path)
            self.assertTrue(meta.get("trigger"), f"{path.stem} has no trigger")
            self.assertTrue(meta.get("version"), f"{path.stem} has no version")

    def test_the_bundle_carries_the_machinery_the_prose_calls(self):
        engine = PLUGIN / "engine" / "run.py"
        templates = PLUGIN / "templates"
        self.assertTrue(engine.is_file())
        self.assertTrue(os.access(engine, os.X_OK), "the bundled engine must stay executable")
        names = {p.name for p in templates.glob("*.json")}
        self.assertTrue(names, "the package ships JSON spec examples in templates/")

    def test_no_vendor_or_skills_directory(self):
        self.assertFalse((PLUGIN / "vendor").exists(), "vendor/ was retired")
        self.assertFalse((PLUGIN / "skills").exists(),
                         "skills/ was retired: the prose is served by riel_guide")

    def test_the_package_registers_no_skill(self):
        with open(PLUGIN / "__init__.py", encoding="utf-8") as fh:
            source = fh.read()
        self.assertNotIn("register_skill", source)


class VersionContractTest(unittest.TestCase):
    """6.0.0 — said identically by manifest, README and engine."""

    def test_the_manifest_is_6_0_0(self):
        self.assertEqual(_manifest_field("version"), VERSION, MANIFEST)

    def test_the_package_readme_says_the_same_version(self):
        readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"# Riel — Hermes plugin (v{VERSION})", readme)
        self.assertIn(f"all say `{VERSION}`", readme)

    def test_the_engine_says_the_same_version(self):
        source = (PLUGIN / "engine" / "run.py").read_text(encoding="utf-8")
        match = re.search(r'^VERSION\s*=\s*"([^"]+)"', source, re.MULTILINE)
        self.assertIsNotNone(match, "engine/run.py has no VERSION literal")
        self.assertEqual(match.group(1), VERSION,
                         "the engine's VERSION and the manifest disagree")

    def test_the_manifest_lists_six_tools_in_order_and_no_check(self):
        self.assertEqual(_manifest_tools(), list(TOOLS))
        text = MANIFEST.read_text(encoding="utf-8")
        self.assertNotIn("riel_check", text)
        self.assertNotIn("Seven typed tools", text)
        for key in ("gate", "gate_attempts", "gate_timeout", "sync_todos",
                    "context", "harness_note", "tools"):
            self.assertIn(f"  {key}:", text, key)


class WiringTest(unittest.TestCase):
    """Manifest, schemas and handlers describe the same six tools."""

    @classmethod
    def setUpClass(cls):
        cls.tools = load_module("riel_plugin_tools_wiring", PLUGIN / "tools.py")
        cls.schemas = load_module("riel_plugin_schemas_wiring", PLUGIN / "schemas.py")

    def test_the_surface_is_the_six_tools_of_v6(self):
        self.assertEqual(tuple(self.tools.HANDLERS), TOOLS)
        self.assertEqual(_manifest_tools(), list(self.tools.HANDLERS))

    def test_schemas_match_handlers_in_order(self):
        self.assertEqual(tuple(s["name"] for s in self.schemas.SCHEMAS),
                         tuple(self.tools.HANDLERS))

    def test_every_schema_has_a_description(self):
        for schema in self.schemas.SCHEMAS:
            self.assertTrue(schema.get("description"), schema["name"])

    def test_no_hermes_import_at_module_level(self):
        for name in ("tools.py", "schemas.py", "hooks.py", "section.py",
                     "settings.py", "_load.py", "todos.py", "commands.py", "guide.py"):
            with open(PLUGIN / name, encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith(("import ", "from ")):
                        self.assertNotIn("hermes", line.lower(), f"{name}: {line}")
                        self.assertNotIn("from tools.", line, f"{name}: {line}")


class LoaderRetryTest(unittest.TestCase):
    """A failed engine load is never poisoned forever, and requires dispatch."""

    @classmethod
    def setUpClass(cls):
        cls.tools = load_module("riel_plugin_loader_v6", PLUGIN / "tools.py")

    def tearDown(self):
        self.tools.ENGINE = PLUGIN / "engine" / "run.py"
        self.tools._ENGINE["module"] = None

    def test_a_failed_load_is_retried_and_dispatch_is_required(self):
        tmp = tempfile.mkdtemp(prefix="riel-loader-")
        self.addCleanup(shutil.rmtree, tmp, True)
        broken = Path(tmp) / "broken.py"
        broken.write_text("raise RuntimeError('half-written update')\n", encoding="utf-8")
        nodispatch = Path(tmp) / "nodispatch.py"
        nodispatch.write_text("VERSION = '6.0.0'\n", encoding="utf-8")
        good = Path(tmp) / "good.py"
        good.write_text(
            "def dispatch(request, worktree):\n"
            "    return {'ok': True, 'request': request, 'worktree': worktree}\n",
            encoding="utf-8",
        )

        real = self.tools.ENGINE
        try:
            self.tools._ENGINE["module"] = None
            self.tools.ENGINE = broken
            self.assertIsNone(self.tools._engine())

            self.tools._ENGINE["module"] = None
            self.tools.ENGINE = nodispatch
            self.assertIsNone(self.tools._engine(),
                              "a module without dispatch() is not a v6 engine")

            self.tools._ENGINE["module"] = None
            self.tools.ENGINE = good
            module = self.tools._engine()
            self.assertIsNotNone(module)
            result = json.loads(self.tools.riel_run({
                "verb": "status", "worktree": tmp,
            }))
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["worktree"], tmp)
        finally:
            self.tools.ENGINE = real
            self.tools._ENGINE["module"] = None


if __name__ == "__main__":
    unittest.main()
