"""Behaviour at the native FILEMAP and release evidence boundaries."""
import hashlib
import json
import runpy
import os
from pathlib import Path
import subprocess
import tempfile
from textwrap import dedent
import unittest
from unittest.mock import call, patch
from types import SimpleNamespace

from ci import harness_accept as accept, harness_check as check, testing


class Tree:
    def __init__(self, rows, *files):
        self.data = {check.REGISTRY: {"schema_version": 2, "files": [row(check.REGISTRY), *rows],
                                      "execution_plans": {"test:tbook": {}, "test:template-manifest": {}}}}
        self.files = {check.REGISTRY, *files}
        self.file_modes = dict.fromkeys(self.files, "100644")
        self.objects = dict.fromkeys(self.files, "fixed-blob")

    def json(self, path):
        return self.data[path]

    def read(self, path):
        return json.dumps(self.data[path])


def row(path, target="test:tbook"):
    return {"path": path, "owner": "template", "cost": "unmeasured",
            "edges": [{"kind": "test-execution", "to": target}]}


class ProofRuntimeTests(unittest.TestCase):
    def test_tbook_requires_the_documented_minimum_python_before_loading_the_cli(self):
        import tbook
        with patch.object(tbook.sys, "version_info", (3, 10, 19)):
            with self.assertRaisesRegex(SystemExit, "requires Python 3.11 or newer"):
                tbook.require_python()
        for version in ((3, 11, 0), (3, 13, 1)):
            with self.subTest(version=version), patch.object(tbook.sys, "version_info", version):
                tbook.require_python()

    def test_apple_node_suite_verifies_only_the_browser_and_node_inputs(self):
        module = runpy.run_path(str(check.ROOT / ".chrono-harness/verification/macos-book-runtime.py"))
        verify = module["verify_selected"]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folders = {"node_modules": root / "modules", "chromium": root / "cache/chromium"}
            values = {}
            for name, directory in folders.items():
                directory.mkdir(parents=True)
                (directory / "member").write_bytes(name.encode())
                values[name] = hashlib.sha256(b"member\0F" + hashlib.sha256(name.encode()).digest()).hexdigest()
            (root / "macos-book-runtime.json").write_text(json.dumps({
                "npm": values["node_modules"], "browsers": {"chromium": values["chromium"], "full": "absent"},
                "browser_programs": {"headless": "chromium/member", "full": "full/member"}, "fonts": {},
                "stdlib_only": ["fixed.CodeTests"]}))
            with patch.dict(verify.__globals__, HERE=root, font_paths=set), \
                    patch.dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=str(root / "cache"), PW_CHROMIUM_PATH=""), \
                    patch.object(Path, "cwd", return_value=root):
                with patch.dict(verify.__globals__, Path=lambda value: folders.get(value, Path(value))):
                    verify(root, python_tests=(), browser_tests=False, node_tests=True)
                    with patch.dict(os.environ, PW_CHROMIUM_PATH=str(root / "cache/full/member")):
                        with self.assertRaisesRegex(ValueError, "missing installed directory.*full"):
                            verify(root, python_tests=(), browser_tests=False, node_tests=True)
                    local_cache = folders["node_modules"] / "playwright-core/.local-browsers"
                    local_cache.mkdir(parents=True)
                    (local_cache / "chromium").mkdir()
                    (local_cache / "chromium/member").write_bytes(b"chromium")
                    with patch.dict(os.environ, PLAYWRIGHT_BROWSERS_PATH="0"):
                        verify(root, python_tests=(), browser_tests=False, node_tests=True)
                        (local_cache / "chromium/member").write_bytes(b"changed")
                        with self.assertRaisesRegex(ValueError, "chromium: expected SHA-256"):
                            verify(root, python_tests=(), browser_tests=False, node_tests=True)
                    (folders["node_modules"] / "member").write_bytes(b"damaged")
                    with self.assertRaisesRegex(ValueError, "expected SHA-256"):
                        verify(root, python_tests=(), browser_tests=False, node_tests=True)
                    verify(root, python_tests=["fixed.CodeTests"], browser_tests=False, node_tests=False)

    def test_apple_runtime_relocates_and_rejects_drift_before_running_command(self):
        runtime = runpy.run_path(str(check.ROOT / ".chrono-harness/verification/macos-runtime.py"))
        run = runtime["run"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            # Exercise the shipped template-manifest selection. Only replace file
            # contents, Apple-owned system files and the OS observations in this test.
            original = run.__globals__["HERE"] / "macos-runtime.json"
            manifest = json.loads(original.read_text())
            selected = manifest["operations"]["template-manifest"]
            programs = manifest["programs"]
            interpreter = programs["python3"]
            library = next(name for name in selected["files"] if Path(name).name.startswith("libsqlite3."))
            system_files = {name for name in selected["files"]
                            if name.startswith(("/bin/", "/usr/lib/", "/System/Library/"))}
            contents = {name: name.encode() for name in selected["files"] if name not in system_files}
            module = b"enum source"
            manifest["stdlib"]["sha256"] = hashlib.sha256(b"enum.py\0" + hashlib.sha256(module).digest()).hexdigest()
            manifest["files"].update({name: hashlib.sha256(data).hexdigest() for name, data in contents.items()})
            (root / "macos-runtime.json").write_text(json.dumps(manifest))
            original_digest = runtime["digest"]

            def digest(path):
                return manifest["files"][str(path)] if str(path) in system_files else original_digest(path)

            for prefix in (root / "one", root / "two with spaces"):
                for name, data in contents.items():
                    self.assertFalse(Path(name).is_absolute(), name)
                    (prefix / name).parent.mkdir(parents=True, exist_ok=True)
                    (prefix / name).write_bytes(data)
                self.assertFalse(Path(manifest["stdlib"]["path"]).is_absolute())
                stdlib = prefix / manifest["stdlib"]["path"]
                stdlib.mkdir(parents=True, exist_ok=True)
                (stdlib / "enum.py").write_bytes(module)
                with (patch.dict(run.__globals__, HERE=root, digest=digest, shared_cache=lambda: manifest["dyld_shared_cache"]),
                      patch("sys.executable", str(prefix / interpreter)),
                      patch("sysconfig.get_path", return_value=str(stdlib)),
                      patch("sysconfig.get_config_var", return_value=str(prefix / "opt/python@3.15/Frameworks")),
                      patch("shutil.which", side_effect=lambda name: str(prefix / programs[name])),
                      patch("venv.EnvBuilder.create"), patch("subprocess.run") as command):
                    command.return_value.returncode = 17
                    self.assertEqual(run("template-manifest", ["inspect-book"]), 17)
                    self.assertEqual(command.call_args.args, (["inspect-book"],))
                    command.reset_mock()
                    with patch("shutil.which", return_value=str(root / "other-python")):
                        with self.assertRaisesRegex(ValueError, "python3 resolves to"):
                            run("template-manifest", ["inspect-book"])
                    build_alias = root / ("build-" + prefix.name)
                    build_alias.symlink_to(prefix, target_is_directory=True)
                    with patch("sysconfig.get_config_var", return_value=str(build_alias / "opt/python@3.15/Frameworks")):
                        self.assertEqual(run("template-manifest", ["inspect-book"]), 17)
                    command.reset_mock()
                    with patch("sysconfig.get_config_var", return_value=str(root / "opt/python@3.15/Frameworks")):
                        with self.assertRaisesRegex(ValueError, "different Homebrew installation"):
                            run("template-manifest", ["inspect-book"])
                    (stdlib / "enum.py").write_bytes(b"changed")
                    with self.assertRaisesRegex(ValueError, "python3.*expected SHA-256"):
                        run("template-manifest", ["inspect-book"])
                    (stdlib / "enum.py").write_bytes(module)
                    (prefix / library).write_bytes(b"changed")
                    with self.assertRaisesRegex(ValueError, "libsqlite3.*dylib.*expected SHA-256"):
                        run("template-manifest", ["inspect-book"])
                    command.assert_not_called()

    def test_book_venv_uses_the_verified_interpreter_under_each_prefix(self):
        runtime = runpy.run_path(str(check.ROOT / ".chrono-harness/verification/macos-book-runtime.py"))
        select = runtime["selected_python"]
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, TBOOK_PYTHON=""):
            root = Path(directory)
            (root / "macos-book-runtime.json").write_text(json.dumps({"python": hashlib.sha256(b"").hexdigest()}))
            for prefix in (root / "one", root / "two with spaces"):
                system = prefix / "python"
                prefix.mkdir()
                system.touch()
                env = prefix / ".venv"
                (env / "bin").mkdir(parents=True)
                (env / "pyvenv.cfg").write_text("include-system-site-packages = false\n")
                python = env / "bin/python"
                python.symlink_to(system)
                (env / "lib/python3.15/site-packages").mkdir(parents=True)
                with patch.dict(select.__globals__, HERE=root):
                    self.assertEqual(select(python, system), python)
                    with self.assertRaisesRegex(ValueError, "differs from"):
                        select(python, root / "wrong-python")

    def test_selected_rust_component_rejects_changed_installed_bytes(self):
        runtime = runpy.run_path(str(check.ROOT / ".chrono-harness/verification/ubuntu-proof-runtime.py"))
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, RUSTUP_HOME=directory):
            rustlib = Path(directory) / "toolchains/test-toolchain/lib/rustlib"
            rustlib.mkdir(parents=True)
            installed = rustlib / "libstd.rlib"
            installed.write_bytes(b"original")
            member = "lib/rustlib/libstd.rlib"
            (rustlib / "manifest-rust-std-x86_64-unknown-linux-gnu").write_text("file:" + member + "\n")
            expected = hashlib.sha256(member.encode() + b"\0" + hashlib.sha256(b"original").digest()).hexdigest()
            manifest = {
                "rust_toolchain": "test-toolchain", "rust": {"rust-std": expected},
                "operations": {"setup-proof": {"programs": {}, "packages": [], "rust": ["rust-std"], "files": []}},
            }
            runtime["verify"]("setup-proof", manifest)
            installed.write_bytes(b"Original")
            with self.assertRaisesRegex(SystemExit, "setup-proof: rust-std: expected SHA-256"):
                runtime["verify"]("setup-proof", manifest)


