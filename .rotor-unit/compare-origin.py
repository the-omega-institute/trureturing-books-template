import json
import os
from pathlib import Path
import subprocess
import sys
from ci.harness_check import fixed_book_command
from tbook import template
root, out, fixture = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
def git(*args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()
repo = template._origin_repo(root)
assert repo == "the-omega-institute/trureturing-books" + ("-template" if fixture == "template" else ""), repo
head, base = git("rev-parse", "HEAD"), git("rev-parse", "HEAD^")
program = """import json,sys
from pathlib import Path
sys.path.insert(0,"tools")
from ci import plan
from tbook import template
root=Path.cwd(); repo=template._origin_repo(root)
old=plan.Tree(root,sys.argv[1]); new=plan.Tree(root,"HEAD")
changed=plan.changed_paths(root,old.sha,new.sha)
def select(paths):
 return plan.impact(new,old,paths,repo=repo)
print(json.dumps(dict(repo=repo,actual=select(changed),example=select(["books/example-monograph/zh/SUMMARY.md"])),sort_keys=True))
"""
command = ["python3", "-c", program, base]
outside = subprocess.check_output(command, cwd=root, text=True)
(out / f"{fixture}-host.json").write_text(outside)
fd = os.dup(1)
try:
    with (out / f"{fixture}-container.stdout").open("w") as capture:
        os.dup2(capture.fileno(), 1)
        fixed_book_command(root, base, head, repo, command)
finally:
    os.dup2(fd, 1)
    os.close(fd)
inside = (out / f"{fixture}-container.stdout").read_text().splitlines()[-1]
assert json.loads(inside) == json.loads(outside)
print(f"{fixture}: repository and both host/container selections agree for {base}..{head}, {repo}")
