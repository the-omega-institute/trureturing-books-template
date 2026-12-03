from pathlib import Path
import json,os,subprocess
out=Path(os.environ['RUNNER_TEMP'])/'macos-selected-inputs'
ids=json.loads((out/'identities.json').read_bytes())
suite='books/quantum-geometry/viz/tests/arc-completeness-missing-gap-sandbox.test.mjs'
argv=['mise','run','harness-check','--base',ids['baseline'],'--head',ids['candidate'],'--book-action','node-suite','--suite',suite]
receipt=Path('.chrono-harness/verification/macos-runtime.json')
original=receipt.read_bytes()
results={}
try:
    for group, member in [('positive',''),('files','icudtl.dat'),('system_fonts','/System/Library/Fonts/Menlo.ttc')]:
        config=json.loads(original)
        if member:
            config['visualization_chromium'][group][member]='0'*64
        receipt.write_text(json.dumps(config))
        p=subprocess.run(argv,capture_output=True)
        (out/(group+'.stdout')).write_bytes(p.stdout)
        (out/(group+'.stderr')).write_bytes(p.stderr)
        ok=(p.returncode==0 if not member else p.returncode!=0 and member.encode()+b': expected SHA-256' in p.stderr)
        results[group]={'exit':p.returncode,'accepted':ok}
        print(group,results[group],p.stderr[-240:],flush=True)
finally:
    receipt.write_bytes(original)
(out/'native-browser-results.json').write_text(json.dumps(results))
raise SystemExit(0 if all(r['accepted'] for r in results.values()) else 1)