class XcodeRegistrationTests(unittest.TestCase):
    def test_shipped_apple_inputs_follow_the_selected_xcode(self):
        config = json.loads((check.ROOT / ".chrono-harness/config-macos-aarch64.json").read_text())
        inputs = {entry["id"]: entry for entry in config["environment"]["inputs"]}
        for name in ("clang", "ld"):
            tool = inputs["apple-" + name]
            self.assertIs(tool.get("xcrun_tool"), True, name)
            self.assertEqual(tool["location"], name)

        aliases = [entry for entry in inputs.values() if "sdk_alias" in entry]
        self.assertTrue(aliases)
        for entry in aliases:
            alias = entry["sdk_alias"]
            members = [entry["location"], alias["sdk_root"], alias["resolved"]]
            members.extend(link["path"] for link in alias["links"])
            for member in members:
                with self.subTest(input=entry["id"], member=member):
                    self.assertFalse(Path(member).is_absolute(), "the selected SDK supplies the installation root")


class FilemapTests(unittest.TestCase):
    def test_fixed_book_suite_selects_the_recorded_image_and_both_git_identities(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pin = root / ".chrono-harness/ci/book-runtime-image"
            pin.parent.mkdir(parents=True)
            image = "ghcr.io/example/book@sha256:" + "a" * 64
            pin.write_text(image + "\n")
            with patch.object(check.subprocess, "run") as run:
                check.fixed_book_command(root, "b" * 40, "c" * 40, "owner/library", ["./tbook", "test"])
                calls = [invocation.args[0] for invocation in run.call_args_list]
                self.assertEqual(calls[1][-1], f"{'b' * 40}:refs/heads/base")
                self.assertEqual(calls[2][-1], f"{'c' * 40}:refs/heads/book")
                for fetch in run.call_args_list[1:3]:
                    self.assertEqual(fetch.kwargs["env"]["GIT_NO_LAZY_FETCH"], "0")
                self.assertNotIn("env", run.call_args_list[-1].kwargs)
                argv = calls[-1]
                self.assertEqual(argv[0], "/usr/bin/docker")
                self.assertIn(image, argv)
                self.assertEqual(argv[-4:], ["c" * 40, "https://github.com/owner/library.git", "./tbook", "test"])
                self.assertIn('git remote set-url origin "$2"', argv[argv.index("-c") + 1])
                with self.assertRaisesRegex(ValueError, "public GitHub"):
                    check.fixed_book_command(root, "b" * 40, "c" * 40, "token@example.com/owner/library", ["node"])
                self.assertEqual(argv.count("--volume"), 1)
                self.assertTrue(argv[argv.index("--volume") + 1].endswith("/source.git:/source:ro"))
                self.assertNotIn(str(root), " ".join(argv))
                self.assertIn("--read-only", argv)
                scratch = [argv[i + 1] for i, arg in enumerate(argv) if arg == "--tmpfs"]
                self.assertIn("/opt/tbook/node_modules/.vite", scratch)
                self.assertIn("none", argv)
                self.assertTrue(all(entry.kwargs["check"] for entry in run.call_args_list))
                pin.write_text("ghcr.io/example/book:latest")
                with self.assertRaisesRegex(ValueError, "pinned by SHA-256"):
                    check.fixed_book_command(root, "b" * 40, "c" * 40, "owner/library", ["./tbook", "test"])
                self.assertEqual(run.call_count, 4)

    def test_registered_actions_restore_the_repository_used_for_template_checks(self):
        base, head = "a" * 40, "b" * 40
        source = "publisher/books-template"
        for repo in (source, "writer/books"):
            with (self.subTest(repo=repo),
                  patch.object(check.plan, "git", return_value=head.encode()),
                  patch.object(check.template, "_origin_repo", return_value=repo),
                  patch.object(check.template.TemplateConfig, "load", return_value=SimpleNamespace(repo=source)),
                  patch.object(check, "fixed_book_command") as command,
                  patch.object(check.sys, "platform", "linux"),
                  patch.object(check.sys, "argv", ["harness-check", "--base", base, "--head", head,
                                                    "--book-action", "inspect"]),
                  patch.object(check.os, "chdir")):
                check.main()
                args = command.call_args.args
                self.assertEqual(args[:4], (check.ROOT, base, head, repo))
                self.assertEqual(args[4][-4:], ["./tbook", "template", "list", "--json"])
                self.assertEqual("template manifest --check" in " ".join(args[4]), repo == source)

    def test_harness_reuses_landed_setup_only_for_template_release_tags(self):
        workflow = (check.ROOT / ".github/workflows/check.yml").read_text()
        resolve = workflow.split("  resolve:\n", 1)[1].split("    runs-on:", 1)[0]
        self.assertIn("github.event_name == 'workflow_dispatch' ||", resolve)
        self.assertIn("github.event_name == 'push' && github.repository == 'the-omega-institute/trureturing-books-template' &&", resolve)
        self.assertIn("github.ref_type == 'tag' && startsWith(github.ref_name, 'v')", resolve)
        self.assertIn("!cancelled() && needs.resolve.outputs.template-release != 'true'", workflow)
        step = workflow.split("      - name: Identify the template release tag\n", 1)[1].split("\n      - ", 1)[0]
        self.assertIn("if: github.event_name == 'push'", step)
        script = dedent(step.split("        run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            for tag in ("v1.33.2", "v2.0.0-rc.1", "V1.33.2", "v1/preview", "example-v1.0.0"):
                with self.subTest(tag=tag):
                    output.write_text("")
                    subprocess.run(["bash", "-eu", "-c", script], check=True,
                                   env=dict(os.environ, GITHUB_REF_NAME=tag, GITHUB_OUTPUT=str(output)))
                    self.assertEqual(output.read_text(), "template-release=true\n"
                                     if tag in ("v1.33.2", "v2.0.0-rc.1") else "")

    def test_macos_installation_uses_the_actual_setup_inputs_and_git_range(self):
        workflow = (check.ROOT / ".github/workflows/check.yml").read_text()
        step = workflow.split("      - name: Select macOS installation\n", 1)[1]
        script = dedent(step.split("        run: |\n", 1)[1].split("\n  macos:", 1)[0])
        stub = r"""
git() {
    [[ "$1 $2 $3" == "diff --quiet --no-renames" && "$4" == "$EXPECT_BASE" && "$5" == "$GITHUB_SHA" && "$6" == "--" ]] || return 98
    shift 6
    if [[ "$DIFF_ERROR" == true ]]; then return 128; fi
    local input
    for input in "$@"; do
        if [[ "$CHANGED" == "$input" || "$CHANGED" == "$input/"* ]]; then return 1; fi
    done
    return 0
}
"""
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            def run(event="pull_request", path="README.md", before="push-base", ref_type="branch", error=False):
                output.write_text("")
                result = subprocess.run(
                    ["bash", "-eu", "-c", stub + script], capture_output=True, text=True,
                    env=dict(os.environ, GITHUB_EVENT_NAME=event, GITHUB_REF_TYPE=ref_type,
                             GITHUB_OUTPUT=str(output), GITHUB_SHA="candidate", BEFORE=before,
                             EXPECT_BASE="candidate^1" if event == "pull_request" else before,
                             CHANGED=path, DIFF_ERROR=str(error).lower()))
                return result.returncode, output.read_text().strip()
            self.assertEqual(run(), (0, "required=false"))
            for path in (".github/actions/harness-tools/action.yml", ".chrono-harness/install-tools.sh",
                         ".chrono-harness/check-template-host.sh", ".github/workflows/check.yml",
                         ".config/mise/conf.d/chrono-harness.toml", ".chrono-harness/ci/bootstrap.sh",
                         ".chrono-harness/config.json", ".chrono-harness/config-macos-aarch64.json"):
                with self.subTest(path=path):
                    self.assertEqual(run(path=path), (0, "required=true"))
            self.assertEqual(run("push"), (0, "required=false"))
            self.assertEqual(run("push", before="0" * 40), (0, "required=true"))
            self.assertEqual(run("push", ref_type="tag"), (0, "required=true"))
            self.assertEqual(run("workflow_dispatch"), (0, "required=true"))
            self.assertEqual(run(error=True), (128, ""))

    def test_native_file_check_installs_only_tools_for_selected_tests(self):
        args = SimpleNamespace(base="HEAD^", full=False, list=False, slow=False)
        npm = ["npm", "ci", "--no-audit", "--no-fund"]
        chromium = ["./node_modules/.bin/playwright", "install", "--with-deps", "chromium"]
        for source, units, browsers, suites, setup in (
            ("ci", [], [], [], []),
            ("ci", ["ordinary"], [], [], [npm]),
            ("ci", [], ["browser"], [], [npm, chromium]),
            ("ci", [], [], ["scene"], [npm, chromium]),
            ("local", [], ["browser"], [], []),
        ):
            selected = dict(unit_tests=units, browser_tests=browsers, suites=suites, layer_manifests=[])
            with (self.subTest(source=source, selected=selected),
                  patch.dict(os.environ, CHRONO_CHECK_SOURCE=source, GITHUB_EVENT_NAME="push"),
                  patch.object(testing, "working_changes", return_value=(SimpleNamespace(sha="base"), None, [])),
                  patch.object(testing.template, "_origin_repo", return_value="library"),
                  patch.object(check.plan, "impact", return_value=selected),
                  patch.object(testing, "run_tests") as tests,
                  patch.object(testing.subprocess, "run") as run):
                self.assertEqual(testing.local(args), 0)
                commands = [call.args[0] for call in run.call_args_list]
                self.assertEqual(commands[:len(setup)], setup)
                self.assertEqual(len(commands), len(setup) + bool(suites))
                if npm in setup:
                    self.assertEqual(run.call_args_list[0].kwargs["env"]["PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD"], "1")
                if suites:
                    self.assertEqual(commands[-1][:2], ["node", "tools/node/viz-test.mjs"])
                self.assertEqual(tests.call_args_list, [call(units), call(browsers, required=True)])

    def test_registered_book_action_defers_only_to_the_matching_required_pr_check(self):
        repo, base, head, merge = "owner/books", "a" * 40, "b" * 40, "c" * 40
        workflow = ".github/workflows/ci.yml"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / workflow).parent.mkdir(parents=True)
            (root / workflow).write_text("managed workflow")
            manifest = testing.template.Manifest("template", "1", {workflow: testing.template.file_entry(root / workflow)})
            (root / testing.template.MANIFEST_NAME).write_text(manifest.to_json())
            policy = root / ".chrono-harness/pr-policy.json"
            policy.parent.mkdir()
            policy.write_text('{"required_checks":["Check"]}')
            event = root / "event"
            pr = {"base": {"sha": base, "repo": {"full_name": repo}},
                  "head": {"sha": head, "repo": {"full_name": "fork/books"}}}
            event.write_text(json.dumps({"pull_request": pr}))
            env = {"CHRONO_CHECK_SOURCE": "ci", "GITHUB_EVENT_NAME": "pull_request", "GITHUB_REPOSITORY": repo,
                   "GITHUB_EVENT_PATH": str(event), "CHRONO_WORKFLOW_REVISION": merge}
            parents = f"{merge} {base} {head}".encode()

            def check_action(delegated, git_outputs=(), platform="linux", ancestor=False, **changes):
                with (patch.dict(os.environ, {**env, **changes}, clear=True), patch.object(check, "ROOT", root),
                      patch.object(check.os, "chdir"), patch.object(check.plan, "ancestor", return_value=ancestor) as ancestry,
                      patch.object(check.plan, "git", side_effect=[merge.encode(), *git_outputs]),
                      patch.object(check.sys, "argv", ["harness-check", "--base", base, "--head", merge, "--book-action", "test"]),
                      patch.object(check.sys, "platform", platform), patch.object(check, "fixed_book_command") as command,
                      patch.object(check.subprocess, "run") as native, patch("builtins.print") as output):
                    check.main()
                    if ancestor:
                        ancestry.assert_called_once_with(root, pr["base"]["sha"], base)
                    if platform == "darwin":
                        command.assert_not_called()
                        native.assert_called_once()
                        self.assertEqual(native.call_args.args[0], ["./tbook", "test", "--base", base])
                        self.assertEqual(native.call_args.kwargs["env"]["TBOOK_NATIVE_BOOK_CHECK"], "1")
                        self.assertNotIn("TBOOK_MACOS_RUNTIME_PREFIX", native.call_args.kwargs["env"])
                    elif delegated:
                        command.assert_not_called()
                        self.assertIn(f"{base}..{merge}", output.call_args.args[0])
                        self.assertIn("Check", output.call_args.args[0])
                    else:
                        command.assert_called_once_with(root, base, merge, repo, ["./tbook", "test", "--base", base])

            for reported_merge in (merge, None, "d" * 40):
                pr["merge_commit_sha"] = reported_merge
                event.write_text(json.dumps({"pull_request": pr}))
                check_action(True, [parents, b"", b""])
            pr["base"]["sha"] = "e" * 40
            event.write_text(json.dumps({"pull_request": pr}))
            check_action(True, [parents, b"", b""], ancestor=True)
            check_action(False, [parents])
            del pr["base"]["sha"]
            event.write_text(json.dumps({"pull_request": pr}))
            check_action(False, [parents])
            pr["base"]["sha"] = base
            event.write_text(json.dumps({"pull_request": pr}))
            check_action(False, [parents, b"", b""], platform="darwin")
            check_action(False, [b"wrong parents"])
            check_action(False, [parents], CHRONO_WORKFLOW_REVISION=head)
            check_action(False, [parents, b"changed workflow or policy"])
            check_action(False, [parents, b"", b"dirty"])
            check_action(False, GITHUB_EVENT_NAME="push")
            check_action(False, GITHUB_EVENT_NAME="workflow_dispatch")
            check_action(False, CHRONO_CHECK_SOURCE="local")
            check_action(False, GITHUB_EVENT_PATH="")
            (root / workflow).write_text("custom workflow")
            check_action(False)
            (root / workflow).write_text("managed workflow")
            policy.write_text('{"required_checks":[]}')
            check_action(False)

    def test_native_test_entry_runs_explicit_requests_and_defers_ordinary_pr_tests(self):
        selected = dict(unit_tests=["unit"], browser_tests=["browser"], suites=["scene"], layer_manifests=["layer"])
        for request in ("auto", "list", "full", "slow"):
            args = SimpleNamespace(base="base", list=request == "list", full=request == "full", slow=request == "slow")
            with (self.subTest(request=request), patch.dict(os.environ, clear=True),
                  patch.object(testing, "working_changes", return_value=(SimpleNamespace(sha="base"), None, [])),
                  patch.object(testing.template, "_origin_repo", return_value="owner/books"),
                  patch.object(check.plan, "impact", return_value=selected) as select,
                  patch.object(testing, "pr_check_owns_tests", return_value=True) as owns,
                  patch.object(testing, "check_layer_manifests") as layers,
                  patch.object(testing, "run_tests") as tests, patch.object(testing.subprocess, "run") as run):
                self.assertEqual(testing.local(args), 0)
                if request == "auto":
                    owns.assert_called_once()
                    select.assert_not_called()
                else:
                    owns.assert_not_called()
                    select.assert_called_once()
                if request in ("slow", "full"):
                    layers.assert_called_once()
                    self.assertEqual(tests.call_args_list, [call(["unit"]), call(["browser"], required=True)])
                    self.assertEqual("--slow" in run.call_args.args[0], args.slow)
                else:
                    layers.assert_not_called()
                    tests.assert_not_called()
                    run.assert_not_called()

    def test_manual_harness_recovery_requires_the_open_pull_request_merge_tree(self):
        workflow = (check.ROOT / ".github/workflows/check.yml").read_text()

        def script_for(name):
            step = workflow.split(f"      - name: {name}\n", 1)[1]
            body = step.split("        run: |\n", 1)[1]
            return dedent(body.split("\n      - ", 1)[0].split("\n  setup:", 1)[0])

        resolver = script_for("Resolve the pull request for a manual rerun")
        require_tree = script_for("Require a resolved merge tree for a manual rerun")
        verify_tree = script_for("Verify the pull request merge tree for a manual rerun")
        check_filemap = script_for("Check the book FILEMAP for this change")
        stubs = r"""
gh() { printf '%s\n' "$PR_DETAILS"; }
git() {
    case "$*" in
        "-c credential.helper= -c credential.helper=!gh auth git-credential fetch --no-tags origin $EXPECTED_MERGE") : ;;
        "checkout --detach $EXPECTED_MERGE") echo selected ;;
        "rev-list --parents -n 1 $EXPECTED_MERGE") printf '%s\n' "$MERGE_PARENTS" ;;
        "merge-base --is-ancestor $EXPECTED_BASE origin/main") [[ "$BASE_MATCHES" == true ]] ;;
        "rev-parse HEAD^1") echo base ;;
        "rev-parse HEAD") echo "$EXPECTED_MERGE" ;;
        *) return 1 ;;
    esac
}
mise() { printf '%s\n' "$*"; }
"""
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "output"
            base_sha = "a" * 40
            merge_sha = "c" * 40
            metadata = dict(
                DEFAULT_BRANCH="main", GITHUB_REF_TYPE="branch", PR_NUMBER="17",
                GITHUB_REPOSITORY="owner/repo", GITHUB_REF_NAME="feature", GITHUB_SHA="head",
                GITHUB_OUTPUT=str(output), GITHUB_EVENT_NAME="workflow_dispatch", BEFORE="",
                PR_DETAILS=f"open\tmain\t{base_sha}\towner/repo\tfeature\thead\t{merge_sha}",
                MERGE_PARENTS=f"{merge_sha} {base_sha} head", BASE_MATCHES="true",
                EXPECTED_BASE=base_sha, EXPECTED_MERGE=merge_sha,
            )

            def run(script, **overrides):
                return subprocess.run(
                    ["bash", "-eu", "-o", "pipefail", "-c", stubs + script],
                    env={**os.environ, **metadata, **overrides}, capture_output=True, text=True,
                )

            self.assertEqual(run(resolver).returncode, 0)
            self.assertEqual(output.read_text(), f"merge-sha={merge_sha}\nbase-sha={base_sha}\n")
            for details in (f"closed\tmain\t{base_sha}\towner/repo\tfeature\thead\t{merge_sha}",
                            f"open\tdev\t{base_sha}\towner/repo\tfeature\thead\t{merge_sha}",
                            f"open\tmain\t{base_sha}\tother/repo\tfeature\thead\t{merge_sha}",
                            f"open\tmain\t{base_sha}\towner/repo\tother\thead\t{merge_sha}",
                            f"open\tmain\t{base_sha}\towner/repo\tfeature\tstale\t{merge_sha}",
                            f"open\tmain\tbad-base\towner/repo\tfeature\thead\t{merge_sha}",
                            f"open\tmain\t{base_sha}\towner/repo\tfeature\thead\tbad-merge"):
                with self.subTest(details=details):
                    self.assertNotEqual(run(resolver, PR_DETAILS=details).returncode, 0)
            self.assertNotEqual(run(resolver, GITHUB_REF_TYPE="tag").returncode, 0)
            self.assertNotEqual(run(resolver, PR_NUMBER="../17").returncode, 0)
            self.assertEqual(run(require_tree, RESOLVER_RESULT="success").returncode, 0)
            self.assertNotEqual(run(require_tree, RESOLVER_RESULT="failure").returncode, 0)
            default_pr = metadata["PR_DETAILS"].replace("feature", "main")
            self.assertNotEqual(run(resolver, GITHUB_REF_NAME="main", PR_DETAILS=default_pr).returncode, 0)
            valid = run(verify_tree)
            self.assertEqual(valid.returncode, 0, valid.stderr)
            self.assertEqual(valid.stdout, "selected\n")
            self.assertNotEqual(run(verify_tree, MERGE_PARENTS=f"{merge_sha} {base_sha} stale").returncode, 0)
            self.assertNotEqual(run(verify_tree, MERGE_PARENTS=f"{merge_sha} {base_sha} head extra").returncode, 0)
            stale_base = "b" * 40
            self.assertNotEqual(run(verify_tree, MERGE_PARENTS=f"{merge_sha} {stale_base} head").returncode, 0)
            self.assertNotEqual(run(verify_tree, MERGE_PARENTS=f"other {base_sha} head").returncode, 0)
            wrong_branch = run(verify_tree, BASE_MATCHES="false")
            self.assertNotEqual(wrong_branch.returncode, 0)
            self.assertEqual(wrong_branch.stdout, "")
            invocation = run(check_filemap)
            self.assertEqual(invocation.returncode, 0, invocation.stderr)
            self.assertEqual(invocation.stdout, f"run harness-check --ci --base base --head {merge_sha}\n")

    def test_changed_edges_and_deleted_files_reach_the_native_judge(self):
        added = "pages/developer/index.html"
        old = Tree([row("old"), row("shared")], "old", "shared")
        new = Tree([row("shared", "test:template-manifest"), row(added)], "shared", added)
        with patch.object(check.subprocess, "run") as run:
            run.return_value.stdout = '{"selected_tests":["test:tbook","test:template-manifest"]}'
            result = check.selection(old, new, [check.REGISTRY, "old", added])
        self.assertEqual(run.call_args.args[0], ["chrono-judge-filemap", "closure-v1"])
        query = json.loads(run.call_args.kwargs["input"])
        self.assertEqual({s["id"] for s in query["seeds"]}, {check.REGISTRY, "old", "shared", added})
        self.assertIn({"from":"file:old","kind":"test-execution","to":"test:tbook"}, query["base"])
        self.assertIn({"from":"file:" + added,"kind":"test-execution","to":"test:tbook"}, query["candidate"])
        self.assertEqual(len(result["selected_tests"]), 2)

    def test_sibling_only_change_uses_each_endpoint_view_and_seeds_the_changed_row(self):
        source = ".chrono-harness/filemap.project.json"
        nested = ".chrono-harness/other/filemap.ignored.json"
        old = Tree([row(source), row(nested)], "page.html", source, nested)
        new = Tree([row(source), row(nested)], "page.html", source, nested)
        for tree, target in [(old, "test:tbook"), (new, "test:template-manifest")]:
            tree.data[source] = {"files": [row("page.html", target)]}
        def reply(tree):
            merged = {**tree.json(check.REGISTRY), "files": tree.json(check.REGISTRY)["files"] + tree.json(source)["files"]}
            return subprocess.CompletedProcess([], 0, stdout=json.dumps({
                "filemap": merged, "file_origins": {"page.html": {"path": source, "pointer": "/files/0"}}}))
        selected = {"selected_tests": ["test:tbook", "test:template-manifest"]}
        with patch.object(check.subprocess, "run", side_effect=[
            reply(old), reply(new), subprocess.CompletedProcess([], 0, stdout=json.dumps(selected)),
        ]) as run:
            self.assertEqual(check.selection(old, new, [source]), selected)
        for call, tree in zip(run.call_args_list[:2], [old, new]):
            self.assertEqual(call.args[0], ["chrono-judge-registration", "filemap-view-v1"])
            self.assertEqual(json.loads(call.kwargs["input"]), {
                "path": check.REGISTRY, "documents": {check.REGISTRY: tree.json(check.REGISTRY), source: tree.json(source)}})
        query = json.loads(run.call_args_list[-1].kwargs["input"])
        self.assertEqual({seed["id"] for seed in query["seeds"]}, {source, "page.html"})
        self.assertIn({"from": "file:page.html", "kind": "test-execution", "to": "test:tbook"}, query["base"])
        self.assertIn({"from": "file:page.html", "kind": "test-execution", "to": "test:template-manifest"}, query["candidate"])

    def test_candidate_requires_a_row_for_each_path_and_a_path_for_each_row(self):
        page = "pages/developer/index.html"
        registered = Tree([row(page)], page)
        cases = [
            (Tree([]), Tree([], page), [page]),
            (registered, Tree([], page), [check.REGISTRY]),
            (registered, Tree([row(page)]), [page]),
        ]
        with patch.object(check.subprocess, "run") as run:
            for old, new, changes in cases:
                with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, page):
                    check.selection(old, new, changes)
            run.assert_not_called()

    def test_forward_registration_repair_keeps_edges_and_seeds_both_added_rows(self):
        profile = ".chrono-harness/ci/check.json"
        source = ".chrono-harness/filemap.publication.json"
        en, zh = "books/title/en/appendix.md", "books/title/zh/appendix.md"
        old = Tree([row(profile), row(source)], profile, source, en, zh)
        new = Tree([row(profile), row(source)], profile, source, en, zh)
        old.data[source] = {"files": []}
        new.data[source] = {"files": [row(en), row(zh)]}
        def execute(argv, *, input, **kwargs):
            query = json.loads(input)
            if argv == ["chrono-judge-registration", "filemap-view-v1"]:
                docs = query["documents"]
                return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({
                    "filemap": {**docs[check.REGISTRY], "files": docs[check.REGISTRY]["files"] + docs[source]["files"]},
                    "file_origins": {p: {"path": source, "pointer": "/files/0"} for p in (en, zh)}}))
            self.assertEqual(argv, ["chrono-judge-filemap", "closure-v1"])
            self.assertEqual({seed["id"] for seed in query["seeds"]}, {source, en, zh})
            self.assertEqual(query["base"], check.edges({r["path"]: r for r in old.data[check.REGISTRY]["files"]}))
            for path in (en, zh):
                self.assertIn({"from": "file:" + path, **row(path)["edges"][0]}, query["candidate"])
            self.assertTrue(kwargs["check"])
            return subprocess.CompletedProcess(argv, 0, stdout='{"selected_tests":["test:tbook"]}')
        with patch.object(check.subprocess, "run", side_effect=execute) as run:
            result = check.selection(old, new, [source])
        self.assertEqual(run.call_count, 3)
        self.assertEqual(result["selected_tests"], ["test:tbook"])
        self.assertEqual(result["forward_file_registration"]["original_unregistered_files"], [en, zh])

    def test_forward_registration_preserves_existing_row_shards(self):
        first = ".chrono-harness/filemap.first.json"
        second = ".chrono-harness/filemap.second.json"
        tracked = [first, second, "listed.md", "missing.md"]
        old = Tree([row(first), row(second)], *tracked)
        new = Tree([row(first), row(second)], *tracked)
        old.data[first] = {"files": [row("listed.md")]}
        old.data[second] = {"files": []}
        new.data[first] = {"files": []}
        new.data[second] = {"files": [row("listed.md"), row("missing.md")]}
        before = {p: row(p) for p in old.files - {"missing.md"}}
        after = {**before, "missing.md": row("missing.md")}
        with self.assertRaisesRegex(ValueError, "unregistered path in base: missing.md.*existing file row moved"):
            check.forward_registration(old, new, before, after, [first, second])

    def test_forward_registration_rejects_incomplete_or_noninventory_repairs(self):
        profile = ".chrono-harness/ci/check.json"
        en, zh = "missing.en.md", "missing.zh.md"
        def inputs():
            old = Tree([row(profile)], profile, en, zh)
            new = Tree([row(profile), row(en), row(zh)], profile, en, zh)
            return old, new
        for case in ("incomplete", "row-edit", "metadata", "content", "add", "delete", "mode", "symlink", "identity", "oid-content", "missing-oid"):
            old, new = inputs()
            before = {r["path"]: r for r in old.data[check.REGISTRY]["files"]}
            after = {r["path"]: r for r in new.data[check.REGISTRY]["files"]}
            changed = {check.REGISTRY}
            if case == "incomplete": del after[zh]
            if case == "row-edit": after[profile] = row(profile, "test:template-manifest")
            if case == "metadata": new.data[check.REGISTRY]["execution_plans"]["test:extra"] = {}
            if case == "content": changed.add(en)
            if case == "add": new.files.add("added")
            if case == "delete": new.files.remove(zh)
            if case == "mode": new.file_modes[profile] = "100755"
            if case == "symlink": old.file_modes[en] = new.file_modes[en] = "120000"
            if case == "identity": del new.objects
            if case == "oid-content": new.objects[en] = "different-blob"
            if case == "missing-oid": del new.objects[en]
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "unregistered path in base: missing.en.md"):
                check.forward_registration(old, new, before, after, changed)
        old, new = inputs()
        new.data[check.REGISTRY]["files"] = old.data[check.REGISTRY]["files"]
        with patch.object(check.subprocess, "run") as run, self.assertRaisesRegex(ValueError, "unregistered path in candidate"):
            check.selection(old, new, [check.REGISTRY])
        run.assert_not_called()

    def test_native_baseline_requires_registration_but_legacy_adoption_accepts_partial_map(self):
        profile = ".chrono-harness/ci/check.json"
        old = Tree([], "old-book.md")
        new = Tree([row(profile), row("old-book.md")], profile, "old-book.md")
        with patch.object(check.subprocess, "run") as run:
            run.return_value.stdout = '{"selected_tests":["test:tbook"]}'
            check.selection(old, new, [profile, check.REGISTRY])
            self.assertEqual(run.call_count, 1)
            old.files.add(profile)
            old.data[check.REGISTRY]["files"].append(row(profile))
            with self.assertRaisesRegex(ValueError, "old-book.md"):
                check.selection(old, new, [check.REGISTRY])
            self.assertEqual(run.call_count, 1)

    def test_future_rows_use_each_endpoint_mode_map_and_protected_declarations(self):
        solution = "lean/proofs/chosen/Solution.lean"
        helper = "lean/proofs/chosen/Modules/Nested/Helper.lean"
        old = Tree([])
        new = Tree([], solution, helper)
        for tree in (old, new):
            tree.data[check.REGISTRY]["reserved_files"] = [
                {"selector": {"path": solution}, "owner": "template", "surface": "product",
                 "cost": "unmeasured", "edges": row(solution)["edges"]},
                {"selector": {"directory": "lean/proofs/chosen/Modules", "suffix": ".lean"},
                 "owner": "template", "surface": "product", "cost": "unmeasured", "edges": row(helper)["edges"]},
            ]

        def view(tree):
            return {
                "filemap": {**tree.json(check.REGISTRY), "files": [
                    row(p) for p in sorted(tree.files) if p in (check.REGISTRY, solution, helper)
                ]},
                "file_origins": {
                    p: {"path": check.REGISTRY, "pointer": f"/reserved_files/{index}"}
                    for index, p in enumerate((solution, helper)) if p in tree.files
                },
            }

        def execute(args, *, input, **kwargs):
            query = json.loads(input)
            if args[0] == "chrono-judge-registration":
                self.assertEqual(args[1], "filemap-tree-view-v1")
                endpoint = new if solution in query["tree"] else old
                self.assertEqual(query["tree"], endpoint.file_modes)
                self.assertEqual(query["documents"], endpoint.data)
                if query["tree"].get(solution) == "120000":
                    raise subprocess.CalledProcessError(2, args)
                return subprocess.CompletedProcess(args, 0, stdout=json.dumps(view(endpoint)))
            self.assertEqual(args, ["chrono-judge-filemap", "closure-v1"])
            for path in (solution, helper):
                self.assertIn({"from": "file:" + path, **row(path)["edges"][0]}, query["candidate"])
            return subprocess.CompletedProcess(args, 0, stdout='{"selected_tests":["test:tbook"]}')

        with patch.object(check.subprocess, "run", side_effect=execute):
            self.assertEqual(check.selection(old, new, [solution, helper]), {"selected_tests": ["test:tbook"]})
            new.data[check.REGISTRY]["reserved_files"].reverse()
            with self.assertRaisesRegex(ValueError, "reservation.*" + solution):
                check.selection(old, new, [check.REGISTRY, solution])
            new.data[check.REGISTRY]["reserved_files"].reverse()
            other = "lean/proofs/other/Solution.lean"
            new.files.add(other)
            new.file_modes[other] = "100644"
            with self.assertRaisesRegex(ValueError, "unregistered path.*" + other):
                check.selection(old, new, [solution, helper, other])
            new.files.remove(other)
            del new.file_modes[other]
            new.file_modes[solution] = "120000"
            with self.assertRaises(subprocess.CalledProcessError):
                check.selection(old, new, [solution])

    def test_book_test_target_must_have_a_plan_at_the_same_endpoint(self):
        source = ".chrono-harness/filemap.project.json"
        test_id = "test:rotor-readout"
        book = Tree([row(source)], source, "rotor.js")
        book.data[source] = {"files": [row("rotor.js", test_id)],
                             "execution_plans": {test_id: {"operations": ["verify.rotor"]}}}
        merged = {**book.json(check.REGISTRY),
                  "files": [*book.json(check.REGISTRY)["files"], *book.data[source]["files"]],
                  "execution_plans": {**book.json(check.REGISTRY)["execution_plans"],
                                      **book.data[source]["execution_plans"]}}
        with patch.object(check, "filemap_view", return_value={"filemap": merged, "file_origins": {}}):
            rows, *_ = check.registry(book, required=True)
            self.assertEqual(rows["rotor.js"]["edges"], [{"kind": "test-execution", "to": test_id}])
            del merged["execution_plans"][test_id]
            with self.assertRaisesRegex(ValueError, "rotor.js.*" + test_id):
                check.registry(book, required=True)

    def test_unknown_edges_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown.py"):
            check.registry(Tree([row("unknown.py", "test:missing")], "unknown.py"), required=True)

    def test_working_inventory_includes_git_symlinks_to_directories(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "skills").mkdir()
            (root / "alias").symlink_to("skills", target_is_directory=True)
            with patch.object(testing.subprocess, "check_output", return_value=b"alias\0deleted\0"):
                self.assertEqual(testing.WorkingTree(root).files, {"alias"})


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


