"""Affected tests must follow old/new dependencies without launching unrelated browsers."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from ci import testing
from example_inputs import prepare
from example_support import example_fixture
import test_ci_performance as fixtures
from tbook.template import DEFAULT_REPO

planner = fixtures.planner



class SourceAdmissionTests(unittest.TestCase):
    fragment = ".chrono-harness/filemap.research.json"
    publication = ["books/*/zh/*.md", "books/*/figures/**", "books/*/viz/**", ".chrono-harness/filemap.*.json",
                   "site.toml", "template.toml", "template-manifest.json"]

    def tree(self, *, files=(), fragment=None, policy=None):
        managed = {"tools/tbook/cli.py": {"sha256": "a" * 64, "mode": "100644"}}
        data = {
            "site.toml": "",
            "template.toml": '[template]\nversion="1"\n[managed]\npaths=["tools/", "docs/"]\nexclude=["docs/project/"]',
            "template-manifest.json": json.dumps({"schema": planner.template_metadata.MANIFEST_SCHEMA, "files": managed}),
            "tools/tbook/cli.py": "",
            self.fragment: json.dumps(fragment if fragment is not None else {"files": []}),
            **dict.fromkeys(files, ""),
        }
        tree = SimpleNamespace(files=set(data), read=data.__getitem__, json=lambda name: json.loads(data[name]),
                               toml=lambda name: {"ci": {"source_admission": policy}} if name == "site.toml" else {})
        return tree

    def test_plan_rejects_script_and_self_registration_together(self):
        script = "docs/project/native-three-query/parallel_probe.py"
        tree = self.tree(files=[script], fragment={"files": [{"path": script}], "scripts": [{"id": "probe"}]},
                         policy={"host_paths": self.publication, "files_only_fragments": True})
        with self.assertRaises(ValueError) as rejected:
            planner.impact(tree, tree, [script, self.fragment])
        self.assertIn(script, str(rejected.exception))
        self.assertIn(self.fragment + ": /scripts", str(rejected.exception))

    def test_moving_project_to_an_admitted_publication_directory_does_not_admit_its_plan(self):
        path = "books/one/viz/a/model.py"
        for key in ("projects", "execution_plans", "unit_tests"):
            with self.subTest(field=key):
                tree = self.tree(files=[path], fragment={"files": [{"path": path}], key: {"other": {}}},
                                 policy={"host_paths": self.publication, "files_only_fragments": True})
                with self.assertRaisesRegex(ValueError, "/" + key):
                    planner.check_source_admission(tree, [path, self.fragment])

    def test_publication_inputs_and_retirement_are_admitted(self):
        files = ["books/one/zh/ch.md", "books/one/figures/chart.py", "books/one/viz/tests/chart.test.mjs"]
        tree = self.tree(files=files, policy={"host_paths": self.publication, "files_only_fragments": True})
        planner.check_source_admission(tree, ["docs/project/old/replay.py", *files, self.fragment])
        planner.check_source_admission(tree, ["site.toml"])

    def test_raw_inputs_outside_book_and_root_registration_are_rejected(self):
        research = ["renamed/probe.py", "lab/input.npz", "elsewhere/requirements.txt"]
        root = ".chrono-harness/projects.json"
        tree = self.tree(files=[*research, root], policy={"host_paths": self.publication, "files_only_fragments": True})
        with self.assertRaises(ValueError) as rejected:
            planner.check_source_admission(tree, [*research, root])
        for name in [*research, root]:
            self.assertIn(name, str(rejected.exception))

    def test_visualization_payload_requires_a_registered_card(self):
        path = "books/one/viz/renamed/model.js"
        policy = {"host_paths": self.publication, "registered_visualizations": True}
        tree = self.tree(files=[path], policy=policy)
        with self.assertRaisesRegex(ValueError, "absent from the book"):
            planner.check_source_admission(tree, [path])
        tree.files.add("books/one/viz/visualizations.json")
        tree.json = lambda name: {"visualizations": [{"id": "renamed"}]}
        planner.check_source_admission(tree, [path])

    def test_opt_in_and_delta(self):
        script = "renamed/foo.py"
        unrestricted = self.tree(files=[script], fragment={"files": [], "scripts": []})
        planner.check_source_admission(unrestricted, None)
        restricted = self.tree(files=[script], policy={"host_paths": self.publication})
        planner.check_source_admission(restricted, ["books/one/zh/ch.md"])
        with self.assertRaisesRegex(ValueError, script):
            planner.check_source_admission(restricted, ["site.toml"])


class LayerMetadataSelectionTests(unittest.TestCase):
    config = "template.d/chrono-pages.toml"
    manifest = "template.d/chrono-pages.manifest.json"
    suite = "books/one/viz/tests/reader.test.mjs"
    owner = "example/chrono-pages"

    def tree(self, *, config=True, manifest=True, reader=False, declared=False):
        files = {
            "books/one/book.toml": "",
            "tools/tests/test_template_layers.py": "class LayersTests(TestCase):\n def test_layer(self): pass\n",
            "tools/tests/test_model.py": "class ModelTest(TestCase):\n def test_model(self): pass\n",
            "tools/tests/test_site.py": "class BrowserLayoutTest(TestCase):\n def test_layout(self): pass\n",
        }
        if config:
            files[self.config] = (f'[template]\nname = "chrono-pages"\nrepo = "{self.owner}"\nversion = "1.0.0"\n'
                                  '[managed]\npaths = ["pages/chrono/"]\n')
        if manifest:
            files[self.manifest] = "{}"
        if reader:
            files[self.suite] = ""
            files["books/one/viz/tests/dependencies.json"] = json.dumps({
                "schema": planner.DEPENDENCIES, "suites": {"reader.test.mjs": [self.manifest] if declared else []},
            })
        return SimpleNamespace(files=set(files), read=files.__getitem__, sha="fixture", _blob_ids=files,
                               toml=lambda path: planner.tomllib.loads(files.get(path, "")),
                               json=lambda path: json.loads(files[path]))

    def test_installed_metadata_selects_only_layer_regressions(self):
        installed, absent = self.tree(), self.tree(config=False, manifest=False)
        for current, previous in ((installed, installed), (absent, installed), (installed, absent)):
            for path in (self.config, self.manifest):
                with self.subTest(path=path, present=path in current.files, previously=path in previous.files):
                    selected = planner.impact(current, previous, [path], repo="example/book")
                    self.assertEqual(selected["unit_tests"], ["test_template_layers.LayersTests"])
                    self.assertEqual(selected["reasons"], [f"template layer metadata: {path}"])
                    self.assertFalse(selected["site"])
                    for key in ("layer_manifests", "exports", "books", "browser_tests", "suites", "films", "slides"):
                        self.assertEqual(selected[key], [], key)

    def test_layer_metadata_keeps_a_reader_declared_at_either_endpoint(self):
        declared = self.tree(reader=True, declared=True)
        absent = self.tree(reader=True, manifest=False)
        for current, previous in ((absent, declared), (declared, absent)):
            selected = planner.impact(current, previous, [self.manifest], repo="example/book")
            self.assertEqual(selected["suites"], [self.suite])
            self.assertTrue(selected["checks"]["structure"])
            self.assertEqual(selected["browser_tests"], [])
            self.assertEqual(selected["exports"], [])

    def test_source_metadata_selects_its_own_manifest_including_partial_deletion(self):
        source = self.tree()
        for current, path in ((source, self.config), (source, self.manifest),
                              (self.tree(manifest=False), self.manifest), (self.tree(config=False), self.config)):
            selected = planner.impact(current, source, [path], repo=self.owner.upper())
            self.assertEqual(selected["layer_manifests"], ["chrono-pages"])
            self.assertFalse(selected["checks"]["manifest"])
        removed = planner.impact(self.tree(config=False, manifest=False), source, [self.config, self.manifest],
                                 repo=self.owner)
        self.assertEqual(removed["layer_manifests"], [])

    def test_layer_payload_selects_manifest_only_in_its_source_repository(self):
        tree = self.tree()
        for path, repo, expected in (
            ("pages/chrono/styles/nyx.css", self.owner, ["chrono-pages"]),
            ("pages/chrono/styles/nyx.css", "example/book", []),
            ("pages/local/home.html", self.owner, []),
        ):
            with self.subTest(path=path, repo=repo):
                result = planner.impact(tree, tree, [path], repo=repo)
                self.assertEqual(result["layer_manifests"], expected)

    def test_layer_manifest_runner_executes_the_existing_checked_command(self):
        with mock.patch.object(testing.subprocess, "run") as run:
            testing.check_layer_manifests(Path("source"), ["chrono-pages"])
            run.assert_called_once_with(["./tbook", "template", "manifest", "--layer", "chrono-pages", "--check"],
                                        cwd=Path("source"), check=True)
            run.side_effect = subprocess.CalledProcessError(1, "tbook")
            with self.assertRaises(subprocess.CalledProcessError):
                testing.check_layer_manifests(Path("source"), ["chrono-pages"])


@unittest.skipUnless(shutil.which("node"), "node not available")
class LocalVizRunnerTests(unittest.TestCase):
    setUp = fixtures.AffectedPlanTest.setUp
    git = fixtures.AffectedPlanTest.git
    write = fixtures.AffectedPlanTest.write
    commit = fixtures.AffectedPlanTest.commit

    def run_viz(self, *args, **env):
        return subprocess.run(["node", str(Path(__file__).parents[1] / "node/viz-test.mjs"), *args],
                              cwd=self.root, capture_output=True, text=True, timeout=60,
                              env={**os.environ, "TBOOK_ROOT": str(self.root), "TBOOK_PYTHON": sys.executable, **env})

    def listed(self, *args):
        run = self.run_viz(*args, "--list")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout.strip().splitlines()

    def test_default_limits_committed_changes_and_book_arguments_filter_them(self):
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        self.write("books/one/viz/a/model.js", "export const n=2;\n")
        self.commit()
        owner = "books/one/viz/tests/a.test.mjs"
        self.assertEqual(self.listed(), [owner])
        self.assertEqual(self.listed("one"), [owner])
        self.assertEqual(self.listed("two"), [])
        self.assertEqual(self.listed("--base", "HEAD"), [])
        self.assertEqual(self.listed("--shard", "2/2"), [])

    def test_staged_unstaged_and_untracked_inputs_match_the_shared_selector(self):
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        self.write("books/one/viz/a/model.js", "export const n=2;\n")
        self.git("add", "books/one/viz/a/model.js")
        self.write("books/one/viz/b/model.js", "export const n=2;\n")
        self.write("books/two/viz/a/new.js", "export const n=2;\n")
        expected = [f"books/{book}/viz/tests/{ident}.test.mjs" for book, ident in
                    (("one", "a"), ("one", "b"), ("two", "a"))]
        self.assertEqual(self.listed(), expected)
        old, current, changed = testing.working_changes(self.root, "origin/main")
        self.assertEqual(self.listed(), planner.impact(current, old, changed)["suites"])

    def test_shared_module_selects_only_its_actual_readers(self):
        self.write("theme/viz/shared.js", "export const n=1;\n")
        self.write("books/two/viz/tests/a.test.mjs", 'import "../../../../theme/viz/shared.js";\n')
        self.git("update-ref", "refs/remotes/origin/main", self.commit())
        self.write("theme/viz/shared.js", "export const n=2;\n")
        self.assertEqual(self.listed(), ["books/two/viz/tests/a.test.mjs"])

    def test_clean_and_documentary_changes_exit_without_starting_suites(self):
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        for edited in (False, True):
            if edited:
                self.write("docs/PUBLISHING.md", "新说明\n")
            run = self.run_viz("--slow")
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("no affected visualization suites", run.stdout)
            self.assertNotIn("=== books/", run.stdout)

    def test_default_executes_only_the_affected_child_with_slow_frames_and_report(self):
        for book in ("one", "two"):
            for ident in ("a", "b"):
                self.write(f"books/{book}/viz/tests/{ident}.test.mjs", "throw new Error('unrelated suite ran');\n")
        owner = "books/one/viz/tests/a.test.mjs"
        self.write(owner, 'console.log("frames="+process.env.VIZ_SLOW_FRAMES);\n')
        self.git("update-ref", "refs/remotes/origin/main", self.commit())
        self.write("books/one/viz/a/model.js", "export const n=2;\n")
        report = self.root / ".git/result.json"
        run = self.run_viz("--slow", "--report", str(report))
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("frames=1000", run.stdout)
        self.assertIn("1/1 suites passed", run.stdout)
        data = json.loads(report.read_text())
        self.assertEqual([row["unit"] for row in data["results"]], [owner])
        self.assertEqual(data["frames"], 1000)

    def test_missing_base_fails_without_full_fallback_and_full_needs_no_git_history(self):
        run = self.run_viz("--list")
        self.assertEqual(run.returncode, 2)
        self.assertIn("--base <ref>", run.stderr)
        self.assertNotIn("=== books/", run.stdout)
        self.assertEqual(self.listed("--full", "one"),
                         [f"books/one/viz/tests/{ident}.test.mjs" for ident in ("a", "b")])
        shutil.rmtree(self.root / ".git")
        self.assertEqual(len(self.listed("--full")), 4)

    def test_explicit_ci_selection_bypasses_git_but_rejects_ambiguous_modes(self):
        owner = "books/two/viz/tests/b.test.mjs"
        run = self.run_viz("--selection-env", "CI_ITEMS", "--list", CI_ITEMS=json.dumps([owner]))
        self.assertEqual((run.returncode, run.stdout.strip()), (0, owner), run.stderr)
        for args in (("--full",), ("--base", "HEAD")):
            run = self.run_viz("--selection-env", "CI_ITEMS", *args, "--list", CI_ITEMS="[]")
            self.assertEqual(run.returncode, 2)
        self.assertEqual(self.run_viz("--base").returncode, 2)


class FixtureInputsTests(unittest.TestCase):
    def test_hidden_example_assets_are_prepared_only_in_the_source_repository(self):
        hidden_site = mock.Mock()
        hidden_site.hidden_by.return_value = "example-*"
        fixture_path = mock.MagicMock()
        (fixture_path / "example-monograph" / "book.toml").is_file.return_value = True
        with mock.patch("example_support.config.load_site", return_value=hidden_site), \
             mock.patch("example_support.paths.BOOKS", new=fixture_path), \
             mock.patch("example_support.template._origin_repo", return_value="owner/books"), \
             mock.patch("example_inputs.figure.build") as build:
            self.assertFalse(example_fixture())
            prepare()
            build.assert_not_called()
        with mock.patch("example_support.config.load_site", return_value=hidden_site), \
             mock.patch("example_support.paths.BOOKS", new=fixture_path), \
             mock.patch("example_support.template._origin_repo", return_value=DEFAULT_REPO):
            self.assertTrue(example_fixture())

    def test_film_starter_changes_select_solid_film_checks_without_host_books(self):
        source = "tools/tests/test_film_solid.py"
        tree = mock.Mock(spec=["files", "read"], files={source})
        tree.read.return_value = """
