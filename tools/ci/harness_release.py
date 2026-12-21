"""Adopt stable releases of the official Copier source for the book template."""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import tomllib
from pathlib import Path

from ci import tool_releases
from tbook.template import TemplateConfig, parse_semver

REPOSITORY = "chrono-harness/chrono-harness-copier"
SOURCE = f"gh:{REPOSITORY}"
ANSWERS = ".chrono-harness/template-answers.yml"
PINS = ".config/mise/conf.d/chrono-harness.toml"
HOST_PR_TEMPLATE = ".github/pull_request_template.md"
COPIER_PR_TEMPLATE = ".github/PULL_REQUEST_TEMPLATE.md"
WORKFLOWS = {".github/workflows/dependabot-auto-merge.yml", ".github/workflows/issue-roadmap.yml"}
PREFIXES = (".chrono-harness/", ".config/mise/conf.d/", ".github/ISSUE_TEMPLATE/", "docs/licenses/")
FILES = {"CLAUDE.md", "AGENTS.md", ".github/dependabot.yml", ".github/roadmap.cjs", *WORKFLOWS}


def version(tag: str, *, installed: bool = False) -> tuple:
    number = r"(?:0|[1-9][0-9]*)"
    pattern = rf"v{number}\.{number}\.{number}"
    if installed:
        pattern += rf"(?:-alpha\.{number})?"
    if not re.fullmatch(pattern, tag):
        raise ValueError(f"Invalid {'installed Copier tag' if installed else 'stable release tag'}: {tag!r}")
    return parse_semver(tag[1:])


def git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(repo), *args])


def pin_versions(source: str) -> dict[str, str]:
    return {tool: pin["version"] for tool, pin in tomllib.loads(source)["tools"].items()}


def apply(root: Path, old: str, new: str) -> None:
    if version(new) <= version(old, installed=True):
        print(f"Chrono Harness Copier already at {old}")
        return
    config = TemplateConfig.load(root)
    before = pin_versions((root / PINS).read_text())
    with tempfile.TemporaryDirectory() as work:
        stage = Path(work) / "candidate"
        git(root, "worktree", "add", "--quiet", "--detach", str(stage), "HEAD")
        try:
            # The book PR form is maintained at the existing lowercase path.
            subprocess.run(["copier", "update", "--defaults", "--vcs-ref", new,
                            "--answers-file", ANSWERS, "--conflict", "rej",
                            "--exclude", COPIER_PR_TEMPLATE, "--exclude", HOST_PR_TEMPLATE],
                           cwd=stage, check=True)
            git(stage, "add", "-A")
            paths = git(stage, "diff", "--cached", "--name-only", "-z").decode().split("\0")
            for path in filter(None, paths):
                if (path.endswith(".rej") or not config.manages(path)
                        or not (path in FILES or path.startswith(PREFIXES))):
                    raise ValueError(f"Review the Copier merge for {path}")
            after = pin_versions((stage / PINS).read_text())
            for tool, previous in before.items():
                proposed = after.get(tool)
                if proposed is None:
                    raise ValueError(f"Copier update removed the pin for {tool}")
                parts = 4 if tool == "http:verus" else 3
                if tuple(map(int, proposed.split(".")[:parts])) < tuple(map(int, previous.split(".")[:parts])):
                    raise ValueError(f"Copier update would downgrade {tool} from {previous} to {proposed}")
            if before != after or PINS in paths:
                changes = tool_releases.Changes(stage)
                tool_releases.sync_native_tools(changes)
                changes.save()
                git(stage, "add", "-u", "--", ".chrono-harness")
            patch = git(stage, "diff", "--cached", "--binary")
            if patch:
                subprocess.run(["git", "-C", str(root), "apply", "--index", "-"], input=patch, check=True)
        finally:
            git(root, "worktree", "remove", "--force", str(stage))
    print(f"Chrono Harness Copier {old} → {new}")


def main() -> None:
    import yaml  # Installed alongside the pinned Copier CLI by the update workflow.

    root = Path.cwd()
    answers = yaml.safe_load((root / ANSWERS).read_text())
    if answers["_src_path"] != SOURCE:
        raise ValueError(f"Expected the official Copier source {SOURCE}")
    release = json.loads(subprocess.check_output(
        ["gh", "release", "view", "--repo", REPOSITORY, "--json", "tagName,isDraft,isPrerelease"]))
    if release["isDraft"] or release["isPrerelease"]:
        raise ValueError(f"{release['tagName']} is not a published stable release")
    apply(root, answers["_commit"], release["tagName"])


if __name__ == "__main__":
    main()