def inventory_observations():
    """Exercise the Python adapter for the decisions checked by the Verus proof."""
    import tbook
    for major, minor in ((2, 99), (3, 10), (3, 11), (3, 13), (4, 0)):
        with patch.object(tbook.sys, "version_info", (major, minor)):
            try:
                tbook.require_python()
            except SystemExit:
                supported = False
            else:
                supported = True
            print("python", f"{major}.{minor}", str(supported).lower())
    for required in (False, True):
        for extra_file in (False, True):
            for extra_row in (False, True):
                files = ["common", "unregistered"] if extra_file else ["common"]
                rows = [row("common"), row("absent")] if extra_row else [row("common")]
                try:
                    check.registry(Tree(rows, *files), required=required)
                    outcome = "Accept"
                except ValueError as error:
                    expected_errors = {
                        f"{check.REGISTRY}: unregistered path in candidate: unregistered": "UnregisteredPath",
                        f"{check.REGISTRY}: registered path absent from candidate: absent": "AbsentPath",
                    }
                    outcome = expected_errors[str(error)]
                print("registry", str(required).lower(), str(extra_file).lower(), str(extra_row).lower(), outcome)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "plain").touch()
        (root / "dir").mkdir()
        (root / "file-link").symlink_to("plain")
        (root / "dir-link").symlink_to("dir", target_is_directory=True)
        (root / "dangling").symlink_to("absent")
        paths = ["plain", "dir", "file-link", "dir-link", "dangling", "absent"]
        listed = ("\0".join(paths) + "\0").encode()
        with patch.object(testing.subprocess, "check_output", return_value=listed):
            observed = testing.WorkingTree(root).files
        for path in paths:
            print("working", path, str(path in observed).lower())

    workflow_observations()
    recipe_observations()
    for name in ("file-checks", "check", "pages", "unrecognized-workflow"):
        path = f".github/workflows/{name}.yml"
        print("maintenance", name, str(check.plan._harness_maintenance(path)).lower())

    from itertools import product
    from test_verification import gha_if

    workflow = (check.ROOT / ".github/workflows/template-release.yml").read_text()
    publish = workflow.split("\n  publish:\n", 1)[1].split("    runs-on:", 1)[0]
    guard = " ".join(publish.split("    if: >-", 1)[1].split())
    statuses = ("success", "skipped", "failure", "cancelled")
    for cancelled, verify, site, ci, reused in product((False, True), statuses, statuses, statuses, (False, True)):
        context = {"needs.verify.result": verify, "needs.site.result": site, "needs.ci.result": ci,
                   "needs.verify.outputs.verified_ci": "123" if reused else ""}
        allowed = gha_if(guard, event="push", ref="refs/tags/v1", context=context, cancelled=cancelled)
        print("release", str(cancelled).lower(), verify, site, ci, str(reused).lower(), str(allowed).lower())


