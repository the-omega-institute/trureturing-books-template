"""Refresh the template manifest from Git objects, without checking out PR code."""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

from tbook.template import Entry, MANIFEST_NAME, Manifest, TemplateConfig


def generate(root: Path, head: str) -> bytes:
    # The configuration and Python code belong to the trusted base checkout.
    cfg = TemplateConfig.load(root)
    manifest = Manifest(cfg.name, cfg.version)
    entries = subprocess.check_output(["git", "ls-tree", "-rz", head], cwd=root)
    blobs = {}
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        header, name = entry.split(b"\t", 1)
        mode, kind, oid = header.decode("ascii").split()
        path = name.decode()
        if kind == "blob" and cfg.manages(path):
            blobs.setdefault(oid, []).append((path, mode))
    values = subprocess.check_output(["git", "cat-file", "--batch"], cwd=root,
                                     input="".join(oid + "\n" for oid in blobs).encode())
    offset = 0
    for oid, paths in blobs.items():
        end = values.index(b"\n", offset)
        actual, kind, size = values[offset:end].split()
        if actual.decode() != oid or kind != b"blob":
            raise ValueError("Unexpected Git object")
        offset = end + 1 + int(size)
        digest = hashlib.sha256(memoryview(values)[end + 1:offset]).hexdigest()
        offset += 1
        for path, mode in paths:
            manifest.files[path] = Entry(digest, mode)
    return manifest.to_json().encode()


def main() -> None:
    root = Path.cwd()
    head = os.environ["HEAD_SHA"]
    branch = os.environ["HEAD_BRANCH"]
    subprocess.run(["git", "check-ref-format", "refs/heads/" + branch], check=True)
    if not branch.startswith("dependabot/"):
        raise ValueError("Expected a Dependabot branch")
    subprocess.run(["git", "fetch", "--no-tags", "origin", "refs/heads/" + branch], check=True)
    if subprocess.check_output(["git", "rev-parse", "FETCH_HEAD"], text=True).strip() != head:
        sys.exit("Dependabot branch changed before synchronization")
    # Read configuration at the same revision as the PR, using trusted code. If
    # a rebase moved the configuration, let the new event use that baseline.
    base = subprocess.check_output(["git", "merge-base", "HEAD", head], text=True).strip()
    if subprocess.run(["git", "diff", "--quiet", base, head, "--", "template.toml"]).returncode:
        sys.exit("Unexpected template configuration change in a dependency PR")
    if subprocess.run(["git", "diff", "--quiet", "HEAD", head, "--", "template.toml"]).returncode:
        sys.exit("Rebase the dependency PR on the current template configuration")
    content = generate(root, head)
    if content == subprocess.check_output(["git", "show", head + ":" + MANIFEST_NAME]):
        print(head)
        return
    # Only the generated manifest is writable; the incoming tree stays in Git.
    oid = subprocess.check_output(["git", "hash-object", "-w", "--stdin"], input=content).strip().decode()
    env = dict(os.environ, GIT_INDEX_FILE=str(Path(os.environ["RUNNER_TEMP"]) / "manifest.index"))
    subprocess.run(["git", "read-tree", head], env=env, check=True)
    subprocess.run(["git", "update-index", "--cacheinfo", f"100644,{oid},{MANIFEST_NAME}"], env=env, check=True)
    tree = subprocess.check_output(["git", "write-tree"], env=env, text=True).strip()
    commit = subprocess.check_output(["git", "commit-tree", tree, "-p", head, "-m",
                                      "chore(deps): refresh template manifest"], text=True).strip()
    subprocess.run(["git", "push", "origin", f"{commit}:refs/heads/{branch}"], check=True)
    print(commit)


if __name__ == "__main__":
    main()
