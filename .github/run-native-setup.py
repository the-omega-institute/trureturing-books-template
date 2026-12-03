import json, os, subprocess
from pathlib import Path
out=Path(os.environ['RUNNER_TEMP'])/'mac-python-runtime'
out.mkdir(exist_ok=True)
projects=json.loads(Path('.chrono-harness/projects.json').read_bytes())
operations={row['operation']:row for project in projects['projects']+projects['scripts'] for row in project.get('actions',{}).values()}
setup=json.loads(Path('.chrono-harness/FILEMAP.json').read_bytes())['execution_plans']['test:setup-proof']
environment={**os.environ,'PATH':str(Path.cwd()/'.chrono-harness/bin')+':'+os.environ['PATH']}
exit_codes={}
for op in setup['operations']:
    a=operations[op];r=subprocess.run([a['tool'],*a['argv']],env=environment,capture_output=True)
    (out/(op+'.stdout')).write_bytes(r.stdout)
    (out/(op+'.stderr')).write_bytes(r.stderr)
    exit_codes[op]=r.returncode
    if r.returncode:break
(out/'setup-operations.json').write_text(json.dumps(exit_codes))
raise SystemExit(int(any(exit_codes.values())))
