"""The tool contract as the MODEL sees it: six schemas, closed roots, verbs.

A tool description is the routing signal: the first sentence has to name the
family (`Riel`) inside the deferred-catalog window. The schema properties are a
PROMPT PROMISE (Hermes refuses undeclared names before the handler for
`additionalProperties: false` schemas), so every handler's accepted key set is
asserted EQUAL to its schema properties.
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PLUGIN = REPO / "hermes_plugin" / "riel"

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))

from hermes_plugin.riel import schemas, tools  # noqa: E402

CATALOG_WINDOW = 60
DESC_MAX_CHARS = 1_200
SIX_TOOLS = (
    "riel_guide", "riel_project", "riel_shape", "riel_run", "riel_note",
    "riel_clean",
)


class SchemaContractTest(unittest.TestCase):
    def test_exactly_six_schemas_in_plugin_order(self):
        self.assertEqual(tuple(s["name"] for s in schemas.SCHEMAS), SIX_TOOLS)
        self.assertEqual(set(tools.HANDLERS), set(SIX_TOOLS))
        self.assertNotIn("riel_check", tools.HANDLERS)

    def test_every_description_names_riel_inside_the_catalog_window(self):
        for schema in schemas.SCHEMAS:
            head = schema["description"][:CATALOG_WINDOW].lower()
            self.assertIn("riel", head,
                          f"{schema['name']} hides its family from the catalog line")

    def test_every_description_opens_with_one_actionable_sentence(self):
        for schema in schemas.SCHEMAS:
            first = schema["description"].split(". ")[0]
            self.assertLessEqual(len(first), 220,
                                 f"{schema['name']}: first sentence runs long")

    def test_descriptions_stay_within_their_token_budget(self):
        for schema in schemas.SCHEMAS:
            self.assertLessEqual(len(schema["description"]), DESC_MAX_CHARS,
                                 schema["name"])

    def test_every_tool_declares_a_closed_object_schema(self):
        for schema in schemas.SCHEMAS:
            params = schema["parameters"]
            self.assertEqual(params["type"], "object", schema["name"])
            self.assertIs(params.get("additionalProperties"), False, schema["name"])

    def test_every_tool_declares_a_worktree_uniformly(self):
        for schema in schemas.SCHEMAS:
            self.assertIn("worktree", schema["parameters"]["properties"], schema["name"])
            self.assertNotIn("worktree", schema["parameters"].get("required", []),
                             schema["name"])

    def test_schema_properties_match_handler_accepted_keys_exactly(self):
        for schema in schemas.SCHEMAS:
            name = schema["name"]
            props = set(schema["parameters"]["properties"])
            self.assertEqual(props, set(tools.ACCEPTED[name]),
                             f"{name}: schema properties drift from handler args")
            self.assertEqual(props, set(tools.ACCEPTED[name]))

    def test_no_tool_takes_argv(self):
        for schema in schemas.SCHEMAS:
            props = schema["parameters"]["properties"]
            for banned in ("args", "argv", "flags", "command_b64"):
                self.assertNotIn(banned, props,
                                 f"{schema['name']} smuggles a command line ({banned})")

    def test_spec_stays_an_open_object(self):
        for name in ("riel_project", "riel_shape", "riel_run"):
            props = next(s for s in schemas.SCHEMAS if s["name"] == name)[
                "parameters"]["properties"]
            self.assertEqual(props["spec"]["type"], "object", name)
            self.assertIsNot(props["spec"].get("additionalProperties"), False, name)


class VerbAndKeySurfaceTest(unittest.TestCase):
    def schema(self, name):
        return next(s for s in schemas.SCHEMAS if s["name"] == name)

    def test_project_declares_and_refuses_its_verbs(self):
        props = self.schema("riel_project")["parameters"]["properties"]
        for verb in tools.PROJECT_VERBS:
            self.assertIn(verb, props["verb"]["description"])
        self.assertEqual(set(props["verb"]["enum"]), set(tools.PROJECT_VERBS))
        payload = tools.riel_project({"verb": "activate", "worktree": "/tmp"})
        data = __import__("json").loads(payload)
        self.assertFalse(data["ok"])
        self.assertIn("unsupported verb", data["error"])
        self.assertEqual(data["allowed"], list(tools.PROJECT_VERBS))

    def test_run_declares_and_refuses_its_twelve_verbs(self):
        props = self.schema("riel_run")["parameters"]["properties"]
        for verb in tools.RUN_VERBS:
            self.assertIn(verb, props["verb"]["description"])
        self.assertEqual(set(props["verb"]["enum"]), set(tools.RUN_VERBS))
        self.assertEqual(len(tools.RUN_VERBS), 12)
        for gone in ("new", "rebase", "check"):
            self.assertNotIn(gone, tools.RUN_VERBS)
        payload = __import__("json").loads(tools.riel_run(
            {"verb": "rebase", "worktree": "/tmp"}))
        self.assertIn("unsupported verb", payload["error"])
        self.assertEqual(payload["allowed"], list(tools.RUN_VERBS))

    def test_shape_declares_and_refuses_its_verbs(self):
        props = self.schema("riel_shape")["parameters"]["properties"]
        for verb in tools.SHAPE_VERBS:
            self.assertIn(verb, props["verb"]["description"])
        self.assertEqual(set(props["verb"]["enum"]), set(tools.SHAPE_VERBS))
        payload = __import__("json").loads(tools.riel_shape(
            {"verb": "new", "worktree": "/tmp"}))
        self.assertIn("unsupported verb", payload["error"])
        self.assertEqual(payload["allowed"], list(tools.SHAPE_VERBS))

    def test_clean_takes_force_and_never_scope_or_archive(self):
        props = self.schema("riel_clean")["parameters"]["properties"]
        self.assertIn("force", props)
        self.assertEqual(props["force"]["type"], "boolean")
        for gone in ("scope", "file", "archive"):
            self.assertNotIn(gone, props)
        self.assertIn("archives by default", self.schema("riel_clean")["description"])

    def test_note_schema_covers_the_v6_contract(self):
        note = self.schema("riel_note")
        props = note["parameters"]["properties"]
        for name in ("run", "slug", "gates", "command", "covering", "claims",
                     "partial", "timeout", "text", "decision", "open",
                     "settled_by", "close", "answer", "evidence", "worktree"):
            self.assertIn(name, props, name)
        self.assertEqual(props["gates"]["type"], "array")
        self.assertEqual(props["claims"]["type"], "array")
        self.assertEqual(props["timeout"]["type"], "integer")
        self.assertEqual(props["partial"]["type"], "boolean")
        self.assertNotIn("exit_code", props,
                         "the engine records the exit code; the model never passes one")
        text = note["description"]
        for phrase in ("proves", "passed", "Omit command for gates with a frozen cmd",
                       "ok", "gate_timeout", "close accepts"):
            self.assertIn(phrase, text, phrase)

    def test_guide_description_names_every_shipped_topic(self):
        described = self.schema("riel_guide")["parameters"]["properties"]["topic"]["description"]
        guide = __import__("hermes_plugin.riel.guide", fromlist=["topics"])
        for topic in guide.topics():
            self.assertIn(topic, described, topic)

    def test_run_and_note_descriptions_mention_v6_semantics(self):
        run = self.schema("riel_run")["description"]
        self.assertIn("reopened_gates", run)
        self.assertIn("Evidence is valid by gate command", run)
        self.assertNotIn("rebase", run.lower())
        self.assertNotIn("new", run.lower().split())
        self.assertNotIn("RUTA.md", run)
        note = self.schema("riel_note")["description"]
        self.assertIn("proves", note)
        self.assertIn("one kind", note)


if __name__ == "__main__":
    unittest.main()
