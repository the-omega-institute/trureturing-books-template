"""Exact-head export trust boundaries; all external commands and APIs are mocked."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ci import book_exports as exports
from ci import testing
from tbook import template

ROOT = Path(__file__).resolve().parents[2]
SHA = "a" * 40
BASE = "b" * 40
WORKFLOW_COMMIT = "c" * 40
WORKFLOW_TREE = "d" * 40
RUNTIME_KEYS = ("ACTIONS_RUNTIME_TOKEN", "ACTIONS_CACHE_URL", "ACTIONS_RESULTS_URL", "ACTIONS_RUNTIME_URL",
                "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_URL")


class ExportFixture:
    """Distinct source/data identities, with mocks only at the command boundary."""
    def __init__(self, parent, *, materialized=True):
        parent = Path(parent).resolve()
        self.root, self.out = parent / "trusted", parent / "report"
        self.candidate = self.out.with_name(self.out.name + "-candidate")
        self.root.mkdir()
        self.out.mkdir()
        if materialized:
            self.candidate.mkdir()
        self.request = {"head": SHA, "tree": BASE, "workflow_commit": WORKFLOW_COMMIT,
                        "workflow_tree": WORKFLOW_TREE, "operations": [], "outputs": [], "epubcheck": [],
                        "status": "MATERIALIZED_NOT_BUILT" if materialized else "VALIDATED_NOT_BUILT",
                        "books": [{"slug": "a", "version": "1", "languages": ["en"], "pdf": ["screen"]}]}
        self.git_calls, self.commands, self.identities, self.tracked = [], [], {}, {}
        self.after_command = lambda argv: None
        self.seed_candidate = lambda path: None
        self.fail_command = None

    def run(self, argv, **kwargs):
        if argv[0] == "git":
            self.git_calls.append(argv)
            location = Path(argv[2])
            if "worktree" in argv and "add" in argv:
                self.candidate.mkdir()
                self.seed_candidate(self.candidate)
                value = b""
            elif "ls-files" in argv:
                value = self.tracked.get((location, argv[-1]), b"")
            elif "status" in argv:
                value = self.identities.get((location, "status"), b"")
            elif "rev-parse" in argv:
                key = argv[-1]
                is_workflow_source = location == self.root
                default = (WORKFLOW_COMMIT if is_workflow_source else SHA) if key == "HEAD" else (WORKFLOW_TREE if is_workflow_source else BASE)
                value = (self.identities.get((location, key), default) + "\n").encode()
            else:
                raise AssertionError(f"unexpected mocked Git command: {argv}")
            return subprocess.CompletedProcess(argv, 0, value, b"")
        self.commands.append((argv, {**kwargs, "env": kwargs["env"].copy()}))
        kwargs["stdout"].write(json.dumps({"commit": SHA}).encode() if "resolve-lock" in argv else b"tool output\n")
        self.after_command(argv)
        return subprocess.CompletedProcess(argv, 1 if self.fail_command in argv else 0)

    def outputs(self):
        for name in exports.expected_outputs(self.request["books"]):
            path = self.candidate / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"an output")

    def dependencies(self, *, fonts=False):
        path = self.root / "node_modules/katex/package.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"trusted node dependency")
        if fonts:
            font = self.root / ".cache/fonts/fixture/font.ttf"
            font.parent.mkdir(parents=True)
            font.write_bytes(b"trusted font dependency")


class ExportRequestTests(unittest.TestCase):
    def test_books_are_bounded_distinct_names_not_shell_arguments(self):
        self.assertEqual(exports.parse_books('["alpha","beta"]'), ["alpha", "beta"])
        for value in ('[]', '["a","a"]', '["a","b","c"]', '["../a"]', '["--all"]', '{}'):
            with self.subTest(value=value), self.assertRaises(exports.ExportError):
                exports.parse_books(value)

    def test_only_open_same_repository_default_branch_pr_at_exact_head(self):
        repo = {"full_name": "owner/books", "default_branch": "main"}
        pr = {"number": 7, "state": "open", "head": {"sha": SHA, "repo": repo},
              "base": {"ref": "main", "sha": BASE, "repo": repo}, "changed_files": 1}
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main",
               "GITHUB_REPOSITORY": "owner/books", "GITHUB_SHA": BASE,
               "GITHUB_WORKFLOW_REF": "owner/books/.github/workflows/book-exports.yml@refs/heads/main"}
        exports.validate_request(env, repo, pr, SHA, 7)
        mutations = [("state", "closed"), ("head", {"sha": "c" * 40, "repo": repo}),
                     ("head", {"sha": SHA, "repo": {"full_name": "fork/books"}}),
                     ("base", {"sha": BASE, "ref": "other", "repo": repo}),
                     ("changed_files", 3001)]
        for key, value in mutations:
            with self.subTest(key=key), self.assertRaises(exports.ExportError):
                exports.validate_request(env, repo, {**pr, key: value}, SHA, 7)
        with self.assertRaises(exports.ExportError):
            exports.validate_request({**env, "GITHUB_REF": "refs/heads/feature"}, repo, pr, SHA, 7)
        with self.assertRaises(exports.ExportError):
            exports.validate_request({**env, "GITHUB_WORKFLOW_REF":
                                      "owner/books/.github/workflows/ci.yml@refs/heads/main"}, repo, pr, SHA, 7)
        with self.assertRaises(exports.ExportError):
            exports.validate_request(env, repo, pr, "a" * 39, 7)
        for public_sha in ("a" * 39, "A" * 40, "not-a-commit", ""):
            with self.subTest(public_sha=public_sha), self.assertRaises(exports.ExportError):
                exports.validate_request({**env, "GITHUB_SHA": public_sha}, repo, pr, SHA, 7)

    def test_api_paginates_to_end_and_reconciles_count(self):
        first = [{"filename": f"books/a/en/{i}.md"} for i in range(100)]
        with patch.object(exports, "api", side_effect=[first, [{"filename": "last"}]]) as api:
            self.assertEqual(len(exports.api_files("owner/books", 7, 101)), 101)
            self.assertIn("page=2", api.call_args.args[0])
        with patch.object(exports, "api", return_value=[]), self.assertRaises(exports.ExportError):
            exports.api_files("owner/books", 7, 1)
        with patch.object(exports, "api", return_value=[{"filename": "x"}] * 2), self.assertRaises(exports.ExportError):
            exports.api_files("owner/books", 7, 2)


class ExportDiffTests(unittest.TestCase):
    def change(self, path="books/a/en/ch03.md", **changes):
        return {"path": path, "old_mode": "100644", "new_mode": "100644",
                "old_oid": BASE, "new_oid": SHA, "status": "M", **changes}

    def test_raw_git_parser_keeps_modes_types_and_nul_paths(self):
        raw = f":100644 120000 {BASE} {SHA} M\0books/a/en/x.md\0".encode()
        self.assertEqual(exports.parse_raw(raw)[0]["new_mode"], "120000")
        with self.assertRaises(exports.ExportError):
            exports.parse_raw(raw[:-1])

    def test_prose_and_existing_lock_only(self):
        read = lambda oid: "A new paragraph.\n"
        exports.validate_diff([self.change(), self.change("trureturing.lock.json")], {"a": ["en", "zh"]}, read)
        for change in (self.change("tools/x.py"), self.change("books/a/book.toml"),
                       self.change("books/b/en/x.md"), self.change("books/a/en/../x.md"),
                       self.change("books/a/en/x.md", new_mode="120000"),
                       self.change(status="D", new_mode="000000"),
                       self.change(status="R100"), self.change("trureturing.lock.json", status="A", old_mode="000000")):
            with self.subTest(change=change), self.assertRaises(exports.ExportError):
                exports.validate_diff([change], {"a": ["en", "zh"]}, read)

    def test_control_characters_in_paths_are_rejected(self):
        with self.assertRaises(exports.ExportError):
            exports.validate_diff([self.change("books/a/en/a\nname.md")], {"a": ["en"]}, lambda oid: "text")

    def test_media_uses_canonical_parser_and_preserves_sequence_and_attributes(self):
        before = '::: {.viz src="orbit"}\n::: \n'
        after = 'A paragraph.\n\n' + before
        exports.validate_diff([self.change()], {"a": ["en"]}, lambda oid: before if oid == BASE else after)
        for text in ('::: {.film src="orbit"}\n::: \n', '::: {.viz src="other"}\n::: \n',
                     '::: {.viz src="orbit" poster="new.png"}\n::: \n'):
            with self.subTest(text=text), self.assertRaises(exports.ExportError):
                exports.validate_diff([self.change()], {"a": ["en"]}, lambda oid: before if oid == BASE else text)
        self.assertEqual(exports.media_references('```md\n' + before + '```\n'), [])

    def test_api_and_git_agree_on_every_file_status_and_blob(self):
        change = self.change()
        rows = [{"filename": change["path"], "status": "modified", "sha": SHA}]
        exports.reconcile_files([change], rows)
        for bad in ([], [{**rows[0], "sha": BASE}], [{**rows[0], "status": "renamed"}],
                    [{**rows[0], "previous_filename": "old.md"}]):
            with self.subTest(bad=bad), self.assertRaises(exports.ExportError):
                exports.reconcile_files([change], bad)

    def test_git_commands_disable_external_diff_and_never_use_shell(self):
        with patch.object(exports.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"", b"")) as run:
            exports.git(Path("repo"), "diff", "--raw", "--no-ext-diff", "--no-textconv", BASE, SHA)
            self.assertNotIn("shell", run.call_args.kwargs)
            self.assertIsInstance(run.call_args.args[0], list)


class ExportArtifactTests(unittest.TestCase):
    def test_build_executes_absolute_trusted_bootstrap_with_candidate_as_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "trusted"
            out = Path(temp) / "report"
            candidate = out.with_name(out.name + "-candidate")
            for directory in (root, out, candidate):
                directory.mkdir()
            request = {"head": SHA, "tree": BASE, "workflow_commit": SHA, "workflow_tree": BASE,
                       "operations": [], "books": [{"slug": "a", "languages": ["en", "zh"]}]}
            calls = []
            def run(argv, **kwargs):
                if argv[0] == "git":
                    value = "" if "status" in argv else ((SHA if argv[-1] == "HEAD" else BASE) + "\n")
                    return subprocess.CompletedProcess(argv, 0, value.encode(), b"")
                calls.append((argv, kwargs["cwd"], kwargs["env"].copy()))
                if "resolve-lock" in argv:
                    kwargs["stdout"].write(json.dumps({"commit": SHA}).encode())
                return subprocess.CompletedProcess(argv, 0)
            with patch.object(exports.subprocess, "run", side_effect=run), patch.dict(exports.os.environ):
                exports.build(root, out, request)
            self.assertEqual(calls[0][0][0], str(root / "tbook"))
            for argv, cwd, env in calls:
                self.assertEqual(cwd, candidate)
                self.assertEqual(env["TBOOK_ROOT"], str(candidate))
                if "stills.py" in " ".join(argv):
                    self.assertEqual(argv[1], str(root / "tools/ci/stills.py"))

    def test_collect_binds_all_output_bytes_and_actual_epubcheck_and_tools(self):
        from tbook import pandoc
        with tempfile.TemporaryDirectory() as temp:
            fixture = ExportFixture(temp)
            request = fixture.request
            request["status"] = "BUILT_PENDING_OUTPUT_VALIDATION"
            fixture.outputs()
            with patch.object(exports.subprocess, "run", side_effect=fixture.run), \
                    patch.dict(exports.os.environ), \
                    patch.object(pandoc, "check_epub", return_value=pandoc.EpubReport(True, [], ["warning kept"])) as check:
                exports.collect(fixture.root, fixture.out, request)
            self.assertEqual(request["status"], "PASSED_MANUAL_EXPORTS_ONLY")
            self.assertEqual(len(request["outputs"]), 3)
            self.assertTrue(all(len(item["sha256"]) == 64 for item in request["outputs"]))
            self.assertEqual(request["epubcheck"][0]["warnings"], ["warning kept"])
            self.assertEqual(check.call_count, 1)
            self.assertTrue({"node", "mdbook", "java", "pandoc"} <= set(request["tools"]))

    def test_failed_command_start_is_preserved_without_inventing_an_exit_code(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            request = {"operations": []}
            with patch.object(exports.subprocess, "run", side_effect=FileNotFoundError("missing executable")), \
                    self.assertRaises(exports.ExportError):
                exports.run_logged(root, root, request, ["missing", "--version"], {})
            self.assertIsNone(request["operations"][0]["exit_code"])
            self.assertIn("launch_error", request["operations"][0])

    def test_build_uses_one_snapshot_and_only_bounded_canonical_targets(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = ExportFixture(temp)
            request = fixture.request
            request["books"][0]["languages"] = ["en", "zh"]
            with patch.object(exports.subprocess, "run", side_effect=fixture.run), patch.dict(exports.os.environ):
                exports.build(fixture.root, fixture.out, request)
            commands = [op["argv"] for op in request["operations"]]
            self.assertEqual(commands[-1], [str(fixture.root / "tbook"), "build", "html", "pdf", "epub", "--book", "a",
                                             "--lang", "en", "--lang", "zh"])
            for _, call in fixture.commands[1:]:
                self.assertEqual(call["env"]["TBOOK_LOCK_SNAPSHOT"], str(fixture.out / "resolved-lock.json"))
            self.assertFalse({"all", "site", "films", "slides"}.intersection(sum(commands, [])))
            self.assertEqual(request["resolved_lock"]["commit"], SHA)

    def test_lock_snapshot_contains_stdout_only_while_stderr_is_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            request = {"operations": []}
            def run(argv, **kwargs):
                kwargs["stdout"].write(b'{"commit":"' + SHA.encode() + b'"}\n')
                kwargs["stderr"].write(b"lock diagnostic\n")
                return subprocess.CompletedProcess(argv, 0)
            with patch.object(exports.subprocess, "run", side_effect=run):
                exports.run_logged(root, root, request, ["./tbook", "resolve-lock", "--branch-only"], {},
                                   stdout_path=root / "resolved-lock.json")
            self.assertEqual(json.loads((root / "resolved-lock.json").read_text())["commit"], SHA)
            self.assertIn("lock diagnostic", next(root.glob("*.log")).read_text())

    def test_skipped_or_invalid_epubcheck_cannot_pass(self):
        exports.require_epub(SimpleNamespace(valid=True, skipped="", errors=[], warnings=["preserved"]))
        for report in (SimpleNamespace(valid=True, skipped="no java", errors=[]),
                       SimpleNamespace(valid=False, skipped="", errors=[]),
                       SimpleNamespace(valid=True, skipped="", errors=["bad"])):
            with self.assertRaises(exports.ExportError):
                exports.require_epub(report)

    def test_expected_outputs_cover_every_language_and_enabled_pdf_variant(self):
        spec = [{"slug": "a", "version": "1", "languages": ["en", "zh"],
                 "pdf": ["screen", "print", "academic"]}]
        expected = exports.expected_outputs(spec)
        self.assertEqual(len(expected), 10)
        self.assertEqual(sum(p.endswith(".pdf") for p in expected), 6)
        self.assertEqual(sum(p.endswith(".epub") for p in expected), 2)
        self.assertIn("build/html/a/zh/index.html", expected)


class ExportTrustBoundaryTests(unittest.TestCase):
    def test_dependency_supply_preserves_relative_symlink_layout(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = ExportFixture(temp)
            fixture.dependencies()
            package = fixture.root / "node_modules/pkg/cli.js"
            package.parent.mkdir()
            package.write_text("require('./relative-module');\n", encoding="utf-8")
            link = fixture.root / "node_modules/.bin/command"
            link.parent.mkdir()
            try:
                link.symlink_to(Path("..") / "pkg" / "cli.js")
            except OSError:
                # Windows without symlink privilege: still require the copy
                # contract; Linux/privileged hosts exercise the real link above.
                with patch.object(exports.subprocess, "run", side_effect=fixture.run), \
                        patch.object(exports.shutil, "copytree", wraps=exports.shutil.copytree) as copy:
                    exports.supply_dependencies(fixture.root, fixture.candidate)
                call = next(call for call in copy.call_args_list
                            if call.args[0] == fixture.root / "node_modules")
                self.assertTrue(call.kwargs.get("symlinks", False))
                return
            with patch.object(exports.subprocess, "run", side_effect=fixture.run):
                exports.supply_dependencies(fixture.root, fixture.candidate)
            copied = fixture.candidate / "node_modules/.bin/command"
            self.assertTrue(copied.is_symlink())
            self.assertEqual(copied.readlink().as_posix(), "../pkg/cli.js")
            self.assertEqual(copied.read_bytes(), package.read_bytes())

    def test_materialize_detaches_exact_head_in_fresh_sibling_and_copies_only_dependencies(self):
        for fonts in (False, True):
            with self.subTest(fonts=fonts), tempfile.TemporaryDirectory() as temp:
                fixture = ExportFixture(temp, materialized=False)
                fixture.dependencies(fonts=fonts)
                with patch.object(exports.subprocess, "run", side_effect=fixture.run):
                    exports.materialize(fixture.root, fixture.out, fixture.request)
                worktree = next(call for call in fixture.git_calls if "worktree" in call)
                self.assertEqual(worktree[-5:], ["worktree", "add", "--detach", str(fixture.candidate), SHA])
                self.assertIn("core.hooksPath=/dev/null", worktree)
                self.assertFalse(fixture.candidate.is_relative_to(fixture.out))
                self.assertEqual(fixture.request["status"], "MATERIALIZED_NOT_BUILT")
                expected = ["node_modules", ".cache/fonts"] if fonts else ["node_modules"]
                self.assertEqual(fixture.request["supplied_dependencies"], expected)
                copied = fixture.candidate / "node_modules/katex/package.json"
                self.assertEqual(copied.read_bytes(), b"trusted node dependency")
                copied.write_bytes(b"candidate-local change")
                self.assertEqual((fixture.root / "node_modules/katex/package.json").read_bytes(), b"trusted node dependency")
                if fonts:
                    self.assertEqual((fixture.candidate / ".cache/fonts/fixture/font.ttf").read_bytes(),
                                     b"trusted font dependency")
                self.assertFalse(fixture.commands)

    def test_materialize_rejects_existing_candidate_missing_dependency_and_tracked_collisions(self):
        cases = ("existing-candidate", "missing-node", "trusted-tracked-node", "candidate-tracked-font", "existing-node")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temp:
                fixture = ExportFixture(temp, materialized=case == "existing-candidate")
                fixture.request["status"] = "VALIDATED_NOT_BUILT"
                if case != "missing-node":
                    fixture.dependencies()
                if case == "trusted-tracked-node":
                    fixture.tracked[(fixture.root, "node_modules")] = b"node_modules/tracked.js\0"
                if case == "candidate-tracked-font":
                    fixture.tracked[(fixture.candidate, ".cache/fonts")] = b".cache/fonts/tracked.ttf\0"
                if case == "existing-node":
                    fixture.seed_candidate = lambda path: (path / "node_modules").mkdir()
                with patch.object(exports.subprocess, "run", side_effect=fixture.run), \
                        self.assertRaises(exports.ExportError):
                    exports.materialize(fixture.root, fixture.out, fixture.request)
                self.assertFalse(fixture.commands)
                self.assertNotEqual(fixture.request["status"], "MATERIALIZED_NOT_BUILT")

    def test_candidate_must_be_outside_trusted_and_report_directories(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = ExportFixture(temp, materialized=False)
            with patch.object(exports.subprocess, "run", side_effect=fixture.run), \
                    self.assertRaisesRegex(exports.ExportError, "outside"):
                exports.materialize(fixture.root, fixture.root / "report", fixture.request)
            self.assertFalse(any("worktree" in call for call in fixture.git_calls))

    def test_build_rejects_each_source_identity_or_cleanliness_mismatch_before_commands(self):
        for side in ("trusted", "candidate"):
            for coordinate in ("HEAD", "HEAD^{tree}", "status"):
                with self.subTest(side=side, coordinate=coordinate), tempfile.TemporaryDirectory() as temp:
                    fixture = ExportFixture(temp)
                    path = fixture.root if side == "trusted" else fixture.candidate
                    fixture.identities[(path, coordinate)] = b" M tracked.py\0" if coordinate == "status" else "e" * 40
                    with patch.object(exports.subprocess, "run", side_effect=fixture.run), \
                            patch.dict(exports.os.environ), self.assertRaises(exports.ExportError):
                        exports.build(fixture.root, fixture.out, fixture.request)
                    self.assertFalse(fixture.commands)

    def test_build_detects_tracked_changes_after_commands_and_preserves_manifest(self):
        for side in ("trusted", "candidate"):
            with self.subTest(side=side), tempfile.TemporaryDirectory() as temp:
                fixture = ExportFixture(temp)
                path = fixture.root if side == "trusted" else fixture.candidate
                def mutate(argv):
                    if "build" in argv:
                        fixture.identities[(path, "status")] = b" M tracked.py\0"
                fixture.after_command = mutate
                with patch.object(exports.subprocess, "run", side_effect=fixture.run), \
                        patch.dict(exports.os.environ), self.assertRaisesRegex(exports.ExportError, "tracked source changed"):
                    exports.build(fixture.root, fixture.out, fixture.request)
                saved = json.loads((fixture.out / "manifest.json").read_text())
                self.assertEqual(len(saved["operations"]), 4)

    def test_build_strips_all_runtime_capabilities_but_keeps_readonly_repository_tokens(self):
        fake_env = {**{key: "test-capability" for key in RUNTIME_KEYS},
                    "GH_TOKEN": "test-readonly-gh", "GITHUB_TOKEN": "test-readonly-github"}
        with tempfile.TemporaryDirectory() as temp:
            fixture = ExportFixture(temp)
            with patch.object(exports.subprocess, "run", side_effect=fixture.run), patch.dict(exports.os.environ, fake_env):
                exports.build(fixture.root, fixture.out, fixture.request)
                self.assertTrue(all(key not in exports.os.environ for key in RUNTIME_KEYS))
            for argv, call in fixture.commands:
                env = call["env"]
                self.assertTrue(all(key not in env for key in RUNTIME_KEYS))
                self.assertEqual(env["GH_TOKEN"], "test-readonly-gh")
                self.assertEqual(env["GITHUB_TOKEN"], "test-readonly-github")
                self.assertEqual(env["TBOOK_ROOT"], str(fixture.candidate))
                self.assertEqual(env["TBOOK_PYTHON"], sys.executable)
                self.assertEqual(env["PYTHONPATH"], str(fixture.root / "tools"))
                self.assertEqual(call["cwd"], fixture.candidate)

    def test_failed_build_command_keeps_real_exit_and_stops_remaining_targets(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = ExportFixture(temp)
            fixture.fail_command = "check"
            with patch.object(exports.subprocess, "run", side_effect=fixture.run), \
                    patch.dict(exports.os.environ), self.assertRaisesRegex(exports.ExportError, "command failed \\(1\\)"):
                exports.build(fixture.root, fixture.out, fixture.request)
            saved = json.loads((fixture.out / "manifest.json").read_text())
            self.assertEqual([op["exit_code"] for op in saved["operations"]], [0, 1])
            self.assertFalse(any("build" in argv or "--ensure-books" in argv for argv, _ in fixture.commands))
            self.assertTrue((fixture.out / saved["operations"][-1]["log"]).is_file())

    def test_collect_strips_direct_epubcheck_environment_and_reads_only_candidate_outputs(self):
        from tbook import pandoc
        fake_env = {**{key: "test-capability" for key in RUNTIME_KEYS}, "GH_TOKEN": "test-readonly-gh"}
        with tempfile.TemporaryDirectory() as temp:
            fixture = ExportFixture(temp)
            fixture.outputs()
            fixture.request["status"] = "BUILT_PENDING_OUTPUT_VALIDATION"
            def check_epub(path):
                self.assertEqual(path.parent.parent.parent, fixture.candidate / "build")
                self.assertTrue(path.is_relative_to(fixture.candidate))
                self.assertEqual(exports.os.environ["TBOOK_ROOT"], str(fixture.candidate))
                self.assertTrue(all(key not in exports.os.environ for key in RUNTIME_KEYS))
                self.assertEqual(exports.os.environ["GH_TOKEN"], "test-readonly-gh")
                return pandoc.EpubReport(True, [], [])
            with patch.object(exports.subprocess, "run", side_effect=fixture.run), \
                    patch.dict(exports.os.environ, fake_env), patch.object(pandoc, "check_epub", side_effect=check_epub) as check:
                exports.collect(fixture.root, fixture.out, fixture.request)
            self.assertEqual(check.call_count, 1)
            self.assertEqual(fixture.request["status"], "PASSED_MANUAL_EXPORTS_ONLY")
            self.assertEqual(len(fixture.request["outputs"]), 3)
            for _, call in fixture.commands:
                self.assertEqual(call["cwd"], fixture.candidate)
                self.assertTrue(all(key not in call["env"] for key in RUNTIME_KEYS))

    def test_collect_cannot_accept_missing_outputs_skipped_epubcheck_or_unfinished_build(self):
        from tbook import pandoc
        for case in ("missing-output", "skipped-epubcheck", "unfinished-build"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temp:
                fixture = ExportFixture(temp)
                fixture.outputs()
                fixture.request["status"] = "BUILT_PENDING_OUTPUT_VALIDATION"
                if case == "missing-output":
                    (fixture.candidate / exports.expected_outputs(fixture.request["books"])[0]).unlink()
                elif case == "unfinished-build":
                    fixture.request["status"] = "BUILDING"
                report = pandoc.EpubReport(True, [], [], skipped="missing java" if case == "skipped-epubcheck" else "")
                with patch.object(exports.subprocess, "run", side_effect=fixture.run), \
                        patch.dict(exports.os.environ), patch.object(pandoc, "check_epub", return_value=report), \
                        self.assertRaises(exports.ExportError):
                    exports.collect(fixture.root, fixture.out, fixture.request)
                self.assertNotEqual(fixture.request["status"], "PASSED_MANUAL_EXPORTS_ONLY")


class ExportWorkflowTests(unittest.TestCase):
    def test_prepare_binds_public_workflow_commit_without_copying_controller_or_tokens(self):
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main",
               "GITHUB_REPOSITORY": "owner/books", "GITHUB_SHA": WORKFLOW_COMMIT,
               "GITHUB_WORKFLOW_REF": "owner/books/.github/workflows/book-exports.yml@refs/heads/main",
               "EXPORT_PR": "7", "EXPORT_HEAD": SHA, "EXPORT_BOOKS": '["a"]', "GH_TOKEN": "dummy-read-token"}
        repo = {"full_name": "owner/books", "default_branch": "main"}
        pr = {"number": 7, "state": "open", "head": {"sha": SHA, "repo": repo},
              "base": {"ref": "main", "sha": BASE, "repo": repo}, "changed_files": 1}
        rows = [{"filename": "books/a/en/x.md", "status": "modified", "sha": SHA}]
        book = SimpleNamespace(slug="a", languages=["en"], outputs_html=True, outputs_epub=True,
                               outputs_pdf=["screen"], version="1.0")
        raw = f":100644 100644 {BASE} {SHA} M\0books/a/en/x.md\0".encode()
        with tempfile.TemporaryDirectory() as temp:
            fixture = ExportFixture(temp, materialized=False)
            def run(argv, **kwargs):
                if "fetch" in argv:
                    self.assertNotIn("dummy-read-token", repr(argv))
                    self.assertIn("GIT_CONFIG_COUNT", kwargs["env"])
                    value = b""
                elif "diff" in argv:
                    value = raw
                elif "cat-file" in argv:
                    value = b"ordinary prose\n"
                elif "merge-base" in argv:
                    value = (BASE + "\n").encode()
                elif argv[-1] == SHA + "^{tree}":
                    value = (BASE + "\n").encode()
                else:
                    return fixture.run(argv, **kwargs)
                return subprocess.CompletedProcess(argv, 0, value, b"")
            with patch.dict(exports.os.environ, env, clear=True), \
                    patch.object(exports, "api", side_effect=[repo, pr, rows, pr]), \
                    patch("tbook.config.load_books", return_value=[book]), \
                    patch.object(exports.subprocess, "run", side_effect=run):
                request = exports.prepare(fixture.root, fixture.out)
            self.assertEqual(request["workflow_commit"], WORKFLOW_COMMIT)
            self.assertEqual(request["workflow_tree"], WORKFLOW_TREE)
            self.assertEqual(request["tree"], BASE)
            self.assertEqual(sorted(path.name for path in Path(temp).iterdir()), ["report", "trusted"])
            saved = (fixture.out / "manifest.json").read_text(encoding="utf-8")
            self.assertNotIn("dummy-read-token", saved)
            self.assertNotIn("AUTHORIZATION", saved)

    def test_export_keeps_one_trusted_checkout_and_never_checks_out_pr_head(self):
        source = (ROOT / ".github/workflows/book-exports.yml").read_text(encoding="utf-8")
        self.assertEqual(source.count("uses: actions/checkout@"), 1)
        self.assertIn("ref: ${{ github.sha }}", source)
        self.assertNotIn("ref: ${{ inputs.head }}", source)

    def test_every_setup_cache_is_tightened_and_npm_post_save_disabled(self):
        source = (ROOT / ".github/actions/setup/action.yml").read_text(encoding="utf-8")
        self.assertIn("cache-read:", source)
        self.assertIn("cache-write:", source)
        for step in source.split("    - name: ")[1:]:
            if "actions/cache/restore@" in step:
                self.assertIn("inputs.cache-read != 'false'", step)
            if "actions/cache/save@" in step:
                self.assertIn("inputs.cache-write != 'false'", step)
        node = next(s for s in source.split("    - name: ") if "actions/setup-node@" in s)
        self.assertIn("inputs.cache-read != 'false'", node)
        self.assertIn("inputs.cache-write != 'false'", node)
        self.assertIn("package-manager-cache: false", node)
        self.assertIn("cache: npm\n", node)
        uncached = next(s for s in source.split("    - name: ")
                        if "actions/setup-node@" in s and "cache: npm\n" not in s)
        self.assertIn("inputs.cache-read == 'false'", uncached)
        self.assertIn("inputs.cache-write == 'false'", uncached)
        self.assertIn("package-manager-cache: false", uncached)
        self.assertNotIn("        cache:", uncached)
        self.assertIn("auto|false)", source)

    def test_prepare_rejects_old_executable_tree_before_candidate_setup(self):
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main",
               "GITHUB_REPOSITORY": "owner/books", "GITHUB_SHA": BASE,
               "GITHUB_WORKFLOW_REF": "owner/books/.github/workflows/book-exports.yml@refs/heads/main",
               "EXPORT_PR": "7", "EXPORT_HEAD": SHA, "EXPORT_BOOKS": '["a"]', "GH_TOKEN": "dummy-read-token"}
        repo = {"full_name": "owner/books", "default_branch": "main"}
        pr = {"number": 7, "state": "open", "head": {"sha": SHA, "repo": repo},
              "base": {"ref": "main", "sha": BASE, "repo": repo}, "changed_files": 1}
        rows = [{"filename": "books/a/en/x.md", "status": "modified", "sha": SHA}]
        book = SimpleNamespace(slug="a", languages=["en"], outputs_html=True, outputs_epub=True,
                               outputs_pdf=["screen"], version="1.0")
        diffs = [f":100644 100644 {BASE} {SHA} M\0books/a/en/x.md\0".encode(),
                 f":100644 100644 {BASE} {SHA} M\0tools/tbook/build.py\0".encode()]
        def run(argv, **kwargs):
            if "diff" in argv:
                output = diffs.pop(0)
            elif "cat-file" in argv:
                output = b"ordinary prose\n"
            elif "fetch" in argv:
                output = b""
                self.assertNotIn("dummy-read-token", repr(argv))
                self.assertIn("GIT_CONFIG_COUNT", kwargs["env"])
            else:
                output = (BASE + "\n").encode()
            return subprocess.CompletedProcess(argv, 0, output, b"")
        with tempfile.TemporaryDirectory() as temp, patch.dict(exports.os.environ, env, clear=True), \
                patch.object(exports, "api", side_effect=[repo, pr, rows]), \
                patch("tbook.config.load_books", return_value=[book]), \
                patch.object(exports.subprocess, "run", side_effect=run):
            root = Path(temp)
            with self.assertRaisesRegex(exports.ExportError, "outside selected"):
                exports.prepare(root, root / "report")
            self.assertFalse((root / "control").exists())

    def test_export_is_separate_and_validated_before_candidate_setup(self):
        source = (ROOT / ".github/workflows/book-exports.yml").read_text(encoding="utf-8")
        job = source.split("  book-exports:\n", 1)[1]
        self.assertNotIn("workflow_call:", source)
        self.assertIn("  workflow_dispatch:", source)
        self.assertIn("persist-credentials: false", job)
        self.assertIn("pull-requests: read", job)
        self.assertIn("cache-read: 'false'", job)
        self.assertIn("cache-write: 'false'", job)
        self.assertLess(job.index("book_exports.py prepare"), job.index("uses: ./.github/actions/setup"))
        self.assertLess(job.index("uses: ./.github/actions/setup"), job.index("book_exports.py materialize"))
        self.assertLess(job.index("book_exports.py materialize"), job.index("book_exports.py build"))
        self.assertNotIn("--control", job)
        self.assertNotIn("book-export-control", job)
        self.assertIn("book-exports-candidate/build/html/", job)
        self.assertIn("book-exports-candidate/build/dist/", job)
        self.assertIn("id: export-build", job)
        self.assertNotIn("secrets.", job)
        self.assertNotIn("build-cache", job)
        self.assertIn("retention-days: 14", job)
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertNotIn("export_books", ci)
        self.assertNotIn("book-exports:", ci)

    def test_existing_selector_selects_new_test_for_workflow_and_setup_changes(self):
        files = {"tools/tests/test_ci_book_exports.py": "import unittest\nclass Guard(unittest.TestCase):\n def test_bound(self): pass\n"}
        tree = SimpleNamespace(files=set(files), read=lambda name: files[name])
        for changed in (".github/workflows/book-exports.yml", ".github/actions/setup/action.yml"):
            selected = testing.select(tree, None, [changed], browsers=set())
            self.assertEqual(selected["unit_tests"], ["test_ci_book_exports.Guard"])


class WindowsManifestTests(unittest.TestCase):
    def test_windows_git_marker_with_unrecognized_repository_is_an_error(self):
        for marker_kind in ("directory", "linked-worktree-pointer"):
            with self.subTest(marker=marker_kind), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                marker = root / ".git"
                if marker_kind == "directory":
                    marker.mkdir()
                else:
                    marker.write_text("gitdir: missing/worktrees/fixture\n", encoding="utf-8")
                with patch.object(template.sys, "platform", "win32"), \
                        patch.object(template.subprocess, "run", return_value=subprocess.CompletedProcess(
                            [], 128, b"", b"cannot recognize repository")), self.assertRaises(template.TemplateError):
                    template._windows_index_modes(root)

    def test_windows_source_archive_without_git_marker_keeps_walk_fallback(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(template.sys, "platform", "win32"), \
                    patch.object(template.subprocess, "run", return_value=subprocess.CompletedProcess(
                        [], 128, b"", b"not a git repository")):
                self.assertIsNone(template._windows_index_modes(root))

    def test_registered_generator_normalizes_manifest_to_lf(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = template.Manifest("fixture", "1", {})
            path = root / "template-manifest.json"
            path.write_bytes(manifest.to_json().replace("\n", "\r\n").encode())
            cfg = SimpleNamespace(name="fixture", version="1", repo="", manifest_path=path.name)
            with patch.object(template.TemplateConfig, "load", return_value=cfg), \
                    patch.object(template, "validate_claims"), \
                    patch.object(template, "build_manifest", return_value=manifest), \
                    patch.object(template.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, b"", b"")):
                self.assertEqual(template.cmd_manifest(root, out=lambda message: None), 0)
            self.assertEqual(path.read_bytes(), manifest.to_json().encode())

    def runner(self, root, index, names=b"script\0link\0new.py\0"):
        def run(argv, **kwargs):
            if "rev-parse" in argv:
                result = str(root).encode() + b"\n"
            else:
                result = index if "--stage" in argv else names
            return subprocess.CompletedProcess(argv, 0, result, b"")
        return run

    def test_windows_generator_preserves_index_modes_and_new_regular_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ("script", "link", "new.py"):
                (root / name).write_text("target", encoding="utf-8")
            index = f"100755 {SHA} 0\tscript\0".encode() + f"120000 {BASE} 0\tlink\0".encode()
            with patch.object(template.sys, "platform", "win32"), \
                    patch.object(template.subprocess, "run", side_effect=self.runner(root, index)):
                rows = template.managed_files(root, SimpleNamespace(manages=lambda name: True))
            self.assertEqual(rows["script"].mode, "100755")
            self.assertEqual(rows["link"].mode, "120000")
            self.assertEqual(rows["new.py"].mode, "100644")

    def test_linux_keeps_real_worktree_mode_without_reading_index_modes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "script").write_bytes(b"source")
            with patch.object(template.sys, "platform", "linux"), \
                    patch.object(template.subprocess, "run", side_effect=self.runner(root, b"", b"script\0")) as run, \
                    patch.object(template, "file_entry", return_value=template.Entry(SHA, "100755")):
                rows = template.managed_files(root, SimpleNamespace(manages=lambda name: True))
            self.assertEqual(rows["script"].mode, "100755")
            self.assertFalse(any("--stage" in call.args[0] for call in run.call_args_list))

    def test_windows_conflicting_or_malformed_index_is_an_error(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for index in (f"100644 {SHA} 1\tx\0".encode(), b"not an index\0",
                          f"100600 {SHA} 0\tx\0".encode(), f"100644 {SHA} 0\tx".encode()):
                with self.subTest(index=index), patch.object(template.sys, "platform", "win32"), \
                        patch.object(template.subprocess, "run", side_effect=self.runner(root, index)), \
                        self.assertRaises(template.TemplateError):
                    template.managed_files(root, SimpleNamespace(manages=lambda name: True))

    def test_windows_unreadable_index_does_not_fall_back_to_regular_modes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def run(argv, **kwargs):
                return subprocess.CompletedProcess(argv, 0 if "rev-parse" in argv else 1,
                                                   str(root).encode(), b"index is unreadable")
            with patch.object(template.sys, "platform", "win32"), \
                    patch.object(template.subprocess, "run", side_effect=run), self.assertRaises(template.TemplateError):
                template.managed_files(root, SimpleNamespace(manages=lambda name: True))


if __name__ == "__main__":
    unittest.main()
