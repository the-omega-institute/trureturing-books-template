from pathlib import Path
import runpy,json,os,time
m=runpy.run_path('.github/ubuntu-proof-runtime.py'); out=Path(os.environ['RUNNER_TEMP'])/'proof-environment'; clusters=json.loads((out/'ubuntu-package-clusters.json').read_text());groups={'setup-proof':('verify.setup-source','verify.template-setup'),'copier-install':('verify.copier-source','verify.copier-install'),'harness-projections':('verify.publication-source','verify.publication-projection'),'filemap-inventory':('verify.filemap-inventory','exercise.filemap-inventory')};result={'operations':{},'packages':{},'rust':{},'files':{}};errors={}
for target,ops in groups.items():
 ps={k for op in ops for k in clusters[op] if k!='unowned'};fs={k for op in ops for k in clusters[op].get('unowned',[])};fs.add('cargo:bin/rustup'); fs.update(['/usr/bin/python3','/usr/bin/cc','/usr/bin/ld','/usr/lib/gcc/x86_64-linux-gnu/13/liblto_plugin.so']);
 result['operations'][target]={'packages':sorted(ps), 'rust':['rustc','rust-std'], 'files':sorted(fs)}
for kind,fn in [('packages','ubuntu_package'),('rust','rust_component'),('files','installed_file')]:
 for name in sorted({n for o in result['operations'].values() for n in o[kind]}):
  t=time.monotonic()
  try:result[kind][name]=m[fn](name)
  except Exception as e:errors[name]=str(e);continue
  print(kind,name,round(time.monotonic()-t,3))
(out/'ubuntu-proof-runtime.json').write_text(json.dumps(result,indent=2)+'\n');(out/'measurement-errors.json').write_text(json.dumps(errors,indent=2));print(errors)
if errors:raise SystemExit(2)
