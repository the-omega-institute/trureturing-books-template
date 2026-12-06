#!/usr/bin/env python3
"""Select host operations with Chrono FILEMAP and delegate book checks to tbook."""
import argparse
import json
import os
import re
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tbook import PY_MIN, require_python
require_python()

from ci import file_shards, plan, testing
from tbook import template

ROOT = TOOLS.parent
REGISTRY = ".chrono-harness/FILEMAP.json"
# These three checks predate execution plans in historical adoption baselines.
PRE_NATIVE_TESTS = {"test:tbook", "test:template-manifest", "test:harness-projections"}


def sibling(path):
    parent, _, name = path.rpartition("/")
    return parent == REGISTRY.rpartition("/")[0] and PurePosixPath(name).match("filemap.*.json")


def filemap_view(tree, siblings, *, reserved):
    def distinct(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate JSON member")
        return obj

    documents = {}
    for path in [REGISTRY, *sorted(siblings)]:
        try:
            documents[path] = json.loads(tree.read(path), object_pairs_hook=distinct)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error
    query = {"path": REGISTRY, "documents": documents}
    operation = "filemap-view-v1"
    if reserved:
        query["tree"] = tree.file_modes
        operation = "filemap-tree-view-v1"
    result = subprocess.run(["chrono-judge-registration", operation],
                            input=json.dumps(query, allow_nan=False),
                            stdout=subprocess.PIPE, text=True, check=True)
    return json.loads(result.stdout)


def registry(tree, *, required, endpoint="candidate", defer_missing=False):
    if REGISTRY not in tree.files:
        if required:
            raise ValueError(f"missing {REGISTRY}")
        return {}, {}, None, set()
    data = tree.json(REGISTRY)
    reservations = data.get("reserved_files")
    reserved_paths = set()
    origins = {}
    siblings = [path for path in tree.files if sibling(path)]
    if siblings or "reserved_files" in data:
        view = filemap_view(tree, siblings, reserved="reserved_files" in data)
        data = view["filemap"]
        for path, source in view["file_origins"].items():
            origins[path] = source["path"]
            if source["pointer"].startswith("/reserved_files/"):
                reserved_paths.add(path)
    if data["schema_version"] != 2:
        raise ValueError(f"{REGISTRY}: expected schema_version 2")
    rows = {}
    for row in data["files"]:
        path = row["path"]
        if not path or path in rows or not row["owner"] or not row["cost"]:
            raise ValueError(f"{REGISTRY}: invalid or duplicate row for {path!r}")
        rows[path] = row
    if required:
        missing_rows = tree.files - rows.keys()
        if missing_rows and not defer_missing:
            raise ValueError(f"{REGISTRY}: unregistered path in {endpoint}: {min(missing_rows)}")
        missing_files = rows.keys() - tree.files
        if missing_files:
            raise ValueError(f"{REGISTRY}: registered path absent from {endpoint}: {min(missing_files)}")
    plans = data.get("execution_plans", {})
    if not isinstance(plans, dict):
        raise ValueError(f"{REGISTRY}: expected execution_plans object in {endpoint}")
    targets = plans if required or "execution_plans" in data else PRE_NATIVE_TESTS
    for path, row in rows.items():
        for edge in row["edges"]:
            target = edge["to"]
            if edge["kind"] == "test-execution" and target in targets:
                continue
            if edge["kind"] == "runtime-input" and target.startswith("file:") and target[5:] in rows:
                continue
            raise ValueError(f"{REGISTRY}: invalid edge {path} -> {target}")
    return rows, origins, reservations, reserved_paths


def edges(rows):
    return [{"from": "file:" + path, **edge} for path, row in rows.items() for edge in row["edges"]]


def forward_registration(old, current, before, after, changed):
    """Admit only complete missing-row repairs; retain the actual historical rows."""
    missing = old.files - before.keys()
    if not missing:
        return set()
    original = f"{REGISTRY}: unregistered path in base: {min(missing)}"
    def reject(reason):
        raise ValueError(f"{original}; forward registration denied: {reason}")
    if old.files != current.files:
        reject("tracked path set changed")
    if any(path != REGISTRY and not sibling(path) for path in changed):
        reject("non-FILEMAP bytes changed")
    old_objects = getattr(old, "objects", None)
    new_objects = getattr(current, "objects", None)
    if old_objects is None or new_objects is None:
        reject("repair requires fixed Git object identities")
    if any(not old_objects.get(path) or old_objects.get(path) != new_objects.get(path)
           for path in old.files if path != REGISTRY and not sibling(path)):
        reject("non-FILEMAP Git object changed or is unknown")
    if old.file_modes != current.file_modes:
        reject("file modes changed")
    if any(old.file_modes.get(path) not in {"100644", "100755"} for path in missing):
        reject("missing historical file is not regular")
    if any(after.get(path) != row for path, row in before.items()):
        reject("existing file row changed or was removed")
    if after.keys() - before.keys() != missing or after.keys() != current.files:
        reject("candidate does not cover exactly the missing file rows")
    for path in sorted(p for p in old.files if p == REGISTRY or sibling(p)):
        historical = dict(old.json(path))
        candidate = dict(current.json(path))
        old_paths = {r["path"] for r in historical.pop("files", [])}
        new_paths = {r["path"] for r in candidate.pop("files", [])}
        if old_paths - new_paths:
            reject("existing file row moved from " + path)
        if historical != candidate:
            reject("non-file FILEMAP declaration changed")
    return missing


def selection(old, current, changed):
    # Releases before native file checks shipped a partial (or no) base registry.
    native_base = ".chrono-harness/ci/check.json" in old.files
    before, old_sources, old_reservations, old_reserved = registry(
        old, required=native_base, endpoint="base", defer_missing=native_base)
    try:
        after, new_sources, new_reservations, new_reserved = registry(current, required=True)
    except ValueError as error:
        missing = old.files - before.keys() if native_base else set()
        if missing:
            raise ValueError(f"{REGISTRY}: unregistered path in base: {min(missing)}; "
                             f"candidate validation failed: {error}") from error
        raise
    repaired = forward_registration(old, current, before, after, changed) if native_base else set()
    paths = set(changed)
    changed_reserved_paths = paths & (old_reserved | new_reserved)
    if changed_reserved_paths and old_reservations != new_reservations:
        raise ValueError(f"{REGISTRY}: reservation changed with reserved file {min(changed_reserved_paths)}")
    if REGISTRY in paths or any(sibling(path) for path in paths):
        paths.update(p for p in before.keys() | after.keys()
                     if before.get(p) != after.get(p) or old_sources.get(p, REGISTRY) != new_sources.get(p, REGISTRY))
    query = {"base": edges(before), "candidate": edges(after), "reachable_only": True,
             "seeds": [{"id": p, "node": "file:" + p, "reference": p, "reason": "changed"} for p in sorted(paths)]}
    run = subprocess.run(["chrono-judge-filemap", "closure-v1"], input=json.dumps(query),
                         stdout=subprocess.PIPE, text=True, check=True)
    result = json.loads(run.stdout)
    if repaired:
        result["forward_file_registration"] = {"original_unregistered_files": sorted(repaired),
                                               "inventory_only": True, "candidate_inventory_complete": True}
    return result


def fixed_book_command(root, base, candidate, repo, command):
    """Run a clean admitted candidate against its immutable Linux publishing image."""
    image = (root / ".chrono-harness/ci/book-runtime-image").read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[a-z0-9./_-]+@sha256:[0-9a-f]{64}", image):
        raise ValueError("book runtime must be an OCI image pinned by SHA-256")
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo) or repo.split("/")[1] in (".", ".."):
        raise ValueError("book runtime requires a public GitHub owner/repository identity")
    with tempfile.TemporaryDirectory(prefix="fixed-book-") as temporary:
        source = Path(temporary) / "source.git"
        subprocess.run(["git", "init", "--quiet", "--bare", "--template=", str(source)], check=True)
        fetch = ["git", "-C", str(source), "fetch", "--quiet", "--no-tags", "--update-shallow"]
        # Give the transfer a common commit before asking for the candidate.
        # Only Git objects and the two explicit refs enter the container.
        # The host checkout may be a partial clone. Let its upload-pack
        # obtain missing objects before the offline container receives the refs.
        fetch_env = {**os.environ, "GIT_NO_LAZY_FETCH": "0"}
        subprocess.run([*fetch, "--depth=1", str(root), f"{base}:refs/heads/base"], check=True, env=fetch_env)
        subprocess.run([*fetch, str(root), f"{candidate}:refs/heads/book"], check=True, env=fetch_env)
        subprocess.run([
            "/usr/bin/docker", "run", "--rm", "--init", "--read-only", "--network", "none",
            "--tmpfs", "/tmp:exec", "--tmpfs", "/root:exec",
            # Slidev writes optimized modules alongside its read-only package installation.
            "--tmpfs", "/opt/tbook/node_modules/.vite",
            "--volume", f"{source}:/source:ro", image, "bash", "-eu", "-o", "pipefail", "-c",
            'git config --global --add safe.directory /source\n'
            'git clone --quiet --no-local --branch book file:///source /tmp/book\n'
            'cd /tmp/book\n'
            'test "$(git rev-parse HEAD)" = "$1"\n'
            'git remote set-url origin "$2"\n'
            'shift 2\n'
            'python "$TBOOK_TOOLCHAIN/container/prepare.py"\n'
            'exec "$@"',
            "book-runtime", candidate, f"https://github.com/{repo}.git", *command,
        ], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version="tbook harness-check 1")
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--book-action", choices=("test", "inspect", "node-suite"),
                        help="run the selected registered publication operation at the fixed candidate")
    parser.add_argument("--suite", help="registered JavaScript suite for --book-action node-suite")
    parser.add_argument("--head", help="exact checked-out candidate commit; default includes working changes")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--ci", action="store_true", help="book units run in the existing CI matrix")
    args = parser.parse_args()
    if args.book_action:
        minimum = ".".join(map(str, PY_MIN))
        print(f"Book check Python {sys.version.split()[0]} at {sys.executable} (requires >= {minimum})", file=sys.stderr)
    os.chdir(ROOT)
    if args.book_action:
        if not args.head or args.ci or args.list:
            parser.error("--book-action requires --head and runs the selected operation")
        if bool(args.suite) != (args.book_action == "node-suite"):
            parser.error("--suite is required exclusively for --book-action node-suite")
        head = plan.git(ROOT, "rev-parse", "--verify", "HEAD").decode().strip()
        if args.head != head or not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", args.base):
            parser.error("registered book actions require a full base OID and the checked-out candidate OID")
        repo = template._origin_repo(ROOT)
        if args.book_action == "test":
            # The fixed Linux runtime receives only Git objects and command arguments.
            if testing.pr_check_owns_tests(ROOT, args.base, repo) or file_shards.owns(ROOT, args.base, repo):
                return
            command = ["./tbook", "test", "--base", args.base]
        elif args.book_action == "inspect":
            command = ["./tbook", "template", "list", "--json"]
            if repo.lower() == template.TemplateConfig.load(ROOT).repo.lower():
                command = ["bash", "-ec", './tbook template manifest --check >&2\nexec "$@"', "manifest", *command]
        else:
            suite = PurePosixPath(args.suite)
            if suite.is_absolute() or ".." in suite.parts or args.suite != suite.as_posix():
                parser.error("--suite requires a repository-relative path")
            command = ["node", "--", args.suite]
        if sys.platform.startswith("linux"):
            fixed_book_command(ROOT, args.base, head, repo, command)
        elif sys.platform == "darwin":
            # Ordinary book checks select Python through the same tbook launcher as authors.
            # The native proof operations have their own registered replay entry.
            env = dict(os.environ, TBOOK_NATIVE_BOOK_CHECK="1")
            subprocess.run(command, cwd=ROOT, env=env, check=True)
        else:
            subprocess.run(command, cwd=ROOT, check=True)
        return
    if args.head:
        old, current = plan.Tree(ROOT, args.base), plan.Tree(ROOT, args.head)
        if current.sha != plan.Tree(ROOT, "HEAD").sha:
            raise ValueError("candidate must be the checked-out HEAD")
        changed = plan.changed_paths(ROOT, old.sha, current.sha)
    else:
        old, current, changed = testing.working_changes(ROOT, args.base)
    repo = template._origin_repo(ROOT)
    if not repo:
        raise ValueError("cannot determine the GitHub repository for this checkout")
    source_host = repo == template.TemplateConfig.load(ROOT).repo
    result = selection(old, current, changed)
    selected = result["selected_tests"]
    print(json.dumps({"base": old.sha, "candidate": getattr(current, "sha", "working-tree"),
                      "changed": changed, **result}, ensure_ascii=False), flush=True)
    if args.list:
        if "test:tbook" in selected:
            print(json.dumps(plan.impact(current, old, changed, template=source_host, repo=repo), ensure_ascii=False, indent=2))
        return
    # CI validates the committed publication manifest in the existing matrix.
    # Setup may refresh this checkout's guide and Copier answers afterwards.
    if source_host and not args.ci and "test:template-manifest" in selected:
        subprocess.run(["./tbook", "template", "manifest", "--check"], check=True)
    if source_host and {"test:setup-proof", "test:harness-projections"}.intersection(selected):
        subprocess.run(["sh", ".chrono-harness/verification/check.sh"], check=True)
    if "test:tbook" in selected and not args.ci:
        subprocess.run(["./tbook", "test", "--base", old.sha], check=True)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
