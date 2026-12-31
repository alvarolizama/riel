"""`riel_guide` — the prose's only door.

What is pinned here is the shape of the door, not the prose itself:

  * with no `topic` it lists the topics (the index the prompt section also uses);
  * with a `topic` it returns that guide's BODY, frontmatter stripped;
  * with `topic` + `section` it returns just that `## heading` — the slice;
  * a bad topic or section is a STRUCTURED error that says what does exist
    (`topic`/`topics`/`sections`/`hint`), never an exception and never a silence;
  * the schema's topic list cannot drift from the files shipped;
  * the tool obeys the same envelope as every other Riel tool.

Stdlib-only and Hermes-free: the handler module imports nothing from Hermes.
"""

import importlib.machinery
import importlib.util
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PLUGIN = os.path.join(REPO, "hermes_plugin", "riel")
GUIDE_DIR = os.path.join(PLUGIN, "guide")

# The topics the prose ships today (the v2 set: the run model replaced the
# ledger/contract pair).
RUN, DELEGATE, TOOLS = "run", "delegate", "tools"


def load_module(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    if spec is None:  # pragma: no cover - SourceFileLoader always yields a spec
        raise RuntimeError(f"could not build a module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class GuideModuleTest(unittest.TestCase):
    """`guide.py` reads the shipped files — it invents nothing."""

    @classmethod
    def setUpClass(cls):
        cls.guide = load_module("riel_plugin_guide_mod", os.path.join(PLUGIN, "guide.py"))
        cls.schemas = load_module("riel_plugin_schemas_guide", os.path.join(PLUGIN, "schemas.py"))

    def test_entries_come_from_the_files(self):
        topics = self.guide.topics()
        files = sorted(f[:-3] for f in os.listdir(GUIDE_DIR) if f.endswith(".md"))
        self.assertEqual(sorted(topics), files)
        self.assertTrue(topics, "the package ships no prose")
        for topic, path, trigger in self.guide.entries():
            self.assertTrue(trigger, f"{topic} ships no trigger")
            self.assertTrue(os.path.isfile(path), path)

    def test_every_topic_has_a_version_and_no_skill_costume(self):
        for topic, path, _trigger in self.guide.entries():
            fields = self.guide._frontmatter(path)
            self.assertRegex(fields.get("version", ""), r"^\d+\.\d+\.\d+$", topic)
            self.assertNotIn("name", fields, f"{topic} still poses as a skill")
            self.assertNotIn("description", fields, topic)

    def test_read_answers_with_the_section_outline_by_default(self):
        outline, error = self.guide.read(RUN)
        self.assertIsNone(error)
        self.assertNotIn("topic: run", outline)
        self.assertIn("# run guide —", outline)
        self.assertEqual(len(self.guide.sections(outline)), 0, "the outline has no ## headings of its own")
        self.assertIn("## State and Evidence", self.guide.read(RUN, full=True)[0])

    def test_full_returns_the_body_without_frontmatter(self):
        body, error = self.guide.read(RUN, full=True)
        self.assertIsNone(error)
        self.assertNotIn("topic: run", body)
        self.assertIn("# run —", body)

    def test_the_outline_is_much_cheaper_than_the_body(self):
        """The whole point of the default: a topic costs its outline, not 20 KB."""
        outline, _ = self.guide.read(DELEGATE)
        body, _ = self.guide.read(DELEGATE, full=True)
        self.assertLess(len(outline) * 3, len(body))

    def test_read_slices_one_section(self):
        body, _ = self.guide.read(RUN, full=True)
        chunk, error = self.guide.read(RUN, "State and Evidence")
        self.assertIsNone(error)
        self.assertLess(len(chunk), len(body))
        self.assertTrue(chunk.startswith("## "))
        self.assertEqual([line for line in chunk.splitlines() if line.startswith("## ")],
                         ["## State and Evidence"])

    def test_an_exact_heading_beats_a_substring(self):
        """`Dispatch` opens the Dispatch section, never 'Failure and revision'."""
        chunk, error = self.guide.read(DELEGATE, "Dispatch")
        self.assertIsNone(error)
        self.assertTrue(chunk.startswith("## Dispatch"), chunk.splitlines()[0])

    def test_unknown_topic_errors_with_the_list(self):
        body, error = self.guide.read("nope")
        self.assertIsNone(body)
        self.assertIn("unknown topic", error["error"])
        self.assertEqual(sorted(error["topics"]), sorted(self.guide.topics()))

    def test_unknown_section_errors_with_the_headings(self):
        body, error = self.guide.read(RUN, "no such heading")
        self.assertIsNone(body)
        self.assertIn("no section matching", error["error"])
        self.assertTrue(error["sections"])
        self.assertTrue(all(s for s in error["sections"]))

    def test_schema_assigns_a_topic_per_shipped_guide(self):
        schema = next(s for s in self.schemas.SCHEMAS if s["name"] == "riel_guide")
        described = schema["parameters"]["properties"]["topic"]["description"]
        for topic in self.guide.topics():
            self.assertIn(topic, described, f"the schema does not name the topic {topic}")


class GuideHandlerTest(unittest.TestCase):
    """The handler: the same envelope as every other tool, and no exception."""

    @classmethod
    def setUpClass(cls):
        cls.tools = load_module("riel_plugin_tools_guide", os.path.join(PLUGIN, "tools.py"))

    def payload(self, args):
        raw = self.tools.riel_guide(args)
        self.assertIsInstance(raw, str, "handlers must return a JSON string")
        return json.loads(raw)

    def test_no_topic_is_the_index(self):
        result = self.payload({})
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["exit_code"], 0)
        self.assertTrue(os.path.isdir(result["worktree"]), result["worktree"])
        for topic in result["topics"]:
            self.assertIn(f"- {topic} —", result["stdout"])
        self.assertTrue(result["bytes"])

    def test_a_topic_returns_the_section_outline(self):
        result = self.payload({"topic": RUN})
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["topic"], RUN)
        self.assertIn("sections", result["stdout"])
        self.assertIn('section="<name>"', result["stdout"])
        self.assertNotIn("content", result, "the text rides in stdout only, never duplicated")
        self.assertEqual(result["bytes"], len(result["stdout"]))

    def test_full_returns_the_whole_body(self):
        outline = self.payload({"topic": RUN})
        body = self.payload({"topic": RUN, "full": True})
        self.assertTrue(body["passed"], body)
        self.assertGreater(body["bytes"], outline["bytes"])
        self.assertIn("runs/<slug>.md", body["stdout"])

    def test_a_section_returns_just_that_slice(self):
        whole = self.payload({"topic": RUN, "full": True})
        slice_ = self.payload({"topic": RUN, "section": "Definition"})
        self.assertTrue(slice_["passed"], slice_)
        self.assertLess(slice_["bytes"], whole["bytes"])
        self.assertEqual(slice_["section"], "Definition")
        self.assertIn("## Definition", slice_["stdout"])
        self.assertNotIn("content", slice_)

    def test_unknown_topic_is_a_structured_error(self):
        result = self.payload({"topic": "no-such-topic"})
        self.assertFalse(result["passed"])
        self.assertEqual(result["exit_code"], 1)
        self.assertIn("unknown topic", result["error"])
        self.assertTrue(result["topics"])
        self.assertIn("hint", result)

    def test_unknown_section_is_a_structured_error(self):
        result = self.payload({"topic": RUN, "section": "no such heading"})
        self.assertFalse(result["passed"])
        self.assertIn("no section matching", result["error"])
        self.assertTrue(result["sections"])

    def test_the_guide_needs_no_worktree_state(self):
        """The prose ships with the package: a call outside any worktree works."""
        result = self.payload({"topic": TOOLS, "worktree": "/tmp"})
        self.assertTrue(result["passed"], result)

    def test_an_empty_worktree_with_no_repo_still_answers(self):
        """A bare `/tmp` has no `.riel/`: the guide does not care."""
        result = self.payload({"topic": DELEGATE, "worktree": "/tmp"})
        self.assertEqual(result["bytes"], len(result["stdout"]))
        self.assertIn("delegat", result["stdout"].lower())

    def test_no_topic_also_has_no_duplicate_content_key(self):
        result = self.payload({})
        self.assertNotIn("content", result)
        self.assertEqual(result["bytes"], len(result["stdout"]))


if __name__ == "__main__":
    unittest.main()
