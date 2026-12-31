"""`riel_guide` — the prose's only door (v6 envelope: markdown + bytes once).

What is pinned here is the shape of the door, not the prose itself: index by
default, outline with a topic, one section with section=, full body with
full=true, structured errors that name what exists, and no duplicate text.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PLUGIN = REPO / "hermes_plugin" / "riel"
GUIDE_DIR = PLUGIN / "guide"

sys.path.insert(0, str(REPO))

from hermes_plugin.riel import guide, schemas, tools  # noqa: E402

RUN, DELEGATE, TOOLS = "run", "delegate", "tools"


class GuideModuleTest(unittest.TestCase):
    """`guide.py` reads the shipped files — it invents nothing."""

    def test_entries_come_from_the_files(self):
        topics = guide.topics()
        files = sorted(f[:-3] for f in os.listdir(GUIDE_DIR) if f.endswith(".md"))
        self.assertEqual(sorted(topics), files)
        self.assertTrue(topics, "the package ships no prose")
        for topic, path, trigger in guide.entries():
            self.assertTrue(trigger, f"{topic} ships no trigger")
            self.assertTrue(os.path.isfile(path), path)

    def test_every_topic_has_a_version_and_no_skill_costume(self):
        for topic, path, _trigger in guide.entries():
            fields = guide._frontmatter(path)
            self.assertRegex(fields.get("version", ""), r"^\d+\.\d+\.\d+$", topic)
            self.assertNotIn("name", fields, f"{topic} still poses as a skill")
            self.assertNotIn("description", fields, topic)

    def test_read_answers_with_the_section_outline_by_default(self):
        outline, error = guide.read(RUN)
        self.assertIsNone(error)
        self.assertNotIn("topic: run", outline)
        self.assertIn("# run guide —", outline)
        self.assertEqual(len(guide.sections(outline)), 0,
                         "the outline has no ## headings of its own")
        body, _ = guide.read(RUN, full=True)
        self.assertIn("## ", body)

    def test_full_returns_the_body_without_frontmatter(self):
        body, error = guide.read(RUN, full=True)
        self.assertIsNone(error)
        self.assertNotIn("topic: run", body)
        self.assertIn("# run —", body)

    def test_the_outline_is_cheaper_than_the_body(self):
        outline, _ = guide.read(DELEGATE)
        body, _ = guide.read(DELEGATE, full=True)
        self.assertLess(len(outline), len(body))
        self.assertLess(len(outline) * 2, len(body))

    def test_read_slices_one_section(self):
        body, _ = guide.read(RUN, full=True)
        first = guide.headings(body)[0]
        chunk, error = guide.read(RUN, first)
        self.assertIsNone(error)
        self.assertLess(len(chunk), len(body))
        self.assertTrue(chunk.startswith("## "), chunk[:60])
        self.assertEqual(guide.headings(chunk), [first])

    def test_an_exact_heading_beats_a_substring(self):
        text = (
            "## Dispatch and evidence\nfirst\n\n"
            "## Step 6: Write the dispatch prompt\nsecond\n"
        )
        chunk = guide.slice_section(text, "Dispatch")
        self.assertTrue(chunk.startswith("## Dispatch and evidence"), chunk)
        chunk = guide.slice_section(text, "Write the dispatch")
        self.assertTrue(chunk.startswith("## Step 6"), chunk)

    def test_unknown_topic_errors_with_the_list(self):
        body, error = guide.read("nope")
        self.assertIsNone(body)
        self.assertIn("unknown topic", error["error"])
        self.assertEqual(sorted(error["topics"]), sorted(guide.topics()))

    def test_unknown_section_errors_with_the_headings(self):
        body, error = guide.read(RUN, "no such heading")
        self.assertIsNone(body)
        self.assertIn("no section matching", error["error"])
        self.assertTrue(error["sections"])

    def test_schema_assigns_a_topic_per_shipped_guide(self):
        schema = next(s for s in schemas.SCHEMAS if s["name"] == "riel_guide")
        described = schema["parameters"]["properties"]["topic"]["description"]
        for topic in guide.topics():
            self.assertIn(topic, described, f"the schema does not name the topic {topic}")


class GuideHandlerTest(unittest.TestCase):
    """The handler: v6 envelope, markdown once, bytes real, no engine call."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="riel-guide-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def payload(self, args):
        raw = tools.riel_guide({**args, "worktree": self.tmp})
        self.assertIsInstance(raw, str, "handlers must return a JSON string")
        return json.loads(raw)

    def test_no_topic_is_the_index(self):
        result = self.payload({})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["tool"], "riel_guide")
        self.assertIsNone(result["topic"])
        self.assertIsNone(result["section"])
        for topic in guide.topics():
            self.assertIn(f"- {topic} —", result["markdown"])
        self.assertEqual(result["bytes"], len(result["markdown"].encode("utf-8")))
        self.assertNotIn("stdout", result)
        self.assertNotIn("content", result)

    def test_a_topic_returns_the_section_outline(self):
        result = self.payload({"topic": RUN})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["topic"], RUN)
        self.assertIsNone(result["section"])
        self.assertIn("sections" if "sections" in result["markdown"] else "# run guide", result["markdown"])
        self.assertIn("full=true", result["markdown"])
        self.assertNotIn("content", result)
        self.assertNotIn("stdout", result)
        self.assertEqual(result["bytes"], len(result["markdown"].encode("utf-8")))

    def test_full_returns_the_whole_body(self):
        outline = self.payload({"topic": RUN})
        body = self.payload({"topic": RUN, "full": True})
        self.assertTrue(body["ok"], body)
        self.assertGreater(body["bytes"], outline["bytes"])
        self.assertIn("## ", body["markdown"])

    def test_a_section_returns_just_that_slice(self):
        full = self.payload({"topic": RUN, "full": True})
        first = guide.headings(full["markdown"])[0]
        slice_ = self.payload({"topic": RUN, "section": first})
        self.assertTrue(slice_["ok"], slice_)
        self.assertLess(slice_["bytes"], full["bytes"])
        self.assertEqual(slice_["section"], first)
        self.assertIn("## ", slice_["markdown"])
        self.assertNotIn("content", slice_)

    def test_unknown_topic_is_a_structured_error(self):
        result = self.payload({"topic": "no-such-topic"})
        self.assertFalse(result["ok"])
        self.assertIn("unknown topic", result["error"])
        self.assertTrue(result["topics"])
        self.assertIn("hint", result)
        for key in ("tool", "worktree", "ok", "error"):
            self.assertIn(key, result)

    def test_unknown_section_is_a_structured_error(self):
        result = self.payload({"topic": RUN, "section": "no such heading"})
        self.assertFalse(result["ok"])
        self.assertIn("no section matching", result["error"])
        self.assertTrue(result["sections"])

    def test_the_guide_needs_no_worktree_state(self):
        result = self.payload({"topic": TOOLS})
        self.assertTrue(result["ok"], result)
        result = self.payload({"topic": DELEGATE})
        self.assertEqual(result["bytes"], len(result["markdown"].encode("utf-8")))

    def test_unknown_parameter_is_refused_before_reading(self):
        result = self.payload({"topic": RUN, "bogus": 1})
        self.assertFalse(result["ok"])
        self.assertIn("unknown parameter 'bogus' for riel_guide", result["error"])
        self.assertIn("accepted", result["error"])


if __name__ == "__main__":
    unittest.main()
