"""Plan CI before setup, using Git diffs and trusted successful producer records.

No third party Python/Node dependency is needed. Unknown paths widen coverage; malformed
inventories and selector failures fail the plan job rather than becoming an empty selection.
"""
from __future__ import annotations

import argparse
import fnmatch
from functools import cache, partial
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tomllib
from urllib.parse import urlencode
import zipfile

# This constructor is dependency-free and shared with the actual video unit.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tbook import buildcache, film_inputs, page_lines, site_pages, template as template_metadata
from ci import viz_budget, testing, trusted_cache
from tbook.github import read_json

VERSION = 6
SCHEMA = "tbook-ci-coverage-v1"
DEPENDENCIES = "tbook-ci-dependencies-v1"
MAX_FILM_SHARDS = 16
DEFAULT_TOOL_BROWSER_SHARDS = 8
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
JOBS = ("validate", "browser", "stills", "build", "viz", "viz-slow", "media", "films")
BUILD_CACHE_ACTION = ".github/actions/build-cache/"
SHARED_WORKFLOW_TESTS = {
    "test_template.WorkflowTests",
    "test_verification.BuildCacheWorkflowTests",
    "test_verification.PullRequestCacheTests",
}
CACHE_WORKFLOW_TESTS = SHARED_WORKFLOW_TESTS | {"test_ci_cache_store.CacheTransferWorkflowTest"}
SCOPED_WORKFLOW_TESTS = {
    BUILD_CACHE_ACTION: CACHE_WORKFLOW_TESTS,
    ".chrono-harness/config-macos-aarch64.json": {"test_harness.XcodeRegistrationTests"},
    ".github/workflows/lean-verify.yml": SHARED_WORKFLOW_TESTS,
    ".github/workflows/release.yml": CACHE_WORKFLOW_TESTS | {"test_hide.ReleasePlanTests"},
    ".github/workflows/template-release.yml": CACHE_WORKFLOW_TESTS,
}


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.PIPE)


