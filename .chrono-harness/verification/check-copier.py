"""Check the released Copier proof and replay the installation for this checkout."""
import hashlib
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys

from copier import Settings, run_copy
import yaml

HERE = Path(__file__).resolve().parent
HOST = HERE.parent.parent
FIXTURE = HERE / "copier"
INSTALLER = Path(".chrono-harness/install-tools.sh")
SELECTED_TOOLS = Path(".config/mise/conf.d/selected-chrono-harness.toml")
# rustc cannot checksum the released template's space-containing filename.
# Keep its original bytes under a literal name and reconstruct its upstream path for Copier.
SELECTED_TEMPLATE = "selected-chrono-harness.toml.jinja"
SELECTED_TEMPLATE_PATH = (
    "scaffold/.config/mise/conf.d/{% import 'render-tools.jinja' as render with context %}"
    "{% if render.install %}selected-chrono-harness.toml{% endif %}.jinja"
)
ROADMAP = Path(".github/roadmap.cjs")
DEPENDABOT = Path(".github/workflows/dependabot-auto-merge.yml")
PROJECTIONS = {
    (): "install-target.jinja",
    ("--selection",): ".chrono-harness/install-policy.sh",
    ("--render-selection",): "render-selection.jinja",
    ("--self-install-target",): ".chrono-harness/install-target.sh",
    ("--delivery",): ".github/delivery_decisions.py",
}
# chrono-harness/chrono-harness-copier at 0b5037f2cf8ee42df59c5b2ea3994b7a18ebfaac.
REFERENCE_TAG = "v0.1.73"
COPIER_SOURCE = "gh:chrono-harness/chrono-harness-copier"
RELEASE_SUMS = "05ff947b551bb3c5fba0954515a47f898c88fcf1275bb7f83c607d2329608e6b"


def require_digest(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise SystemExit(f"Copier source bytes differ from the pinned input: {path}")


def compare_projections(source, binary):
    subprocess.run(
        [HOST / ".chrono-harness/bin/verus", "--no-cheating", "--no-external-by-default",
         "--compile", "--edition=2021", "-o", str(binary), "verification/install_target.rs"],
        cwd=source, check=True,
    )
    for args, path in PROJECTIONS.items():
        expected = subprocess.check_output([str(binary), *args], cwd=source)
        if expected != (source / path).read_bytes():
            raise SystemExit(f"Copier executable projection differs: {path}")


def compare_host(source, destination, answers, *, vcs_ref=None):
    run_copy(str(source), destination, vcs_ref=vcs_ref, data=answers, defaults=True,
             quiet=True, skip_tasks=True, settings=Settings())
    for path in (INSTALLER, SELECTED_TOOLS):
        if (destination / path).read_bytes() != (HOST / path).read_bytes():
            raise SystemExit(f"Installed file differs from the selected Copier render: {path}")
    # The book workflow also refreshes the manifest from the trusted base when
    # needed. Compare the trigger and admission expression from Copier and
    # check the host's added step, checkout ref, and the guarded merge target.
    def workflow(path):
        return yaml.load(path.read_bytes(), Loader=yaml.BaseLoader)
    rendered = workflow(destination / DEPENDABOT)
    deployed = workflow(HOST / DEPENDABOT)
    actual = deployed["jobs"]["auto-merge"]
    expected = rendered["jobs"]["auto-merge"]
    if {**deployed, "jobs": {}} != {**rendered, "jobs": {}} or (
        {**actual, "steps": []} != {**expected, "steps": []}
    ):
        raise SystemExit("Dependabot trigger or admission differs from the selected Copier render")
    checkout, refresh, merge = actual["steps"]
    renderer_checkout = checkout["uses"].split("@", 1)[0]
    book_repo = "github.repository == 'the-omega-institute/trureturing-books-template'"
    template_merge, = expected["steps"]
    actual_merge = {**merge, "env": {**merge["env"], "HEAD_SHA": template_merge["env"]["HEAD_SHA"]}}
    if (renderer_checkout != "actions/checkout" or checkout["if"] != book_repo
        or checkout["with"]["ref"] != "${{ github.event.pull_request.base.sha }}"
        or refresh["if"] != book_repo or refresh["id"] != "manifest"
        or refresh["env"]["HEAD_SHA"] != template_merge["env"]["HEAD_SHA"]
        or refresh["env"]["HEAD_BRANCH"] != "${{ github.event.pull_request.head.ref }}"
        or refresh["run"].splitlines()[-2:] != [
            "result=$(python3 tools/ci/dependabot_manifest.py)", 'echo "head=$result" >> "$GITHUB_OUTPUT"']
        or merge["env"]["HEAD_SHA"] != "${{ steps.manifest.outputs.head || github.event.pull_request.head.sha }}"
        or actual_merge != template_merge
    ):
        raise SystemExit("Dependabot manifest refresh or merge head differs from the book workflow contract")


def verify_scheduled_update():
    path = HOST / ".github/workflows/stable-dependencies.yml"
    workflow = yaml.load(path.read_bytes(), Loader=yaml.BaseLoader)
    job = workflow["jobs"]["update"]
    if job["if"] != ("github.repository == 'the-omega-institute/trureturing-books-template' "
                      "&& github.ref_name == github.event.repository.default_branch"):
        raise SystemExit("Stable updates must run on the book template default branch")
    step, = (step for step in job["steps"] if step.get("name") == "Apply published releases")
    expected = [
        'if [[ "$GROUP" == harness-template ]]; then',
        '  PYTHONPATH=tools uv run --no-project --with copier==9.19.1 python tools/ci/harness_release.py',
        'else',
        '  python3 tools/ci/tool_releases.py "$GROUP"',
        'fi',
        './tbook template manifest',
    ]
    if step["run"].splitlines() != expected:
        raise SystemExit("Stable update no longer invokes the registered programs and refreshes the manifest")
    subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "test_stable_dependencies.ReleaseTests"],
        env={**os.environ, "PYTHONPATH": "tools:tools/tests"}, cwd=HOST, check=True,
    )


def main():
    sums = FIXTURE / "SHA256SUMS"
    require_digest(sums, RELEASE_SUMS)
    with tempfile.TemporaryDirectory(prefix="chrono-copier-") as tmp:
        stage = Path(tmp)
        source = stage / "source"
        for row in sums.read_text().splitlines():
            digest, name = row.split("  ", 1)
            require_digest(FIXTURE / name, digest)
            out = source / (SELECTED_TEMPLATE_PATH if name == SELECTED_TEMPLATE else name)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(FIXTURE / name, out)
        compare_projections(source, stage / "released")
        answers = yaml.safe_load((HOST / ".chrono-harness/template-answers.yml").read_bytes())
        installed_source = answers.pop("_src_path")
        installed_tag = answers.pop("_commit")
        if installed_source != COPIER_SOURCE or not re.fullmatch(
            r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", installed_tag
        ):
            raise SystemExit("The host answers must select a stable release of the official Copier source")
        installed = stage / "verified-host"
        compare_host(source, installed, answers)
        if installed_tag != REFERENCE_TAG:
            installed = stage / "installed-host"
            compare_host(COPIER_SOURCE, installed, answers, vcs_ref=installed_tag)
        if answers.get("manage_roadmap") and (installed / ROADMAP).read_bytes() != (HOST / ROADMAP).read_bytes():
            raise SystemExit(f"Installed file differs from the selected Copier render: {ROADMAP}")
    verify_scheduled_update()
    print("Released Copier installer: five projections match, installer, selected mise tools and Dependabot admission match")


if __name__ == "__main__":
    main()