import unittest
class PageAssemblyTest(unittest.TestCase):
    def test_assembly(self): pass
class SolidShotInTheBrowser(unittest.TestCase):
    def test_render(self): pass
"""
        browsers = testing.browser_regressions({}, set(), source=True)
        selected = testing.select(tree, None, ["templates/film/film.json"], browsers=browsers)
        self.assertEqual(selected["unit_tests"], ["test_film_solid.PageAssemblyTest"])
        self.assertEqual(selected["browser_tests"], ["test_film_solid.SolidShotInTheBrowser"])


class BrowserPlanningTests(unittest.TestCase):
    hidden = 'hide = ["example-*"]'
    partial = 'hide = ["example-monograph"]'
    monograph = "books/example-monograph/"
    primer = "books/example-primer/"
    owner = "owner/books"
    config = f'[template]\nrepo="{DEFAULT_REPO}"\nversion="1.31.0"\n[managed]\npaths=["tools/"]'

    def tree(self, settings="", *, hide=None, extra=None):
        files = {
            "site.toml": f"[books]\n{self.hidden if hide is None else hide}\n{settings}",
            "template.toml": self.config,
            self.monograph + "book.toml": "",
            self.monograph + "slides/overview/slides.md": "# title",
            self.monograph + "figures/model.py": "pass",
            self.monograph + "films/model/film.json": '{"solid": true}',
            self.monograph + "viz/model/index.html": "",
            self.primer + "book.toml": "[outputs]\nepub=false\npdf=false",
            "tools/tests/test_html.py": "class BookTomlTest(TestCase):\n def test_book(self): pass\n",
        }
        for ident in testing.BROWSER:
            module, cls = ident.split(".")
            source = f"tools/tests/{module}.py"
            files[source] = files.get(source, "") + f"class {cls}(TestCase):\n def test_run(self): pass\n"
        files.update(extra or {})
        return SimpleNamespace(root=Path("."), sha="a" * 40, files=set(files), read=files.__getitem__, _blob_ids=files,
                               toml=lambda name: planner.tomllib.loads(files.get(name, "")),
                               json=lambda name: json.loads(files[name]))

    def test_hidden_unused_and_source_regressions(self):
        tree = self.tree()
        path = self.monograph + "figures/model.py"
        hidden = planner.impact(tree, tree, [path], repo=self.owner)
        self.assertFalse(hidden["site"])
        self.assertFalse(any(hidden["checks"].values()))
        source = planner.impact(tree, tree, [path], repo=DEFAULT_REPO)
        self.assertIn("test_html.BookTomlTest", source["unit_tests"])
        self.assertTrue(source["checks"]["compat"])
        for repo, count in ((self.owner, 0), (DEFAULT_REPO, len(testing.BROWSER) - 1)):
            selected = planner.impact(tree, tree, ["package-lock.json"], repo=repo)
            self.assertEqual(len(selected["browser_tests"]), count)
            for kind in ("books", "exports", "slides", "films", "suites"):
                self.assertEqual(selected[kind], [], kind)
            self.assertFalse(selected["checks"]["slides_static"])
            self.assertFalse(selected["checks"]["viz_static"])

    def test_site_css_schedules_catalog_layout_for_visible_download_only_books(self):
        path = "theme/site/site.css"
        layout = "test_site.BrowserLayoutTest"
        cases = {
            "pdf": "[outputs]\nhtml=false\npdf=true\nepub=false",
            "epub": "[outputs]\nhtml=false\npdf=false\nepub=true",
            "hidden-only": None,
        }
        for output, metadata in cases.items():
            with self.subTest(output=output):
                extra = {} if metadata is None else {"books/paper/book.toml": metadata}
                old = self.tree(extra={**extra, path: ".book { gap: 1rem; }"})
                current = self.tree(extra={**extra, path: ".book { gap: 2rem; }"})
                result = self.plan(current, old, [path])
                selected = result["selections"]["normal"]
                expected = [layout] if metadata is not None else []
                self.assertTrue(selected["site"])
                self.assertEqual(selected["browser_tests"], expected)
                self.assertEqual([item for row in result["browser"] for item in row["items"]], expected)
                self.assertEqual(result["tasks"]["browser"], bool(expected))
                for key in ("books", "exports", "slides", "films", "suites"):
                    self.assertEqual(selected[key], [], key)

    def test_visibility_changes_preserve_the_current_product(self):
        both, partial, none = self.tree(hide="hide=[]"), self.tree(hide=self.partial), self.tree()
        selected = planner.impact(partial, both, ["site.toml"], repo=self.owner)
        self.assertTrue(selected["site"])
        self.assertTrue(selected["checks"]["structure"])
        self.assertEqual(selected["books"], [])
        self.assertEqual(selected["exports"], [])
        self.assertEqual(selected["browser_tests"], [])
        selected = planner.impact(partial, partial, ["package-lock.json"], repo=self.owner)
        self.assertEqual(selected["browser_tests"], ["test_site.BrowserLayoutTest"])
        selected = planner.impact(both, partial, ["site.toml"], repo=self.owner)
        self.assertEqual(selected["books"], ["example-monograph"])
        self.assertEqual({item["book"] for item in selected["exports"]}, {"example-monograph"})
        self.assertEqual(selected["slides"], ["example-monograph/overview"])
        self.assertEqual(selected["films"], ["example-monograph/model"])
        self.assertIn("test_buildcache.BuildIntegrationTests", selected["browser_tests"])
        registry = self.monograph + "viz/visualizations.json"
        extra = {registry: '{"visualizations":[{"id":"model","status":"live"}]}'}
        current, previous = self.tree(hide="hide=[]", extra=extra), self.tree(hide=self.partial, extra=extra)
        rows = planner.image_shards(current, selected["exports"], previous=previous, paths=["site.toml"])
        self.assertEqual([item for row in rows for item in row["items"]], ["example-monograph/model"])
        selected = planner.impact(partial, none, ["site.toml"], repo=self.owner)
        self.assertEqual(selected["books"], ["example-primer"])
        self.assertEqual(selected["browser_tests"], ["test_site.BrowserLayoutTest"])

    def test_a_visible_solid_film_uses_the_shared_solid_renderer(self):
        tree = self.tree(extra={
            "books/paper/book.toml": "[outputs]\nhtml=false\nepub=false\npdf=false",
            "books/paper/films/scene/film.json": '{"solid": true}',
        })
        selected = planner.impact(tree, tree, ["theme/viz/solid-core.js"], repo=self.owner)
        self.assertEqual(selected["browser_tests"], [
            "test_film_solid.SolidShotInTheBrowser",
            "test_viz_solid.SolidInTheBrowser",
            "test_viz_solid.SolidProgramsInTheBrowser",
        ])

    def test_hidden_input_still_selects_a_live_reader_from_either_endpoint(self):
        path = self.monograph + "viz/model/shared.js"
        prefix = "books/own/viz/tests/"
        suite = prefix + "model.test.mjs"
        extra = {"books/own/book.toml": "", path: "", suite: ""}
        def tree(inputs, text):
            return self.tree(extra={**extra, path: text, suite: f"// {text}", prefix + "dependencies.json": json.dumps({
                "schema": planner.DEPENDENCIES, "suites": {"model.test.mjs": inputs},
            })})
        reader, other = tree([path], "before"), tree([], "after")
        for current, previous in ((reader, other), (other, reader)):
            selection = planner.impact(current, previous, [path], repo=self.owner)
            self.assertEqual(selection["suites"], [suite])
            self.assertEqual(selection["books"], ["own"])
            self.assertEqual(selection["unit_tests"], [])

    def plan(self, head, old, changed, *, repo=None):
        with mock.patch.object(planner, "Tree", side_effect=lambda root, ref: old if ref == "base" else head), \
             mock.patch.object(planner, "changed_paths", return_value=changed), \
             mock.patch.object(planner, "ancestor", return_value=True), \
             mock.patch.object(planner, "signature", return_value="signature"):
            return planner.plan(Path("."), event="workflow_dispatch", payload={}, repo=repo or self.owner,
                                branch="main", ref="refs/heads/main", base="base")

    def test_standalone_edits_in_an_empty_downstream_select_no_books_jobs(self):
        old = self.tree()
        for path in ("lean/proofs/demo/Solution.lean", "manuscript/note.tex"):
            with self.subTest(path=path):
                head = self.tree(extra={path: ""})
                result = self.plan(head, old, [path])
                self.assertFalse(any(result["tasks"].values()))
                self.assertFalse(result["selections"]["normal"]["site"])
                self.assertEqual(result["selections"]["normal"]["unit_tests"], [])
                planner.verify_results(result, {"plan": {"result": "success"}, "validate": {"result": "skipped"}})

    def test_empty_downstream_keeps_unknown_inputs_with_a_post_build_hook(self):
        path = "project/input.dat"
        hook = '[site]\npost_build = ["python3", "docs/project/post_build.py", "project/input.dat"]'
        old = self.tree(extra={path: "before"})
        head = self.tree(extra={path: "after"})
        hooked_old = self.tree(hook, extra={path: "before"})
        hooked_head = self.tree(hook, extra={path: "after"})
        for name, current, previous in (
            ("both", hooked_head, hooked_old), ("head", hooked_head, old), ("base", head, hooked_old),
        ):
            with self.subTest(hook_at=name):
                result = self.plan(current, previous, [path])
                selected = result["selections"]["normal"]
                self.assertTrue(result["tasks"]["validate"])
                self.assertTrue(selected["site"])
                self.assertEqual(selected["reasons"], [f"unknown impact: {path}"])
                for key in ("books", "exports", "browser_tests", "suites", "films", "slides"):
                    self.assertEqual(selected[key], [], key)

    def test_unknown_edits_keep_live_and_template_readers(self):
        path = "project/input.dat"
        visible = self.tree(hide="hide=[]")
        mounted = self.tree(extra={"site.toml": '[books]\nhide=["example-*"]\n[site.mounts]\nproject="project"'})
        static = self.tree(extra={"static/index.html": ""})
        owns_path = self.config.replace('"tools/"', '"project/"')
        managed = self.tree(extra={"template.toml": owns_path})
        layer = self.tree(extra={"template.d/project.toml": owns_path})
        invalid = self.tree(extra={"template.toml": '[template]\nversion="1.31.0"'})
        empty = self.tree()
        endpoints = {"visible": visible, "static": static, "managed": managed, "layer": layer, "invalid": invalid}
        for name, endpoint in endpoints.items():
            for head, old in ((endpoint, empty), (empty, endpoint)):
                with self.subTest(endpoint=name, reverse=head is empty):
                    selected = planner.impact(head, old, [path], repo=self.owner)
                    self.assertTrue(selected["checks"]["unit"])
        for head, old in ((mounted, empty), (empty, mounted)):
            selected = planner.impact(head, old, [path], repo=self.owner)
            self.assertTrue(selected["site"])
            self.assertEqual(selected["unit_tests"], [])
        self.assertTrue(planner.impact(empty, empty, [path], repo=DEFAULT_REPO)["checks"]["unit"])
        self.assertTrue(planner.impact(empty, empty, [path], full=True, repo=self.owner)["checks"]["unit"])
        self.assertTrue(planner.impact(empty, empty, ["template.toml"], repo=self.owner)["checks"]["unit"])
        self.assertTrue(planner.impact(empty, empty, ["tools/tests/test_html.py"], repo=self.owner)["checks"]["unit"])

    def test_empty_downstream_keeps_a_tool_test_with_a_matching_input(self):
        path = "project_state.py"
        old = self.tree(extra={
            path: "state = 1",
            "tools/tests/test_state.py": "import project_state\nclass StateTest(TestCase):\n def test_state(self): pass\n",
        })
        selected = planner.impact(old, old, [path], repo=self.owner)
        self.assertEqual(selected["unit_tests"], ["test_state.StateTest"])
        self.assertFalse(selected["site"])

    def test_shard_ceiling_and_empty_output(self):
        old = self.tree()
        for maximum in (None, 1, 3, 30):
            with self.subTest(maximum=maximum):
                settings = "" if maximum is None else f"[ci]\ntool_browser_shards={maximum}"
                current = self.tree(settings)
                result = self.plan(current, old, ["site.toml", "package-lock.json"], repo=DEFAULT_REPO)
                tests = result["selections"]["normal"]["browser_tests"]
                shards = result["browser"]
                self.assertEqual(len(tests), len(testing.BROWSER) - 1)
                self.assertEqual(len(shards), min(len(tests), maximum or 8))
                self.assertTrue(all(row["items"] for row in shards))
                self.assertEqual(sorted(item for row in shards for item in row["items"]), tests)
                self.assertTrue(result["tasks"]["browser"])
                result = self.plan(current, old, ["site.toml"])
                self.assertFalse(any(result["tasks"].values()))
                self.assertEqual(result["browser"], [])
                self.assertFalse(result["selections"]["normal"]["site"])
                planner.verify_results(result, {"plan": {"result": "success"}, "browser": {"result": "skipped"}})

    def test_invalid_shard_ceiling_rejects_a_plan_with_no_browser_work(self):
        old = self.tree()
        for value in ("0", "-1", "true", '"3"', "3.0", "[]", "{ count = 3 }"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "tool_browser_shards.*positive integer"):
                self.plan(self.tree(f"[ci]\ntool_browser_shards={value}"), old, ["site.toml"])

    def test_shard_setting_ignores_broad_site_dependencies_but_keeps_real_changes(self):
        prefix = "books/paper/viz/tests/"
        suite = prefix + "reader.test.mjs"
        extra = {
            "books/paper/book.toml": "", suite: "",
            prefix + "dependencies.json": json.dumps({
                "schema": planner.DEPENDENCIES, "suites": {"reader.test.mjs": ["site.toml"]},
            }),
        }
        old = self.tree(extra=extra)
        current = self.tree("[ci]\ntool_browser_shards=2", extra=extra)
        selected = planner.impact(current, old, ["site.toml"], repo=self.owner)
        self.assertEqual(selected["suites"], [])
        self.assertFalse(selected["site"])
        selected = planner.impact(current, old, [suite, "site.toml"], repo=self.owner)
        self.assertEqual(selected["suites"], [suite])


class SelectionTests(unittest.TestCase):
    setUp = fixtures.AffectedPlanTest.setUp
    git = fixtures.AffectedPlanTest.git
    write = fixtures.AffectedPlanTest.write
    commit = fixtures.AffectedPlanTest.commit

    def views(self):
        return planner.Tree(self.root, self.commit()), planner.Tree(self.root, self.base)

    def test_static_changes_select_site_assembly_only(self):
        path = "static/cinema/index.html"
        self.write(path, "<!doctype html><title>Cinema</title>")
        self.write("tools/tests/test_site.py", "import unittest\n"
                   "class BrowserLayoutTest(unittest.TestCase):\n def test_layout(self): pass\n")
        head, old = self.views()
        for current, previous in ((head, old), (old, head)):
            selected = planner.impact(current, previous, [path])
            self.assertTrue(selected["site"])
            self.assertEqual(selected["reasons"], [f"static site input: {path}"])
            for key in ("books", "unit_tests", "browser_tests", "suites", "films", "slides", "exports"):
                self.assertEqual(selected[key], [], key)

    def test_declared_site_sources_select_publication_from_either_endpoint(self):
        def tree(home, mount, route):
            data = {"site": {"homepage": home, "stylesheet": f"{route}/theme.css",
                             "mounts": {route: mount}}}
            return SimpleNamespace(files={"site.toml"}, toml=lambda name: data)

        old = tree("pages/home.html", "pages/old", "project")
        head = tree("pages/welcome.html", "pages/new", "project/v2")
        for path in ("pages/home.html", "pages/welcome.html", "pages/old/index.html", "pages/new/theme.css"):
            with self.subTest(path=path):
                selected = planner.impact(head, old, [path])
                self.assertTrue(selected["site"])
                self.assertEqual(selected["reasons"], [f"configured site input: {path}"])
                for key in ("books", "unit_tests", "browser_tests", "suites", "films", "slides", "exports"):
                    self.assertEqual(selected[key], [], key)
        self.assertEqual(planner.impact(head, old, ["site.toml"])["reasons"],
                         ["site page configuration: site.toml"])

    def test_python_dependency_selects_its_test_and_preserves_removed_imports(self):
        self.write("tools/tbook/model.py", "n=1\n")
        self.write("tools/tests/test_model.py", "import unittest\nfrom tbook import model\n"
                   "class ModelTest(unittest.TestCase):\n def test_model(self): pass\n")
        self.base = self.commit()
        self.write("tools/tests/test_model.py", "import unittest\n"
                   "class ModelTest(unittest.TestCase):\n def test_model(self): pass\n")
        head, old = self.views()
        selected = testing.select(head, old, ["tools/tbook/model.py"], browsers=())
        self.assertEqual(selected["unit_tests"], ["test_model.ModelTest"])
        self.assertEqual(selected["browser_tests"], [])

    def test_ci_tool_edit_does_not_run_epub_or_visualization_browsers(self):
        self.write("tools/tests/test_export_layout.py", "import unittest\n"
                   "class EpubLayoutTest(unittest.TestCase):\n def test_layout(self): pass\n")
        self.write("tools/ci/plan.py", "pass\n")
        head, old = self.views()
        selected = planner.impact(head, old, ["tools/ci/plan.py"])
        self.assertEqual(selected["browser_tests"], [])
        self.assertEqual(selected["suites"], [])
        selected = planner.impact(head, old, ["theme/epub/style.css"])
        self.assertEqual(selected["browser_tests"], ["test_export_layout.EpubLayoutTest"])

    def test_toolchain_image_workflow_edit_has_no_unrelated_browser_consumers(self):
        self.write(".github/workflows/toolchain-image.yml", "name: Toolchain image\n")
        head, old = self.views()
        selected = planner.impact(head, old, [".github/workflows/toolchain-image.yml"])
        self.assertEqual(selected["browser_tests"], [])
        self.assertEqual(selected["suites"], [])
        self.assertEqual(selected["films"], [])
        self.assertEqual(selected["exports"], [])

    def test_local_runner_regressions_follow_the_node_entrypoint(self):
        self.write("tools/tests/test_ci_testing.py", "import unittest\n"
                   "class LocalVizRunnerTests(unittest.TestCase):\n def test_runner(self): pass\n")
        head, old = self.views()
        selected = testing.select(head, old, ["tools/node/viz-test.mjs"], browsers=())
        self.assertIn("test_ci_testing.LocalVizRunnerTests", selected["unit_tests"])

    def test_collaboration_files_keep_declared_readers_without_unrelated_outputs(self):
        metadata = [".github/ISSUE_TEMPLATE/bug.yml", ".github/pull_request_template.md",
                    ".github/workflows/pr-conventions.yml", ".github/workflows/template-sync.yml",
                    ".github/workflows/trureturing-bump.yml"]
        for path in metadata:
            self.write(path, "name: collaboration\n")
        head, old = self.views()
        for path in metadata:
            with self.subTest(path=path):
                selected = planner.impact(head, old, [path])
                for key in ("browser_tests", "suites", "films", "slides", "exports", "books"):
                    self.assertEqual(selected[key], [], key)
        deps = json.loads(head.read("books/one/viz/tests/dependencies.json"))
        deps["suites"]["a.test.mjs"].append(metadata[0])
        self.write("books/one/viz/tests/dependencies.json", json.dumps(deps))
        head, old = self.views()
        self.assertEqual(planner.impact(head, old, [metadata[0]])["suites"],
                         ["books/one/viz/tests/a.test.mjs"])

    def test_site_browser_regression_is_separate_from_unrelated_python_imports(self):
        self.write("tools/tests/test_site.py", "import unittest\nfrom tbook import cli\n"
                   "class BrowserLayoutTest(unittest.TestCase):\n def test_layout(self): pass\n")
        self.write("tools/tbook/cli.py", "pass\n")
        head, old = self.views()
        selected = planner.impact(head, old, ["tools/tbook/cli.py"])
        self.assertNotIn("test_site.BrowserLayoutTest", selected["unit_tests"])
        self.assertEqual(selected["browser_tests"], [])
        selected = planner.impact(head, old, ["theme/mdbook/tr-book.css"])
        self.assertEqual(selected["browser_tests"], ["test_site.BrowserLayoutTest"])

    def test_starter_browser_regressions_follow_the_template_and_scaffolder(self):
        self.write("tools/tests/test_viz.py", "import unittest\n"
                   "class RailGate(unittest.TestCase):\n def test_starter(self): pass\n")
        head, old = self.views()
        for path in ("templates/viz/main.js", "templates/viz/index.html", "tools/tbook/viz.py"):
            with self.subTest(path=path):
                selected = planner.impact(head, old, [path])
                self.assertNotIn("test_viz.RailGate", selected["unit_tests"])
                self.assertEqual(selected["browser_tests"], ["test_viz.RailGate"])

    def test_citation_dependencies_follow_both_endpoints_and_ignore_fenced_examples(self):
        deps = {"schema": planner.DEPENDENCIES, "suites": {
            "a.test.mjs": ["@citations"], "b.test.mjs": ["@citations"]}}
        path = "books/one/zh/chapter.md"
        self.write("books/one/viz/tests/dependencies.json", json.dumps(deps))
        self.base = self.commit()
        self.write(path, '::: {.viz src="b" height="600"}\n:::\n\n```markdown\n::: {.viz src="a"}\n```\n')
        head, old = self.views()
        selected = planner.impact(head, old, [path])
        self.assertEqual(selected["suites"], [f"books/one/viz/tests/{x}.test.mjs" for x in ("a", "b")])
        selected = planner.impact(head, head, [path])
        self.assertEqual(selected["suites"], ["books/one/viz/tests/b.test.mjs"])

    def test_summary_selects_changed_citation_order_and_explicit_readers(self):
        book = "books/one/"
        toc = book + "zh/SUMMARY.md"
        self.write(book + "viz/tests/dependencies.json", json.dumps({"schema": planner.DEPENDENCIES, "suites": {
            "a.test.mjs": ["@citations"], "b.test.mjs": [book + "zh/SUM*.md"]}}))
        self.write(book + "zh/next.md", '::: {.viz src="a" preset="next"}\n:::\n')
        self.write(book + "zh/text.md", "# Text\n")
        first = "- [First](chapter.md)\n"
        second = "- [Second](next.md)\n"
        self.write(toc, first + second)
        self.base = self.commit()
        for summary_text, expected in ((first + "- [Text](text.md)\n" + second, ["b"]),
                                       (second + first, ["a", "b"]), (second, ["a", "b"])):
            with self.subTest(summary_text=summary_text):
                self.write(toc, summary_text)
                head, old = self.views()
                selected = planner.impact(head, old, [toc])
                self.assertEqual(selected["suites"], [book + f"viz/tests/{s}.test.mjs" for s in expected])
                self.assertTrue(selected["exports"])

    def test_new_summary_does_not_replay_unchanged_readers_but_keeps_changed_inputs(self):
        dep = "books/one/viz/tests/dependencies.json"
        (self.root / dep).unlink()
        self.base = self.commit()
        self.write(dep, json.dumps({"schema": planner.DEPENDENCIES, "suites": {
            "a.test.mjs": ["@citations"], "b.test.mjs": ["@citations"]}}))
        head, old = self.views()
        self.assertEqual(planner.impact(head, old, ["tools/ci/plan.py"])["suites"], [])
        self.write("books/one/viz/a/model.js", "export const n=3;\n")
        head, old = self.views()
        self.assertEqual(planner.impact(head, old, ["books/one/viz/a/model.js"])["suites"],
                         ["books/one/viz/tests/a.test.mjs"])

    def test_refined_chapter_summary_applies_to_unchanged_old_reader(self):
        dep = "books/one/viz/tests/dependencies.json"
        path = "books/one/zh/other.md"
        self.write(dep, json.dumps({"schema": planner.DEPENDENCIES, "suites": {
            "a.test.mjs": ["books/one/zh/*.md"], "b.test.mjs": ["books/one/zh/*.md"]}}))
        self.write(path, '# Other\n::: {.viz src="b"}\n:::\n')
        self.base = self.commit()
        self.write(dep, json.dumps({"schema": planner.DEPENDENCIES, "suites": {
            "a.test.mjs": ["@citations"], "b.test.mjs": ["@citations"]}}))
        self.write(path, '# Changed other\n::: {.viz src="b"}\n:::\n')
        head, old = self.views()
        self.assertEqual(planner.impact(head, old, [path])["suites"], ["books/one/viz/tests/b.test.mjs"])
        # An edited reader cannot use the corrected summary to discard its old reads.
        self.write("books/one/viz/a/model.js", "export const n=3;\n")
        head, old = self.views()
        self.assertEqual(planner.impact(head, old, [path])["suites"],
                         [f"books/one/viz/tests/{x}.test.mjs" for x in ("a", "b")])

    def test_generated_book_data_only_selects_actual_film_readers(self):
        path = "books/one/data/statistics.json"
        self.write(path, '{}\n')
        head, old = self.views()
        self.assertEqual(planner.impact(head, old, [path])["films"], [])
        self.write("books/one/films/001-film/scenes.js", "const load = url => import(url);\n")
        head, old = self.views()
        self.assertEqual(planner.impact(head, old, [path])["films"], ["one/001-film"])

    def test_local_list_includes_staged_unstaged_and_untracked_inputs_without_running(self):
        self.write("tools/test.py", "n=2\n")
        self.git("add", "tools/test.py")
        self.write("docs/PUBLISHING.md", "changed\n")
        self.write("tools/tests/test_new.py", "import unittest\n"
                   "class NewTest(unittest.TestCase):\n def test_new(self): pass\n")
        old, head, changed = testing.working_changes(self.root, self.base)
        self.assertEqual(changed, ["docs/PUBLISHING.md", "tools/test.py", "tools/tests/test_new.py"])
        selected = testing.select(head, old, changed, browsers=())
        self.assertIn("test_new.NewTest", selected["unit_tests"])
        self.assertIn("test_template.ExampleTest", selected["unit_tests"])
        self.assertEqual(selected["browser_tests"], [])

    def test_required_browser_skip_is_a_failure(self):
        with mock.patch("unittest.defaultTestLoader.loadTestsFromNames", return_value=unittest.TestSuite()), \
             mock.patch("unittest.TextTestRunner.run", return_value=mock.Mock(skipped=[("test", "missing")],
                                                                            wasSuccessful=lambda: True)):
            with self.assertRaises(SystemExit):
                testing.run_tests(["test_export_layout.EpubLayoutTest"], required=True)

    def test_canonical_cache_browser_fixture_requires_a_visible_book(self):
        self.write("tools/tests/test_buildcache.py", "import unittest\n"
                   "class BuildIntegrationTests(unittest.TestCase):\n def test_build(self): pass\n")
        self.write("books/example-monograph/book.toml", '[book]\neditions=["en"]\n')
        self.base = self.commit()
        ident = "test_buildcache.BuildIntegrationTests"
        head = old = planner.Tree(self.root, self.base)
        self.assertIn(ident, planner.impact(head, old, ["tools/tbook/build.py"])["browser_tests"])
        for hidden in ('[books]\nhide=["example-*"]\n', '[books]\nhide=["example-monograph"]\n'):
            self.write("site.toml", hidden)
            head, old = self.views()
            for full in (False, True):
                self.assertNotIn(ident, planner.impact(head, old, ["tools/tbook/build.py"], full=full)["browser_tests"])
        self.assertIn(ident, planner.impact(old, head, ["site.toml"])["browser_tests"])
        (self.root / "books/example-monograph/book.toml").unlink()
        head, old = self.views()
        self.assertNotIn(ident, planner.impact(head, old, ["tools/tbook/build.py"], full=True)["browser_tests"])

    def test_missing_artifact_uses_a_successful_tree_and_preserves_pending_source_changes(self):
        self.write("books/one/viz/a/model.js", "export const n=2;\n")
        self.commit()
        self.write("docs/PUBLISHING.md", "new\n")
        self.commit()
        revision = mock.Mock(return_value=self.base)
        result = planner.plan(self.root, event="push", payload={}, repo="owner/books", branch="main",
                              ref="refs/heads/main", get_baseline=lambda *a: None, get_revision=revision)
        self.assertEqual(result["selections"]["normal"]["suites"], ["books/one/viz/tests/a.test.mjs"])
        self.assertIsNone(result["coverage"]["normal"]["inherited"])
        self.assertEqual(result["coverage"]["normal"]["comparison"], self.base)
        self.assertEqual([call.args[3] for call in revision.call_args_list], ["ci", "pages"])

    def test_no_comparison_history_fails_instead_of_selecting_all_browsers(self):
        self.git("checkout", "-q", self.base + "^")
        with self.assertRaisesRegex(ValueError, "cannot determine changed scope"):
            planner.plan(self.root, event="push", payload={}, repo="owner/books", branch="main",
                         ref="refs/heads/main", get_baseline=lambda *a: None)

    def test_revision_lookup_rejects_foreign_and_failed_producers_without_artifacts(self):
        valid = dict(id=17, workflow_id=3, head_repository={"full_name": "owner/books"}, head_branch="main",
                     event="push", status="completed", conclusion="success", head_sha=self.base)
        def api(endpoint):
            if endpoint.endswith("/ci.yml"):
                return dict(id=3, path=".github/workflows/ci.yml")
            return {"workflow_runs": [dict(valid, id=18, conclusion="failure"),
                                     dict(valid, id=19, head_repository={"full_name": "fork/books"}), valid]}
        with mock.patch.object(planner, "api", side_effect=api):
            self.assertEqual(planner.trusted_revision(self.root, "owner/books", "main", "ci", "HEAD"), self.base)
