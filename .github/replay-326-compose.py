from pathlib import Path
import hashlib, json, os, subprocess
root=Path('.chrono-harness/state/collection/preparation'); evidence=Path(os.environ['RUNNER_TEMP'])/'evidence'
argv=json.loads((root/'compose-native-inputs.json').read_text())['argv'][1:]
original=Path(argv[argv.index('--manifest')+1])
current=Path(os.environ['RUNNER_TEMP'])/'inputs'
for label,binary in [('previous',Path('.chrono-harness/bin/chrono-inputs')),('duplicate',current),('digest',current),('original',current)]:
    args=argv[:]
    if label in ('duplicate','digest'):
        j=json.loads(original.read_text())
        if label=='duplicate':j['sources'][0]['unit_job']['job']=j['sources'][1]['unit_job']['job']
        else:j['sources'][0]['pair']['sha256']='0'*64
        changed=root/(label+'.json');changed.write_text(json.dumps(j));args[args.index('--manifest')+1]=str(changed)
    env=dict(os.environ,GITHUB_JOB='aggregate');env.pop('GH_TOKEN',None)
    proc=subprocess.run([str(binary),*args],env=env,capture_output=True)
    (evidence/(label+'.stderr')).write_bytes(proc.stderr);(evidence/(label+'.stdout')).write_bytes(proc.stdout)
    print(label,proc.returncode,proc.stderr.decode()[:1000],flush=True)
    if label=='previous':assert proc.returncode==2 and b'collection_job' in proc.stderr
    elif label=='duplicate':assert proc.returncode==2 and b'E_COMPOSE_ENVIRONMENT' in proc.stderr
    elif label=='digest':assert proc.returncode==2
    else:
        assert proc.returncode==0
        receipt=Path(args[args.index('--receipt')+1]);report=json.loads(receipt.read_bytes())
        actual=Path(args[args.index('--output')+1]);assert hashlib.sha256(actual.read_bytes()).hexdigest()==report['output']['sha256']
        (evidence/'composition.json').write_bytes(receipt.read_bytes());(evidence/'retained.json').write_bytes(actual.read_bytes())
