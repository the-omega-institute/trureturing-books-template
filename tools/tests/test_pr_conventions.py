"""PR metadata checks cover forks, automation and adoption of existing PRs."""
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
from textwrap import dedent
import unittest

from ci import pr_conventions as policy


class PullRequestConventionsTests(unittest.TestCase):
    def test_draft_runs_have_independent_groups_and_ready_check_names(self):
        from test_verification import gha_value

        workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/pr-conventions.yml").read_text()
        group = re.search(r"^  group: (.+)$", workflow, re.M)[1]
        name = re.search(r"^    name: (.+)$", workflow, re.M)[1]

        def labels(draft, run_id):
            context = {"github.event.pull_request.draft": draft, "github.event.pull_request.number": 1,
                       "github.run_id": run_id}

            def evaluate(match):
                return str(gha_value(match[1], event="pull_request", ref="refs/pull/1/merge", context=context))

            return tuple(re.sub(r"\$\{\{(.*?)\}\}", evaluate, value) for value in (group, name))

        first = labels(True, 48248803605)
        second = labels(True, 48248820042)
        ready = labels(False, 48249504997)
        self.assertEqual(len({first[0], second[0], ready[0]}), 3)
        self.assertEqual(first[1], second[1])
        self.assertNotEqual(first[1], ready[1])
        self.assertEqual(ready, ("pr-conventions-1", "PR conventions"))
        self.assertEqual(labels(False, 48249504998), ready)

    def test_workflow_reads_current_target_even_when_the_pr_predates_adoption(self):
        path = Path(__file__).resolve().parents[2] / ".github/workflows/pr-conventions.yml"
        workflow = path.read_text()
        self.assertIn("\n  pull_request:\n", workflow)
        self.assertNotIn("pull_request_target:", workflow)
        self.assertIn("\npermissions:\n  contents: read\n", workflow)
        # An existing PR's base SHA can precede the checker. Follow the current
        # target branch, while keeping the untrusted head out of the checkout.
        self.assertIn("ref: ${{ github.event.pull_request.base.ref }}", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("sparse-checkout: tools/ci/pr_conventions.py", workflow)
        script = dedent(workflow.split("        run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            event = root / "event.json"
            checker = root / "tools/ci/pr_conventions.py"
            env = {**os.environ, "GITHUB_EVENT_PATH": str(event), "PR_CONVENTIONS_SINCE": ""}
            # A first adoption PR has no checker on its target branch yet. Later
            # PRs must run the current target's checker and reject invalid metadata.
            for installed, title, expected in ((False, "Historical title", 0),
                                               (True, "fix(ci): Adopt policy", 0),
                                               (True, "Invalid title", 1)):
                if installed:
                    checker.parent.mkdir(parents=True, exist_ok=True)
                    checker.write_text(Path(policy.__file__).read_text())
                event.write_text(json.dumps({"pull_request": self.pr(title=title)}))
                run = subprocess.run(["bash", "-e", "-c", script], cwd=root, env=env, capture_output=True, text=True)
                self.assertEqual(run.returncode, expected, run.stdout + run.stderr)

    def pr(self, title="fix(ch19): 修正证明范围", branch="fix/ch19-proof-scope", created="2026-11-17T00:00:00Z"):
        return {"title": title, "head": {"ref": branch}, "created_at": created}

    def test_regular_fork_and_automation_metadata(self):
        for title, branch in (
            ("docs: Clarify the source", "docs/123-source-location"),
            ("feat(export)!: 调整目录", "feat/export-layout"),
            ("chore(template): upstream 1.2.1 → 1.3.0 [conflicts]", "template-update/1.3.0"),
            ("chore(template): layer beta", "template-update/academic/v1.3.0-beta.1"),
            ("chore(trureturing): pin abcdef123456 [review statements]", "trureturing-bump/abcdef123456"),
        ):
            with self.subTest(branch=branch):
                pr = self.pr(title, branch)
                pr["head"]["repo"] = {"fork": True}
                self.assertEqual(policy.validate(pr), [])

    def test_dependabot_uses_its_own_branch_only_in_the_host_repository(self):
        pr = self.pr("ci(deps): bump the github-actions group", "dependabot/github_actions/github-actions-123")
        pr.update(user={"login": "dependabot[bot]"}, base={"repo": {"full_name": "org/books"}})
        pr["head"]["repo"] = {"full_name": "org/books"}
        self.assertEqual(policy.validate(pr), [])
        self.assertTrue(policy.validate({**pr, "title": "Bump actions"}))
        self.assertTrue(policy.validate({**pr, "user": {"login": "contributor"}}))
        pr["head"]["repo"] = {"full_name": "fork/books"}
        self.assertTrue(policy.validate(pr))

    def test_invalid_titles_and_branch_names(self):
        for title in ("Fix an error", "Fix: error", "fix: ", " fix: error", "fix: error ",
                      "fix: one\ntwo", "fix(Scope): error", "fix: " + "x" * 96):
            with self.subTest(title=title):
                self.assertTrue(policy.validate(self.pr(title=title)))
        for branch in ("main", "quick-fix", "fix/Some-topic", "fix/a--b", "fix/a/b", "fix/-a",
                       "template-update/anything", "template-update/layer/no-version", "trureturing-bump/abc"):
            with self.subTest(branch=branch):
                self.assertTrue(policy.validate(self.pr(branch=branch)))

    def test_existing_prs_are_exempt_only_before_the_configured_utc_cutoff(self):
        pr = self.pr("Historical title", "old-branch", "2026-11-16T15:59:59Z")
        self.assertEqual(policy.validate(pr, "2026-11-16T16:00:00Z"), [])
        self.assertEqual(len(policy.validate(pr)), 2)
        pr["created_at"] = "2026-11-16T16:00:00Z"
        self.assertEqual(len(policy.validate(pr, "2026-11-16T16:00:00Z")), 2)
        for cutoff in ("invalid", "2026-11-16T16:00:00", "2026-11-16T16:00:00+08:00"):
            with self.subTest(cutoff=cutoff), self.assertRaises(ValueError):
                policy.validate(pr, cutoff)

    def test_cli_rejects_missing_payload_and_keeps_untrusted_titles_out_of_annotations(self):
        script = Path(policy.__file__)
        with tempfile.TemporaryDirectory() as directory:
            event = Path(directory) / "event.json"
            for payload, expected in (({"pull_request": self.pr()}, 0), ({}, 1),
                                      ({"pull_request": self.pr("$(touch injected)\n::warning::untrusted")}, 1)):
                event.write_text(json.dumps(payload), encoding="utf-8")
                run = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                                     env={**os.environ, "GITHUB_EVENT_PATH": str(event), "PR_CONVENTIONS_SINCE": ""})
                self.assertEqual(run.returncode, expected, run.stdout + run.stderr)
                self.assertNotIn("::warning::untrusted", run.stdout)
