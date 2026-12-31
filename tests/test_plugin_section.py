"""The `riel` prompt section and the name mapping — the discovery surface.

Stdlib-only and Hermes-free on purpose: the section is loaded from the repo
package and the only Hermes touch (`hermes_cli.config.load_config_readonly`)
is faked, so these tests exercise the render the way a session build does —
including the budget, the fail-open switches and the operator's note.

The section is STATIC (Hermes freezes the system prompt snapshot once per
session): these tests pin that `render` carries no volatile worktree state and
never touches the engine or `dashboard/ledger_status`.
"""

import os
import sys
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PLUGIN = REPO / "hermes_plugin" / "riel"

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))

from hermes_plugin.riel import section  # noqa: E402


def fake_hermes_config(settings=None):
    """Install a fake `hermes_cli.config` returning *settings* for this plugin."""
    module = types.ModuleType("hermes_cli.config")
    payload = {"plugins": {"entries": {"riel": {"settings": settings or {}}}}}
    setattr(module, "load_config_readonly", lambda: payload)
    package = types.ModuleType("hermes_cli")
    setattr(package, "config", module)
    sys.modules["hermes_cli"] = package
    sys.modules["hermes_cli.config"] = module


class SectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(HERE.parent)
        fake_hermes_config({})

    def tearDown(self):
        for name in ("hermes_cli", "hermes_cli.config"):
            sys.modules.pop(name, None)

    def block(self, session_info=None):
        return section.render(session_info or {"cwd": self.tmp})

    # -- the index ---------------------------------------------------------

    def test_names_the_one_door_and_the_seven_tools(self):
        block = self.block()
        self.assertIn("riel_guide()", block)
        self.assertIn("everything Riel does is a tool", block)
        for tool in ("riel_guide", "riel_project", "riel_shape", "riel_run",
                     "riel_note", "riel_clean", "riel_check"):
            self.assertIn(tool, block, block)
        self.assertNotIn("riel_todo", block, "the run owns the checks now")
        self.assertNotIn("skill_view", block)
        self.assertNotIn("riel_plan", block, "the old plan tool is gone")
        self.assertNotIn("riel_seam", block, "the old seam tool is gone")
        self.assertNotIn("riel:", block)

    def test_the_run_verbs_travel_in_the_door_line(self):
        block = self.block()
        self.assertIn("new|validate|activate|rebase|status|list|slice", block)
        self.assertIn("riel_project (new|validate|status)", block)
        self.assertIn("riel_shape (new|validate)", block)

    def test_stays_within_the_section_budget(self):
        block = self.block()
        self.assertTrue(block)
        self.assertLessEqual(len(block), section.SECTION_MAX_CHARS)

    def test_the_note_yields_to_the_budget(self):
        """Nothing is cut mid-sentence: the operator's note is dropped whole."""
        original = section.SECTION_MAX_CHARS
        try:
            core = len(section.HEAD) + len(section.index_line()) + len(section._door_line()) + 4
            fake_hermes_config({"harness_note": "x" * 200})
            section.SECTION_MAX_CHARS = core + 160
            block = section.render({"cwd": self.tmp})
            self.assertTrue(block)
            self.assertLessEqual(len(block), section.SECTION_MAX_CHARS)
            self.assertNotIn("x" * 200, block)
            section.SECTION_MAX_CHARS = core + 1
            tight = section.render({"cwd": self.tmp})
            self.assertEqual(tight.splitlines()[0], section.HEAD)
            self.assertLessEqual(len(tight), section.SECTION_MAX_CHARS)
        finally:
            section.SECTION_MAX_CHARS = original

    def test_the_note_still_renders_under_a_generous_budget(self):
        fake_hermes_config({"harness_note": "your harness defers tools: use tool_search"})
        block = self.render()
        self.assertIn("your harness defers tools: use tool_search", block)
        self.assertLessEqual(len(block), section.SECTION_MAX_CHARS)

    def test_returns_empty_when_not_even_one_line_fits(self):
        original = section.SECTION_MAX_CHARS
        try:
            section.SECTION_MAX_CHARS = 60
            self.assertEqual(section.render({"cwd": self.tmp}), "")
        finally:
            section.SECTION_MAX_CHARS = original

    # -- the switches (fail-open) ------------------------------------------

    def test_context_switch_off_renders_nothing(self):
        fake_hermes_config({"context": False})
        self.assertEqual(section.render({"cwd": self.tmp}), "")

    def test_a_mis_typed_switch_fails_open(self):
        fake_hermes_config({"context": "false"})
        self.assertTrue(section.render({"cwd": self.tmp}))

    def test_an_unreadable_config_fails_open(self):
        sys.modules.pop("hermes_cli", None)
        sys.modules.pop("hermes_cli.config", None)
        self.assertTrue(section.render({"cwd": self.tmp}))

    # -- the operator's line -----------------------------------------------

    def test_harness_note_renders_last_when_set(self):
        fake_hermes_config({"harness_note": "your harness defers tools: use tool_search"})
        block = self.render()
        self.assertTrue(block.rstrip().endswith("your harness defers tools: use tool_search"))

    def test_harness_note_is_capped(self):
        fake_hermes_config({"harness_note": "x" * 5000})
        block = self.render()
        self.assertLessEqual(len(block), section.SECTION_MAX_CHARS)
        self.assertIn("x" * section.settings.NOTE_MAX_CHARS, block)

    def test_harness_note_of_the_wrong_type_is_ignored(self):
        fake_hermes_config({"harness_note": ["not", "a", "string"]})
        self.assertNotIn("not a string", self.render())

    def render(self):
        return section.render({"cwd": self.tmp})

    # -- static only: no volatile state, no engine call --------------------

    def test_render_has_no_volatile_state_line_or_ledger_api(self):
        self.assertFalse(hasattr(section, "state_line"))
        self.assertFalse(hasattr(section, "_ledger_status"))
        self.assertFalse(hasattr(section, "_read_runs"))
        for marker in ("Worktree state", "Goal:", "Next:", "STALE"):
            self.assertNotIn(marker, self.block())

    def test_render_ignores_session_info_and_never_calls_the_engine(self):
        calls = []
        original = section._load.session_cwd

        def boom(*args, **kwargs):
            calls.append((args, kwargs))
            raise AssertionError("render must not resolve or read worktree state")

        section._load.session_cwd = boom
        self.addCleanup(setattr, section._load, "session_cwd", original)
        block = section.render({"cwd": "/tmp/anywhere", "session_id": "s1"})
        self.assertTrue(block)
        self.assertEqual(calls, [])


class GuideWiringTest(unittest.TestCase):
    """The section reads the guide's own files — the index cannot drift from them."""

    def test_the_index_line_names_every_shipped_topic(self):
        line = section.index_line()
        topics = section.guide.topics()
        self.assertTrue(topics, "the package ships no guide topics")
        for topic in topics:
            self.assertIn(topic, line)
        self.assertIn('riel_guide(topic="', line)

    def test_section_module_does_not_import_ledger_status(self):
        source = (PLUGIN / "section.py").read_text(encoding="utf-8")
        self.assertNotIn("ledger_status", source)
        self.assertNotIn("importlib.util.spec_from_file_location", source.split("try:", 1)[-1])

    def test_no_hermes_import_at_module_level(self):
        for name in ("section.py", "settings.py"):
            with open(PLUGIN / name, encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith(("import ", "from ")):
                        self.assertNotIn("hermes", line.lower(), f"{name}: {line}")
                        self.assertNotIn("from tools.", line, f"{name}: {line}")


if __name__ == "__main__":
    unittest.main()
