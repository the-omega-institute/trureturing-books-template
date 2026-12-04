"""Bounded manual PR exports, controlled by the default branch, never normal CI coverage.

The default-branch checkout remains in place for every controller and tool entry.
A separate, validated worktree supplies candidate prose and receives its outputs.
External commands use argv, and API credentials are neither serialized nor logged.
"""
from __future__ import annotations

import argparse
import base64
from dataclasses import asdict
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tbook import mdscan  # noqa: E402

SHA = re.compile(r"[0-9a-f]{40}\Z")
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
MEDIA = {"figure", "viz", "film", "slides", "stats"}
RUNTIME_CAPABILITIES = (
    "ACTIONS_RUNTIME_TOKEN", "ACTIONS_CACHE_URL", "ACTIONS_RESULTS_URL", "ACTIONS_RUNTIME_URL",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_URL",
)


class ExportError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ExportError(message)


def parse_books(value):
    try:
        books = json.loads(value)
    except (ValueError, TypeError) as exc:
        raise ExportError("export_books must be a JSON array") from exc
    require(isinstance(books, list) and 1 <= len(books) <= 2, "select one or two books")
    require(all(isinstance(s, str) and NAME.fullmatch(s) for s in books), "invalid book slug")
    require(len(set(books)) == len(books), "duplicate book")
    return books


def api(path):
    request = urllib.request.Request(
        "https://api.github.com/" + path,
        headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                 "Authorization": "Bearer " + os.environ["GH_TOKEN"]})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def validate_request(env, repo, pr, head, number):
    name, default = repo.get("full_name"), repo.get("default_branch")
    require(name == env.get("GITHUB_REPOSITORY"), "repository identity mismatch")
    require(env.get("GITHUB_EVENT_NAME") == "workflow_dispatch", "manual exports only")
    ref = "refs/heads/" + default
    require(env.get("GITHUB_REF") == ref, "dispatch from the default branch")
    require(env.get("GITHUB_WORKFLOW_REF") == f"{name}/.github/workflows/book-exports.yml@{ref}",
            "use the default branch workflow")
    require(bool(SHA.fullmatch(head)) and bool(SHA.fullmatch(env.get("GITHUB_SHA", ""))),
            "full lowercase 40-character SHAs are required")
    require(pr.get("number") == number and pr.get("state") == "open", "PR must be open")
    require(pr.get("head", {}).get("repo", {}).get("full_name") == name, "fork PRs are excluded")
    require(pr.get("base", {}).get("repo", {}).get("full_name") == name, "base repository mismatch")
    require(pr.get("base", {}).get("ref") == default, "PR must target the default branch")
    require(pr.get("head", {}).get("sha") == head, "PR head moved or does not match head")
    require(bool(SHA.fullmatch(pr.get("base", {}).get("sha", ""))), "invalid base SHA")
    require(type(pr.get("changed_files")) is int and 1 <= pr["changed_files"] <= 3000,
            "PR file count must be in 1..3000 (GitHub files API limit)")


def api_files(repo, number, expected):
    rows = []
    for page in range(1, 32):
        chunk = api(f"repos/{repo}/pulls/{number}/files?per_page=100&page={page}")
        require(isinstance(chunk, list) and len(chunk) <= 100, "invalid files API page")
        rows.extend(chunk)
        require(len(rows) <= 3000, "files API limit exceeded")
        if len(chunk) < 100:
            break
    else:
        raise ExportError("files API did not terminate")
    names = [row.get("filename") for row in rows]
    require(len(rows) == expected and len(set(names)) == len(names), "incomplete or duplicate files API")
    return rows


def git(root, *args, env=None):
    return subprocess.run(["git", "-C", str(root), "-c", "core.hooksPath=/dev/null", *args],
                          check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env).stdout


