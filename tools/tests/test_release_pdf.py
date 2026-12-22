"""Exercise the draft protocol with real staging and mocked executable boundaries."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
from importlib.machinery import EXTENSION_SUFFIXES
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tbook import build, buildcache, config, lean, pandoc, paths, release_pdf


TAG = "one-v1.2.3"
REPO = "owner/books"
BASE = "https://docs.example.org/books/"
NAME = "one-1.2.3-en-screen.pdf"
CONTENT = b"%PDF-1.7\n" + b"x" * (1 << 20) + b"\n%%EOF\n"
ENTRY = {"size": len(CONTENT), "sha256": hashlib.sha256(CONTENT).hexdigest()}


class ReleasePdfTests(unittest.TestCase):
    def setUp(self):
        self.root = root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.directory = root / "draft"
        self.directory.mkdir()
        self.manifest = self.directory / "prebuilt-pdf.json"
        self.pdf = self.directory / ("prebuilt-pdf-" + NAME)
        self.enterContext(patch.multiple(paths, ROOT=root, BOOKS=root / "books", BUILD=root / "build",
                                         CACHE=root / ".cache", GENERATED=root / "theme/generated",
                                         SITE_TOML=root / "site.toml", LOCK_FILE=root / "trureturing.lock.json"))
        self.enterContext(patch.dict(os.environ, dict(GITHUB_REPOSITORY=REPO, TBOOK_BASE_URL=BASE,
                                                     PANDOC="pandoc", NODE="node"), clear=True))
        for reset in (config.load_site.cache_clear, buildcache._clear_memos):
            reset()
            self.addCleanup(reset)
        paths.SITE_TOML.write_text('[site]\npdf_release_only=true\n[books]\nhide=["hidden"]\n')
        self.book("one", ["screen"])
        self.book("hidden", ["print"])
        self.book("disabled", [])
        self.commit = "a" * 40
        self.status = b""
        self.workers = []
        self.failure = ""
        self.enterContext(patch.object(subprocess, "run", side_effect=self.command))
        self.data = dict(schema="trureturing-books.prebuilt-pdf.v1", repository=REPO, commit=self.commit,
                         tag=TAG, base_url=BASE, trureturing_commit="",
                         typst=dict(version="0.15.2", sha256="b" * 64), files={NAME: ENTRY.copy()})

    def book(self, slug, variants, languages=("en",)):
        folder = paths.BOOKS / slug
        for lang in languages:
            edition = folder / lang
            edition.mkdir(parents=True, exist_ok=True)
            (edition / "SUMMARY.md").write_text("# Summary\n\n- [Intro](intro.md)\n")
            (edition / "intro.md").write_text("# Intro\n\nFresh source.\n")
        (folder / "book.toml").write_text(
            f'[book]\nversion="1.2.3"\ntitle="Sample"\neditions={json.dumps(languages)}\n'
            f'[outputs]\npdf={json.dumps(variants)}\n[derived]\noutputs=["data/generated.json"]\n')

    def command(self, argv, **kwargs):
        if argv[0] == "git":
            if argv[1] == "-C" and argv[3] in ("ls-files", "check-ignore"):
                return subprocess.CompletedProcess(argv, 1, b"", b"")
            self.assertEqual(kwargs["cwd"], self.root)
            self.assertTrue(kwargs["check"] and kwargs["capture_output"])
            if argv[1:] == ["rev-parse", "--verify", "HEAD"]:
                return subprocess.CompletedProcess(argv, 0, (self.commit + "\n").encode(), b"")
            self.assertEqual(argv[1:], ["status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all"])
            return subprocess.CompletedProcess(argv, 0, self.status, b"")
        if argv in (["node", "--version"], ["pandoc", "--version"]):
            return subprocess.CompletedProcess(argv, 0, "v22.0" if argv[0] == "node" else "pandoc 3.9", "")
        if argv[0] == "pandoc":
            self.assertEqual(argv[argv.index("--to") + 1], "typst")
            self.assertEqual(argv[argv.index("--output") + 1], "main.typ")
            stage = kwargs["cwd"]
            self.assertIn("Fresh source.", (stage / "book.md").read_text())
            (stage / "main.typ").write_text("Fresh Typst")
            return subprocess.CompletedProcess(argv, 0, "", "")
        self.assertEqual(argv, [sys.executable, str(Path(pandoc.__file__).with_name("typst_worker.py"))])
        request = json.loads(kwargs["input"])
        self.assertEqual(Path(request["main"]).read_text(), "Fresh Typst")
        self.assertFalse(buildcache.enabled())
        self.assertFalse(buildcache.remote_enabled())
        self.assertNotIn("TBOOK_RELEASE_PDF_DIR", os.environ)
        output = Path(request["kwargs"]["output"])
        self.workers.append(output.name)
        if self.failure:
            return subprocess.CompletedProcess(argv, 1, "", self.failure)
        output.write_bytes(CONTENT)
        return subprocess.CompletedProcess(argv, 0, "[]", "")

    def compiler_fixture(self):
        # The worker runs in a subprocess. Give its extension and distribution
        # distinct on-disk bytes so a hash of the package wrapper cannot pass.
        self.enterContext(patch.dict(sys.modules))
        sys.modules.pop("typst", None)
        sys.modules.pop("typst._typst", None)
        self.enterContext(patch.object(sys, "path", [str(self.root), *sys.path]))
        self.enterContext(patch.dict(pandoc._FAMILIES, clear=True))
        package = self.root / "typst"
        package.mkdir()
        (package / "__init__.py").write_text("# wrapper\n")
        self.native = package / ("_typst" + EXTENSION_SUFFIXES[0])
        self.native.write_bytes(b"native binary")
        metadata = self.root / "typst-0.15.2.dist-info"
        metadata.mkdir()
        (metadata / "METADATA").write_text("Name: typst\nVersion: 0.15.2\n")

    def write_manifest(self):
        self.manifest.write_text(json.dumps(self.data))

    def cli(self, command):
        with redirect_stdout(io.StringIO()):
            release_pdf.main([command, "--dir", str(self.directory), "--tag", TAG])

    def test_prepare_binds_native_renderer_and_rebuilds_all_enabled_editions(self):
        self.compiler_fixture()
        self.book("two", ["print", "academic"], ("zh", "en"))
        os.environ.update(TBOOK_CACHE="1", TBOOK_CACHE_REMOTE="1", TBOOK_RELEASE_PDF_DIR="old-draft")
        original = dict(os.environ)
        stale = paths.BUILD / "stage/one/en/pandoc/main.typ"
        stale.parent.mkdir(parents=True)
        stale.write_text("Stale Typst")
        self.cli("prepare")
        self.assertEqual(dict(os.environ), original)
        self.assertEqual(stale.read_text(), "Fresh Typst")
        names = {NAME, *(f"two-1.2.3-{lang}-{variant}.pdf" for lang in ("zh", "en")
                         for variant in ("print", "academic"))}
        self.assertCountEqual(self.workers, names)
        self.data["files"] = {name: ENTRY for name in names}
        self.data["typst"]["sha256"] = hashlib.sha256(b"native binary").hexdigest()
        self.assertEqual(json.loads(self.manifest.read_text()), self.data)
        self.assertEqual(self.pdf.read_bytes(), CONTENT)
        self.cli("verify")
        self.assertCountEqual(self.workers, names)

    def test_failed_renderer_cannot_reuse_old_dist_or_publish_manifest(self):
        self.compiler_fixture()
        old = paths.BUILD / "dist/one" / NAME
        old.parent.mkdir(parents=True)
        old.write_bytes(CONTENT)
        self.failure = "renderer failed"
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "renderer failed"):
            release_pdf.prepare(self.directory, tag=TAG)
        self.assertTrue(buildcache.enabled())
        self.assertFalse(self.manifest.exists())
        self.assertFalse(self.pdf.exists())

    def test_same_version_different_binary_renders_again_and_changes_binding(self):
        self.compiler_fixture()
        self.cli("prepare")
        first = release_pdf.load(self.directory)["typst"]
        self.native.write_bytes(b"another build")
        self.cli("prepare")
        second = release_pdf.load(self.directory)["typst"]
        self.assertEqual(first["version"], second["version"])
        self.assertNotEqual(first["sha256"], second["sha256"])
        self.assertEqual(self.workers, [NAME, NAME])

    def test_release_import_rechecks_attachment_without_renderer_fallback(self):
        self.write_manifest()
        self.pdf.write_bytes(CONTENT)
        os.environ.update(TBOOK_RELEASE_PDF_DIR=str(self.directory), TBOOK_CACHE="0",
                          TBOOK_BUILD_RELEASE="1", GITHUB_REF="refs/tags/" + TAG, GITHUB_SHA=self.commit)
        self.cli("verify")
        out = build.dist_dir("one") / NAME
        with redirect_stdout(io.StringIO()):
            result = build.build(["pdf"], config.load_books())
            self.assertEqual(result.failures, [])
            self.assertEqual(out.read_bytes(), CONTENT)
            out.unlink()
            self.pdf.write_bytes(CONTENT[:-1] + b"!")
            result = build.build(["pdf"], config.load_books())
        self.assertIn("SHA-256 mismatch", " ".join(result.failures))
        self.assertFalse(out.exists())
        self.assertFalse(self.workers)

    def test_load_binds_repository_commit_tag_and_base_url(self):
        self.write_manifest()
        self.assertEqual(release_pdf.load(self.directory), self.data)
        for key, value in (("commit", "f" * 40), ("repository", "foreign/books"), ("tag", "v2"),
                           ("base_url", BASE + "other/"), ("schema", "old")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                self.manifest.write_text(json.dumps({**self.data, key: value}))
                release_pdf.load(self.directory, tag=TAG)
        self.write_manifest()
        with patch.dict(os.environ, GITHUB_REF="refs/tags/v9"), self.assertRaisesRegex(ValueError, "tag"):
            release_pdf.load(self.directory)
        with (patch.dict(os.environ, GITHUB_REF="refs/tags/" + TAG, GITHUB_SHA="d" * 40),
              self.assertRaisesRegex(ValueError, "commit")):
            release_pdf.load(self.directory)
        self.commit = "c" * 40
        with self.assertRaisesRegex(ValueError, "commit"):
            release_pdf.verify(self.directory, tag=TAG)

    def test_pin_binding_resolves_the_same_lean_snapshot_as_publication(self):
        spec = dict(schema=lean.LOCK_SCHEMA, repo="owner/lean", branch="dev")
        paths.LOCK_FILE.write_text(json.dumps(spec))
        snapshot = self.root / "snapshot.json"
        os.environ["TBOOK_LOCK_SNAPSHOT"] = str(snapshot)
        self.data["trureturing_commit"] = "d" * 40
        self.write_manifest()
        snapshot.write_text(json.dumps(dict(spec, commit="d" * 40)))
        self.assertEqual(release_pdf.load(self.directory), self.data)
        snapshot.write_text(json.dumps(dict(spec, commit="e" * 40)))
        with self.assertRaisesRegex(ValueError, "trureturing_commit"):
            release_pdf.load(self.directory)

    def test_metadata_only_then_missing_size_digest_and_extra_pdf(self):
        self.write_manifest()
        self.assertEqual(release_pdf.load(self.directory, tag=TAG), self.data)
        with self.assertRaises(FileNotFoundError):
            release_pdf.verify(self.directory, tag=TAG)
        for content, message in ((CONTENT[:-1], "size"), (CONTENT[:-1] + b"!", "SHA-256")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.pdf.write_bytes(content)
                release_pdf.verify(self.directory, tag=TAG)
        self.pdf.write_bytes(CONTENT)
        for name in ("prebuilt-pdf-extra.pdf", "foreign.PDF"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "unexpected"):
                (self.directory / name).touch()
                release_pdf.verify(self.directory, tag=TAG)
            (self.directory / name).unlink()

    def test_manifest_rejects_wrong_inventory_duplicate_and_malformed_metadata(self):
        for files in ({}, {**self.data["files"], "ghost.pdf": ENTRY}, {"../ghost.pdf": ENTRY},
                      {NAME: dict(ENTRY, size=True)}, {NAME: dict(ENTRY, sha256="bad")}):
            with self.subTest(files=files), self.assertRaises(ValueError):
                self.manifest.write_text(json.dumps(dict(self.data, files=files)))
                release_pdf.load(self.directory)
        self.manifest.write_text('{"tag":"v1",' + json.dumps(self.data)[1:])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            release_pdf.load(self.directory)
        self.data["typst"]["sha256"] = "invalid"
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "typst"):
            release_pdf.load(self.directory)

    def test_reject_traversal_and_linked_or_special_files(self):
        for name in ("/tmp/out.pdf", "../a.pdf", "a/b.pdf", r"a\b.pdf", "a.pdf\0", "a.txt"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                release_pdf.pdf_path(self.directory, name)
        outside = self.root / "elsewhere"
        outside.write_bytes(CONTENT)
        self.pdf.symlink_to(outside)
        with self.assertRaises(ValueError):
            release_pdf.verify_file(self.pdf, ENTRY)
        self.pdf.unlink()
        os.mkfifo(self.pdf)
        with self.assertRaises(ValueError):
            release_pdf.verify_file(self.pdf, ENTRY)
        outside.write_text(json.dumps(self.data))
        self.manifest.symlink_to(outside)
        with self.assertRaises(ValueError):
            release_pdf.load(self.directory)

    def test_reject_linked_bundle_and_unsafe_output_before_rendering(self):
        link = self.root / "linked"
        link.symlink_to(self.directory, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "linked"):
            release_pdf.prepare(link, tag=TAG)
        dest = build.dist_dir("one") / NAME
        dest.parent.mkdir(parents=True)
        dest.symlink_to(self.root / "outside")
        with self.assertRaisesRegex(ValueError, "unsafe build output"):
            release_pdf.prepare(self.directory, tag=TAG)
        self.assertFalse(self.workers)

    def test_clean_source_allows_only_registered_outputs_and_bundle(self):
        self.write_manifest()
        self.pdf.write_bytes(CONTENT)
        self.status = b"?? books/one/data/generated.json\0?? draft/prebuilt-pdf.json\0"
        self.assertEqual(release_pdf.verify(self.directory, tag=TAG), self.data)
        for status in (b" M books/one/en/intro.md\0", b"M  site.toml\0", b"?? books/one/en/new.md\0"):
            self.status = status
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "clean checkout"):
                release_pdf.prepare(self.directory, tag=TAG)
            with self.assertRaisesRegex(ValueError, "clean checkout"):
                release_pdf.verify(self.directory, tag=TAG)
        self.assertFalse(self.workers)

    def test_cli_exits_nonzero_on_git_failure(self):
        self.write_manifest()
        failure = subprocess.CalledProcessError(128, ["git", "rev-parse"], stderr=b"no checkout")
        with (patch.object(subprocess, "run", side_effect=failure), redirect_stderr(io.StringIO()),
              self.assertRaises(SystemExit) as exc):
            self.cli("verify")
        self.assertEqual(exc.exception.code, 1)
