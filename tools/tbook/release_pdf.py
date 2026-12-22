"""Prepare locally rendered book PDFs and verify the release draft against this checkout."""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from contextlib import contextmanager
import hashlib
import importlib.machinery
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory

from . import artifacts, build, config, lean, paths

SCHEMA = "trureturing-books.prebuilt-pdf.v1"
MANIFEST = "prebuilt-pdf.json"
PREFIX = "prebuilt-pdf-"
SHA256 = re.compile(r"[0-9a-f]{64}")


def _check_name(name: str) -> None:
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*\.pdf", name):
        raise ValueError(f"unsafe PDF artifact name: {name!r}")


def pdf_path(directory: Path, name: str) -> Path:
    """Map a canonical Book.artifact name to its single draft attachment."""
    _check_name(name)
    if directory.is_symlink():
        raise ValueError(f"linked PDF directory: {directory}")
    return directory / (PREFIX + name)


def _outputs(books: list[config.Book]) -> dict[str, Path]:
    outputs = {}
    for book in books:
        for edition in book.editions:
            for variant in book.outputs_pdf:
                name = book.artifact(edition.lang, "pdf", variant)
                _check_name(name)
                if name in outputs:
                    raise ValueError(f"duplicate PDF artifact: {name}")
                outputs[name] = build.dist_dir(book.slug) / name
    return outputs


def _git(*args: str) -> str:
    result = subprocess.run(["git", *args], cwd=paths.ROOT, capture_output=True, check=True)
    return os.fsdecode(result.stdout)


def _clean(directory: Path, books: list[config.Book], names: Iterable[str]) -> None:
    # Git omits ignored build/stage and cache trees. For other untracked paths allow
    # only the registered generated outputs and this bundle, never a source subtree.
    status = _git("status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all")
    if not status:
        return
    root = paths.ROOT.resolve()
    generated = {root / p.relative_to(paths.ROOT) for book in books for p in artifacts.outputs(book)}
    staging = directory.resolve()
    generated.add(staging / MANIFEST)
    generated.update(pdf_path(staging, name) for name in names)
    for row in status.split("\0"):
        if row and not (row.startswith("?? ") and root / row[3:] in generated):
            raise ValueError(f"release requires a clean checkout: {row}")


def _identity(tag: str) -> dict:
    if not isinstance(tag, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", tag):
        raise ValueError(f"invalid release tag: {tag!r}")
    ref = os.environ.get("GITHUB_REF", "")
    if ref.startswith("refs/tags/") and ref != f"refs/tags/{tag}":
        raise ValueError("release tag differs from GitHub ref")
    commit = _git("rev-parse", "--verify", "HEAD").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("expected a full Git commit")
    if ref.startswith("refs/tags/") and os.environ.get("GITHUB_SHA", commit) != commit:
        raise ValueError("checkout commit differs from the release event")
    site = config.load_site()
    if (not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", site.repo)
            or os.environ.get("GITHUB_REPOSITORY", site.repo) != site.repo):
        raise ValueError(f"invalid or mismatched repository: {site.repo!r}")
    lock = lean.Lock.load()
    return dict(schema=SCHEMA, repository=site.repo, commit=commit, tag=tag,
                base_url=site.base_url, trureturing_commit=lock.commit if lock else "")


@contextmanager
def _regular(path: Path):
    if path.parent.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"expected a regular file: {path}")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(f"expected a regular file: {path}")
        yield stream


def _entry(name: str, entry: dict) -> None:
    if (not isinstance(entry, dict) or entry.keys() != {"sha256", "size"}
            or type(entry["size"]) is not int or entry["size"] <= 0
            or not isinstance(entry["sha256"], str) or not SHA256.fullmatch(entry["sha256"])):
        raise ValueError(f"invalid PDF size or SHA-256: {name}")


def verify_file(path: Path, entry: dict) -> None:
    """Check a single attachment, reading its bytes afresh in bounded chunks."""
    _entry(path.name, entry)
    with _regular(path) as stream:
        if os.fstat(stream.fileno()).st_size != entry["size"]:
            raise ValueError(f"PDF size mismatch: {path.name}")
        if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
            raise ValueError(f"PDF SHA-256 mismatch: {path.name}")


def _unique(pairs: list) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError(f"duplicate key in {MANIFEST}")
    return result


