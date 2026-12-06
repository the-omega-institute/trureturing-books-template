"""Shared local/CI test selection. Python imports and explicit resource reads are inputs."""
from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
from pathlib import Path, PurePosixPath
import subprocess
import sys

from tbook import template

# Non-Python reads and dynamically loaded modules cannot be recovered from imports.
# Keep these alongside the selector; new test constructors must declare such reads.
EXTRA = {
    "test_ci*": ["tools/ci/**", ".github/**"],
    "test_ci_testing": ["tools/node/viz-test.mjs"],
    "test_pr_conventions": [".github/workflows/pr-conventions.yml"],
    "test_template*": ["template.toml", "tools/migrations/**", "templates/**"],
    "test_migration*": ["tools/migrations/**"],
    "test_container": ["tools/container/**", ".github/**"],
    "test_verification": [".github/**"],
    "test_*pandoc": ["tools/filters/**", "theme/typst/**", "theme/epub/**"],
    "test_export_layout": ["tools/filters/**", "theme/epub/**", "tools/tests/epub-layout.mjs"],
    "test_pdf*": ["tools/filters/**", "theme/typst/**"],
    "test_*viz*": ["tools/node/viz*", "theme/viz/**", "templates/viz/**", "tools/tests/*harness.mjs"],
    "test_*film*": ["theme/film/**", "tools/tests/*harness.mjs"],
    "test_film_solid": ["templates/film/**"],
    "test_slides": ["theme/slides/**", "templates/slides/**", "tools/node/slides*"],
    "test_*fig*": ["tools/figkit/**", "templates/figure/**", "tools/node/figure*"],
    "test_html": ["theme/mdbook/**", "tools/node/**"],
}
BROWSER = {
    "test_slides.PrintBackdropTest": ["tools/node/slides*", "theme/slides/**", "theme/tokens.json"],
    "test_buildcache.BuildIntegrationTests": ["site.toml", "tools/tbook/build.py", "tools/tbook/buildcache.py", "tools/tbook/derived.py",
        "tools/node/viz*", "theme/**", "books/example-monograph/**"],
    "test_site.BrowserLayoutTest": ["tools/tbook/site.py", "tools/tbook/html.py", "tools/tbook/mathrender.py",
                                    "theme/mdbook/**", "theme/site/**", "theme/tokens.json", "theme/generated/**"],
    "test_export_layout.EpubLayoutTest": ["tools/tbook/pandoc.py", "tools/tbook/mathrender.py",
        "tools/filters/**", "theme/epub/**", "tools/tests/epub-layout.mjs"],
    **{f"test_viz.{name}": ["tools/tbook/viz.py", "tools/node/viz*", "theme/viz/**", "templates/viz/**"]
       for name in ("RailGate", "StageViewGate", "CitedNoteBar", "KeysGate")},
    "test_viz_runtime.RuntimeRegressions": ["tools/node/viz*", "theme/viz/**", "tools/tests/*harness.mjs"],
    "test_slides.OwnBackgroundBuildTest": ["tools/node/slides*", "theme/slides/**", "templates/slides/**"],
    **{f"test_viz_solid.{name}": ["theme/viz/solid*", "theme/viz/vendor/**", "tools/tests/*solid*harness.mjs"]
       for name in ("SolidInTheBrowser", "SolidProgramsInTheBrowser")},
    **{f"test_viz_kit.{name}": ["theme/viz/**", "tools/node/viz*", "tools/tests/kit_harness.mjs"]
       for name in ("KitInTheBrowser", "FrozenAndCapitalsGate")},
    "test_film_solid.SolidShotInTheBrowser": ["theme/film/**", "theme/viz/solid*", "theme/viz/vendor/**",
                                            "templates/film/**", "tools/tests/film_solid_harness.mjs"],
    "test_figure_shots.ShotGeometryTests": ["tools/tbook/figure.py", "tools/figkit/**",
                                          "tools/tests/figure-shots.mjs"],
}
GLOBAL = ("requirements.txt", "package.json", "package-lock.json")
EXAMPLE_READERS = {
    "test_buildcache", "test_ci_performance", "test_film", "test_film_solid", "test_followups_core",
    "test_html", "test_pandoc", "test_slides", "test_template", "test_viz", "test_viz_kit",
}
# This export/cache fixture builds the canonical book, unlike the private browser fixtures.
BROWSER_BOOKS = {"test_buildcache.BuildIntegrationTests": "example-monograph"}
BROWSER_CONSUMERS = {
    "test_site.BrowserLayoutTest": {"catalog"},
    "test_export_layout.EpubLayoutTest": {"epub"},
    "test_figure_shots.ShotGeometryTests": {"figures"},
    "test_film_solid.SolidShotInTheBrowser": {"solid_film"},
    "test_slides.PrintBackdropTest": {"slidev"},
    "test_slides.OwnBackgroundBuildTest": {"slidev"},
    "test_viz_solid.SolidInTheBrowser": {"viz", "solid_film"},
    "test_viz_solid.SolidProgramsInTheBrowser": {"viz", "solid_film"},
    **{ident: {"viz"} for ident in (
        "test_viz.RailGate", "test_viz.StageViewGate", "test_viz.CitedNoteBar", "test_viz.KeysGate",
        "test_viz_runtime.RuntimeRegressions", "test_viz_kit.KitInTheBrowser", "test_viz_kit.FrozenAndCapitalsGate",
    )},
}
RESOURCE_INPUTS = {
    "tools/tbook/pandoc.py": ["tools/filters/**", "theme/typst/**", "theme/epub/**"],
    "tools/tbook/html.py": ["theme/mdbook/**"],
    "tools/tbook/figure.py": ["tools/figkit/**"],
    "tools/tbook/theme.py": ["theme/tokens.json", "theme/generated/**"],
}


