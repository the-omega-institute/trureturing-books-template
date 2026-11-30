"""Behaviour at the native FILEMAP and release evidence boundaries."""
import json
import unittest
from unittest.mock import patch

from ci import harness_accept as accept, harness_check as check


class Tree:
    def __init__(self, rows, *files):
        self.data = {check.REGISTRY: {"schema_version": 2, "files": rows},
                     "template-manifest.json": {"files": {}}}
        self.files = {*self.data, *files}

    def json(self, path):
        return self.data[path]

    def read(self, path):
        return '[template]\nname="books"\nversion="1.0.0"\n[managed]\npaths=["tools/"]'


def row(path, target="test:tbook"):
    return {"path": path, "owner": "template", "cost": "unmeasured",
            "edges": [{"kind": "test-execution", "to": target}]}


class FilemapTests(unittest.TestCase):
    def test_changed_edges_and_deleted_files_reach_the_native_judge(self):
        old = Tree([row("old"), row("shared")])
        new = Tree([row("shared", "test:template-manifest")])
        with patch.object(check.subprocess, "run") as run:
            run.return_value.stdout = '{"selected_tests":["test:tbook","test:template-manifest"]}'
            result = check.selection(old, new, [check.REGISTRY, "old", "books/new/ch.md"], source_host=False)
        self.assertEqual(run.call_args.args[0], ["chrono-judge-filemap", "closure-v1"])
        query = json.loads(run.call_args.kwargs["input"])
        self.assertEqual({s["id"] for s in query["seeds"]}, {check.REGISTRY, "old", "shared", "books/new/ch.md"})
        self.assertIn({"from":"file:old","kind":"test-execution","to":"test:tbook"}, query["base"])
        self.assertIn({"from":"file:books/new/ch.md","kind":"test-execution","to":"test:tbook"}, query["candidate"])
        self.assertEqual(len(result["selected_tests"]), 2)

    def test_unknown_edges_and_new_unregistered_managed_files_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown.py"):
            check.registry(Tree([row("unknown.py", "test:missing")]), required=True)
        with self.assertRaisesRegex(ValueError, "tools/new.py"):
            check.selection(Tree([]), Tree([], "tools/new.py"), ["tools/new.py"], source_host=True)


class AcceptanceTests(unittest.TestCase):
    def test_wrong_installed_version_stops_before_release_lookup(self):
        with patch.object(accept, "file_at", return_value=b'[template]\nrepo="test/books"\nversion="1.0.0"'):
            with self.assertRaisesRegex(ValueError, "has template 1.0.0"):
                accept.verify_release("test/consumer", "a"*40, "v2.0.0")

    def test_covering_pages_requires_ancestry_and_preserves_landed_paths(self):
        landed, deployed = "a" * 40, "b" * 40
        with patch.object(accept.subprocess, "run") as run, patch.object(accept.subprocess, "check_output") as diff:
            run.return_value.returncode = 1
            with self.assertRaisesRegex(ValueError, "descendant"):
                accept.verify_covering_tree(landed, deployed)
            diff.assert_not_called()
            run.return_value.returncode = 0
            diff.side_effect = [b"old\0new\0", b"chapter\0", b"old\0new\0", b"old\0"]
            accept.verify_covering_tree(landed, deployed)
            with self.assertRaisesRegex(ValueError, "old"):
                accept.verify_covering_tree(landed, deployed)
            self.assertEqual(run.call_args.args[0], ["git", "merge-base", "--is-ancestor", landed, deployed])
            self.assertEqual(diff.call_args_list[0].args[0][-3:], [landed + "^1", landed, "--"])
            self.assertEqual(diff.call_args_list[1].args[0][-3:], [landed, deployed, "--"])