def recipe_observations():
    """Run the actual composite action's recipe step with mise replaced at its call boundary."""
    source = (check.ROOT / ".github/actions/harness-tools/action.yml").read_text()
    shell = dedent(source.split("    - id: recipes\n", 1)[1].split("      run: |\n", 1)[1])
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        output = root / "outputs"
        steps = {}
        names = ("judge-registration", "judge-filemap", "judge-ci")
        recipes = []
        for i, tool in enumerate(names):
            recipe = f'[tools."http:{tool}"]\nversion = "1.2.{i}"\n'
            pin = root / f"{tool}.toml"
            pin.write_text(recipe)
            recipes.append(recipe)
            steps[tool] = {"outputs": {"pin": str(pin), "executable": str(root / tool / "bin")}}
        env = {"COMPONENT_STEPS": json.dumps(steps), "GITHUB_OUTPUT": str(output), "RUNNER_TEMP": temporary}
        for limit in range(len(names) + 1):
            def link(argv, *, check):
                i = linked.call_count - 1
                assert check and argv == ["mise", "link", "--force", f"http:{names[i]}@1.2.{i}", root / names[i]]
                if i == limit:
                    raise subprocess.CalledProcessError(1, argv)
            with patch.dict(os.environ, env), patch.object(subprocess, "run", side_effect=link) as linked:
                try:
                    exec(compile(shell, "harness-tools/action.yml", "exec"), {})
                except subprocess.CalledProcessError:
                    pass
            published = output.exists()
            if published:
                label, path = output.read_text().strip().split("=", 1)
                assert label == "pins" and Path(path).read_text() == "".join(r.rstrip() + "\n\n" for r in recipes)
                output.unlink()
            print("recipes", limit, linked.call_count, str(published).lower())


