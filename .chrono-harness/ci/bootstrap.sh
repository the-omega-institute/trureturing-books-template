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
from pathlib import Path
import os,json,tempfile,subprocess,hashlib
candidate='1a64f10fe5e4886260dfa47946f6b0841c7eae28'
def git(*args):return subprocess.check_output(['git',*args])
# Use one exact tree for the registry, tool pins, and Verus proof declarations.
git('fetch','--no-tags','origin',candidate)
reg='.chrono-harness/'
docs={}
for key in git('ls-tree','-r','--name-only',candidate,reg).decode().splitlines():
    if key.endswith('.json'):docs[key]=json.loads(git('show',candidate+':'+key))
conf=docs[reg+'config-linux-x86_64.json']
with tempfile.TemporaryDirectory() as directory:
    root=Path(directory)/'host'; bin_dir=root/reg/'bin';bin_dir.mkdir(parents=True)
    import tomllib
    pins=tomllib.loads(git('show',candidate+':.config/mise/conf.d/chrono-harness.toml').decode())['tools']
    for tool in conf['tools']:
        path=tool['program']
        if not path.startswith(reg+'bin/'): continue
        name=tool['id'];entry=pins['http:'+name];key='http:'+name+'@'+entry['version']
        target=bin_dir/name
        if name=='verus':
            location=Path(subprocess.check_output(['mise','where',key],text=True).strip())/name
            target.symlink_to(location)
        else:
            selected=entry['platforms']['linux-x64']
            installed=Path(directory)/'selected'/name;installed.parent.mkdir(exist_ok=True)
            subprocess.run(['curl','--fail','--silent','--show-error','--location',selected['url'],'--output',str(installed)],check=True)
            with installed.open('rb') as f: observed='sha256:'+hashlib.file_digest(f,'sha256').hexdigest()
            if observed!=selected['checksum']: raise SystemExit('Candidate download differs for '+name)
            installed.chmod(0o700);target.symlink_to(installed)
    env={**os.environ,'PATH':str(bin_dir)+os.pathsep+os.environ['PATH']}
    inherited={key:env.get(key) for key in conf['environment']['inherit']}
    def check(unit,want):
        p=subprocess.run([bin_dir/'chrono-judge-registration','capture-plan-v1'],cwd=root,env=env,capture_output=True,text=True,input=json.dumps({'config':reg+'config.json','documents':docs,'unit':unit,'inherited_environment':inherited}))
        if p.returncode:
            print('BOOK_CAPTURE_264',unit,p.returncode,p.stderr.strip())
        else:
            report=json.loads(p.stdout); print('BOOK_CAPTURE_264',unit,p.returncode,len(report['required']),','.join(report['required']))
        if p.returncode!=want:raise SystemExit(2)
    for name in ('setup','book','publication'):check(name,0)
    next(i for i in conf['environment']['inputs'] if i['id']=='verus-solver')['sha256']='0'*64
    check('publication',2)
BOOK_LINK_264_PY
