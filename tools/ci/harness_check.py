"""Select host operations with Chrono FILEMAP and delegate book checks to tbook."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from ci import plan, testing
from tbook.template import TemplateConfig

ROOT = TOOLS.parent
REGISTRY = ".chrono-harness/FILEMAP.json"
OPERATIONS = {"test:tbook", "test:template-manifest", "test:harness-projections", "test:setup-proof",
              "test:filemap-inventory", "test:filemap-merge"}


def registry(tree, *, required, endpoint="candidate"):
    if REGISTRY not in tree.files:
        if required:
            raise ValueError(f"missing {REGISTRY}")
        return {}
    data = tree.json(REGISTRY)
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
        if missing_rows:
            raise ValueError(f"{REGISTRY}: unregistered path in {endpoint}: {min(missing_rows)}")
        missing_files = rows.keys() - tree.files
        if missing_files:
            raise ValueError(f"{REGISTRY}: registered path absent from {endpoint}: {min(missing_files)}")
    for path, row in rows.items():
        for edge in row["edges"]:
            target = edge["to"]
            if edge["kind"] == "test-execution" and target in OPERATIONS:
                continue
            if edge["kind"] == "runtime-input" and target.startswith("file:") and target[5:] in rows:
                continue
            raise ValueError(f"{REGISTRY}: invalid edge {path} -> {target}")
    return rows


def edges(rows):
    return [{"from": "file:" + path, **edge} for path, row in rows.items() for edge in row["edges"]]


def selection(old, current, changed):
    # Releases before native file checks shipped a partial (or no) base registry.
    before = registry(old, required=".chrono-harness/ci/check.json" in old.files, endpoint="base")
    after = registry(current, required=True)
    paths = set(changed)
    if REGISTRY in paths:
        paths.update(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))
    query = {"base": edges(before), "candidate": edges(after), "reachable_only": True,
             "seeds": [{"id": p, "node": "file:" + p, "reference": p, "reason": "changed"} for p in sorted(paths)]}
    run = subprocess.run(["chrono-judge-filemap", "closure-v1"], input=json.dumps(query),
                         stdout=subprocess.PIPE, text=True, check=True)
    return json.loads(run.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--head", help="exact checked-out candidate commit; default includes working changes")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--ci", action="store_true", help="book units run in the existing CI matrix")
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.head:
        old, current = plan.Tree(ROOT, args.base), plan.Tree(ROOT, args.head)
        if current.sha != plan.Tree(ROOT, "HEAD").sha:
            raise ValueError("candidate must be the checked-out HEAD")
        changed = plan.changed_paths(ROOT, old.sha, current.sha)
    else:
        old, current, changed = testing.working_changes(ROOT, args.base)
    template = TemplateConfig.load(ROOT)
    repo = json.loads((ROOT / ".chrono-harness/pr.json").read_text())["repository"]
    source_host = repo == template.repo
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
