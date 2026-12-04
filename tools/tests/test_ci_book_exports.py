"""Exact-head export trust boundaries; all external commands and APIs are mocked."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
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
    def test_collect_binds_all_output_bytes_and_actual_epubcheck_and_tools(self):
        from tbook import pandoc
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            spec = [{"slug": "a", "version": "1", "languages": ["en"], "pdf": ["screen"]}]
            request = {"head": SHA, "tree": BASE, "operations": [], "books": spec,
                       "outputs": [], "epubcheck": [], "status": "BUILT_PENDING_OUTPUT_VALIDATION"}
            for name in exports.expected_outputs(spec):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"an output")
            def run(argv, **kwargs):
                if argv[0] == "git":
                    value = "" if "status" in argv else ((SHA if argv[-1] == "HEAD" else BASE) + "\n")
                    return subprocess.CompletedProcess(argv, 0, value.encode(), b"")
                kwargs["stdout"].write(b"tool version\n")
                return subprocess.CompletedProcess(argv, 0)
            with patch.object(exports.subprocess, "run", side_effect=run), \
                    patch.dict(exports.os.environ), \
                    patch.object(pandoc, "check_epub", return_value=pandoc.EpubReport(True, [], ["warning kept"])) as check:
                exports.collect(root, root, request)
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
            root = Path(temp)
            request = {"head": SHA, "tree": BASE, "operations": [],
                       "books": [{"slug": "a", "languages": ["en", "zh"]}]}
            def run(argv, **kwargs):
                if argv[0] == "git":
                    value = (SHA if argv[-1] == "HEAD" else BASE) + "\n"
                    if "status" in argv:
                        value = ""
                    return subprocess.CompletedProcess(argv, 0, value.encode(), b"")
                if "resolve-lock" in argv:
                    kwargs["stdout"].write(json.dumps({"commit": SHA}).encode())
                    kwargs["stderr"].write(b"diagnostic kept separately\n")
                else:
                    self.assertEqual(kwargs["env"]["TBOOK_LOCK_SNAPSHOT"], str(root / "resolved-lock.json"))
                return subprocess.CompletedProcess(argv, 0)
            with patch.object(exports.subprocess, "run", side_effect=run):
                exports.build(root, root, request)
            commands = [op["argv"] for op in request["operations"]]
            self.assertEqual(commands[-1], ["./tbook", "build", "html", "pdf", "epub", "--book", "a",
                                             "--lang", "en", "--lang", "zh"])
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


class ExportWorkflowTests(unittest.TestCase):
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
                exports.prepare(root, root / "report", root / "control")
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
        self.assertLess(job.index("book_exports.py prepare"), job.index("ref: ${{ inputs.head }}"))
        self.assertLess(job.index('book_exports.py" verify-checkout'), job.index("uses: ./.github/actions/setup"))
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
