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

# Observe effective book-native input identities for issue #264.
python3 - <<'BOOK_INPUTS_264_PY'
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

def observe(path):
    path = Path(path)
    resolved = path.resolve(strict=True)
    with resolved.open("rb") as binary:
        digest = hashlib.file_digest(binary, "sha256").hexdigest()
    return {"path": str(path), "resolved": str(resolved), "length": resolved.stat().st_size, "sha256": digest}

def version(program):
    result = subprocess.run([str(program), "--version"], capture_output=True, text=True)
    return {"exit_code": result.returncode, "stdout": result.stdout.strip(), "stderr": result.stderr.strip()}

def installed(name):
    result = subprocess.run(["mise", "which", name], capture_output=True, text=True)
    if result.returncode:
        return {"error": result.stderr.strip()}
    path = Path(result.stdout.strip())
    return {**observe(path), "version": version(path)}

def main():
    result = {"system": platform.system(), "arch": platform.machine(), "tools": {}, "verus": {}}
    tools = result["tools"]
    for name in ("python3", "node", "npm", "java", "pandoc", "typst", "mdbook"):
        path = shutil.which(name)
        if path:
            tools[name] = {**observe(path), "version": version(path)}
    py = Path(".venv/bin/python")
    if py.is_file():
        tools["book-python"] = {**observe(py), "version": version(py)}
    for name in ("verus", "chrono-harness", "chrono-judge-registration", "chrono-judge-filemap", "chrono-judge-projects",
                 "chrono-judge-routes", "chrono-judge-cost", "chrono-judge-mixed", "chrono-judge-workflow"):
        tools[name] = installed(name)
    directory = Path(tools["verus"]["resolved"]).parent
    ext = ".dylib" if platform.system() == "Darwin" else ".so"
    for name in ("verus", "rust_verify", "z3", "vstd.vir", "libvstd.rlib", "libverus_builtin.rlib",
                 "libverus_builtin_macros"+ext,"libverus_state_machines_macros"+ext):
        obj = directory / name
        result["verus"][name] = observe(obj) if obj.is_file() else {"error":"absent"}
    print("BOOK_INPUTS_264 " + json.dumps(result, sort_keys=True))

if __name__ == "__main__":
    main()
BOOK_INPUTS_264_PY
