"""Verify a merged books PR, its deployment and optional installed template release."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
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


def verify_run(repo, branch, sha, workflow, job, step):
    query = urlencode({"branch": branch, "head_sha": sha, "event": "push", "per_page": 1})
    runs = gh_json(f"repos/{repo}/actions/workflows/{workflow}/runs?{query}")["workflow_runs"]
    if not runs:
        raise ValueError(f"{repo}: missing {workflow} push for {sha}")
    run = runs[0]
    judge("template-run-v1", dict(repository=repo, branch=branch, sha=sha, workflow=workflow, run=run))
    url = f"repos/{repo}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs"
    pages = json.loads(subprocess.check_output(["gh", "api", "--paginate", "--slurp", url + "?per_page=100"]))
    jobs = [j for page in pages for j in page["jobs"]]
    judge("template-acceptance-v1", dict(sha=sha, jobs=jobs, required_jobs=[job], step=step))
    return run["html_url"] + f"/attempts/{run['run_attempt']}"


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
    args = parser.parse_args()
    host = json.loads(Path(".chrono-harness/pr.json").read_text())
    repo, branch = host["repository"], host["base"]
    if args.landed:
        if args.release:
            parser.error("--release requires --pr")
        print(verify_run(repo, branch, args.landed, "check.yml", "Push setup", "Verify the host selected by this checkout"))
        return
    pr = gh_json(f"repos/{repo}/pulls/{args.pr}")
    if not pr["merged"] or pr["base"]["ref"] != branch or pr["base"]["repo"]["full_name"] != repo:
        raise ValueError(f"PR #{args.pr} has not landed on {repo}/{branch}")
    sha = pr["merge_commit_sha"]
    result = {"pr": pr["html_url"], "head": pr["head"]["sha"], "landed": sha}
    result["setup"] = verify_run(repo, branch, sha, "check.yml", "Push setup", "Verify the host selected by this checkout")
    result["pages"] = verify_run(repo, branch, sha, "pages.yml", "Deploy", "Deploy to GitHub Pages")
    if args.release:
        result["release"] = verify_release(repo, sha, args.release)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