def parse_raw(raw):
    if not raw:
        return []
    require(raw.endswith(b"\0"), "unterminated Git raw diff")
    parts = raw[:-1].split(b"\0")
    require(len(parts) % 2 == 0, "malformed Git raw diff")
    result = []
    for index in range(0, len(parts), 2):
        header = parts[index].decode("ascii").split()
        require(len(header) == 5 and header[0].startswith(":"), "malformed Git change")
        old_mode, new_mode, old_oid, new_oid, status = header
        require(bool(SHA.fullmatch(old_oid)) and bool(SHA.fullmatch(new_oid)), "abbreviated Git object")
        result.append(dict(path=parts[index + 1].decode("utf-8"), old_mode=old_mode[1:],
                           new_mode=new_mode, old_oid=old_oid, new_oid=new_oid, status=status))
    return result


def diff(root, before, after):
    return parse_raw(git(root, "diff", "--raw", "-z", "--no-abbrev", "--no-renames",
                         "--no-ext-diff", "--no-textconv", before, after, "--"))


def media_references(text):
    issues = []
    nodes = mdscan.parse_blocks(text, issues)
    require(not issues, "Markdown scanner issues: cannot certify unchanged media")
    return [(node.attrs.id, node.attrs.classes, node.attrs.kv)
            for node in mdscan.walk(nodes)
            if isinstance(node, mdscan.Div) and MEDIA.intersection(node.classes)]


def validate_diff(changes, books, read_blob):
    for change in changes:
        path = change["path"]
        parts = PurePosixPath(path).parts
        require("\\" not in path and str(PurePosixPath(path)) == path and
                not any(ord(char) < 32 or ord(char) == 127 for char in path) and
                all(part not in ("", ".", "..") for part in parts) and not path.startswith("/"),
                f"unsafe path: {path!r}")
        status = change["status"]
        require(status in ("A", "M") and change["new_mode"] == "100644" and
                change["old_mode"] == ("000000" if status == "A" else "100644"),
                f"only added/modified ordinary prose files are allowed: {path}")
        if path == "trureturing.lock.json":
            require(status == "M", "the lock must already exist")
            continue
        require(len(parts) >= 4 and parts[0] == "books" and parts[1] in books and
                parts[2] in books[parts[1]] and path.endswith(".md"),
                f"outside selected prose/lock scope: {path}")
        before = read_blob(change["old_oid"]) if status == "M" else ""
        require(media_references(before) == media_references(read_blob(change["new_oid"])),
                f"media references changed: {path}")


def reconcile_files(changes, rows):
    actual = {c["path"]: c for c in changes}
    require(len(actual) == len(changes) == len(rows), "API/Git file count mismatch")
    for row in rows:
        change = actual.get(row.get("filename"))
        require(change is not None and "previous_filename" not in row and
                row.get("status") == {"A": "added", "M": "modified"}.get(change["status"]) and
                row.get("sha") == change["new_oid"], "API/Git file, status or blob mismatch")


def expected_outputs(spec):
    outputs = []
    for book in spec:
        slug, version = book["slug"], book["version"]
        for lang in book["languages"]:
            outputs.append(f"build/html/{slug}/{lang}/index.html")
            stem = f"build/dist/{slug}/{slug}-{version}-{lang}"
            outputs.extend(f"{stem}-{variant}.pdf" for variant in book["pdf"])
            outputs.append(f"{stem}.epub")
    return outputs