def python_inputs(tree, source):
    """Follow repository imports in both production code and reusable test fixtures."""
    if not hasattr(tree, "_python_edges"):
        tree._python_edges = {}
    seen, pending = set(), [source]
    while pending:
        p = pending.pop()
        if p in seen or p not in tree.files or not p.endswith(".py"):
            continue
        seen.add(p)
        if p in tree._python_edges:
            pending.extend(tree._python_edges[p] - seen)
            continue
        edges = set()
        parsed = ast.parse(tree.read(p), filename=p)
        package = p.removesuffix(".py").split("/")[:-1]
        for node in ast.walk(parsed):
            modules = []
            if isinstance(node, ast.Import):
                modules = [a.name.replace(".", "/") for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                prefix = "/".join(package[:len(package) - node.level + 1]) if node.level else ""
                base = "/".join(x for x in (prefix, (node.module or "").replace(".", "/")) if x)
                modules = [base, *(base + "/" + a.name for a in node.names)]
            for module in modules:
                for stem in (module, "tools/" + module, "tools/tests/" + module):
                    for candidate in (stem + ".py", stem + "/__init__.py"):
                        if candidate in tree.files:
                            edges.add(candidate)
        tree._python_edges[p] = edges
        pending.extend(edges - seen)
    return seen


def browser_regressions(books, consumers, *, source):
    """Private fixtures cover the template itself or features a library uses."""
    return {ident for ident in BROWSER if
            (BROWSER_BOOKS[ident] in books if ident in BROWSER_BOOKS
             else source or bool(BROWSER_CONSUMERS[ident] & consumers))}


def select(tree, previous, changed, *, browsers, example_fixtures=(), newly_applicable=(), full=False):
    changed = set(changed)
    tests = sorted(p for p in tree.files if p.startswith("tools/tests/test_") and p.endswith(".py"))
    ordinary, browser = [], []
    layer_metadata_changed = any(template.layer_metadata_name(p) for p in changed)
    for test in tests:
        module = PurePosixPath(test).stem
        sources = set()
        patterns = [*GLOBAL]
        for view in (tree, previous):
            if view and test in view.files:
                sources.update(python_inputs(view, test))
        for glob, extra in EXTRA.items():
            if fnmatch.fnmatchcase(module, glob):
                patterns.extend(extra)
        for source, extra in RESOURCE_INPUTS.items():
            if source in sources:
                patterns.extend(extra)
        if "example-monograph" in example_fixtures and module in EXAMPLE_READERS:
            patterns.append("books/example-monograph/**")
        if module == "test_viz_kit":
            patterns.extend(f"books/{slug}/viz/*/index.html" for slug in example_fixtures)
        layer_reader = layer_metadata_changed and module == "test_template_layers"
        affected = full or layer_reader or bool(changed & sources) or any(
            fnmatch.fnmatchcase(p, pat) for p in changed for pat in patterns)
        classes = [n for n in ast.parse(tree.read(test)).body if isinstance(n, ast.ClassDef)]
        for cls in classes:
            # Loading a fixture-only class is harmless, but do not include arbitrary helper objects.
            if not cls.bases:
                continue
            ident = module + "." + cls.name
            if ident in BROWSER:
                if ident not in browsers:
                    continue
                helpers = {p for p in sources if p.startswith("tools/tests/")}
                if full or ident in newly_applicable or bool(changed & helpers) or any(fnmatch.fnmatchcase(p, pat)
                        for p in changed for pat in (*GLOBAL, "tools/tbook/doctor.py", "tools/tbook/paths.py",
                                                   *BROWSER[ident])):
                    browser.append(ident)
            elif affected and (any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
                                  for n in cls.body) or any(isinstance(b, ast.Name) for b in cls.bases)):
                ordinary.append(ident)
    return dict(unit_tests=sorted(ordinary), browser_tests=sorted(browser))