class Tree:
    def __init__(self, root, ref):
        self.root = Path(root)
        self.sha = git(root, "rev-parse", "--verify", ref + "^{commit}").decode().strip()
        self.objects = {}
        self.file_modes = {}
        for entry in git(root, 'ls-tree', '-r', '-z', self.sha).split(b'\0'):
            if entry:
                meta, name = entry.split(b'\t', 1)
                mode, _, object_id = meta.split()
                path = name.decode()
                self.objects[path] = object_id.decode()
                self.file_modes[path] = mode.decode()
        self.files = set(self.objects)
        self.cache = {}
        self.reader = None

    def read(self, name):
        if name not in self.cache:
            if self.reader is None:
                self.reader = subprocess.Popen(['git', '-C', str(self.root), 'cat-file', '--batch'],
                                               stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            # Object IDs, never filenames, enter the line-based protocol; unusual paths stay inert.
            self.reader.stdin.write((self.objects[name] + '\n').encode())
            self.reader.stdin.flush()
            header = self.reader.stdout.readline().split()
            if len(header) != 3 or header[1] != b'blob':
                raise ValueError(f'cannot read Git blob: {name}')
            self.cache[name] = self.reader.stdout.read(int(header[2])).decode()
            if self.reader.stdout.read(1) != b'\n':
                raise ValueError('invalid Git object stream')
        return self.cache[name]

    def __del__(self):
        reader = getattr(self, 'reader', None)
        if reader is not None:
            reader.stdin.close()
            reader.stdout.close()
            reader.wait()

    def json(self, name):
        return json.loads(self.read(name))

    def toml(self, name):
        return tomllib.loads(self.read(name)) if name in self.files else {}


def inventory(tree):
    site = tree.toml("site.toml")
    pdf_release_only = site.get("site", {}).get("pdf_release_only", False)
    if not isinstance(pdf_release_only, bool):
        raise ValueError("site.toml: site.pdf_release_only must be a boolean")
    epub_release_only = site.get("site", {}).get("epub_release_only", False)
    if not isinstance(epub_release_only, bool):
        raise ValueError("site.toml: site.epub_release_only must be a boolean")
    hide = site.get("books", {}).get("hide", [])
    if not isinstance(hide, list) or not all(isinstance(x, str) and x for x in hide):
        raise ValueError("site.toml: invalid books.hide")
    books = {}
    for p in sorted(tree.files):
        m = re.fullmatch(r"books/([^/]+)/book.toml", p)
        if not m or any(fnmatch.fnmatchcase(m[1], pat) for pat in hide):
            continue
        slug = m[1]
        if not SLUG.fullmatch(slug):
            raise ValueError(f"unsafe book slug: {slug}")
        raw = tree.toml(p)
        outputs = raw.get("outputs", {})
        pdf = outputs.get("pdf", ["screen", "print"])
        pdf = ["screen", "print"] if pdf is True else [] if pdf is False else pdf
        if not isinstance(pdf, list) or any(v not in ("screen", "print", "academic") for v in pdf):
            raise ValueError(f"{p}: invalid outputs.pdf")
        prefix = f"books/{slug}/"
        suites = sorted(f for f in tree.files if re.fullmatch(re.escape(prefix) + r"viz/tests/[^/]+\.test\.mjs", f))
        films = {}
        decks = set()
        for f in sorted(tree.files):
            fm = re.fullmatch(re.escape(prefix) + r"films/([^/]+)/film.json", f)
            sm = re.fullmatch(re.escape(prefix) + r"slides/([^/]+)/.+", f)
            if fm:
                if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", fm[1]):
                    raise ValueError(f"invalid film directory: {fm[1]}")
                meta = tree.json(f)
                scripts = meta.get("scripts", [])
                if not isinstance(scripts, list) or not all(isinstance(x, str) for x in scripts):
                    raise ValueError(f"{f}: invalid scripts")
                if not isinstance(meta.get("solid", False), bool):
                    raise ValueError(f"{f}: invalid solid")
                if any(not x.endswith(".js") or x.startswith("/") or ".." in PurePosixPath(x).parts or "\\" in x for x in scripts):
                    raise ValueError(f"{f}: invalid script path")
                films[f"{slug}/{fm[1]}"] = {"scripts": [prefix + x for x in scripts], "solid": meta.get("solid", False)}
            if sm and not sm[1].startswith(("_", ".")):
                if not SLUG.fullmatch(sm[1]):
                    raise ValueError(f"unsafe slide id: {sm[1]}")
                decks.add(f"{slug}/{sm[1]}")
        deps_path = prefix + "viz/tests/dependencies.json"
        deps = {}
        if deps_path in tree.files:
            data = tree.json(deps_path)
            if data.get("schema") != DEPENDENCIES or not isinstance(data.get("suites"), dict):
                raise ValueError(f"{deps_path}: invalid schema or suites")
            for name, patterns in data["suites"].items():
                suite = prefix + "viz/tests/" + name
                if "/" in name or not name.endswith(".test.mjs") or suite not in suites:
                    raise ValueError(f"{deps_path}: unknown suite {name}")
                if not isinstance(patterns, list) or not all(isinstance(x, str) and x and not x.startswith("/") and
                        ".." not in PurePosixPath(x).parts and "\\" not in x for x in patterns):
                    raise ValueError(f"{deps_path}: unsafe dependency patterns for {name}")
                deps[suite] = patterns
        parts_path = prefix + "viz/tests/execution-parts.json"
        declared = viz_budget.parts(tree.json(parts_path), [PurePosixPath(s).name for s in suites]) if parts_path in tree.files else {}
        has_viz = any(f.startswith(prefix + "viz/") for f in tree.files)
        has_figures = any(re.fullmatch(re.escape(prefix) + r"figures/[^_/][^/]*\.py", f) for f in tree.files)
        books[slug] = dict(has_viz=has_viz, suites=suites, parts=declared, films=films, slides=sorted(decks), deps=deps,
                           has_figures=has_figures, has_epub=bool(outputs.get("epub", True)),
                           outputs=[*(["html"] if outputs.get("html", True) else []),
                                    *("pdf-" + v for v in pdf if not pdf_release_only),
                                    *(["epub"] if outputs.get("epub", True) and not epub_release_only else [])])
    return books


def changed_paths(root, base, head):
    # --no-renames deliberately represents both endpoints as D+A; NUL preserves unusual filenames.
    return sorted(set(git(root, "diff", "--no-renames", "--name-only", "-z", base, head, "--").decode().rstrip("\0").split("\0")) - {""})


def shards(items, maximum):
    items = sorted(set(items))
    count = min(maximum, len(items))
    return [{"shard": f"{i + 1}/{count}", "items": items[i::count]} for i in range(count)]


def tool_browser_shards(site):
    ci = site.get("ci", {})
    if not isinstance(ci, dict):
        raise ValueError("site.toml: [ci] must be a table")
    count = ci.get("tool_browser_shards", DEFAULT_TOOL_BROWSER_SHARDS)
    if type(count) is not int or count < 1:
        raise ValueError("site.toml: [ci].tool_browser_shards must be a positive integer")
    return count


def export_matrix(exports):
    """One installation per enabled format, with an exact list of affected books."""
    groups = {}
    for item in exports:
        key = (item["target"], item["variant"])
        if key not in groups:
            groups[key] = dict(name="-".join(x for x in key if x), target=key[0], variant=key[1], books=[])
        groups[key]["books"].append(item["book"])
    for group in groups.values():
        group["books"] = sorted(set(group["books"]))
    return list(groups.values())


def imports(tree, *sources):
    """Literal relative JS import closure; computed/extra reads need a complete summary."""
    # Trees are immutable. Many suite summaries share the same runtime roots;
    # parse each module once rather than once per consumer/profile.
    if not hasattr(tree, "_import_edges"):
        tree._import_edges = {}
    seen, pending = set(), list(sources)
    while pending:
        p = pending.pop()
        if p in seen:
            continue
        seen.add(p)
        if p not in tree.files or not p.endswith((".js", ".mjs")):
            continue
        if p not in tree._import_edges:
            import posixpath
            tree._import_edges[p] = [posixpath.normpath(str(PurePosixPath(p).parent / spec))
                for spec in re.findall(r'(?:from\s*|import\s*(?:\(\s*)?)[\'"]([^\'"]+)[\'"]', tree.read(p))
                if spec.startswith(".")]
        pending.extend(q for q in tree._import_edges[p] if q not in seen)
    return seen


def suite_inputs(tree, slug, book, suite, *, expand_citations=True):
    """Implicit own inputs plus the existing complete extra-read contract.

    Imports of declared runtime modules count too, so a new module reached by
    the same constructor does not require a second concrete filename registry.
    Semantic completeness is a source/author premise, not inferred from JSON.
    """
    base = f"books/{slug}/viz/"
    ident = PurePosixPath(suite).name.removesuffix(".test.mjs")
    patterns = [base + ident + "/**", base + "visualizations.json", *book["deps"].get(suite, [])]
    # The author declares these lock reads are solely the shared evidence-link gate.
    # Structural/static validation still checks them on every lock change.
    if "@lean-links" in patterns:
        patterns.remove("@lean-links")
    if '@registry-entry' in patterns:
        patterns.remove('@registry-entry')
        patterns.remove(base + 'visualizations.json')
    if "@citations" in patterns:
        patterns.remove("@citations")
        if expand_citations:
            patterns.extend(citation_inputs(tree, slug, ident))
    roots = [suite, *(p for p in tree.files if p.endswith((".js", ".mjs")) and
                      any(fnmatch.fnmatchcase(p, pat) for pat in patterns))]
    return patterns, imports(tree, *roots)


def registry_entry(tree, slug, ident):
    if tree is None:
        return None
    name = f'books/{slug}/viz/visualizations.json'
    if name not in tree.files:
        return None
    if not hasattr(tree, '_registry_entries'):
        tree._registry_entries = {}
    if name not in tree._registry_entries:
        data = tree.json(name)
        entries = data['visualizations']
        if not isinstance(entries, list) or any(not isinstance(v, dict) or not SLUG.fullmatch(v.get('id', '')) for v in entries):
            raise ValueError(f'invalid visualization registry: {name}')
        values = {v['id']: v for v in entries}
        if len(values) != len(entries):
            raise ValueError(f'duplicate visualization registry ID: {name}')
        tree._registry_entries[name] = values
    return tree._registry_entries[name].get(ident)


def chapter_citations(tree, slug, path):
    """Compare ordered embed blocks, independent of line numbers and surrounding prose."""
    from tbook import mdscan, model
    if (tree is None or path not in tree.files or not path.endswith(".md")
            or not path.startswith(f"books/{slug}/") or PurePosixPath(path).name == "SUMMARY.md"):
        return {}
    if not hasattr(tree, "_chapter_citations"):
        tree._chapter_citations = {}
    if path not in tree._chapter_citations:
        data = {}
        tree._chapter_citations[path] = data
        meta = tree.toml(f"books/{slug}/book.toml")
        langs = meta.get("book", {}).get("editions") or tree.toml("site.toml").get("site", {}).get("languages", ["zh", "en"])
        if path.split("/")[2] in langs:
            lines = tree.read(path).split("\n")
            for node in mdscan.walk(mdscan.parse_blocks(mdscan.scan_blocks(lines))):
                if isinstance(node, mdscan.Div) and model.kind_of(node) == "viz":
                    ident = (node.attrs.get("src") or "").strip()
                    data.setdefault(ident, []).append(lines[node.start - 1:node.end or None])
    return tree._chapter_citations[path]


def citation_inputs(tree, slug, ident):
    """Full input sets are still needed for workload provenance and summary changes."""
    if not hasattr(tree, "_citation_inputs"):
        tree._citation_inputs = {}
    if slug not in tree._citation_inputs:
        data = {}
        for p in sorted(tree.files):
            for reader in chapter_citations(tree, slug, p):
                data.setdefault(reader, set()).add(p)
        tree._citation_inputs[slug] = data
    return sorted(tree._citation_inputs[slug].get(ident, ()))


def published_citation_chapters(tree, slug, ident, toc):
    """Ordered chapters in this edition that supply the suite's published embeds."""
    from tbook import summary
    if tree is None or toc not in tree.files:
        return []
    if not hasattr(tree, "_summary_chapters"):
        tree._summary_chapters = {}
    if toc not in tree._summary_chapters:
        path = PurePosixPath(toc)
        tree._summary_chapters[toc] = [
            str(path.parent / name) for name in summary.parse_summary(Path(toc), text=tree.read(toc)).files()
        ]
    cited = set(citation_inputs(tree, slug, ident))
    return [path for path in tree._summary_chapters[toc] if path in cited]


def execution_inventory(tree, *, with_workloads=False):
    """Every part inherits the parent's full real input relation and source identity."""
    blobs = {}
    for entry in git(tree.root, "ls-tree", "-r", "-z", tree.sha).split(b"\0"):
        if entry:
            meta, name = entry.split(b"\t", 1)
            blobs[name.decode()] = meta.decode()
    result, workloads = {}, {}
    for slug, book in inventory(tree).items():
        for suite in book["suites"]:
            declared = book["parts"].get(PurePosixPath(suite).name, [])
            patterns, closure = suite_inputs(tree, slug, book, suite)
            files = closure | {p for p in tree.files if any(fnmatch.fnmatchcase(p, pat) for pat in patterns)}
            # Cost eligibility follows the executable test/import/part definition.
            # Page/data changes remain visible as workload provenance; estimates
            # are advisory and do not discharge the newly selected work.
            definition = viz_budget.fingerprint([(p, blobs.get(p)) for p in imports(tree, suite)], declared)
            workload = viz_budget.fingerprint([(p, blobs.get(p)) for p in files], patterns)
            result[suite] = {u: definition for u in viz_budget.units(suite, declared)}
            workloads.update({u: workload for u in result[suite]})
    return (result, workloads) if with_workloads else result


def scope_contains(path, source):
    return path == source.rstrip("/") or (source.endswith("/") and path.startswith(source))


def film_reads(tree, slug, film, meta, *, verify_live_players):
    """Project the film shard's constructor, retaining provenance and exclusions.

    Classic scripts are inlined in out/index.html. Their module URLs would have
    a different base; do not treat source-relative imports as complete film reads.
    Arbitrary custom I/O is outside this constructor's completeness premise.
    """
    where = f"books/{slug}/films/{film.split('/')[1]}"
    live = tree.toml("site.toml").get("site", {}).get("film_release_only", False)
    if live and not verify_live_players:
        return (), set(film_inputs.audio_files(where)), False
    scopes = (*film_inputs.video_files(where), *film_inputs.extra_files(meta["scripts"], meta["solid"]))
    sources = set(film_inputs.engine_sources(slug))
    if live:
        sources.add("theme/film/site/player.html")
    scripts = [*meta["scripts"], where + "/scenes.js"]
    closure = imports(tree, *scripts)
    uncertain = any(re.search(r"\bimport\s*(?:\(|['\"{*]|[\w$]+\s*(?:,|from\b))|\bexport\s+.*\bfrom\s*['\"]", tree.read(p))
                    for p in scripts if p in tree.files)
    return scopes, sources | closure, uncertain


def film_lock_inputs(tree, film):
    """Return the fixed lock's projection for this film's render data, if available."""
    if tree is None or "trureturing.lock.json" not in tree.files:
        return None
    if not hasattr(tree, "_film_lock"):
        tree._film_lock = tree.json("trureturing.lock.json")
    lock = tree._film_lock
    slug, ident = film.split("/")
    path = f"books/{slug}/films/{ident}/film.json"
    if (path not in tree.files or not isinstance(lock.get("declarations"), dict) or
            not lock.get("repo") or not lock.get("commit")):
        return None
    gids = tree.json(path).get("lean") or []
    declarations = lock["declarations"]
    evidence = {}
    for gid in gids:
        declaration = declarations.get(gid)
        if declaration is not None and not isinstance(declaration, dict):
            return None
        evidence[gid] = film_inputs.render_declaration(declaration) if declaration is not None else None
    return lock.get("mode", "frozen-state"), evidence


def _harness_maintenance(path):
    return path.startswith(".chrono-harness/") or path in {
        ".config/mise/config.books.toml", ".config/mise/conf.d/.gitignore", ".config/mise/conf.d/books.toml", ".config/mise/conf.d/chrono-harness.toml",
        ".config/mise/conf.d/selected-chrono-harness.toml", ".config/mise/conf.d/template-bootstrap.toml",
        ".github/dependabot.yml", ".github/roadmap.cjs",
        ".github/workflows/file-checks.yml", ".github/workflows/native-file-checks.yml",
        ".github/workflows/dependabot-auto-merge.yml", ".github/workflows/issue-roadmap.yml",
        ".github/workflows/stable-dependencies.yml",
    }


def _template_version_only(current, previous):
    """Prove release metadata or collaboration ownership changes without output readers.

    Keep every other parsed field (including unknown fields) in the comparison.
    Missing/invalid inputs cannot establish this narrower responsibility class.
    """
    name = template_metadata.TEMPLATE_TOML
    if previous is None or any(name not in tree.files for tree in (current, previous)):
        return False
    versions, remaining, ownership = [], [], []
    try:
        for tree in (current, previous):
            text = tree.read(name)
            cfg = template_metadata.TemplateConfig.from_bytes(text.encode())
            if template_metadata.parse_semver(cfg.version) is None:
                return False
            data = tomllib.loads(text)
            versions.append(data["template"].pop("version"))
            # These entries describe ownership without changing build inputs.
            # Keep every other ownership change conservative, and still propagate
            # explicitly declared consumers before this classification.
            metadata_paths = {"CONTRIBUTING.md", ".github/ISSUE_TEMPLATE/", ".github/pull_request_template.md"}
            metadata_excludes = {".github/ISSUE_TEMPLATE/local-"}
            managed = data.get("managed", {})
            metadata_paths.update(p for p in managed.get("paths", []) if _harness_maintenance(p))
            ownership.append((managed.get("paths", []), managed.get("exclude", []), managed.get("owned", [])))
            for key, metadata in (("paths", metadata_paths), ("exclude", metadata_excludes), ("owned", {"static/"})):
                if key in managed:
                    managed[key] = [p for p in managed[key] if p not in metadata]
                    if not managed[key]:
                        managed.pop(key)
            # Preserve TOML value types (e.g. true != 1); unsupported values widen.
            remaining.append(json.dumps(data, sort_keys=True))
    except (template_metadata.TemplateError, ValueError, TypeError, AttributeError, KeyError,
            subprocess.SubprocessError):
        return False
    return (versions[0] != versions[1] or ownership[0] != ownership[1]) and remaining[0] == remaining[1]


def blob_id(tree, name):
    if name not in tree.files:
        return None
    if hasattr(tree, "sha"):
        if not hasattr(tree, "_blob_ids"):
            tree._blob_ids = {}
            for entry in git(tree.root, "ls-tree", "-r", "-z", tree.sha).split(b"\0"):
                if entry:
                    meta, path = entry.split(b"\t", 1)
                    tree._blob_ids[path.decode()] = meta.split()[2].decode()
        return tree._blob_ids[name]
    # The local adapter includes uncommitted binary assets too.
    data = (tree.root / name).read_bytes()
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def adopt_unchanged_summaries(current, previous, now, old, layer_changes):
    """A corrected complete summary describes both trees when ALL its inputs are equal."""
    if previous is None:
        return
    for slug, book in now.items():
        prior = old.get(slug)
        if not prior:
            continue
        for suite, deps in book["deps"].items():
            prior_deps = prior["deps"].get(suite)
            if prior_deps == deps or suite not in prior["suites"]:
                continue
            # A changed layer input can still have a declared reader in the base.
            if any(fnmatch.fnmatchcase(path, pattern) for path in layer_changes for pattern in prior_deps or ()):
                continue
            view = dict(prior, deps={**prior["deps"], suite: deps})
            relations = []
            for tree, metadata in ((current, book), (previous, view)):
                patterns, closure = suite_inputs(tree, slug, metadata, suite)
                relations.append(closure | {p for p in tree.files
                                             if any(fnmatch.fnmatchcase(p, pat) for pat in patterns)})
            if relations[0] == relations[1] and all(blob_id(current, p) == blob_id(previous, p) for p in relations[0]):
                prior["deps"][suite] = deps


def select_tests(current, previous, paths, *, full, browsers, example_fixtures, newly_applicable):
    select = partial(testing.select, current, previous, browsers=browsers, example_fixtures=example_fixtures)
    scoped = {p: SCOPED_WORKFLOW_TESTS[BUILD_CACHE_ACTION if p.startswith(BUILD_CACHE_ACTION) else p]
              for p in paths if p.startswith(BUILD_CACHE_ACTION) or p in SCOPED_WORKFLOW_TESTS}
    if full or not scoped:
        return select(paths, full=full, newly_applicable=newly_applicable)
    selected = select(set(paths) - scoped.keys(), newly_applicable=newly_applicable)
    direct = set().union(*scoped.values())
    # The shared selector accepts source paths. Feed it the direct test modules,
    # then keep only the classes that actually read the workflow or action.
    sources = {f"tools/tests/{test.split('.')[0]}.py" for test in direct}
    available = select(sources)
    for kind in selected:
        selected[kind] = sorted(set(selected[kind]) | (set(available[kind]) & direct))
    return selected


def publication_theme_readers(path):
    """Export formats and deck kinds for theme resources with known consumers."""
    prefix, _, name = path.rpartition("/")
    if path.startswith("theme/typst/fonts/") or path == "theme/typst/fonts.sha256":
        return {"pdf", "epub"}, {"academic"}
    if prefix == "theme/typst" and buildcache.is_staged_typst_asset(PurePosixPath(name)):
        return ({"pdf", "epub"} if name == "cover.typ" else {"pdf"}), set()
    if path == "theme/generated/tokens.typ":
        return {"pdf", "epub"}, set()
    if path == "theme/generated/tokens.css":
        return {"html", "pdf", "epub"}, {"slidev"}
    if path.startswith("theme/viz/"):
        return {"pdf", "epub"}, set()
    for directory, formats, decks in (
        ("theme/mdbook/", {"html"}, set()), ("theme/epub/", {"epub"}, set()),
        ("theme/beamer/", set(), {"academic"}), ("theme/slides/", set(), {"slidev"}),
        ("theme/site/", set(), set()), ("theme/film/", set(), set()),
        ("theme/typst/", set(), set()),
        ("tools/filters/", {"pdf", "epub"}, set()),
    ):
        if path.startswith(directory):
            return formats, decks
    if path == "theme/generated/tokens.mjs":
        return set(), set()
    return None


def deck_kind(tree, deck):
    slug, name = deck.split("/")
    return "academic" if f"books/{slug}/slides/{name}/deck.toml" in tree.files else "slidev"


def book_viz_test_reads(tree, slug, *, deck=None):
    prefix = f"books/{slug}/"
    raw = tree.toml(prefix + "book.toml")
    if raw.get("derived", {}).get("command") is not None:
        return True
    languages = raw.get("book", {}).get("editions") or tree.toml("site.toml").get("site", {}).get("languages", ["zh", "en"])
    for path in tree.files:
        if not path.startswith(prefix):
            continue
        name = path.removeprefix(prefix)
        parts = name.split("/")
        if deck and len(parts) > 2 and parts[0] == "slides" and parts[1] != deck and not parts[1].startswith(("_", ".")):
            continue
        if buildcache.book_viz_test_reader(name, languages, lambda: tree.read(path), slides=deck is not None):
            return True
    return False


def browser_regressions(tree, books, *, source):
    # Every visible book has a catalog card and landing page, even without HTML exports.
    consumers = {"catalog"} if books else set()
    for book in books.values():
        if book["has_epub"]:
            consumers.add("epub")
        if book["has_viz"]:
            consumers.add("viz")
        if book["has_figures"]:
            consumers.add("figures")
        if any(film["solid"] for film in book["films"].values()):
            consumers.add("solid_film")
        if any(deck_kind(tree, deck) == "slidev" for deck in book["slides"]):
            consumers.add("slidev")
    return testing.browser_regressions(books, consumers, source=source)


def post_build_script(tree, command):
    """Only a direct repository script is a known assembler input. Other argv may be code or data."""
    if not (tree and isinstance(command, list) and len(command) == 2
            and command[0] in ("node", "python3") and isinstance(command[1], str)):
        return None
    name = command[1].removeprefix("./")
    path = PurePosixPath(name)
    if (not name or name.startswith("-") or path.is_absolute() or ".." in path.parts
            or name != path.as_posix() or name not in tree.files):
        return None
    return command[0], name


def site_page_inputs(tree):
    """Return declared assembler-only settings, their inputs, and the remaining site settings."""
    raw = tree.toml("site.toml") if tree else {}
    options = raw.get("site", {})
    pages = site_pages.parse(options)
    other = {key: value for key, value in options.items() if key not in ("homepage", "stylesheet", "mounts")}
    script = post_build_script(tree, options.get("post_build"))
    if script:
        other.pop("post_build")
    books = raw.get("books", {})
    # Keep unrecognized options in the comparison, so only known settings get narrow impact.
    rest = {key: value for key, value in raw.items() if key not in ("site", "books", "ci")}
    ci = raw.get("ci", {})
    rest["ci"] = ({key: value for key, value in ci.items() if key != "tool_browser_shards"}
                  if isinstance(ci, dict) else ci)
    rest["books"] = {key: value for key, value in books.items() if key != "hide"}
    remaining = json.dumps((other, rest), sort_keys=True, default=str)
    return pages, script, remaining, books.get("hide", [])


def host_path_matches(path, pattern):
    if pattern.endswith("/**") or "/**/" in pattern:
        prefix, _, suffix = pattern.partition("/**")
        return any(parent.match("/" + prefix) and
                   (not suffix or path.relative_to(parent).match(suffix[1:])) for parent in path.parents)
    return path.match("/" + pattern)


def registered_viz_tests(tree, slug):
    if not hasattr(tree, "_registered_viz_tests"):
        tree._registered_viz_tests = {}
    if slug not in tree._registered_viz_tests:
        prefix = f"books/{slug}/viz/tests/"
        suites = [name for name in tree.files if name.startswith(prefix) and name.endswith(".test.mjs")
                  and registry_entry(tree, slug, name[len(prefix):-len(".test.mjs")]) is not None]
        tree._registered_viz_tests[slug] = imports(tree, *suites)
    return tree._registered_viz_tests[slug]


def check_source_admission(tree, changed):
    """Apply the host's publication boundary before selecting jobs or replaying coverage."""
    policy = tree.toml("site.toml").get("ci", {}).get("source_admission")
    if policy is None:
        return
    label = "site.toml [ci.source_admission]"
    if not isinstance(policy, dict) or set(policy) - {"host_paths", "files_only_fragments", "registered_visualizations", "cited_figures"}:
        raise ValueError(f"{label}: unknown source admission option")
    patterns = policy.get("host_paths")
    if patterns is not None and (not isinstance(patterns, list) or
            not all(isinstance(p, str) and p and not p.startswith("/") and ".." not in p.split("/") for p in patterns)):
        raise ValueError(f"{label}.host_paths: expected a list of repository-relative paths or patterns")
    cited_figures = policy.get("cited_figures", False)
    if not isinstance(cited_figures, bool):
        raise ValueError(f"{label}.cited_figures: expected a boolean")
    registered_viz = policy.get("registered_visualizations", False)
    if not isinstance(registered_viz, bool):
        raise ValueError(f"{label}.registered_visualizations: expected a boolean")
    files_only = policy.get("files_only_fragments", False)
    if not isinstance(files_only, bool):
        raise ValueError(f"{label}.files_only_fragments: expected a boolean")

    # A changed contract or upstream inventory can reclassify existing paths.
    policy_files = {"site.toml", template_metadata.TEMPLATE_TOML, template_metadata.MANIFEST_NAME}
    scope = tree.files
    if changed is not None and policy_files.isdisjoint(changed):
        scope = tree.files.intersection(changed)
    manifest_files = set()
    registries = {".chrono-harness/FILEMAP.json", ".chrono-harness/projects.json"}
    if patterns is not None or files_only and scope.intersection(registries):
        manifest = template_metadata.Manifest.from_bytes(tree.read(template_metadata.MANIFEST_NAME).encode())
        config = template_metadata.TemplateConfig.from_bytes(tree.read(template_metadata.TEMPLATE_TOML).encode())
        manifest_files = {name for name in manifest.files if config.manages(name)}
    # The base template also registers source fixtures owned by downstream Git trees.
    # Accept a fixture as template-provided only when the installed registry bytes match.
    root_registry = ".chrono-harness/FILEMAP.json"
    if (registered_viz or cited_figures) and root_registry in manifest_files:
        raw = tree.read(root_registry)
        if hashlib.sha256(raw.encode()).hexdigest() == manifest.files[root_registry].sha256:
            manifest_files.update(row["path"] for row in json.loads(raw)["files"])
    problems = []
    for name in sorted(scope):
        path = PurePosixPath("/" + name)
        if files_only and name in registries:
            expected = manifest.files.get(name)
            if expected is None or hashlib.sha256(tree.read(name).encode()).hexdigest() != expected.sha256:
                problems.append(f"{name}: the files-only host requires the installed template's registration")
        if files_only and path.parent == PurePosixPath("/.chrono-harness") and path.match("filemap.*.json"):
            document = tree.json(name)
            if not isinstance(document, dict):
                raise ValueError(f"{name}: expected a FILEMAP fragment object")
            for key in sorted(document.keys() - {"files", "retirements"}):
                problems.append(f"{name}: /{key} is outside this host's files-only FILEMAP policy")
        if patterns is not None and name not in manifest_files:
            # Match whole paths. A trailing /** also admits descendants at any depth.
            if not any(host_path_matches(path, pattern) for pattern in patterns):
                problems.append(f"{name}: outside the host publication paths in {label}")
        if cited_figures and name not in manifest_files:
            figure = re.fullmatch(r"books/([^/]+)/figures/([^/]+)\.py", name)
            if figure and name not in published_figure_sources(tree, figure[1]):
                problems.append(f"{name}: no published chapter cites a figure that uses this source")
        if registered_viz and name not in manifest_files:
            card = re.fullmatch(r"books/([^/]+)/viz/([^/]+)/.+", name)
            if card and card[2] == "tests" and name.endswith(".mjs"):
                if name not in registered_viz_tests(tree, card[1]):
                    problems.append(f"{name}: no registered visualization suite uses this test source")
            elif card and card[2] not in ("assets", "tests") and registry_entry(tree, card[1], card[2]) is None:
                problems.append(f"{name}: visualization {card[2]} is absent from the book's visualizations.json")
    if problems:
        raise ValueError("Publication source admission failed:\n" + "\n".join(problems))


def source_layer_manifests(current, previous, paths, repo, *, full):
    """Select the source manifests affected by their declared metadata or payload."""
    layers = {name for path in current.files if (name := template_metadata.layer_metadata_name(path))}
    if not layers:
        return []
    if repo is None:
        repo = template_metadata._origin_repo(current.root)
    selected = []
    for layer in sorted(layers):
        config, manifest = template_metadata.layer_metadata_paths(layer)
        view = current if config in current.files else previous
        if view is None or config not in view.files:
            continue
        cfg = template_metadata.TemplateConfig.from_bytes(view.read(config).encode(), config)
        if cfg.repo.lower() != repo.lower():
            continue
        if full or config in paths or manifest in paths or any(cfg.manages(path) for path in paths):
            selected.append(layer)
    return selected


def impact(current, previous, paths, *, full=False, template=False, repo=None, verify_live_players=False):
    site_config = current.toml("site.toml")
    tool_browser_shards(site_config)
    live_films = site_config.get("site", {}).get("film_release_only", False)
    check_source_admission(current, None if full else paths)
    template = template or (repo or "").lower() == template_metadata.DEFAULT_REPO
    now, old = inventory(current), inventory(previous) if previous else {}
    pages, hook, other_site, hide = site_page_inputs(current)
    old_pages, old_hook, old_other_site, old_hide = site_page_inputs(previous)
    page_sources = pages.sources() | old_pages.sources()
    # A retained file that loses its declared role can acquire other consumers.
    hook_paths = {command[1] for command in (hook, old_hook) if command}
    for tree, command in ((current, hook), (previous, old_hook)):
        if tree:
            hook_paths -= (hook_paths & tree.files) - ({command[1]} if command else set())
    layer_metadata = {p: name for p in paths if (name := template_metadata.layer_metadata_name(p))}
    adopt_unchanged_summaries(current, previous, now, old, layer_metadata)
    all_suites = {s for b in now.values() for s in b["suites"]}
    all_films = {f for b in now.values() for f in b["films"]}
    all_slides = {s for b in now.values() for s in b["slides"]}
    selected_books, suites, films, slides = set(), set(), set(), set()
    export_outputs = set()
    checks = dict(unit=False, theme=False, structure=False, viz_static=False, slides_static=False,
                  compat=False, manifest=template)
    reasons, path_reasons = set(), {}
    site = False
    all_tests = full
    test_paths = set(paths)
    browsers = browser_regressions(current, now, source=template)
    prior_browsers = browser_regressions(previous, old, source=template) if previous else browsers
    layer_manifests = source_layer_manifests(current, previous, paths, repo, full=full)

    @cache
    def empty_downstream_templates():
        # Only narrow unknown paths when neither endpoint has a publication consumer.
        if not repo or template or previous is None or now or old:
            return ()
        if pages != site_pages.SitePages() or old_pages != pages:
            return ()
        configs = []
        name = template_metadata.TEMPLATE_TOML
        for tree in (current, previous):
            if name not in tree.files or any(scope_contains(p, "static/") for p in tree.files):
                return ()
            # Post-build commands run from the repository root and may read host files.
            if tree.toml("site.toml").get("site", {}).get("post_build") is not None:
                return ()
            layer_configs = sorted(p for p in tree.files if p.endswith(".toml") and template_metadata.layer_metadata_name(p))
            try:
                base, *layers = [template_metadata.TemplateConfig.from_bytes(tree.read(path).encode(), path)
                                 for path in (name, *layer_configs)]
            except (template_metadata.TemplateError, AttributeError):
                return ()
            if base.repo.lower() == repo.lower():
                return ()
            configs.extend((base, *layers))
        return tuple(configs)

    def path_reason(prefix, path, suffix=""):
        key = (prefix, suffix)
        first, count = path_reasons.get(key, (path, 0))
        path_reasons[key] = (first, count + 1)

    def shared_outputs(reason, path=None):
        nonlocal site
        if path is None:
            reasons.add(reason)
        else:
            path_reason(reason, path)
        site = True
        checks.update({k: True for k in checks if k != "manifest"})
        checks["compat"] = template
        for slug in now:
            # publish_assets copies optional runtimes/vendor even for browser nonreaders.
            # Preserve complete export/static/deck responsibility independently of execution.
            selected_books.add(slug)
            export_outputs.update((slug, output) for output in now[slug]["outputs"])
            slides.update(now[slug]["slides"])

    def everything(reason, path=None):
        nonlocal all_tests
        all_tests = True
        shared_outputs(reason, path)
        suites.update(all_suites)
        films.update(all_films)

    if full:
        everything("full: explicit mode or unavailable comparable successful coverage")
    readers = []
    test_readers = {}
    for tree, books in ((current, now), (previous, old)):
        if tree is not None and paths:
            readers.append((tree, books,
                {s: suite_inputs(tree, slug, b, s, expand_citations=False) for slug, b in books.items() for s in b["suites"]},
                {f: film_reads(tree, slug, f, m, verify_live_players=verify_live_players)
                 for slug, b in books.items() for f, m in b["films"].items()}))
    uncertain_films = set()
    for film in all_films:
        summaries = [video_reads.get(film) for _, _, _, video_reads in readers]
        if len(summaries) != 2 or any(s is None or s[2] for s in summaries):
            uncertain_films.add(film)
    for p in sorted(set(paths)):
        if (p == "site.toml" and previous and other_site == old_other_site
                and pages == old_pages and hook == old_hook and hide == old_hide):
            # Neither the site nor its declared readers need a planner-only edit.
            test_paths.discard(p)
            continue
        # Declared nonlocal dependencies apply even to otherwise documentary paths.
        matched_suites, matched_films = set(), set()
        for tree, books, suite_reads, video_reads in readers:
            for suite, (patterns, closure) in suite_reads.items():
                if suite in all_suites and (p in closure or any(fnmatch.fnmatchcase(p, pat) for pat in patterns)):
                    matched_suites.add(suite)
            for slug, book in books.items():
                if p.startswith(f"books/{slug}/") and p.endswith(".md"):
                    before = chapter_citations(previous, slug, p) if slug in old else {}
                    after = chapter_citations(current, slug, p) if slug in now else {}
                    for ident in before.keys() | after.keys():
                        suite = f"books/{slug}/viz/tests/{ident}.test.mjs"
                        if (suite in all_suites and "@citations" in book["deps"].get(suite, [])
                                and before.get(ident) != after.get(ident)):
                            matched_suites.add(suite)
                if PurePosixPath(p).match(f"books/{slug}/*/SUMMARY.md"):
                    for suite in book["suites"]:
                        if suite in all_suites and "@citations" in book["deps"].get(suite, []):
                            ident = PurePosixPath(suite).name.removesuffix(".test.mjs")
                            if published_citation_chapters(current, slug, ident, p) != published_citation_chapters(previous, slug, ident, p):
                                matched_suites.add(suite)
                if p == f'books/{slug}/viz/visualizations.json':
                    for suite in book['suites']:
                        ident = PurePosixPath(suite).name.removesuffix('.test.mjs')
                        if (suite in all_suites and '@registry-entry' in book['deps'].get(suite, []) and
                                registry_entry(current, slug, ident) != registry_entry(previous, slug, ident)):
                            matched_suites.add(suite)
            for film, (scopes, sources, uncertain) in video_reads.items():
                if film in all_films and (p in sources or any(scope_contains(p, src) and
                        not any(skip in "/" + p for skip in exclude) for src, exclude in scopes)):
                    matched_films.add(film)
        if p == "trureturing.lock.json":
            for film in matched_films.copy() - uncertain_films:
                inputs = film_lock_inputs(current, film)
                if inputs is not None and inputs == film_lock_inputs(previous, film):
                    matched_films.remove(film)
        if p == "theme/tokens.json" and (not live_films or verify_live_players):
            # The video constructor reads tokens.mjs generated from this source.
            matched_films.update(all_films)
        suites.update(matched_suites)
        films.update(matched_films)
        # Each path counts once per live consumer, even when both trees read it.
        # Keep only a representative and count, not the path/consumer cross product.
        for suite in matched_suites:
            path_reason("", p, f" -> suite {suite}")
        for film in matched_films:
            path_reason("", p, f" -> film {film}")
        if p == "static" or p.startswith("static/"):
            site = True
            path_reason("static site input: ", p)
            continue
        declared_page = any(scope_contains(p, source) or source.startswith(p + "/") for source in page_sources)
        if declared_page:
            site = True
            path_reason("configured site input: ", p)
        if p in hook_paths:
            site = True
            test_paths.add("tools/tests/test_site_post_build.py")
            path_reason("configured site post-build script: ", p)
        if p in layer_metadata:
            path_reason("template layer metadata: ", p)
            continue
        if p == "site.toml" and previous and other_site == old_other_site:
            # Planner-only and visibility edits do not invalidate unchanged books.
            test_paths.discard(p)
            if hook != old_hook:
                site = True
                test_paths.add("tools/tests/test_site_post_build.py")
                path_reason("site post-build configuration: ", p)
            if pages != old_pages:
                site = True
                path_reason("site page configuration: ", p)
            if hide != old_hide and now.keys() != old.keys():
                site = True
                checks["structure"] = True
                path_reason("book visibility: ", p)
                for slug in now.keys() - old.keys():
                    book = now[slug]
                    selected_books.add(slug)
                    export_outputs.update((slug, output) for output in book["outputs"])
                    slides.update(book["slides"])
                    suites.update(book["suites"])
                    films.update(book["films"])
                    checks["viz_static"] |= book["has_viz"]
            continue
        if p == "tools/tbook/site_pages.py":
            site = True
            path_reason("site page configuration parser: ", p)
            continue
        if p.startswith(("docs/", "skills/", ".claude/")) or ("/" not in p and p.endswith(".md")) or p in ("LICENSE", "template-manifest.json"):
            continue
        if p.startswith(("tools/ci/", "tools/tests/", "tools/container/")) or p in (
                ".github/workflows/ci.yml", ".github/workflows/toolchain-image.yml", ".dockerignore"):
            # Planning/test infrastructure has no publication output. Declared
            # runtime readers were already propagated above, before classification.
            continue
        if p == ".github/workflows/pages.yml":
            # Validate publication orchestration and exercise assembly/deployment;
            # unchanged book inputs retain their browser and export evidence.
            site = True
            reasons.add(f"publication workflow: {p}")
            continue
        if p.startswith(BUILD_CACHE_ACTION) or p in SCOPED_WORKFLOW_TESTS:
            reasons.add(f"workflow regression tests: {p}")
            continue
        if _harness_maintenance(p) or p.startswith(".github/ISSUE_TEMPLATE/") or p in (
                ".github/pull_request_template.md", ".github/workflows/pr-conventions.yml",
                ".github/workflows/template-sync.yml", ".github/workflows/trureturing-bump.yml"):
            # Collaboration and PR producers have no publication output. Any
            # declared runtime readers and test-file reads remain selected.
            continue
        if p == "template.toml" and _template_version_only(current, previous):
            # Template fixtures/tooling consume this metadata. Site assembly reads
            # it for footer/manifest attribution; export units do not key on it.
            # As for engineering documents, extra consumer reads above still apply.
            checks["unit"] = True
            checks["compat"] = template
            site = True
            reasons.add(f"template version metadata: {p}")
            continue
        if p.startswith("books/"):
            parts = p.split("/")
            slug = parts[1] if len(parts) > 1 else ""
            if template and slug.startswith("example-"):
                # Tool tests copy example source fixtures even when the books are hidden.
                checks["compat"] = True
                path_reason("tool test example fixture: ", p)
            if slug not in now and slug not in old:
                # Hidden books do not participate; unrecognised files outside a book are uncertain.
                if any(fnmatch.fnmatchcase(slug, x) for x in hide):
                    continue
                everything("unknown book path: ", p)
                continue
            local = "/".join(parts[2:])
            test_input = buildcache.viz_harness_file(local)
            site |= not test_input
            checks["structure"] = True
            if slug not in now:
                reasons.add(f"removed book: {slug}; Pages rebuild removes obsolete output")
                continue
            selected_books.add(slug)
            b = now[slug]
            exports_read_tests = False
            test_decks = set()
            if test_input:
                if slug not in test_readers:
                    trees = (current, previous) if previous and slug in old else (current,)
                    test_decks = {deck for deck in b["slides"] if any(
                        book_viz_test_reads(tree, slug, deck=deck.split("/")[1]) for tree in trees)}
                    test_readers[slug] = any(book_viz_test_reads(tree, slug) for tree in trees), test_decks
                exports_read_tests, test_decks = test_readers[slug]
                slides.update(test_decks)
            site |= exports_read_tests
            if not test_input or exports_read_tests:
                export_outputs.update((slug, output) for output in now[slug]["outputs"])
            checks["viz_static"] = True
            checks["slides_static"] |= not test_input or bool(test_decks)
            # Unregistered suites have unknown file reads: widen to the owning book's suites.
            for suite in b["suites"]:
                if local != "viz/tests/dependencies.json" and (suite not in b["deps"] or (slug in old and suite not in old[slug]["deps"])):
                    suites.add(suite)
                    reasons.add(f"unregistered suite dependency -> {suite}")
            for film in set(b["films"]) & uncertain_films:
                films.add(film)
                reasons.add(f"unknown book-local film reads -> {film}")
            if local == "viz/tests/dependencies.json":
                suites.update(suite for suite in b["suites"]
                              if b["deps"].get(suite) != old.get(slug, {}).get("deps", {}).get(suite))
            elif local == "viz/tests/execution-parts.json":
                # Changes to a parent's finite execution contract select that parent
                # in either tree, without widening already-declared nonreaders.
                before = old.get(slug, {}).get("parts", {})
                for suite in b["suites"]:
                    name = PurePosixPath(suite).name
                    if b["parts"].get(name) != before.get(name):
                        suites.add(suite)
            elif local.startswith("viz/tests/") and p in all_suites:
                suites.add(p)
            elif local.startswith("viz/"):
                for suite in b["suites"]:
                    ident = PurePosixPath(suite).name.removesuffix(".test.mjs")
                    if (local.startswith(f"viz/{ident}/") or
                            (local == "viz/visualizations.json" and '@registry-entry' not in b['deps'].get(suite, [])) or
                            local.startswith("viz/assets/")):
                        suites.add(suite)
            elif local.startswith("films/"):
                film = f"{slug}/{parts[3]}" if len(parts) > 3 else ""
                if not live_films and film in all_films:
                    films.add(film)
            elif local.startswith("slides/"):
                deck = f"{slug}/{parts[3]}" if len(parts) > 3 else ""
                if deck in all_slides:
                    slides.add(deck)
            else:
                # Declared chapter readers above select only their own cited visualization.
                languages = current.toml(f"books/{slug}/book.toml").get("book", {}).get("editions") or current.toml("site.toml").get("site", {}).get("languages", ["zh", "en"])
                if local == "book.toml" or local.split("/")[0] not in languages:
                    slides.update(b["slides"])
                    # Supported film constructors already describe their full reads;
                    # unknown readers above keep their own conservative responsibility.
                    path_reason("book metadata/resource or unknown local dependency: ", p)
            # Academic decks read chapters, figures and viz, beyond slides/ itself.
            for deck in b["slides"]:
                if not test_input and deck_kind(current, deck) == "academic":
                    slides.add(deck)
            continue
        if p.startswith(("tools/", "theme/", "templates/", "i18n/")) or p == ".github/workflows/ci.yml":
            publication = publication_theme_readers(p)
            if publication is not None:
                site = True
                formats, decks = publication
                for slug, book in now.items():
                    if p.startswith("theme/viz/") and book["has_viz"]:
                        checks["viz_static"] = True
                        selected_books.add(slug)
                    for output in book["outputs"]:
                        if output.partition("-")[0] in formats:
                            selected_books.add(slug)
                            export_outputs.add((slug, output))
                    slides.update(deck for deck in book["slides"] if deck_kind(current, deck) in decks)
                path_reason("publication theme: ", p)
            else:
                shared_outputs("shared consumer input: ", p)
            for slug, b in now.items():
                for suite in b["suites"]:
                    # Both summaries must apply to the live reader. New or undeclared
                    # suites may read any shared resource, including via computed paths.
                    if suite not in b["deps"] or suite not in old.get(slug, {}).get("deps", {}):
                        suites.add(suite)
                        reasons.add(f"unknown shared reads -> {suite}")
            # Uncertainty belongs to an inapplicable consumer summary, not to a
            # resource filename/role. A complete supported constructor describes
            # optional and future paths too; file existence is no completeness proof.
            films.update(uncertain_films)
            reasons.update(f"unknown shared film reads -> {film}" for film in uncertain_films)
            continue
        if p == "trureturing.lock.json":
            shared_outputs("evidence lock: ", p)
            # Ordinary declared lock readers above still run. Only explicit link-only
            # readers delegate the unchanged browser behavior to static evidence checks.
            for b in now.values():
                suites.update(s for s in b['suites'] if s not in b['deps'])
            films.update(uncertain_films)
            continue
        if p.startswith(("tools/", "theme/", "templates/", ".github/", "i18n/")) or p in (
                "site.toml", "trureturing.lock.json", "package.json", "package-lock.json", "requirements.txt", "template.toml", "tbook"):
            everything("shared input: ", p)
        elif not declared_page and p not in hook_paths:
            configs = empty_downstream_templates()
            if not configs or any(config.manages(p) for config in configs):
                everything("unknown impact: ", p)
    # Any dependency-selected consumer also needs its book's structural/static checks and site publication.
    for item in suites | films | slides:
        slug = item.split("/")[1] if item.startswith("books/") else item.split("/")[0]
        if slug in now:
            selected_books.add(slug)
        checks["structure"] = True
        site |= item in films or item in slides
    checks["viz_static"] = bool(suites) or (checks["viz_static"] and any(b["has_viz"] for b in now.values()))
    checks["slides_static"] = bool(slides) or (checks["slides_static"] and bool(all_slides))
    exports = []
    for slug in sorted(selected_books):
        for output in now[slug]["outputs"]:
            if (slug, output) in export_outputs:
                target, _, variant = output.partition("-")
                exports.append(dict(name=f"{slug}-{output}", book=slug, target=target, variant=variant))
    for (prefix, suffix), (first, count) in path_reasons.items():
        more = f" (+{count - 1} more)" if count > 1 else ""
        reasons.add(f"{prefix}{first}{more}{suffix}")
    fixture_books = set(now)
    if template:
        fixture_books |= {p.split("/")[1] for p in current.files | (previous.files if previous else set())
                          if PurePosixPath(p).match("books/example-*/book.toml")}
    test_selection = select_tests(current, previous, test_paths, full=all_tests, browsers=browsers,
                                  example_fixtures={slug for slug in fixture_books if slug.startswith("example-")},
                                  newly_applicable=browsers - prior_browsers)
    checks["unit"] = bool(test_selection["unit_tests"])
    checks["browser"] = bool(test_selection["browser_tests"])
    return dict(**test_selection, checks=checks, books=sorted(selected_books), suites=sorted(suites), films=sorted(films),
                slides=sorted(slides), exports=exports, layer_manifests=layer_manifests, site=site, reasons=sorted(reasons))


def published_media(tree, slug, kind):
    """Read media from chapters listed in each edition's actual table of contents."""
    from tbook import mdscan, model, summary
    root = f"books/{slug}/"
    langs = tree.toml(root + "book.toml").get("book", {}).get("editions") or tree.toml("site.toml").get("site", {}).get("languages") or ["zh", "en"]
    for lang in langs:
        prefix = root + lang + "/"
        name = prefix + "SUMMARY.md"
        if name not in tree.files:
            continue
        for chapter in summary.parse_summary(Path(name), text=tree.read(name)).chapters:
            if not chapter.path:
                continue
            text = tree.read(str(PurePosixPath(prefix, chapter.path)))
            if kind in text:
                for node in mdscan.walk(mdscan.parse_blocks(text)):
                    if isinstance(node, mdscan.Div) and model.kind_of(node) == kind:
                        yield lang, node.attrs


def published_still_cards(tree, slug):
    """Project the publication parser onto the (preset, language) images it requests."""
    from tbook import viz
    cards = {}
    for lang, attrs in published_media(tree, slug, "viz"):
        preset = (attrs.get("preset") or "").strip()
        if viz.PRESET_RE.fullmatch(preset):
            ident = (attrs.get("src") or "").strip()
            cards.setdefault(ident, set()).add((lang, preset))
    return cards


def published_figure_sources(tree, slug):
    if not hasattr(tree, "_published_figures"):
        tree._published_figures = {}
    if slug not in tree._published_figures:
        directory = f"books/{slug}/figures"
        sources = set()
        for name in {attrs.get("src") for _, attrs in published_media(tree, slug, "figure")}:
            if name and SLUG.fullmatch(name):
                source = f"{directory}/{name}.py"
                sources.update(testing.python_inputs(tree, source, import_dir=directory))
        tree._published_figures[slug] = sources
    return tree._published_figures[slug]


def image_shards(tree, exports, *, previous=None, paths=(), full=False):
    """Schedule capture workers for changed capture inputs or changed published card sets."""
    slugs = {item['book'] for item in exports if item['target'] in ('pdf', 'epub')}
    shared = {"theme/tokens.json", "theme/generated/tokens.css", "package-lock.json",
              *("tools/node/" + name for name in (
                  "viz-thumbs.mjs", "viz-still-cache.mjs", "viz-common.mjs", "viz-server.mjs", "viz-testkit.mjs"))}
    # These Python inputs implement the published citation and generated token contracts.
    shared.update("tools/tbook/" + name + ".py" for name in
                  ("config", "mdscan", "model", "summary", "theme", "viz"))
    shared_change = bool(shared.intersection(paths)) or any(p.startswith("theme/viz/") for p in paths)
    prior_hide = previous.toml("site.toml").get("books", {}).get("hide", []) if previous else []
    items = []
    for slug in sorted(slugs):
        prefix = f"books/{slug}/"
        name = prefix + "viz/visualizations.json"
        if name not in tree.files:
            continue
        all_images = (full or not previous or shared_change
                      or any(fnmatch.fnmatchcase(slug, pattern) for pattern in prior_hide)
                      or any(p.startswith(prefix + "assets/") for p in paths))
        compare_cards = previous and not all_images and any(p in ("site.toml", prefix + "book.toml") or
                (p.startswith(prefix) and p.endswith(".md")) for p in paths)
        before = published_still_cards(previous, slug) if compare_cards else {}
        after = published_still_cards(tree, slug) if compare_cards else {}
        for entry in tree.json(name)["visualizations"]:
            if entry.get("status") != "live":
                continue
            ident = entry["id"]
            old = registry_entry(previous, slug, ident) or {}
            if (all_images or old.get("status") != "live" or
                    any(old.get(k) != entry.get(k) for k in ("thumbnail", "capture_lock")) or
                    before.get(ident) != after.get(ident) or
                    ("trureturing.lock.json" in paths and entry.get("capture_lock") != "links") or
                    any(p.startswith(f"{prefix}viz/{ident}/") for p in paths)):
                items.append(f"{slug}/{ident}")
    return shards(items, 12)


def signature(tree, runtime):
    runtime = viz_budget.runtime_identity(runtime)
    digest = hashlib.sha256(json.dumps([VERSION, runtime], sort_keys=True).encode())
    for entry in git(tree.root, "ls-tree", "-r", "-z", tree.sha).split(b"\0"):
        if not entry:
            continue
        name = entry.split(b"\t", 1)[1].decode()
        if name.startswith(BUILD_CACHE_ACTION):
            continue
        if name.startswith(".github/actions/") or name in (
                "package-lock.json", "requirements.txt", "theme/film/requirements.txt"):
            digest.update(entry + b"\0")
    return digest.hexdigest()


def api(endpoint):
    return read_json(endpoint)


def ancestor(root, base, head):
    return subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", base, head],
                          capture_output=True).returncode == 0


