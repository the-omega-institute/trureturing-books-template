"""Verify a merged books PR, its deployment and optional installed template release."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib
from urllib.parse import quote, urlencode


def gh_json(endpoint):
    return json.loads(subprocess.check_output(["gh", "api", endpoint]))


def judge(operation, evidence):
    subprocess.run(["chrono-host-release", operation], input=json.dumps(evidence), text=True, check=True)


def file_at(repo, sha, path):
    blob = gh_json(f"repos/{repo}/contents/{path}?ref={sha}")
    return base64.b64decode(blob["content"])


def push_run(repo, branch, sha, workflow):
    query = urlencode({"branch": branch, "head_sha": sha, "event": "push", "per_page": 1})
    runs = gh_json(f"repos/{repo}/actions/workflows/{workflow}/runs?{query}")["workflow_runs"]
    if not runs:
        raise ValueError(f"{repo}: missing {workflow} push for {sha}")
    return runs[0]


def verify_run(repo, branch, sha, workflow, job, step, *, attempt=None):
    run = push_run(repo, branch, sha, workflow)
    run_id = run["id"]
    attempts = f"repos/{repo}/actions/runs/{run_id}/attempts"
    if attempt is not None:
        run = gh_json(f"{attempts}/{attempt}")
        if (run["id"], run["run_attempt"]) != (run_id, attempt):
            raise ValueError(f"expected run {run_id} attempt {attempt}, got {run['id']}/{run['run_attempt']}")
    number = run["run_attempt"]
    judge("template-run-v1", dict(repository=repo, branch=branch, sha=sha, workflow=workflow, run=run))
    url = f"{attempts}/{number}/jobs"
    pages = json.loads(subprocess.check_output(["gh", "api", "--paginate", "--slurp", url]))
    jobs = [j for page in pages for j in page["jobs"]]
    for row in jobs:
        if row["name"] == job and (row["run_id"], row["run_attempt"]) != (run_id, number):
            raise ValueError(f"{job} belongs to run {row['run_id']} attempt {row['run_attempt']}, expected {run_id}/{number}")
    judge("template-acceptance-v1", dict(sha=sha, jobs=jobs, required_jobs=[job], step=step))
    return run["html_url"] + f"/attempts/{number}"


def verify_covering_tree(landed, deployed, *, release=False):
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", deployed):
        raise ValueError("--pages-sha requires the full commit SHA from the Pages run")
    ancestry = subprocess.run(["git", "merge-base", "--is-ancestor", landed, deployed])
    if ancestry.returncode:
        raise ValueError(f"cannot verify {deployed} is a descendant of {landed} in local history")

    def changed_paths(base, head):
        raw = subprocess.check_output(["git", "diff", "--no-renames", "--name-only", "-z", base, head, "--"])
        return set(raw.split(b"\0")) - {b""}

    required = changed_paths(landed + "^1", landed)
    if release:
        required.update({b"template.toml", b"template-manifest.json"})
    modified = required & changed_paths(landed, deployed)
    if modified:
        names = ", ".join(name.decode(errors="backslashreplace") for name in sorted(modified))
        raise ValueError(f"deployed tree differs on files changed by the PR: {names}")


def verify_release(consumer, sha, tag):
    config = tomllib.loads(file_at(consumer, sha, "template.toml").decode())["template"]
    upstream, version = config["repo"], config["version"]
    if tag != config.get("tag_prefix", "v") + version:
        raise ValueError(f"{consumer}@{sha} has template {version}, requested {tag}")
    ref = quote(tag, safe="")
    release = gh_json(f"repos/{upstream}/releases/tags/{ref}")
    source_sha = gh_json(f"repos/{upstream}/commits/{ref}")["sha"]
    manifest = file_at(upstream, source_sha, "template-manifest.json")
    if manifest != file_at(consumer, sha, "template-manifest.json"):
        raise ValueError("installed template manifest differs from the release")
    raw = subprocess.check_output(["gh", "release", "download", tag, "--repo", upstream,
                                   "--pattern", "build-cache.json", "--output", "-"])
    assets = {"build-cache.json": "sha256:" + hashlib.sha256(raw).hexdigest()}
    for row in json.loads(raw)["entries"]:
        assets[row["asset"]] = "sha256:" + row["sha256"]
    judge("template-release-v1", dict(release=release, tag=tag, draft=False,
                                      prerelease="-" in version, assets=assets))
    return dict(url=release["html_url"], sha=source_sha, assets=len(assets), version=version)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--pr", type=int)
    group.add_argument("--landed", help="verify the template setup on a tagged commit before release")
    parser.add_argument("--release", help="also verify the release installed at the merged PR")
    parser.add_argument("--pages-sha", help="a deployed mainline descendant covering a queued Pages run")
    parser.add_argument("--pages-attempt", type=int, help="verify this numbered attempt of the selected Pages push")
    args = parser.parse_args()
    if args.pages_attempt is not None and (args.pr is None or args.pages_attempt < 1):
        parser.error("--pages-attempt requires --pr and a positive attempt number")
    host = json.loads(Path(".chrono-harness/pr.json").read_text())
    repo, branch = host["repository"], host["base"]
    if args.landed:
        if args.release or args.pages_sha:
            parser.error("--release and --pages-sha require --pr")
        print(verify_run(repo, branch, args.landed, "check.yml", "Push setup", "Verify the host selected by this checkout"))
        return
    pr = gh_json(f"repos/{repo}/pulls/{args.pr}")
    if not pr["merged"] or pr["base"]["ref"] != branch or pr["base"]["repo"]["full_name"] != repo:
        raise ValueError(f"PR #{args.pr} has not landed on {repo}/{branch}")
    sha = pr["merge_commit_sha"]
    result = {"pr": pr["html_url"], "head": pr["head"]["sha"], "landed": sha}
    result["setup"] = verify_run(repo, branch, sha, "check.yml", "Push setup", "Verify the host selected by this checkout")
    deployed = args.pages_sha or sha
    if deployed != sha:
        original = push_run(repo, branch, sha, "pages.yml")
        if original["conclusion"] not in {"cancelled", "success"}:
            raise ValueError(f"original Pages run is {original['status']}/{original['conclusion']}: {original['html_url']}")
        verify_covering_tree(sha, deployed, release=bool(args.release))
        result["original_pages"] = {"url": original["html_url"], "conclusion": original["conclusion"]}
    result["pages_sha"] = deployed
    result["pages"] = verify_run(repo, branch, deployed, "pages.yml", "Deploy", "Deploy to GitHub Pages",
                                 attempt=args.pages_attempt)
    if args.release:
        result["release"] = verify_release(repo, sha, args.release)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
