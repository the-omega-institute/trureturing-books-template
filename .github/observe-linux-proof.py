from pathlib import Path
import hashlib,json,os,subprocess,sys
host=Path.cwd()
evidence=Path(os.environ["RUNNER_TEMP"])/"proof-environment"
evidence.mkdir(exist_ok=True)
projects=json.loads(Path(".chrono-harness/projects.json").read_text())
actions={a["operation"]:a for item in projects["projects"]+projects["scripts"] for a in item.get("actions",{}).values()}
plans=json.loads(Path(".chrono-harness/FILEMAP.json").read_text())["execution_plans"]
keys=["test:setup-proof","test:harness-projections","test:filemap-inventory","test:copier-install"]
for key in keys:
    for operation in plans[key]["operations"]:
        action=actions[operation]
        args=[action["tool"],*action["argv"]]
        if operation.startswith("prepare."):
            subprocess.run(args,check=True)
            continue
        env=dict(os.environ)
        if operation=="verify.copier-install":
            env["PIP_REPORT"]=str(evidence/"copier-wheels.json")
        trace=evidence/(operation+".strace")
        proc=subprocess.run(["strace","-f","-qq","-yy","-s","300","-e","trace=execve,openat,openat2,readlink", "-o",str(trace),*args], env=env, stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        (evidence/(operation+".out")).write_bytes(proc.stdout)
        print(operation,proc.returncode,flush=True)
        if proc.returncode:
            print(proc.stdout.decode(errors="replace")[-2000:],flush=True)
            sys.exit(proc.returncode)