def load(directory: Path, *, tag: str | None = None) -> dict:
    """Validate producer metadata and the complete edition list without reading PDFs."""
    with _regular(directory / MANIFEST) as stream:
        manifest = json.load(stream, object_pairs_hook=_unique)
    if not isinstance(manifest, dict):
        raise ValueError(f"invalid {MANIFEST}")
    identity = _identity(tag if tag is not None else manifest.get("tag"))
    if manifest.keys() != identity.keys() | {"typst", "files"}:
        raise ValueError(f"invalid fields in {MANIFEST}")
    for key, value in identity.items():
        if manifest[key] != value:
            raise ValueError(f"{MANIFEST}: {key} mismatch")
    typst = manifest["typst"]
    if (not isinstance(typst, dict) or not {"version", "sha256"} <= typst.keys()
            or typst.keys() - {"version", "sha256", "module", "platform"}
            or not all(isinstance(v, str) and v.strip() for v in typst.values())
            or not SHA256.fullmatch(typst["sha256"])):
        raise ValueError(f"invalid typst metadata in {MANIFEST}")
    files = manifest["files"]
    if not isinstance(files, dict) or files.keys() != _outputs(config.load_books()).keys():
        raise ValueError(f"{MANIFEST} does not list exactly the enabled book PDFs")
    for name, entry in files.items():
        _entry(name, entry)
    return manifest


def _inventory(directory: Path, names: Iterable[str], *, complete: bool) -> None:
    expected = {pdf_path(directory, name).name for name in names}
    present = set()
    for path in directory.iterdir():
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError(f"expected a regular draft file: {path}")
        if path.name.lower().endswith(".pdf"):
            present.add(path.name)
    if present - expected:
        raise ValueError(f"unexpected draft PDF: {sorted(present - expected)[0]}")
    if complete and expected - present:
        raise FileNotFoundError(f"missing draft PDF: {sorted(expected - present)[0]}")


def verify(directory: Path, *, tag: str) -> dict:
    manifest = load(directory, tag=tag)
    _clean(directory, config.load_books(), manifest["files"])
    _inventory(directory, manifest["files"], complete=True)
    for name, entry in manifest["files"].items():
        verify_file(pdf_path(directory, name), entry)
    return manifest


def _renderer() -> dict:
    spec = importlib.util.find_spec("typst._typst")
    if not spec or not spec.origin or not spec.origin.endswith(tuple(importlib.machinery.EXTENSION_SUFFIXES)):
        raise ValueError("cannot identify the typst._typst native extension")
    with _regular(Path(spec.origin).resolve(strict=True)) as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(version=importlib.metadata.version("typst"), sha256=digest)


def _render(books: list[config.Book]) -> build.BuildResult:
    # Bypass both the finished PDF and the shared Pandoc/main.typ stages. Two
    # different native extensions can report the very same Python version.
    env = dict(TBOOK_CACHE="0", TBOOK_BUILD_RELEASE="1")
    saved = {key: os.environ.get(key) for key in (*env, "TBOOK_RELEASE_PDF_DIR")}
    try:
        os.environ.update(env)
        os.environ.pop("TBOOK_RELEASE_PDF_DIR", None)
        return build.build(["pdf"], books)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _copy(source: Path, destination: Path) -> dict:
    digest = hashlib.sha256()
    with _regular(source) as src, destination.open("xb") as dst:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            digest.update(chunk)
            dst.write(chunk)
        entry = dict(size=dst.tell(), sha256=digest.hexdigest())
    _entry(source.name, entry)
    return entry


def prepare(directory: Path, *, tag: str) -> dict:
    books = config.load_books()
    outputs = _outputs(books)
    _clean(directory, books, outputs)
    identity = _identity(tag)
    if directory.is_symlink():
        raise ValueError(f"linked PDF directory: {directory}")
    directory.mkdir(parents=True, exist_ok=True)
    _inventory(directory, outputs, complete=False)
    for source in outputs.values():
        if (source.parent.is_symlink() or source.is_symlink() or (source.exists() and not source.is_file())
                or not source.resolve().is_relative_to(paths.ROOT.resolve())):
            raise ValueError(f"unsafe build output: {source}")
    typst = _renderer()
    result = _render(books)
    if result.failures:
        raise ValueError("\n".join(result.failures))
    missing = set(outputs.values()) - set(result.outputs)
    if missing:
        raise ValueError(f"PDF build omitted {sorted(missing)[0]}")
    _clean(directory, books, outputs)
    if _identity(tag) != identity or _renderer() != typst:
        raise ValueError("release inputs changed during PDF preparation")
    with TemporaryDirectory(dir=directory) as temp:
        stage = Path(temp)
        files = {name: _copy(source, pdf_path(stage, name)) for name, source in outputs.items()}
        manifest = dict(**identity, typst=typst, files=files)
        (stage / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        for name in files:
            pdf_path(stage, name).replace(pdf_path(directory, name))
        (stage / MANIFEST).replace(directory / MANIFEST)
    return manifest


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "verify"))
    parser.add_argument("--tag", required=True)
    parser.add_argument("--dir", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        operation = prepare if args.command == "prepare" else verify
        manifest = operation(args.dir, tag=args.tag)
    except (ValueError, OSError, ImportError, subprocess.SubprocessError, config.ConfigError, lean.LeanError) as exc:
        parser.exit(1, f"{MANIFEST}: {exc}\n")
    print(f"{args.command}: {len(manifest['files'])} PDFs for {args.tag} at {manifest['commit']}")


if __name__ == "__main__":
    main()