def check_layer_manifests(root, layers):
    for layer in layers:
        subprocess.run(["./tbook", "template", "manifest", "--layer", layer, "--check"], cwd=root, check=True)


def run_tests(names, *, required=False):
    if not names:
        print("No affected tests.")
        return
    import unittest
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    if not required and any(name.split(".")[0] in EXAMPLE_READERS
                            for name in names):
        from example_inputs import prepare
        prepare()
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or (required and (result.skipped or not result.testsRun)):
        raise SystemExit(1)


class WorkingTree:
    def __init__(self, root):
        self.root, self.cache = Path(root), {}
        raw = subprocess.check_output(["git", "-C", str(root), "ls-files", "--cached", "--others",
                                       "--exclude-standard", "-z"])
        self.files = {p for p in raw.decode().split("\0")
                      if p and ((self.root / p).is_file() or (self.root / p).is_symlink())}

    @property
    def file_modes(self):
        import stat
        modes = {}
        for path in self.files:
            mode = (self.root / path).lstat().st_mode
            if stat.S_ISLNK(mode):
                modes[path] = "120000"
            elif stat.S_ISREG(mode):
                modes[path] = "100755" if mode & stat.S_IXUSR else "100644"
            else:
                raise ValueError(f"expected a regular file or symlink: {path}")
        return modes

    def read(self, name):
        if name not in self.cache:
            self.cache[name] = (self.root / name).read_text(encoding="utf-8")
        return self.cache[name]

    def toml(self, name):
        import tomllib
        return tomllib.loads(self.read(name)) if name in self.files else {}

    def json(self, name):
        return json.loads(self.read(name))


def working_changes(root, ref):
    from ci import plan
    # Compare the working tree with the branch point; include staged, unstaged and new files.
    base = subprocess.check_output(["git", "-C", str(root), "merge-base", ref, "HEAD"]).decode().strip()
    old, current = plan.Tree(root, base), WorkingTree(root)
    diff = subprocess.check_output(["git", "-C", str(root), "diff", "--no-renames", "--name-only", "-z", base, "--"])
    changed = sorted(set(diff.decode().split("\0")) - {""} | (current.files - old.files))
    return old, current, changed


