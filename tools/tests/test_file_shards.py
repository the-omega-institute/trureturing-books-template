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
