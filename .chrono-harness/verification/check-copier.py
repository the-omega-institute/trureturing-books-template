"""Check the released Copier proof and replay the installation for this checkout."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

from copier import Settings, run_copy
import yaml

HERE = Path(__file__).resolve().parent
HOST = HERE.parent.parent
FIXTURE = HERE / "copier"
PATCH = HERE / "copier-fixed-recipes.patch"
INSTALLER = Path(".chrono-harness/install-tools.sh")
DEPENDABOT = Path(".github/workflows/dependabot-auto-merge.yml")
PROJECTIONS = {
    (): "install-target.jinja",
    ("--selection",): ".chrono-harness/install-policy.sh",
    ("--render-selection",): "render-selection.jinja",
    ("--self-install-target",): ".chrono-harness/install-target.sh",
    ("--delivery",): ".github/delivery_decisions.py",
}
# chrono-harness/chrono-harness-copier v0.1.67 at 6966bbf6ccb123c352cebab6dca13d61f0611b9b.
RELEASE_SUMS = "4e9941768d8a400cc2a1ffbe4c27e7109e50cb42fb8d34abc86932bb5af246f6"
# Copier follow-up 59c7158aad5b9c5bad29d69971682453b4f61eca adds fixed Action recipes.
FOLLOWUP_SUM = "0da0c34632e4b0017a8387788ad8b6b1cc47b83d0dffed54010777b220575159"


def require_digest(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise SystemExit(f"Copier source bytes differ from the pinned input: {path}")


def compare_projections(source, binary):
    subprocess.run(
        ["verus", "--no-cheating", "--no-external-by-default", "--compile", "--edition=2021",
         "-o", str(binary), "verification/install_target.rs"], cwd=source, check=True,
    )
    for args, path in PROJECTIONS.items():
        expected = subprocess.check_output([str(binary), *args], cwd=source)
        if expected != (source / path).read_bytes():
            raise SystemExit(f"Copier executable projection differs: {path}")
        (source / path).write_bytes(expected)


def compare_host(source, destination):
    answers = yaml.safe_load((HOST / ".chrono-harness/template-answers.yml").read_bytes())
    if (answers.pop("_src_path"), answers.pop("_commit")) != (
        "gh:chrono-harness/chrono-harness-copier", "v0.1.67"
    ):
        raise SystemExit("The host answers must select the registered Copier release")
    run_copy(str(source), destination, data=answers, defaults=True, quiet=True,
             skip_tasks=True, settings=Settings())
    if (destination / INSTALLER).read_bytes() != (HOST / INSTALLER).read_bytes():
        raise SystemExit(f"Installed file differs from the selected Copier render: {INSTALLER}")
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


def main():
    sums = FIXTURE / "SHA256SUMS"
    require_digest(sums, RELEASE_SUMS)
    require_digest(PATCH, FOLLOWUP_SUM)
    with tempfile.TemporaryDirectory(prefix="chrono-copier-") as tmp:
        stage = Path(tmp)
        source = stage / "source"
        for row in sums.read_text().splitlines():
            digest, name = row.split("  ", 1)
            require_digest(FIXTURE / name, digest)
            out = source / name
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(FIXTURE / name, out)
        compare_projections(source, stage / "released")
        subprocess.run(["git", "apply", str(PATCH)], cwd=source, check=True)
        compare_projections(source, stage / "fixed-recipes")
        compare_host(source, stage / "host")
    print("Copier v0.1.67 and fixed recipes: five projections match, installer bytes and Dependabot admission match")


if __name__ == "__main__":
    main()
