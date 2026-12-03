"""Apply the changes between official Chrono Harness template releases to this host."""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path

REPOSITORY = "chrono-harness/chrono-harness-template"
PIN = Path(".chrono-harness/upstream-version")
# These describe the green template itself. The book template has its own entry points.
UPSTREAM_ONLY = {"README.md"}
HOST_FILES = {"CLAUDE.md", "AGENTS.md", ".github/dependabot.yml", ".github/roadmap.cjs",
              ".github/PULL_REQUEST_TEMPLATE.md", ".github/workflows/check.yml",
              ".github/workflows/dependabot-auto-merge.yml", ".github/workflows/issue-roadmap.yml",
              ".github/workflows/file-checks.yml"}
RELOCATED = {".github/PULL_REQUEST_TEMPLATE.md": ".github/pull_request_template.md",
             ".chrono-harness/licenses/": "docs/licenses/"}


def version(tag: str) -> tuple[int, ...]:
    if not re.fullmatch(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", tag):
        raise ValueError(f"Expected a stable vX.Y.Z release, got {tag!r}")
    return tuple(map(int, tag[1:].split(".")))


def destination(name: str) -> str:
    if name.startswith(".chrono-harness/licenses/"):
        return RELOCATED[".chrono-harness/licenses/"] + name.split("/", 2)[2]
    return RELOCATED.get(name, name)


def git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(repo), *args])


def apply(root: Path, repo: Path, old: str, new: str) -> None:
    """Use Git's three-way merge for customized files, preserving file modes and links."""
    if not re.fullmatch(r"[0-9a-f]{40}", old) and version(new) <= version(old):
        return
    names = git(repo, "diff", "--no-renames", "--name-only", "-z", old, new).decode().split("\0")
    paths = [p for p in names if p and p not in UPSTREAM_ONLY and not p.startswith("spec/")]
    for name in paths:
        if name not in HOST_FILES and not name.startswith(
                (".chrono-harness/", ".config/mise/conf.d/", ".github/ISSUE_TEMPLATE/")):
            raise ValueError(f"Review the host mapping for new upstream path {name}")
    # Import the upstream base blobs so git apply --3way can merge customized host files.
    git(root, "fetch", "--no-tags", str(repo.resolve()), old, new)
    for name in paths:
        local = destination(name)
        patch = git(repo, "diff", "--binary", "--full-index", "--no-renames", old, new, "--", name)
        # Rewrite only patch metadata for the host's relocated source files.
        if local != name:
            header, separator, body = patch.partition(b"\n@@")
            for prefix in ("a/", "b/"):
                header = header.replace((prefix + name).encode(), (prefix + local).encode())
            patch = header + separator + body
        subprocess.run(["git", "-C", str(root), "apply", "--3way", "--index", "-"],
                       input=patch, check=True)
    (root / PIN).write_text(new + "\n")
    print(f"Chrono Harness {old} → {new}")


def main() -> None:
    root = Path.cwd()
    old = (root / PIN).read_text().strip()
    release = json.loads(subprocess.check_output(
        ["gh", "release", "view", "--repo", REPOSITORY, "--json", "tagName,isDraft,isPrerelease"]))
    new = release["tagName"]
    if release["isDraft"] or release["isPrerelease"]:
        raise ValueError(f"{new} is not a published stable release")
    latest = version(new)
    pinned_commit = re.fullmatch(r"[0-9a-f]{40}", old)
    if not pinned_commit and latest <= version(old):
        print(f"Chrono Harness already at {old}")
        return
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        git(repo, "init", "--quiet")
        url = f"https://github.com/{REPOSITORY}.git"
        new_tag = f"refs/tags/{new}:refs/tags/{new}"
        if pinned_commit:
            git(repo, "fetch", "--quiet", "--no-tags", url, old, new_tag)
            ancestry = subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", old, new])
            if ancestry.returncode == 1:
                print(f"Waiting for a stable release containing {old}; latest is {new}")
                return
            ancestry.check_returncode()
        else:
            git(repo, "fetch", "--quiet", "--depth=1", url, f"refs/tags/{old}:refs/tags/{old}", new_tag)
        # A conflict must leave the caller's files and index intact.
        with tempfile.TemporaryDirectory() as work:
            stage = Path(work) / "candidate"
            git(root, "worktree", "add", "--quiet", "--detach", str(stage), "HEAD")
            try:
                apply(stage, repo, old, new)
                patch = git(stage, "diff", "--binary", "HEAD", "--")
                subprocess.run(["git", "-C", str(root), "apply", "--index", "-"], input=patch, check=True)
            finally:
                git(root, "worktree", "remove", "--force", str(stage))


if __name__ == "__main__":
    main()