def workflow_observations():
    """Execute the shipping bash step with its two external commands substituted."""
    workflow = (check.ROOT / ".github/workflows/check.yml").read_text()
    step = workflow.split("      - name: Check the book FILEMAP for this change\n", 1)[1]
    step = step.split("\n      - ", 1)[0]
    env_block, script = step.split("        run: |\n", 1)
    for var, field in [("DEFAULT_BRANCH", "repository.default_branch"), ("BEFORE", "before"), ("FORCED", "forced")]:
        if f"          {var}: ${{{{ github.event.{field} }}}}" not in env_block:
            raise AssertionError(f"missing workflow environment binding for {var}")
    stubs = r"""
git() {
    case "$*" in
        "rev-parse HEAD^1") echo FirstParent ;;
        "merge-base HEAD origin/main") echo MergeBase ;;
        "cat-file -e incoming^{commit}") [[ "$PRESENT" == true ]] ;;
        *) echo "unexpected Git arguments: $*" >&2; return 1 ;;
    esac
}
mise() {
    [[ $# == 7 && "$1 $2 $3 $4" == 'run harness-check --ci --base' &&
        "$6 $7" == '--head candidate' ]] || return 1
    if [[ "$5" == incoming ]]; then echo Before; else echo "$5"; fi
}
"""
    for pr in (False, True):
        for empty in (False, True):
            for forced_branch in (False, True):
                for present in (False, True):
                    result = subprocess.run(
                        ["bash", "-eu", "-o", "pipefail", "-c", stubs + dedent(script)],
                        env=dict(os.environ, DEFAULT_BRANCH="main", BEFORE="0" * 40 if empty else "incoming",
                                 GITHUB_EVENT_NAME="pull_request" if pr else "push",
                                 GITHUB_REF_NAME="other" if forced_branch else "main",
                                 FORCED=str(forced_branch).lower(), PRESENT=str(present).lower(), GITHUB_SHA="candidate"),
                        capture_output=True, text=True, check=True,
                    )
                    print("workflow", str(pr).lower(), str(empty).lower(), str(forced_branch).lower(),
                          str(present).lower(), result.stdout.strip())


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--inventory-observations"]:
        inventory_observations()
    else:
        unittest.main()