def deployed(repo, sha, get=api):
    """Require an active successful Pages deployment; CI coverage cannot substitute for it."""
    deployments = get(f"repos/{repo}/deployments?environment=github-pages&per_page=20")
    for deployment in deployments:
        if deployment.get("sha") != sha:
            continue
        statuses = get(f"repos/{repo}/deployments/{int(deployment['id'])}/statuses?per_page=1")
        if statuses and statuses[0].get("state") == "success":
            return True
    return False


def active_deployment(root, repo, limit, get=api):
    """Use the live deployment as the publication baseline even after artifact expiry."""
    for item in get(f"repos/{repo}/deployments?environment=github-pages&per_page=100"):
        sha = item.get("sha")
        if isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha) and ancestor(root, sha, limit):
            statuses = get(f"repos/{repo}/deployments/{int(item['id'])}/statuses?per_page=1")
            if statuses and statuses[0].get("state") == "success":
                return sha
    return None


def trusted_baseline(root, repo, branch, workflow, profile, sig, limit, *, get=api, download=None, pages_live_sha=None):
    """Only successful own-repository producers of the requested branch. Never PR artifacts/caches.

    PR/main/schedule consumers request the default branch. A manual branch's records
    stay scoped to that branch and can never supply default-branch coverage.

    Retention or API/history misses cause full fallback. A record in a failed/cancelled run
    cannot advance coverage, even when that run managed to upload an artifact before failing.
    """
    if profile == "pages" and pages_live_sha == "":
        return None
    wf = get(f"repos/{repo}/actions/workflows/{workflow}.yml")
    if wf.get("path") != f".github/workflows/{workflow}.yml":
        return None
    query = urlencode(dict(branch=branch, status="success", per_page=100))
    runs = get(f"repos/{repo}/actions/workflows/{workflow}.yml/runs?{query}")["workflow_runs"]
    for run in runs:
        if not (run.get("workflow_id") == wf["id"] and run.get("head_repository", {}).get("full_name") == repo and
                run.get("head_branch") == branch and
                (trusted_cache.pages_producer(run) if workflow == "pages" else run.get("event") in ("push", "workflow_dispatch", "schedule")) and
                run.get("status") == "completed" and run.get("conclusion") == "success" and
                str(run.get("id")) != os.environ.get("GITHUB_RUN_ID")):
            continue
        if not ancestor(root, run["head_sha"], limit):
            continue
        artifacts = get(f"repos/{repo}/actions/runs/{int(run['id'])}/artifacts?per_page=100")["artifacts"]
        for a in artifacts:
            if a.get("name") != f"tbook-coverage-{profile}" or a.get("expired", True):
                continue
            if download:
                record = download(a["id"], profile)
            else:
                archive = subprocess.check_output(["gh", "api", f"repos/{repo}/actions/artifacts/{int(a['id'])}/zip"], timeout=45)
                with zipfile.ZipFile(io.BytesIO(archive)) as z:
                    record = json.loads(z.read(f"{profile}.json"))
            comparable = record.get("signature") == sig
            if not comparable and "runtime" in record:
                # Older records hashed every tool source. Compare the producer tree's
                # environment instead; changed source responsibilities come from its diff.
                comparable = signature(Tree(root, run["head_sha"]), record["runtime"]) == sig
            if (record.get("schema") == SCHEMA and record.get("profile") == profile and comparable and
                    record.get("sha") == run["head_sha"] and record.get("run_id") == str(run["id"]) and
                    record.get("repository") == repo and record.get("ref") == f"refs/heads/{branch}" and
                    record.get("selector_version") == VERSION and record.get("run_attempt") == str(run.get("run_attempt", 1))):
                if profile == "pages":
                    deployment_sha = record.get("deployment_sha")
                    if record.get("deployed") is not True or not deployment_sha:
                        continue
                    if pages_live_sha is not None:
                        if deployment_sha != pages_live_sha:
                            continue
                    elif not deployed(repo, deployment_sha, get):
                        continue
                return dict(record, source_run=run["id"], artifact_id=a["id"])
    return None


