"""Temporary capture for the registered macOS actions. Keep each operation's result."""
import hashlib, json, os, shlex, shutil, subprocess, sys, sysconfig
from pathlib import Path

out = Path(os.environ["RUNNER_TEMP"]) / "macos-selected-inputs"
out.mkdir()
root = Path.cwd()
def execute(name, argv, env=None):
    record = subprocess.run(argv, env=env, capture_output=True)
    (out / (name + ".stdout")).write_bytes(record.stdout)
    (out / (name + ".stderr")).write_bytes(record.stderr)
    status[name] = dict(argv=argv, exit=record.returncode)
    print(name, record.returncode, record.stderr[-250:].decode(errors="replace"), flush=True)
    return record
def identity(path):
    p=Path(path)
    if not p.is_file():return None
    return dict(path=str(p),resolved=str(p.resolve()),sha256=hashlib.file_digest(p.open('rb'),'sha256').hexdigest())
status={}
projects=json.loads(Path(".chrono-harness/projects.json").read_text())
actions={a["operation"]:a for item in projects["projects"]+projects["scripts"] for a in item.get("actions",{}).values()}
plans=json.loads(Path(".chrono-harness/FILEMAP.json").read_text())["execution_plans"]
keys=["test:setup-proof","test:harness-projections","test:filemap-inventory","test:copier-install"]
env=dict(os.environ,RUSTC_LOG="rustc_codegen_ssa::back::link=info")
for operation in dict.fromkeys(op for key in keys for op in plans[key]["operations"]):
    action=actions[operation]
    args=[action["tool"],*action["argv"]]
    execute(operation,args,env)
# Recompile the same sources while requesting Apple's linker dependency output.
ld=[]
for stem in ("template_setup","publication_boundary","filemap_inventory","copier_install"):
    target=out/(stem+".bin"); deps=out/(stem+".ld-dependencies")
    result=execute(stem+".trace",["verus","--no-cheating","--no-external-by-default","--compile","--edition=2021","-C",f"link-arg=-Wl,-dependency_info,{deps}","-o",str(target),f".chrono-harness/verification/{stem}.rs"],env)
    if target.exists():target.unlink()
    if deps.exists():
        for payload in deps.read_bytes().split(b"\0"):
            if payload and payload[0]==0x10:
                path=payload[1:].decode()
                ld.append(dict(operation=stem,**(identity(path) or {"path":path})))
(out/"linked-inputs.json").write_text(json.dumps(ld,indent=2))
candidate=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
base=subprocess.check_output(["git","rev-parse","HEAD^"],text=True).strip()
execute("manifest-template",["mise","run","harness-check","--base",base,"--head",candidate,"--book-action","inspect"])
# The same checkout changes its remote to a real downstream identity for the existing inspect path.
actual_remote=subprocess.check_output(["git","remote","get-url","origin"],text=True).strip()
try:
    subprocess.run(["git","remote","set-url","origin","https://github.com/ChronoAIProject/chrono-kameo-es-pages.git"],check=True)
    execute("manifest-derived-selection",["mise","run","harness-check","--base",base,"--head",candidate,"--book-action","inspect"])
finally:
    subprocess.run(["git","remote","set-url","origin",actual_remote],check=True)
executables={}
for tool in ['mise','verus','rustc','rustup','python3','node','git','bash','sh','xcrun']:
    p=shutil.which(tool)
    if p:executables[tool]=identity(p)
for tool in ['clang','ld']:
    p=subprocess.check_output(['xcrun','--find',tool],text=True).strip()
    executables[tool]=identity(p)
for path in ['/bin/sh','/bin/bash','/usr/bin/readlink','/usr/bin/dirname','/usr/bin/mktemp','/bin/rm','.venv/bin/python']:
    executables[path]=identity(path)
(out/'executables.json').write_text(json.dumps(executables,indent=2))
(out/'status.json').write_text(json.dumps(status,indent=2))
sys.exit(int(any(v['exit'] for v in status.values())))
