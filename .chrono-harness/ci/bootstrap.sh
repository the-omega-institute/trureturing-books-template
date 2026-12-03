#!/bin/sh
set -eu

# The generated workflow runs on ubuntu-24.04. Local setup already provides mise.
if ! command -v mise >/dev/null 2>&1; then
    : "${RUNNER_TEMP:?install mise to use the checks locally}"
    manager_dir=$(mktemp -d "$RUNNER_TEMP/template-mise.XXXXXXXX")
    curl --fail --silent --show-error --location \
        https://github.com/jdx/mise/releases/download/v2026.11.12/mise-v2026.11.12-linux-x64 \
        --output "$manager_dir/mise"
    (cd "$manager_dir" && printf '%s  mise\n' \
        9c12c24f5eac6b6357e5265e2629166cc3005459037f5d747680a99e375ff2ab | sha256sum -c -)
    chmod 700 "$manager_dir/mise"
    export PATH="$manager_dir:$PATH"
    printf '%s\n' "$manager_dir" >> "${GITHUB_PATH:?missing Actions path file}"
fi

if [ "$#" -eq 0 ] && [ "${GITHUB_ACTIONS:-}" = true ]; then
    mise trust
    mise install
fi

bin=.chrono-harness/bin
mkdir -p "$bin"
# Only the executables declared as host-local entry points need links.
programs=$(jq -er '.tools[].program | select(startswith(".chrono-harness/bin/"))' .chrono-harness/config.json)
while IFS= read -r program; do
    case "${program#"$bin"/}" in */*|""|.|..) echo "Invalid tool path: $program" >&2; exit 1 ;; esac
    name=${program##*/}
    if [ "${1:-}" = --installed ]; then
        selected=$(mise ls --current --json "http:$name")
        if [ "$(printf '%s\n' "$selected" | jq -er 'length')" = 0 ]; then continue; fi
    fi
    installed=$(mise which "$name")
    if [ -e "$program" ] && [ ! -L "$program" ]; then
        echo "A file already occupies the registered tool path: $program" >&2
        exit 1
    fi
    ln -sfn "$installed" "$program"
done <<EOF
$programs
EOF
if [ -n "${GITHUB_PATH:-}" ]; then
    mise bin-paths >> "$GITHUB_PATH"
fi

# Observe the actual linked proof inputs for issue #264.
python3 - <<'BOOK_LINK_264_PY'
import json
import os
import subprocess
import tempfile
from pathlib import Path
import hashlib
import shlex

def describe(path):
    with path.open("rb") as fp:
        digest = hashlib.file_digest(fp, "sha256").hexdigest()
    return {"location":str(path),"resolved":str(path.resolve()),"length":path.stat().st_size,"sha256":digest}

with tempfile.TemporaryDirectory() as directory:
    for root in ("template_setup", "publication_boundary", "filemap_inventory"):
        dep=Path(directory)/(root+".deps")
        cmd=["mise","exec","--","verus","--no-cheating","--no-external-by-default","--compile","--edition=2021",
             "-C","link-arg=-Wl,--dependency-file,"+str(dep),"-o",str(Path(directory)/root),".chrono-harness/verification/"+root+".rs"]
        result=subprocess.run(cmd, capture_output=True, text=True)
        report={"exit":result.returncode,"stdout":result.stdout[:350],"stderr":result.stderr[-1000:],"inputs":[]}
        if dep.is_file():
            text=dep.read_text().replace(chr(92)+"\n"," ")
            first=text.splitlines()[0].partition(":")[2]
            for entry in shlex.split(first):
                p=Path(entry)
                if not p.is_file() or not p.is_absolute() or p.is_relative_to(directory):continue
                report["inputs"].append(describe(p))
        print("BOOK_LINK_264 "+json.dumps({"root":root,**report},sort_keys=True))
BOOK_LINK_264_PY
