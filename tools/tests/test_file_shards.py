import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ci import file_shards as shards


class StandaloneShardTests(unittest.TestCase):
    def setUp(self):
        self.identity = dict(base="b" * 40, candidate="c" * 40, repository="owner/library",
                             run="123", attempt="1")
        selected = dict(unit_tests=["one.Case"], browser_tests=["two.Browser"], suites=["a", "b"], layer_manifests=[])
        self.plan = shards.make_plan(selected, dict.fromkeys(shards.KINDS, 2), self.identity)
        self.reports = {job["id"]: dict(identity=self.identity.copy(), shard=job["id"], worker_attempt="1",
                                        results=[dict(item=i, exit_code=0) for i in job["items"]])
                        for job in self.plan["jobs"]}

    def test_checks_every_member_and_rejects_bad_receipts(self):
        shards.validate(self.plan, self.reports, "2")
        empty = dict(identity=self.identity, jobs=[], members=dict.fromkeys(shards.KINDS, []))
        shards.validate(empty, {}, "1")
        corruptions = [
            lambda reports: reports.pop("suites-2"),
            lambda reports: reports.update(extra=reports["suites-1"]),
            lambda reports: reports["suites-2"]["results"].append(dict(item="b", exit_code=0)),
            lambda reports: reports["suites-2"]["results"][0].update(item="a"),
            lambda reports: reports["suites-1"]["results"][0].update(exit_code=1),
            lambda reports: reports["suites-1"]["identity"].update(candidate="d" * 40),
            lambda reports: reports["suites-1"]["identity"].update(run="999"),
            lambda reports: reports["suites-1"].update(worker_attempt="3"),
        ]
        for mutate in corruptions:
            reports = copy.deepcopy(self.reports)
            mutate(reports)
            with self.assertRaises(ValueError):
                shards.validate(self.plan, reports, "2")

    def test_source_partition_rejects_duplicates(self):
        selected = dict(unit_tests=[], browser_tests=[], suites=["a", "a"], layer_manifests=[])
        with self.assertRaises(ValueError):
            shards.make_plan(selected, dict.fromkeys(shards.KINDS, 2), self.identity)

    def test_explicit_dispatch_candidate_and_parentless_native_inventory(self):
        expected = self.identity["base"], self.identity["candidate"]
        push = dict(before=expected[0], after=expected[1])
        self.assertEqual(shards.fixed_pair("push", push), expected)
        manual = dict(inputs=dict(base=expected[0], candidate=expected[1], initial="false"))
        self.assertEqual(shards.fixed_pair("workflow_dispatch", manual), expected)
        manual["inputs"]["initial"] = "true"
        with self.assertRaises(ValueError):
            shards.fixed_pair("workflow_dispatch", manual)
        manual["inputs"]["base"] = ""
        self.assertIsNone(shards.fixed_pair("workflow_dispatch", manual))
        self.assertIsNone(shards.fixed_pair("push", dict(push, created=True)))
        with self.assertRaises(ValueError):
            shards.fixed_pair("push", dict(push, before="moving-branch"))

    def test_selected_parents_expand_to_the_same_execution_parts_as_ci(self):
        selected = dict(unit_tests=[], browser_tests=[], suites=["split", "whole"], layer_manifests=[])
        execution = {"split": {"split#one": "v1", "split#two": "v1"}, "whole": {"whole": "v2"},
                     "unrelated": {"unrelated": "v3"}}
        with (patch.dict(os.environ, GITHUB_REPOSITORY="owner/library"),
              patch.object(shards.plan, "Tree") as tree,
              patch.object(shards.plan, "changed_paths", return_value=["change"]),
              patch.object(shards.plan, "impact", return_value=selected),
              patch.object(shards.plan, "execution_inventory", return_value=execution)):
            tree.return_value.toml.return_value = {}
            result = shards.produce(Path("."), ("b"*40, "c"*40), "123", "1")
        self.assertEqual(result["members"]["suites"], ["split#one", "split#two", "whole"])
        self.assertCountEqual([j["items"] for j in result["jobs"]], [["split#one"], ["split#two"], ["whole"]])

    def test_native_receipt_names_owner_inputs_and_run(self):
        base, candidate = self.identity["base"], self.identity["candidate"]
        with tempfile.TemporaryDirectory() as directory:
            event = Path(directory) / "event.json"
            event.write_text(json.dumps(dict(before=base, after=candidate)))
            env = dict(GITHUB_EVENT_NAME="push", GITHUB_EVENT_PATH=str(event),
                       GITHUB_WORKFLOW_REF=f"owner/library/{shards.PARENT}@refs/heads/main",
                       CHRONO_CHECK_SOURCE="ci", CHRONO_WORKFLOW_REVISION=candidate,
                       GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="2")
            with (patch.dict(os.environ, env), patch.object(shards.sys, "platform", "linux"),
                  patch.object(shards, "supported", return_value=True), patch("builtins.print") as emitted):
                self.assertTrue(shards.owns(Path(directory), base, "owner/library"))
                line = emitted.call_args.args[0]
                for expected in (base, candidate, shards.PARENT, "run 123", "attempt 2"):
                    self.assertIn(expected, line)
                self.assertFalse(shards.owns(Path(directory), base, "other/library"))

    def test_worker_executes_only_assigned_tests_and_records_results(self):
        env = dict(GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="2", GITHUB_REPOSITORY="owner/library")
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, env), patch.object(
                shards.plan, "git", return_value=(self.identity["candidate"]+"\n").encode()), patch.object(
                shards.testing, "run_tests") as run:
            root = Path(temp)
            shards.execute(root, self.plan, "browser_tests-1", root)
            run.assert_called_once_with(["two.Browser"], required=True)
            self.assertEqual(json.loads((root/"result.json").read_text())["worker_attempt"], "2")
            with patch.object(shards.plan, "git", return_value=b"other"), self.assertRaises(ValueError):
                shards.execute(root, self.plan, "browser_tests-1", root)