def require_epub(report):
    require(not report.skipped and report.valid and not report.errors,
            "EPUBCheck must actually run and accept every EPUB")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(root, out):
    books = parse_books(os.environ.get("EXPORT_BOOKS", ""))
    raw_number, head = os.environ.get("EXPORT_PR", ""), os.environ.get("EXPORT_HEAD", "")
    require(bool(re.fullmatch(r"[1-9][0-9]*", raw_number)), "export_pr must be a positive PR number")
    number, repo = int(raw_number), os.environ["GITHUB_REPOSITORY"]
    repository, pr = api(f"repos/{repo}"), api(f"repos/{repo}/pulls/{number}")
    validate_request(os.environ, repository, pr, head, number)
    # Record the declared public workflow identity, rather than process output
    # from the credential-bearing fetch environment. Verify the actual checkout.
    workflow_commit = os.environ["GITHUB_SHA"]
    require(git(root, "rev-parse", "HEAD").decode().strip() == workflow_commit, "trusted checkout mismatch")
    rows = api_files(repo, number, pr["changed_files"])
    # checkout deliberately does not persist credentials. Supply its read-only
    # repository token to this fetch only, in process environment, never argv/logs.
    fetch_env = dict(os.environ)
    index = int(fetch_env.get("GIT_CONFIG_COUNT", "0"))
    fetch_env[f"GIT_CONFIG_KEY_{index}"] = "http.https://github.com/.extraheader"
    auth = base64.b64encode(("x-access-token:" + os.environ["GH_TOKEN"]).encode()).decode()
    fetch_env[f"GIT_CONFIG_VALUE_{index}"] = "AUTHORIZATION: basic " + auth
    fetch_env["GIT_CONFIG_COUNT"] = str(index + 1)
    git(root, "fetch", "--no-tags", "origin", head, pr["base"]["sha"], env=fetch_env)
    merge_base = git(root, "merge-base", pr["base"]["sha"], head).decode().strip()
    # Import only the trusted copy; metadata is forbidden from changing below.
    from tbook import config
    selected = config.load_books(books)
    spec = []
    for book in selected:
        require(1 <= len(book.languages) <= 2 and all(NAME.fullmatch(s) for s in book.languages),
                "each book must have one or two named editions")
        require(book.outputs_html and book.outputs_epub and 1 <= len(book.outputs_pdf) <= 3,
                "selected books must enable HTML, EPUB and one to three PDF variants")
        require(set(book.outputs_pdf) <= {"screen", "print", "academic"}, "unknown PDF variant")
        require(NAME.fullmatch(book.version.replace(".", "-")) is not None, "unsafe artifact version")
        spec.append(dict(slug=book.slug, version=book.version, languages=book.languages, pdf=book.outputs_pdf))
    languages = {b["slug"]: b["languages"] for b in spec}
    read = lambda oid: git(root, "cat-file", "blob", oid).decode("utf-8")
    pr_changes = diff(root, merge_base, head)
    reconcile_files(pr_changes, rows)
    validate_diff(pr_changes, languages, read)
    # Also compare against the workflow's source: an old PR cannot restore older
    # tools, actions, dependency recipes or other executable/configuration inputs.
    validate_diff(diff(root, workflow_commit, head), languages, read)
    # Re-read head after pagination/object validation, before the candidate checkout.
    current = api(f"repos/{repo}/pulls/{number}")
    validate_request(os.environ, repository, current, head, number)
    require(current["base"]["sha"] == pr["base"]["sha"] and current["changed_files"] == len(rows),
            "PR base or diff moved during validation")
    request = dict(kind="manual-book-exports", status="VALIDATED_NOT_BUILT", repository=repo, pr=number,
                   workflow_commit=workflow_commit, workflow_tree=git(root, "rev-parse", f"{workflow_commit}^{{tree}}").decode().strip(),
                   controller_sha256=digest(Path(__file__)),
                   base_sha=pr["base"]["sha"], merge_base=merge_base, head=head,
                   tree=git(root, "rev-parse", f"{head}^{{tree}}").decode().strip(), books=spec,
                   run_id=os.environ.get("GITHUB_RUN_ID"), run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT"),
                   changed_files=rows, operations=[], epubcheck=[], outputs=[])
    write_json(out / "manifest.json", request)
    verify_trusted(root, request)
    return request


def verify_checkout(root, request, *, label="candidate"):
    require(git(root, "rev-parse", "HEAD").decode().strip() == request["head"], f"{label} HEAD mismatch")
    require(git(root, "rev-parse", "HEAD^{tree}").decode().strip() == request["tree"], f"{label} tree mismatch")
    require(not git(root, "status", "--porcelain=v1", "-z", "--untracked-files=no"), "tracked source changed")


def verify_trusted(root, request):
    verify_checkout(root, dict(head=request["workflow_commit"], tree=request["workflow_tree"]), label="trusted")


