from pathlib import Path
import json,os,subprocess,tempfile,shutil,time
out=Path(os.environ['RUNNER_TEMP'])/'proof-environment';out.mkdir(exist_ok=True)
projects=json.loads(Path('.chrono-harness/projects.json').read_text());actions={a['operation']:a for item in projects['projects']+projects['scripts'] for a in item.get('actions',{}).values()};plans=json.loads(Path('.chrono-harness/FILEMAP.json').read_text())['execution_plans'];env=dict(os.environ);scores={}
for grp in ['setup-proof','harness-projections','filemap-inventory','copier-install']:
 for op in plans['test:'+grp]['operations']:
  a=actions[op]; start=time.monotonic();proc=subprocess.run([a['tool'],*a['argv']],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env);scores[op]={'seconds':round(time.monotonic()-start,3),'returncode':proc.returncode};(out/(op+'.out')).write_bytes(proc.stdout); print(op,scores[op],flush=True)
  if proc.returncode:
   print(proc.stdout.decode(errors='replace')[-1200:]);raise SystemExit(proc.returncode)
(out/'success.json').write_text(json.dumps(scores,indent=2))
# Use a separate Rust installation on the hosted worker. One replaced file supplies the negative input.
orig=Path(os.environ.get('RUSTUP_HOME',Path.home()/'.rustup'));tc=env['RUSTUP_TOOLCHAIN'];alt=out.parent/'changed-rustup';alt.mkdir();(alt/'toolchains').mkdir();subprocess.run(['cp','-al',str(orig/'toolchains'/tc),str(alt/'toolchains'/tc)],check=True); std=alt/'toolchains'/tc/'lib/rustlib/x86_64-unknown-linux-gnu/lib'; member=min(std.glob('lib*.rmeta'),key=lambda p:p.stat().st_size); data=member.read_bytes();member.unlink();member.write_bytes(data+b'changed'); env['RUSTUP_HOME']=str(alt); a=actions['verify.template-setup'];start=time.monotonic();neg=subprocess.run([a['tool'],*a['argv']],env=env,capture_output=True,text=True);(out/'changed-member.txt').write_text(str(member.relative_to(alt))+'\n'+neg.stdout+neg.stderr); print(neg.returncode,neg.stderr[-350:]); assert neg.returncode!=0 and 'setup-proof: rust-std: expected SHA-256' in neg.stderr