def event_profiles(event, own, slow=False, workflow="ci"):
    if workflow == "pages":
        return ["pages"]
    if event == "schedule" and own:
        return ["slow"]
    return ["normal", "films", *(["slow"] if slow else [])]


def trusted_revision(root, repo, branch, workflow, limit, *, get=None):
    """A successful producer tree remains a diff baseline after artifacts expire."""
    get = get or api
    wf = get(f"repos/{repo}/actions/workflows/{workflow}.yml")
    if wf.get("path") != f".github/workflows/{workflow}.yml":
        return None
    query = urlencode(dict(branch=branch, status="success", per_page=100))
    for run in get(f"repos/{repo}/actions/workflows/{workflow}.yml/runs?{query}")["workflow_runs"]:
        if (run.get("workflow_id") == wf["id"] and run.get("head_repository", {}).get("full_name") == repo and
                run.get("head_branch") == branch and
                (trusted_cache.pages_producer(run) if workflow == "pages" else run.get("event") in ("push", "workflow_dispatch", "schedule")) and
                run.get("status") == "completed" and run.get("conclusion") == "success" and
                str(run.get("id")) != os.environ.get("GITHUB_RUN_ID") and ancestor(root, run["head_sha"], limit)):
            return run["head_sha"]
    return None


def plan(root, *, event, payload, repo, branch, ref, workflow="ci", own=True, slow=False,
         mode="auto", base="", head="", get_baseline=trusted_baseline, get_revision=None, get_deployment=None,
         runtime="local", pages_branch_head="", release_refresh_sha="", pages_live_sha=None):
    if mode not in ("auto", "full"):
        raise ValueError("mode must be auto or full")
    current = Tree(root, "HEAD")
    browser_ceiling = tool_browser_shards(current.toml("site.toml"))
    if head and Tree(root, head).sha != current.sha:
        raise ValueError("requested head does not match checkout")
    profiles = event_profiles(event, own, slow, workflow)
    sig = signature(current, runtime)
    coverage_branch = ref.removeprefix("refs/heads/") if own and event == "workflow_dispatch" and ref.startswith("refs/heads/") else branch
    limit = current.sha
    pr_base = None
    reasons = []
    if event.startswith("pull_request"):
        pr = payload["pull_request"]
        pr_base, pr_head = Tree(root, pr["base"]["sha"]).sha, Tree(root, pr["head"]["sha"]).sha
        parents = git(root, "rev-list", "--parents", "-n", "1", current.sha).decode().split()[1:]
        if len(parents) != 2 or parents[1] != pr_head or not ancestor(root, pr_base, parents[0]):
            raise ValueError("PR checkout is not the event's base/head merge; refusing mismatched tested tree")
        if parents[0] != pr_base:
            reasons.append(f"PR tested base advanced from {pr_base} to {parents[0]}; replan actual merge")
        pr_base = parents[0]
        limit = pr_base
    selections, coverage = {}, {}
    execution, matrices, workloads = {}, {}, {}
    live_execution, live_workloads = {}, {}
    deferred_films = workflow == "ci" and event == "push" and (ref == f"refs/heads/{branch}" or ref.startswith("refs/tags/"))
    # The tested merge parent and push "before" are independent of caches and coverage.
    before = payload.get("before") if workflow == "ci" and event == "push" else None
    created = before == "0" * 40
    comparison = base or pr_base or (before if not created else None)
    # An empty live SHA from the Pages scheduler confirms that no site has been deployed.
    from_empty_tree = not comparison and (
        (created and ref.startswith("refs/heads/")) or (workflow == "pages" and pages_live_sha == ""))
    # Always enforce source budgets before coverage reuse, setup or network access.
    # PRs compare the actual merge's first parent; pushes compare the event interval.
    line_changes = changed_paths(root, comparison, current.sha) if comparison and mode != "full" else None
    line_failures = page_lines.check_tree(current, line_changes)
    if line_failures:
        raise ValueError("Markdown page line limit exceeded:\n" + "\n".join(
            f"{path}:{limit + 1}: {page_lines.message(actual, limit)}" for path, actual, limit in line_failures))

    def lookup(producer, profile):
        try:
            return get_baseline(root, repo, coverage_branch, producer, profile, sig, limit)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
            reasons.append(f"{profile}/{producer}: baseline unavailable ({type(exc).__name__})")
            return None

    stills = []
    for profile in profiles:
        record = None
        if not comparison and not from_empty_tree and mode != "full":
            for producer in (("ci", "pages") if profile == "films" else (workflow,)):
                candidate = lookup(producer, profile)
                if candidate and (not record or ancestor(root, record["sha"], candidate["sha"])):
                    record = candidate
        cost_record = record
        deployed_sha = None
        previous, paths = None, []
        try:
            previous = Tree(root, record["sha"]) if record else None
            paths = changed_paths(root, previous.sha, current.sha) if previous else []
        except subprocess.SubprocessError:
            previous, record, paths = None, None, []
            reasons.append(f"{profile}: incomplete Git coverage history; determine changed scope")
        if from_empty_tree:
            paths = sorted(current.files)
        elif previous is None and mode != "full":
            revision = comparison
            if profile == "pages" and not revision and get_deployment:
                try:
                    deployed_sha = get_deployment(root, repo, limit) if pages_live_sha is None else pages_live_sha
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                    reasons.append(f"deployment lookup unavailable ({type(exc).__name__}); assemble the site")
                revision = deployed_sha
            if not revision and profile != "pages" and get_revision:
                try:
                    revision = get_revision(root, repo, coverage_branch, "pages" if profile == "films" else workflow, limit)
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                    reasons.append(f"{profile}: revision lookup unavailable ({type(exc).__name__}); use Git event")
            revision = revision or "HEAD^"
            try:
                previous = Tree(root, revision)
                if not ancestor(root, previous.sha, current.sha):
                    raise ValueError("comparison base is not an ancestor of the tested tree")
                paths = changed_paths(root, previous.sha, current.sha)
            except subprocess.SubprocessError as exc:
                raise ValueError("cannot determine changed scope; provide --base or explicitly request --mode full") from exc
            reasons.append(f"{profile}: Git diff from {previous.sha}; no inherited coverage")
        if profile == "pages" and pages_branch_head:
            paths = sorted(set(paths) | {"trureturing.lock.json"})
        selected = impact(current, previous, paths, full=mode == "full", repo=repo,
                          verify_live_players=workflow == "ci" and event == "pull_request")
        if profile == "normal":
            stills = image_shards(current, selected["exports"], previous=previous, paths=paths, full=mode == "full")
        if profile == "pages" and (event == "push" or pages_branch_head or not (record or deployed_sha)
                                   or current.sha == release_refresh_sha):
            # Advance the live commit even when all publication units can be reused.
            selected["site"] = True
        if not record:
            reasons.append(f"{profile}: explicit full" if mode == "full" else f"{profile}: changes only, without coverage artifact")
        if profile != "films" or not deferred_films:
            coverage[profile] = dict(schema=SCHEMA, selector_version=VERSION, ref=ref, profile=profile, sha=current.sha, signature=sig, runtime=runtime,
                                     repository=repo, run_id=os.environ.get("GITHUB_RUN_ID", "local"),
                                     run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT", "1"),
                                     inherited={k: record[k] for k in ("sha", "source_run", "artifact_id", "deployment_sha") if k in record} if record else None,
                                     paths=paths, comparison=previous.sha if previous else None)
        if profile == "pages" and deployed_sha:
            coverage[profile]["deployment_sha"] = deployed_sha
        if profile == "pages" and pages_branch_head:
            coverage[profile]["trureturing_sha"] = pages_branch_head
        if profile in ("normal", "slow"):
            if (comparison or mode == "full") and selected["suites"]:
                cost_record = lookup(workflow, profile)  # timings can only pack the selected work
            if not live_execution and (selected["suites"] or cost_record):
                live_execution, live_workloads = execution_inventory(current, with_workloads=True)
            live = {u: src for part in live_execution.values() for u, src in part.items()}
            raw_hints = cost_record.get("timings", {}) if cost_record and cost_record.get("runtime", runtime) == runtime else {}
            raw_hints = raw_hints if isinstance(raw_hints, dict) else {}
            hints = {u: raw_hints[u] for u, src in live.items() if viz_budget.valid_hint(raw_hints.get(u), src) and
                     isinstance(raw_hints[u].get("workload"), str)}
            coverage[profile]["timings"] = hints
            execution[profile] = {u: src for suite in selected["suites"] for u, src in live_execution[suite].items()}
            workloads[profile] = {u: live_workloads[u] for u in execution[profile]}
            matrices[profile] = viz_budget.pack(execution[profile], hints, workloads[profile])
        if profile == "pages" and release_refresh_sha and current.sha != release_refresh_sha:
            selected["site"] = False
            reasons.append("default branch advanced before the Release download refresh")
        selections[profile] = selected
    normal = selections.get("normal", {})
    if normal:
        normal["films"] = selections["films"]["films"]
    if workflow == "pages" and selections["pages"]["site"]:
        # Pages builds all consumers, including strict films, even when deployment is disabled.
        # A no-op Pages run must not advance film coverage using deployment coverage alone.
        coverage["films"] = dict(coverage["pages"], profile="films", inherited=None)
    film_items = (selections['pages']['films'] if workflow == 'pages' and selections['pages']['site']
                  else [] if deferred_films else normal.get("films", []))
    browser = shards(normal.get("browser_tests", []), browser_ceiling)
    tasks = dict(validate=bool(normal and (any(normal["checks"].values()) or normal["layer_manifests"])),
                 build=bool(normal.get("exports")),
                 browser=bool(browser),
                 stills=bool(stills),
                 viz=bool(normal.get("suites")), **{"viz-slow": bool(selections.get("slow", {}).get("suites"))},
                 media=bool(normal.get("slides")), films=bool(film_items))
    result = dict(version=VERSION, event=event, entry="own" if own else "call", sha=current.sha, mode=mode,
                  profiles=profiles, coverage=coverage, selections=selections, tasks=tasks,
                  viz=matrices.get("normal", []), slow=matrices.get("slow", []), execution=execution, workloads=workloads,
                  browser_budget=dict(target=viz_budget.TARGET, ceiling=viz_budget.CEILING, reserve=viz_budget.RESERVE, margin=viz_budget.MARGIN),
                  films=shards(film_items, MAX_FILM_SHARDS), browser=browser,
                  stills=stills,
                  exports=export_matrix(normal.get("exports", [])), slides=normal.get("slides", []),
                  site=selections.get("pages", {}).get("site", False), deferred_films=normal.get("films", []) if deferred_films else [],
                  publish=own and not event.startswith("pull_request") and (ref == f"refs/heads/{branch}" or
                          (event == "workflow_dispatch" and ref.startswith("refs/heads/"))), baseline_branch=coverage_branch, reasons=reasons)
    return result


