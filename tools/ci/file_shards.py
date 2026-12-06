"""Execute and collect the book tests selected for a standalone file check."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from ci import plan, testing
from tbook import paths

PARENT = ".github/workflows/file-checks.yml"
KINDS = ("unit_tests", "browser_tests", "suites", "layer_manifests")
OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def fixed_pair(event, payload):
    """Return explicit book-test endpoints; initial inventories stay with Chrono."""
    if event == "workflow_dispatch":
        inputs = payload["inputs"]
        if inputs["initial"] in (True, "true"):
            if inputs.get("base"):
                raise ValueError("manual initial cannot include base")
            return None
        if inputs["initial"] not in (False, "false"):
            raise ValueError("manual initial flag is invalid")
        base, candidate = inputs["base"], inputs["candidate"]
    elif event == "push" and not payload.get("created"):
        base, candidate = payload["before"], payload["after"]
    else:
        return None
    if not all(isinstance(x, str) and OID.fullmatch(x) and int(x, 16) for x in (base, candidate)):
        raise ValueError("standalone file checks require both fixed Git endpoints")
    return base, candidate


def supported(root, pair, workflow_revision):
    """The running caller and candidate must agree on the managed delegation contract."""
    if not pair or not OID.fullmatch(workflow_revision):
        return False
    candidate = pair[1]
    from tbook import template
    manifest = template.Manifest.load(root)
    if not manifest or plan.git(root, "rev-parse", "HEAD").decode().strip() != candidate:
        return False
    for filename in (PARENT, ".github/workflows/native-file-checks.yml", "tools/ci/file_shards.py"):
        if filename not in manifest.files or manifest.files[filename] != template.file_entry(root / filename):
            return False
        if plan.git(root, "diff", "--name-only", workflow_revision, candidate, "--", filename):
            return False
    return True


def owns(root, base, repo):
    caller = os.environ.get("GITHUB_WORKFLOW_REF", "")
    if (not sys.platform.startswith("linux") or os.environ.get("CHRONO_CHECK_SOURCE") != "ci"
            or not caller.startswith(f"{repo}/{PARENT}@")):
        return False
    event = os.environ["GITHUB_EVENT_NAME"]
    if event not in {"push", "workflow_dispatch"}:
        return False
    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    pair = fixed_pair(event, payload)
    if not (pair and pair[0] == base and supported(root, pair, os.environ["CHRONO_WORKFLOW_REVISION"])):
        return False
    print(f"Standalone book-test shards in {caller} own {base}..{pair[1]} for run "
          f"{os.environ['GITHUB_RUN_ID']}, attempt {os.environ['GITHUB_RUN_ATTEMPT']}. "
          "The required check validates their original results.", flush=True)
    return True


def make_plan(selected, limits, identity):
    members = {kind: sorted(selected[kind]) for kind in KINDS}
    if any(len(set(items)) != len(items) for items in members.values()):
        raise ValueError("duplicate member in selected book tests")
    jobs = []
    for kind, items in members.items():
        if items and limits[kind] < 1:
            raise ValueError(f"no worker available for selected {kind}")
        for index, group in enumerate(plan.shards(items, limits[kind]), 1):
            jobs.append(dict(id=f"{kind}-{index}", kind=kind, items=group["items"]))
    return dict(identity=identity, members=members, jobs=jobs)


def validate(book_plan, reports, current_attempt):
    expected = {j["id"]: j for j in book_plan["jobs"]}
    if len(expected) != len(book_plan["jobs"]) or expected.keys() != reports.keys():
        raise ValueError("missing, duplicate or unexpected shard report")
    actual = {kind: [] for kind in KINDS}
    for name, job in expected.items():
        report = reports[name]
        produced = report["worker_attempt"]
        if (not isinstance(produced, str) or not re.fullmatch(r"[1-9][0-9]*", produced)
                or not int(book_plan["identity"]["attempt"]) <= int(produced) <= int(current_attempt)
                or report["identity"] != book_plan["identity"] or report["shard"] != name):
            raise ValueError(f"wrong producer for {name}")
        items = []
        for row in report["results"]:
            if type(row["exit_code"]) is not int or row["exit_code"] != 0:
                raise ValueError(f"failed book test in {name}")
            items.append(row["item"])
        if not items or sorted(items) != sorted(job["items"]):
            raise ValueError(f"wrong or incomplete members for {name}")
        actual[job["kind"]].extend(items)
    for kind, items in actual.items():
        if sorted(items) != book_plan["members"][kind] or len(set(items)) != len(items):
            raise ValueError(f"incomplete or overlapping {kind} execution")


def produce(root, pair, run, attempt):
    old, current = (plan.Tree(root, oid) for oid in pair)
    changed = plan.changed_paths(root, *pair)
    selected = plan.impact(current, old, changed, repo=os.environ["GITHUB_REPOSITORY"])
    if selected["suites"]:
        inventory = plan.execution_inventory(current)
        selected["suites"] = [unit for suite in selected["suites"] for unit in inventory[suite]]
    # Reserve one slot for each nonempty executor before sharing the Actions matrix.
    non_browser = sum(bool(selected[kind]) for kind in KINDS if kind != "browser_tests")
    browsers = min(len(selected["browser_tests"]), plan.tool_browser_shards(current.toml("site.toml")),
                   plan.viz_budget.MATRIX_LIMIT - non_browser)
    suites = plan.viz_budget.MATRIX_LIMIT - browsers - bool(selected["unit_tests"]) - bool(selected["layer_manifests"])
    limits = dict(unit_tests=1, browser_tests=browsers, suites=suites, layer_manifests=1)
    identity = dict(base=old.sha, candidate=current.sha, repository=os.environ["GITHUB_REPOSITORY"],
                    run=run, attempt=attempt)
    return make_plan(selected, limits, identity)


def execute(root, book_plan, name, directory):
    identity = book_plan["identity"]
    if (plan.git(root, "rev-parse", "HEAD").decode().strip() != identity["candidate"]
            or os.environ["GITHUB_RUN_ID"] != identity["run"]
            or os.environ["GITHUB_REPOSITORY"] != identity["repository"]):
        raise ValueError("worker checkout or run differs from plan")
    job, = [j for j in book_plan["jobs"] if j["id"] == name]
    if len(set(job["items"])) != len(job["items"]):
        raise ValueError("duplicate selection in shard")
    results = []
    if job["kind"] == "suites":
        browser_report = directory / "visualization.json"
        env = {**os.environ, "TBOOK_TEST_ITEMS": json.dumps(job["items"]), "GITHUB_SHA": identity["candidate"]}
        subprocess.run(["node", "tools/node/viz-test.mjs", "--selection-env", "TBOOK_TEST_ITEMS",
                        "--report", str(browser_report)], check=True, cwd=root, env=env)
        raw = json.loads(browser_report.read_text())
        if (raw["sha"] != identity["candidate"] or raw["run_id"] != identity["run"]
                or raw["run_attempt"] != os.environ["GITHUB_RUN_ATTEMPT"] or raw["profile"] != "normal"):
            raise ValueError("visualization report producer differs")
        results = [dict(item=row["unit"], exit_code=row["exit_code"]) for row in raw["results"]]
    else:
        for item in job["items"]:
            if job["kind"] == "layer_manifests":
                testing.check_layer_manifests(root, [item])
            else:
                testing.run_tests([item], required=job["kind"] == "browser_tests")
            results.append(dict(item=item, exit_code=0))
    report = dict(identity=identity, shard=name, results=results, worker_attempt=os.environ["GITHUB_RUN_ATTEMPT"])
    (directory / "result.json").write_text(json.dumps(report), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run", "collect"))
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--shard")
    parser.add_argument("--directory", type=Path)
    args = parser.parse_args()
    root = paths.ROOT
    if args.command == "plan":
        event = os.environ["GITHUB_EVENT_NAME"]
        pair = fixed_pair(event, json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text()))
        owned = supported(root, pair, os.environ["CHRONO_WORKFLOW_REVISION"])
        result = produce(root, pair, os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"]) if owned else None
        args.file.write_text(json.dumps(result), encoding="utf-8")
        rows = [
            dict(shard=job["id"], browser=job["kind"] in ("browser_tests", "suites"),
                 mdbook=job["kind"] in ("unit_tests", "browser_tests"))
            for job in result["jobs"]
        ] if result else []
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            print("active=" + str(bool(rows)).lower(), file=out)
            print("matrix=" + json.dumps({"include": rows}, separators=(",", ":")), file=out)
            print("attempt=" + os.environ["GITHUB_RUN_ATTEMPT"], file=out)
            print("digest=" + hashlib.sha256(args.file.read_bytes()).hexdigest(), file=out)
        return
    if hashlib.sha256(args.file.read_bytes()).hexdigest() != os.environ["PLAN_DIGEST"]:
        raise ValueError("downloaded shard plan differs from producer")
    book_plan = json.loads(args.file.read_text())
    if args.command == "run":
        args.directory.mkdir(parents=True, exist_ok=True)
        execute(root, book_plan, args.shard, args.directory)
    elif book_plan:
        prefix = "book-shard-" + book_plan["identity"]["attempt"] + "-"
        reports = {p.name.removeprefix(prefix): json.loads((p / "result.json").read_text())
                   for p in args.directory.iterdir() if p.is_dir()} if args.directory.exists() else {}
        if len(book_plan["jobs"]) == 1 and not reports and (args.directory / "result.json").is_file():
            report = json.loads((args.directory / "result.json").read_text())
            reports[report["shard"]] = report
        validate(book_plan, reports, os.environ["GITHUB_RUN_ATTEMPT"])


if __name__ == "__main__":
    main()
