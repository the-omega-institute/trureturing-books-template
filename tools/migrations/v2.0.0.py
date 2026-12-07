"""Retire the Books installer selection and its exact v1 release projections."""

import hashlib
import re
import tomllib
from pathlib import Path

# Canonical managed workflow digests in the v1.41.x and v1.42.0 release manifests.
WORKFLOW_DIGESTS = {
    "09904ee306fe7f9cf58ab811d1b764e258c744e29484b54fa4983e5542cce044",
    "a255c7b7123b8d9ad56c94f1a43b16ce9cfddfda28fbed2adb85f4520908cde5",
}


def migrate(root: Path) -> list[str]:
    site = root / "site.toml"
    if not site.is_file() or site.is_symlink():
        return []
    original = site.read_bytes().decode("utf-8")
    expected = tomllib.loads(original)
    selection = expected.get("template", {}).get("workflows", {}).pop("harness_setup", None)
    if selection is None:
        return []
    # Preserve formatting, comments, and any same-named keys in other sections.
    # Removing a line is safe only if it changes exactly the retired TOML value.
    assignment = r"""(?:harness_setup|"harness_setup"|'harness_setup')\s*=\s*(?:"(?:[^"\\]|\\.)*"|'[^']*')"""
    removals = [
        r"(?m)^[^\r\n]*harness_setup[^\r\n]*(?:\r?\n|$)",
        assignment + r"[ \t]*,[ \t]*",
        r",[ \t]*" + assignment,
        assignment,
    ]
    candidates = (original[:item.start()] + original[item.end():]
                  for pattern in removals for item in re.finditer(pattern, original))
    for candidate in candidates:
        try:
            matches = tomllib.loads(candidate) == expected
        except tomllib.TOMLDecodeError:
            matches = False
        if matches:
            break
    else:
        raise ValueError("Could not preserve the remaining TOML while removing template.workflows.harness_setup")
    notes = ["Removed template.workflows.harness_setup from site.toml"]
    workflow = root / ".github/workflows/check.yml"
    if workflow.is_file() and not workflow.is_symlink() and workflow.resolve().parent == root.resolve() / ".github/workflows":
        data = workflow.read_bytes()
        old = b"startsWith(format('{0}/', github.repository), '" + (selection + "/").encode("ascii") + b"')"
        default = b"startsWith(format('{0}/', github.repository), '')"
        canonical = data.replace(old, default).replace(b"(true && " + default, b"(false && " + default)
        projected = canonical.replace(b"(false && " + default, b"(true && " + default).replace(default, old)
        if data == projected and hashlib.sha256(canonical).hexdigest() in WORKFLOW_DIGESTS:
            workflow.unlink()
            notes.append("Removed the unchanged v1 installer projection")
        else:
            notes.append("Preserved the locally maintained workflow. Review the upstream deletion in the update summary")
    site.write_bytes(candidate.encode("utf-8"))
    return notes