def pr_check_owns_tests(root, base, repo):
    """Report the required publishing Check only for its exact native PR inputs."""
    from ci import plan
    # The publishing matrix verifies Linux. macOS has its own registered runtime.
    if (not sys.platform.startswith("linux") or os.environ.get("GITHUB_EVENT_NAME") != "pull_request"
            or os.environ.get("CHRONO_CHECK_SOURCE") != "ci"):
        return False
    revision = os.environ.get("CHRONO_WORKFLOW_REVISION")
    event_file = os.environ.get("GITHUB_EVENT_PATH")
    if not revision or not event_file:
        return False
    workflow = ".github/workflows/ci.yml"
    try:
        pr = json.loads(Path(event_file).read_text())["pull_request"]
        policy = json.loads((root / ".chrono-harness/pr-policy.json").read_text())
        required_checks = policy["required_checks"]
        manifest = template.Manifest.load(root)
        if (pr["base"]["repo"]["full_name"] != repo or os.environ.get("GITHUB_REPOSITORY") != repo
                or not isinstance(required_checks, list) or "Check" not in required_checks
                or not manifest or workflow not in manifest.files
                or manifest.files[workflow] != template.file_entry(root / workflow)):
            return False
        parents = plan.git(root, "rev-list", "--parents", "-n", "1", "HEAD").decode().split()
        # GitHub can report an empty or previous merge_commit_sha in the PR payload.
        # The CI planner checks the actual merge parents if the target branch advanced.
        event_base = pr["base"]["sha"]
        if (parents != [revision, base, pr["head"]["sha"]]
                or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", event_base)
                or (event_base != base and not plan.ancestor(root, event_base, base))
                or plan.git(root, "diff", "--name-only", base, revision, "--", workflow, ".chrono-harness/pr-policy.json")
                or plan.git(root, "status", "--porcelain", "-z", "--untracked-files=normal")):
            return False
    except (KeyError, OSError, ValueError, TypeError, template.TemplateError, subprocess.CalledProcessError):
        return False
    print("Required PR Check owns the selected unit tests, browser regressions, visualization suites and layer "
          f"manifests for {base}..{revision}. See that Check for execution results.", flush=True)
    return True


def local(args):
    from ci import plan
    root = Path(__file__).resolve().parents[2]
    old, current, changed = working_changes(root, args.base)
    repo = template._origin_repo(root)
    from ci import file_shards
    if not (args.list or args.full or args.slow) and (
            pr_check_owns_tests(root, old.sha, repo) or file_shards.owns(root, old.sha, repo)):
        return 0
    selected = plan.impact(current, old, changed, full=args.full, repo=repo)
    print(json.dumps(dict(paths=changed, **selected), ensure_ascii=False, indent=2), flush=True)
    if args.list:
        return 0
    browser_tests, suites = selected["browser_tests"], selected["suites"]
    if os.environ.get("CHRONO_CHECK_SOURCE") == "ci":
        # Native file checks run this entry point after resolving the FILEMAP.
        # Python unit fixtures use Node packages too, e.g. KaTeX for HTML tests.
        browser = bool(browser_tests or suites)
        if selected["unit_tests"] or browser:
            subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=root, check=True,
                           env={**os.environ, "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD": "1"})
        if browser:
            subprocess.run(["./node_modules/.bin/playwright", "install", "--with-deps", "chromium"],
                           cwd=root, check=True)
    ordinary_book = os.environ.pop("TBOOK_NATIVE_BOOK_CHECK", None) == "1"
    if ordinary_book and (selected["unit_tests"] or browser_tests):
        policy = json.loads((root / ".chrono-harness/verification/macos-book-runtime.json").read_text())
        if browser_tests or set(selected["unit_tests"]) - set(policy["stdlib_only"]):
            from importlib import metadata
            for line in (root / "requirements.txt").read_text().splitlines():
                requirement = line.partition("#")[0].strip()
                if requirement:
                    name, version = requirement.split("==")
                    try:
                        actual = metadata.version(name)
                    except metadata.PackageNotFoundError:
                        actual = "missing"
                    if actual != version:
                        raise ValueError(f"{sys.executable} needs {requirement}, found {actual}")
    prefix = os.environ.pop("TBOOK_MACOS_RUNTIME_PREFIX", None)
    if sys.platform == "darwin" and prefix:
        import runpy
        runtime = runpy.run_path(str(root / ".chrono-harness/verification/macos-book-runtime.py"))
        runtime["verify_selected"](Path(prefix), python_tests=selected["unit_tests"], browser_tests=bool(browser_tests),
                                   node_tests=bool(suites))
    check_layer_manifests(root, selected["layer_manifests"])
    run_tests(selected["unit_tests"])
    run_tests(browser_tests, required=True)
    if suites:
        subprocess.run(["node", "tools/node/viz-test.mjs", "--selection-env", "TBOOK_TEST_ITEMS",
                        *(["--slow"] if args.slow else [])], cwd=root, check=True,
                       env={**os.environ, "TBOOK_TEST_ITEMS": json.dumps(suites)})
    return 0
