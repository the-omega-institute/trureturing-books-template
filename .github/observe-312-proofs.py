"""Capture Python's imported files and the dynamic libraries of its native modules."""
from pathlib import Path
import ensurepip
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

host = Path.cwd()
evidence = Path(os.environ["RUNNER_TEMP"]) / "mac-python-runtime"
evidence.mkdir()
hook = evidence.parent / "mac-import-observer"
hook.mkdir()
(hook / "sitecustomize.py").write_text("""
import atexit,json,os,sys
names = set()
def record(event, args):
    if event == "open" and isinstance(args[0], str):
        names.add(args[0])
sys.addaudithook(record)
@atexit.register
def save():
    mods = [m.__file__ for m in tuple(sys.modules.values()) if getattr(m, '__file__', None)]
    with open(os.path.join(os.environ["BOOK_PYTHON_LOG"], str(os.getpid()) + '.json'), 'w') as f:
        json.dump({"exe":sys.executable, "base":sys.base_prefix, "prefix":sys.prefix, "paths":sorted(set(mods) | names)}, f)
""")
head = subprocess.check_output(["git","rev-parse","HEAD"], text=True).strip()
base = subprocess.check_output(["git","rev-parse","HEAD^"], text=True).strip()
projects = json.loads((host/".chrono-harness/projects.json").read_text())
actions = {a["operation"]:a for item in projects["projects"] + projects["scripts"] for a in item.get("actions",{}).values()}
failed = False
status = {}
import site, shutil
userbase = evidence.parent / "book-observer-userbase"
user_site=Path(subprocess.check_output([sys.executable,"-c","import site; print(site.getusersitepackages())"], env={**os.environ, "PYTHONUSERBASE":str(userbase)},text=True).strip())
venv_site=Path(subprocess.check_output([".venv/bin/python","-c","import site; print(site.getsitepackages()[0])"],text=True).strip())
for site_dir in (user_site,venv_site):
    site_dir.mkdir(exist_ok=True,parents=True)
    (site_dir/"book_observer.pth").write_text(str(hook)+"\n")
product_hook = host/'tools'/'sitecustomize.py'
if product_hook.exists():
    raise RuntimeError(f'Existing Python startup hook at {product_hook}')
shutil.copyfile(hook/'sitecustomize.py', product_hook)
for name in ("prepare.publication-proof", "verify.publication-projection", "prepare.filemap-proofs", "exercise.filemap-inventory"):
    action = actions[name]
    command = [action["tool"], *[value.replace("{base}",base).replace("{candidate}",head) for value in action["argv"]]]
    with tempfile.TemporaryDirectory() as temp:
        dest = Path(temp)
        env = {**os.environ, "BOOK_PYTHON_LOG":str(dest),"PYTHONUSERBASE":str(userbase), "PYTHONPATH":str(hook), "PYTHONDONTWRITEBYTECODE":"1"}
        result = subprocess.run(command, env=env, capture_output=True)
        (evidence / (name+".stdout")).write_bytes(result.stdout)
        (evidence / (name+".stderr")).write_bytes(result.stderr)
        rows = {}
        private = set()
        for receipt in dest.glob("*.json"):
            s = json.loads(receipt.read_text())
            for raw in [s["exe"], *s["paths"]]:
                p = Path(raw)
                if not p.is_absolute(): continue
                if raw.startswith(("/opt/homebrew/", "/Library/Developer/", "/Applications/", "/usr/bin/", "/bin/", "/usr/lib/")):
                    if p.is_file():
                        resolved = p.resolve()
                        if str(resolved) not in rows:
                            with resolved.open("rb") as f:
                                rows[str(resolved)] = {"length":resolved.stat().st_size,"sha256":hashlib.file_digest(f,"sha256").hexdigest()}
                    continue
                if raw.startswith(str(dest)) or raw.startswith(str(hook)): continue
                if "/site-packages/" in raw: private.add(raw.split("/site-packages/",1)[1])
        (evidence/(name+".members.json")).write_text(json.dumps(rows,indent=2,sort_keys=True))
        (evidence/(name+".wheel-members.json")).write_text(json.dumps(sorted(private)))
        native = {str(Path(sys.executable).resolve()), *[p for p in rows if p.endswith((".so",".dylib"))]}
        if name == "exercise.filemap-inventory":
            node = Path(shutil.which("node")).resolve()
            with node.open("rb") as opened:
                rows[str(node)] = {"length":node.stat().st_size, "sha256":hashlib.file_digest(opened,"sha256").hexdigest()}
            native.add(str(node))
            (evidence/(name+".members.json")).write_text(json.dumps(rows,indent=2,sort_keys=True))
        libraries = {}
        checked = set()
        while native:
            raw = native.pop()
            if raw in checked:
                continue
            checked.add(raw)
            path = Path(raw)
            if path.is_file():
                listing = subprocess.check_output(["otool","-L",str(path)], text=True)
                for dep in listing.splitlines()[1:]:
                    dep = dep.strip().split(" (compatibility version")[0]
                    if dep.startswith("/opt/homebrew/"):
                        library = Path(dep).resolve()
                        if dep not in libraries:
                            with library.open("rb") as f:
                                libraries[dep]={"resolved":str(library),"sha256":hashlib.file_digest(f,"sha256").hexdigest()}
                        native.add(str(library))
        if name == "verify.copier-install":
            with ensurepip._get_pip_whl_path_ctx() as wheel:
                wheel = Path(wheel).resolve()
                with wheel.open("rb") as f:
                    libraries[str(wheel)] = {"resolved":str(wheel), "sha256":hashlib.file_digest(f,"sha256").hexdigest()}
        (evidence/(name+".libraries.json")).write_text(json.dumps(libraries,indent=2,sort_keys=True))
        status[name]={"exit":result.returncode,"processes":len(list(dest.glob("*.json"))),"files":len(rows),"wheel_files":len(private)}
        print(name,status[name],flush=True)
        failed |= bool(result.returncode)
(evidence/"results.json").write_text(json.dumps({"candidate":head,"base":base,"operations":status}))
sys.exit(int(failed))
