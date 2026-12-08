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

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tbook.mdscan import Div, parse_blocks
from tbook.model import FORMAL


FROZEN_LOCK = "trureturing.lock.json"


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


def verify_run(repo, branch, sha, workflow, job, step, *, run_id=None):
    if run_id is None:
        run = push_run(repo, branch, sha, workflow)
    else:
        run = gh_json(f"repos/{repo}/actions/runs/{run_id}")
        if run["id"] != run_id:
            raise ValueError(f"{repo}: GitHub returned a different run for {run_id}")
    judge("template-run-v1", dict(repository=repo, branch=branch, sha=sha, workflow=workflow, run=run))
    url = f"repos/{repo}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs"
    pages = json.loads(subprocess.check_output(["gh", "api", "--paginate", "--slurp", url + "?per_page=100"]))
    jobs = [j for page in pages for j in page["jobs"]]
    judge("template-acceptance-v1", dict(sha=sha, jobs=jobs, required_jobs=[job], step=step))
    return run["html_url"] + f"/attempts/{run['run_attempt']}"


def _records_covered(changed, matching):
    return 0 < changed and matching == changed


def covers_frozen_declaration_changes(landed, deployed):
    def lock_at(sha):
        return json.loads(subprocess.check_output(["git", "show", f"{sha}:{FROZEN_LOCK}"]))

    before, merged, live = (lock_at(sha) for sha in (landed + "^1", landed, deployed))
    fields = {"schema", "repo", "branch", "commit", "pinned_at", "declarations"}
    for lock in (before, merged, live):
        if not isinstance(lock, dict) or set(lock) - fields:
            return False
        if lock.get("schema") != "trureturing-books.lock.v1" or not isinstance(lock.get("declarations"), dict):
            return False
        if not isinstance(lock.get("commit"), str) or not re.fullmatch(r"[0-9a-f]{40}", lock["commit"]):
            return False

    repo = merged.get("repo")
    branch = merged.get("branch")
    if not isinstance(repo, str) or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo):
        return False
    if not isinstance(branch, str) or not branch:
        return False
    if any(lock.get("repo") != repo or lock.get("branch") != branch for lock in (before, live)):
        return False
    if before["commit"] != merged["commit"]:
        return False

    previous, accepted, published = (lock["declarations"] for lock in (before, merged, live))
    absent = object()
    changed = {gid for gid in previous.keys() | accepted.keys()
               if previous.get(gid, absent) != accepted.get(gid, absent)}
    matching = sum(published.get(gid, absent) == accepted.get(gid, absent) for gid in changed)
    if not _records_covered(len(changed), matching):
        return False

    previous_pin, deployed_pin = merged["commit"], live["commit"]
    return previous_pin == deployed_pin or gh_json(
        f"repos/{repo}/compare/{previous_pin}...{deployed_pin}?per_page=1"
    )["status"] == "ahead"


def covers_lean_citations(before, landed, deployed):
    """Recognize replacements of written-proof attribution by frozen Lean citations."""
    def environments(text):
        return [node for node in parse_blocks(text)
                if isinstance(node, Div) and node.end and node.attrs.id
                and any(kind in FORMAL for kind in node.classes)]

    old_lines, accepted_lines, live_lines = (text.split("\n") for text in (before, landed, deployed))
    if len(old_lines) != len(accepted_lines):
        return False
    changed = [line for line, (old, new) in enumerate(zip(old_lines, accepted_lines), start=1)
               if old != new]
    if not changed:
        return False

    old_at = {node.start: node for node in environments(before)}
    accepted_at = {node.start: node for node in environments(landed)}
    live = environments(deployed)
    written = {"status", "proof", "doi", "repository", "source", "request"}
    for line in changed:
        old, accepted = old_at.get(line), accepted_at.get(line)
        if old is None or accepted is None or old.end != accepted.end:
            return False
        if old.classes != accepted.classes or old.attrs.id != accepted.attrs.id:
            return False
        if old.attrs.get("status") != "written-proof" or old.attrs.get("lean"):
            return False
        if not accepted.attrs.get("lean") or written & accepted.attrs.kv.keys():
            return False
        if ({k: v for k, v in old.attrs.kv.items() if k not in written}
                != {k: v for k, v in accepted.attrs.kv.items() if k != "lean"}):
            return False
        matches = [node for node in live if node.attrs.id == accepted.attrs.id]
        if len(matches) != 1:
            return False
        actual = matches[0]
        if live_lines[actual.start - 1:actual.end] != accepted_lines[line - 1:accepted.end]:
            return False
    return True


def covers_chapter_citations(landed, deployed, path):
    revisions = (landed + "^1", landed, deployed)
    try:
        texts = [subprocess.check_output(["git", "show", f"{rev}:{path}"]).decode("utf-8")
                 for rev in revisions]
    except (UnicodeDecodeError, subprocess.CalledProcessError):
        return False
    return covers_lean_citations(*texts)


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
    if not release:
        for path in sorted(modified):
            name = path.decode(errors="surrogateescape")
            if re.fullmatch(r"books/[^/]+/[^/]+/[^/]+\.md", name) and covers_chapter_citations(landed, deployed, name):
                modified.remove(path)
        lock = FROZEN_LOCK.encode()
        if modified == {lock} and covers_frozen_declaration_changes(landed, deployed):
            modified.remove(lock)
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
    group.add_argument("--landed", help="verify the landed file checks on a tagged commit before release")
    parser.add_argument("--release", help="also verify the release installed at the merged PR")
    parser.add_argument("--pages-sha", help="a deployed mainline descendant covering a queued Pages run")
    parser.add_argument("--pages-run", type=int, help="the GitHub Actions run that deployed the Pages commit")
    args = parser.parse_args()
    if args.pages_run is not None and args.pages_run <= 0:
        parser.error("--pages-run requires a positive GitHub Actions run ID")
    host = json.loads(Path(".chrono-harness/pr.json").read_text())
    repo, branch = host["repository"], host["base"]
    if args.landed:
        if args.release or args.pages_sha or args.pages_run is not None:
            parser.error("--release, --pages-sha, and --pages-run require --pr")
        print(verify_run(repo, branch, args.landed, "file-checks.yml", "check", "Require native result and assigned shard jobs"))
        return
    pr = gh_json(f"repos/{repo}/pulls/{args.pr}")
    if not pr["merged"] or pr["base"]["ref"] != branch or pr["base"]["repo"]["full_name"] != repo:
        raise ValueError(f"PR #{args.pr} has not landed on {repo}/{branch}")
    sha = pr["merge_commit_sha"]
    result = {"pr": pr["html_url"], "head": pr["head"]["sha"], "landed": sha}
    if "check" in host["required_checks"]:
        result["file_checks"] = verify_run(repo, branch, sha, "file-checks.yml", "check", "Require native result and assigned shard jobs")
    deployed = args.pages_sha or sha
    if deployed != sha:
        original = push_run(repo, branch, sha, "pages.yml")
        if original["conclusion"] not in {"cancelled", "success"}:
            raise ValueError(f"original Pages run is {original['status']}/{original['conclusion']}: {original['html_url']}")
        verify_covering_tree(sha, deployed, release=bool(args.release))
        result["original_pages"] = {"url": original["html_url"], "conclusion": original["conclusion"]}
    result["pages_sha"] = deployed
    result["pages"] = verify_run(
        repo, branch, deployed, "pages.yml", "Deploy", "Deploy to GitHub Pages", run_id=args.pages_run
    )
    if args.release:
        result["release"] = verify_release(repo, sha, args.release)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