def verify_results(plan, results, *, pages=False, pages_enabled=True):
    expected = {"plan": True}
    expected.update({"probe": plan["site"], "films": bool(plan.get('films')), "build": plan["site"],
                     "deploy": plan["site"] and pages_enabled} if pages else plan["tasks"])
    failures = [f"{job}: expected success, got {results.get(job, {}).get('result', 'missing')}"
                for job, selected in expected.items() if selected and results.get(job, {}).get("result") != "success"]
    if failures:
        raise ValueError("; ".join(failures))


def write_outputs(result):
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        fields = dict(plan=result, site=result["site"], publish=result["publish"],
                      **{k.replace("-", "_"): v for k, v in result["tasks"].items()},
                      build_matrix={"include": result["exports"]}, viz_matrix={"include": result["viz"]},
                      slow_matrix={"include": result["slow"]}, film_matrix={"include": result["films"]},
                      still_matrix={"include": result["stills"]}, browser_matrix={"shard": [row["shard"] for row in result["browser"]]})
        with open(output, "a", encoding="utf-8") as f:
            for key, value in fields.items():
                f.write(f"{key}={json.dumps(value, ensure_ascii=False, separators=(',', ':'))}\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        body = json.dumps(result, ensure_ascii=False, indent=2)
        if len(body.encode("utf-8")) > 512 * 1024:
            body = json.dumps(result, ensure_ascii=False, separators=(',', ':'))
        if len(body.encode("utf-8")) <= 512 * 1024:
            body = "```json\n" + body + "\n```\n"
        else:
            body = "Plan exceeds the summary display budget; see ci-plan.json for the complete plan.\n"
        with open(summary, "a", encoding="utf-8") as f:
            f.write("### CI selection\n\n" + body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", choices=("ci", "pages"), default="ci")
    parser.add_argument("--mode", default=os.environ.get("SELECTION_MODE") or "auto")
    parser.add_argument("--base", default=os.environ.get("SELECTION_BASE", ""))
    parser.add_argument("--head", default=os.environ.get("SELECTION_HEAD", ""))
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--needs-file", type=Path, default=Path("ci-needs.json"))
    args = parser.parse_args()
    if args.verify:
        results = json.loads(args.needs_file.read_text(encoding="utf-8"))
        # Use the plan from this exact needs fanout; do not maintain a second copy.
        plan_job = results.get("plan", {})
        status = plan_job.get("result", "missing")
        if status != "success":
            sys.exit(f"plan: expected success, got {status}")
        output = plan_job.get("outputs", {}).get("plan")
        if not output:
            sys.exit("plan: successful job returned no plan output")
        result = json.loads(output)
        verify_results(result, results, pages=args.workflow == "pages", pages_enabled=os.environ.get("PAGES_ENABLED") == "true")
        reports = viz_budget.read_shard_reports(result, Path("viz-reports"))
        check_attempt = os.environ.get("GITHUB_RUN_ATTEMPT")
        viz_budget.merge_reports(result, reports, check_attempt=check_attempt)
        Path("coverage").mkdir(exist_ok=True)
        for profile, record in result["coverage"].items():
            if profile == "pages":
                record["deployed"] = not result["site"] or os.environ.get("PAGES_ENABLED") == "true"
                record["deployment_sha"] = result["sha"] if result["site"] else record.get("deployment_sha") or record["inherited"]["deployment_sha"]
            if check_attempt and check_attempt != record["run_attempt"]:
                record["plan_attempt"] = record["run_attempt"]
                record["run_attempt"] = check_attempt
            # Keep ancestry metadata bounded; retain authoritative run/artifact IDs, not recursively nested records.
            if record["inherited"]:
                record["inherited"] = {k: record["inherited"][k] for k in ("sha", "source_run", "artifact_id")}
            Path(f"coverage/{profile}.json").write_text(json.dumps(record, indent=2) + "\n")
        return
    event = os.environ.get("GITHUB_EVENT_NAME", "workflow_dispatch")
    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text()) if os.environ.get("GITHUB_EVENT_PATH") else {}
    branch = payload.get("repository", {}).get("default_branch", "main")
    workflow_ref = os.environ.get("CI_WORKFLOW_REF", "")
    own = not workflow_ref or f"/.github/workflows/{args.workflow}.yml@" in workflow_ref
    runtime = {k: os.environ.get(k, "") for k in ("ImageOS", "ImageVersion", "TBOOK_TOOLCHAIN")}
    # Multiple coverage profiles can read the same successful workflow runs.
    get = cache(api)
    pages_live_sha = os.environ.get("TBOOK_PAGES_LIVE_SHA") if args.workflow == "pages" else None
    result = plan(Path.cwd(), event=event, payload=payload, repo=os.environ.get("GITHUB_REPOSITORY", "local/repo"),
                  branch=branch, ref=os.environ.get("GITHUB_REF", "local"), workflow=args.workflow, own=own,
                  slow=os.environ.get("SLOW_FRAMES") == "true", mode=args.mode, base=args.base, head=args.head, runtime=runtime,
                  get_baseline=partial(trusted_baseline, get=get, pages_live_sha=pages_live_sha),
                  get_revision=partial(trusted_revision, get=get), get_deployment=partial(active_deployment, get=get),
                  pages_live_sha=pages_live_sha,
                  pages_branch_head=os.environ.get("TBOOK_TRURETURING_SHA", "") if args.workflow == "pages" else "",
                  release_refresh_sha=os.environ.get("RELEASE_REFRESH_SHA", "") if args.workflow == "pages" else "")
    Path("ci-plan.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    write_outputs(result)
    jobs = [name for name, selected in result["tasks"].items() if selected]
    print("Selected CI jobs:", ", ".join(jobs) or "none", "(details in ci-plan.json)")


if __name__ == "__main__":
    main()