def candidate_path(root, out):
    candidate = out.with_name(out.name + "-candidate")
    require(not candidate.is_relative_to(root) and not root.is_relative_to(candidate),
            "candidate must be outside the trusted checkout")
    return candidate


def supply_dependencies(root, candidate):
    supplied = []
    for relative, required in (("node_modules", True), (".cache/fonts", False)):
        source, target = root / relative, candidate / relative
        require(not git(root, "ls-files", "-z", "--", relative) and
                not git(candidate, "ls-files", "-z", "--", relative),
                f"dependency path contains tracked files: {relative}")
        require(not os.path.lexists(target), f"dependency destination already exists: {relative}")
        require(not source.is_symlink() and source.resolve().is_relative_to(root),
                f"dependency source escapes trusted checkout: {relative}")
        if not source.exists():
            require(not required, f"trusted setup dependency missing: {relative}")
            continue
        require(source.is_dir(), f"dependency source is not a directory: {relative}")
        require(not target.parent.is_symlink() and target.parent.resolve().is_relative_to(candidate),
                f"dependency destination escapes candidate: {relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        # Copy trusted setup products, never a whole cache or candidate source.
        # Distinct copies also avoid writing through into the trusted checkout.
        shutil.copytree(source, target, symlinks=True)
        supplied.append(relative)
    return supplied


def materialize(root, out, request):
    verify_trusted(root, request)
    candidate = candidate_path(root, out)
    require(not os.path.lexists(candidate), "candidate destination already exists")
    git(root, "worktree", "add", "--detach", str(candidate), request["head"])
    verify_checkout(candidate, request)
    request["supplied_dependencies"] = supply_dependencies(root, candidate)
    verify_checkout(candidate, request)
    verify_trusted(root, request)
    request["status"] = "MATERIALIZED_NOT_BUILT"
    write_json(out / "manifest.json", request)


def strip_runtime_capabilities():
    # Applies to direct library subprocesses (including EPUBCheck) as well as
    # run_logged children. Later workflow steps get their normal runner env.
    for key in RUNTIME_CAPABILITIES:
        os.environ.pop(key, None)


def run_logged(root, out, request, argv, env, *, stdout_path=None):
    index = len(request["operations"])
    log = out / f"{index:02d}-{Path(argv[0]).name}.log"
    try:
        with log.open("wb") as stream:
            if stdout_path is None:
                result = subprocess.run(argv, cwd=root, env=env, stdout=stream, stderr=subprocess.STDOUT)
            else:
                with stdout_path.open("wb") as output:
                    result = subprocess.run(argv, cwd=root, env=env, stdout=output, stderr=stream)
    except OSError as exc:
        request["operations"].append(dict(argv=argv, exit_code=None, launch_error=str(exc), log=log.name))
        write_json(out / "manifest.json", request)
        raise ExportError(f"command did not start; see manifest: {argv[0]}") from exc
    request["operations"].append(dict(argv=argv, exit_code=result.returncode, log=log.name))
    write_json(out / "manifest.json", request)
    require(result.returncode == 0, f"command failed ({result.returncode}); see {log.name}")
    return log


def build(root, out, request):
    strip_runtime_capabilities()
    candidate = candidate_path(root, out)
    verify_trusted(root, request)
    verify_checkout(candidate, request)
    env = {**os.environ, "TBOOK_ROOT": str(candidate), "TBOOK_CACHE_REMOTE": "1", "TBOOK_EPUBCHECK": "1",
           "TBOOK_PYTHON": sys.executable, "PYTHONPATH": str(root / "tools")}
    bootstrap = str(root / "tbook")
    request["status"] = "BUILDING"
    try:
        # Same branch-lock snapshot contract as the registered resolve-lock action.
        snapshot = out / "resolved-lock.json"
        run_logged(candidate, out, request, [bootstrap, "resolve-lock", "--branch-only"], env, stdout_path=snapshot)
        if snapshot.stat().st_size:
            lock = json.loads(snapshot.read_text(encoding="utf-8"))
            require(bool(SHA.fullmatch(lock.get("commit", ""))), "invalid resolved lock")
            env["TBOOK_LOCK_SNAPSHOT"] = str(snapshot)
            request["resolved_lock"] = dict(commit=lock["commit"], sha256=digest(snapshot))
        else:
            request["resolved_lock"] = None
        args = [item for book in request["books"] for item in ("--book", book["slug"])]
        run_logged(candidate, out, request, [bootstrap, "check", *args], env)
        run_logged(candidate, out, request, [sys.executable, str(root / "tools/ci/stills.py"), "--ensure-books",
                                      *[b["slug"] for b in request["books"]]], env)
        env["TBOOK_STILLS_REQUIRE_CACHE"] = "1"
        languages = sorted({lang for book in request["books"] for lang in book["languages"]})
        run_logged(candidate, out, request, [bootstrap, "build", "html", "pdf", "epub", *args,
                                      *[item for lang in languages for item in ("--lang", lang)]], env)
        request["status"] = "BUILT_PENDING_OUTPUT_VALIDATION"
    finally:
        try:
            verify_checkout(candidate, request)
            verify_trusted(root, request)
        finally:
            write_json(out / "manifest.json", request)


def collect(root, out, request):
    strip_runtime_capabilities()
    candidate = candidate_path(root, out)
    verify_trusted(root, request)
    verify_checkout(candidate, request)
    # Only trusted modules are imported; the candidate supplies validated data.
    os.environ["TBOOK_ROOT"] = str(candidate)
    from tbook import pandoc
    request["tools"] = {"python": sys.version.split()[0]}
    for package in ("pypandoc_binary", "typst", "epubcheck"):
        try:
            request["tools"][package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            request["tools"][package] = "MISSING"
    for name, argv in (("node", ["node", "--version"]), ("mdbook", ["mdbook", "--version"]),
                       ("java", ["java", "-version"]),
                       ("pandoc", [sys.executable, "-c", "import pypandoc; print(pypandoc.get_pandoc_version())"])):
        log = run_logged(candidate, out, request, argv, os.environ.copy())
        request["tools"][name] = log.read_text(encoding="utf-8", errors="replace").strip()
    failures, files = [], set()
    for name in expected_outputs(request["books"]):
        path = candidate / name
        if not path.is_file() or path.is_symlink() or not path.stat().st_size:
            failures.append(f"missing/empty/linked output: {name}")
            continue
        files.add(path)
        if name.endswith("index.html"):
            files.update(p for p in path.parent.rglob("*") if p.is_file())
        if name.endswith(".epub"):
            report = pandoc.check_epub(path)
            request["epubcheck"].append(dict(path=name, **asdict(report)))
            try:
                require_epub(report)
            except ExportError as exc:
                failures.append(f"{name}: {exc}")
    for path in sorted(files):
        require(not path.is_symlink() and path.resolve().is_relative_to(candidate), "linked output escapes source")
        request["outputs"].append(dict(path=path.relative_to(candidate).as_posix(),
                                       bytes=path.stat().st_size, sha256=digest(path)))
    verify_checkout(candidate, request)
    verify_trusted(root, request)
    require(request["status"] == "BUILT_PENDING_OUTPUT_VALIDATION" and not failures,
            "; ".join(failures) or "build phase did not finish")
    request["status"] = "PASSED_MANUAL_EXPORTS_ONLY"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["prepare", "materialize", "build", "collect"])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root, out = args.root.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    request = dict(kind="manual-book-exports", status="FAILED_BEFORE_VALIDATION")
    try:
        if args.phase == "prepare":
            request = prepare(root, out)
        else:
            request = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            {"materialize": materialize, "build": build, "collect": collect}[args.phase](root, out, request)
    except Exception as exc:
        if args.phase == "prepare" and (out / "manifest.json").is_file():
            request = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        request["status"] = "FAILED_MANUAL_EXPORTS"
        request.setdefault("failures", []).append(str(exc))
        print(f"::error::manual book exports failed: {exc}", file=sys.stderr)
        return 1
    finally:
        write_json(out / "manifest.json", request)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
