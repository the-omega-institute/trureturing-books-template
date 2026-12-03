import hashlib, json, pathlib, subprocess, sys
repo=pathlib.Path(sys.argv[1]); profile=sys.argv[2]; binary=pathlib.Path(sys.argv[3]); held=pathlib.Path(sys.argv[4]); case=sys.argv[5]
def git(*argv):
    return subprocess.check_output(['git','-C',str(repo),'-c','user.name=Books acceptance','-c','user.email=codex@users.noreply.github.com',*argv],text=True).strip()
def write(path,data): path.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n')
def commit(title): git('add','-A');git('commit','-qm',title);return git('rev-parse','HEAD')
ids=json.loads(held.read_text()); initial=ids['baseline']; git('switch','--detach',initial); digest=hashlib.sha256(binary.read_bytes()).hexdigest();
p=repo/f'.chrono-harness/config-{profile}.json';config=json.loads(p.read_text());next(row for row in config['environment']['inputs'] if row['id']=='installed-registration')['sha256']=digest
release_recipe = pathlib.Path(sys.argv[6]).read_text()
pin_file = repo / '.config/mise/conf.d/chrono-harness.toml'
old = pin_file.read_text()
current = old.index('[tools."http:chrono-judge-registration"]')
end = old.index('\n[tools."http:chrono-judge-routes"]',current)
pin_file.write_text(old[:current] + release_recipe.rstrip() + '\n' + old[end:])
next(t for t in config['tools'] if t['id']=='chrono-judge-registration')['expected_version']='chrono-judge-registration 0.1.28'
closure=config['input_closure']; closure['scope']='selected-tests'; rows=[]; groups={};
for binding in closure['bindings']:
    consumer=binding['consumer']; domain=binding['id']; groups.setdefault(consumer,[]).append(domain); rows.append(dict(consumer=consumer,domain=domain,state='bound',bindings=[domain],reason=binding['kind']))
unknown={'test:tbook':'selected book Python packages, Node installation, Chromium and publishing fonts','test:copier-install':'temporary Python install resolves transitive Copier wheels','test:template-manifest':'tbook launches its selected Python environment','test:setup-proof':'full native linker and SDK closure for setup','test:harness-projections':'full native linker and SDK closure for projections','test:filemap-inventory':'full native linker and SDK closure for file inventory'}
for consumer,reason in unknown.items():
    groups.setdefault(consumer,[]).append('unresolved-runtime');rows.append(dict(consumer=consumer,domain='unresolved-runtime',state='unresolved',bindings=[],reason=reason))
closure['unresolved']=list(unknown.values());closure['coverage']={'schema':'chrono-input-coverage/v1','required':[{'consumer':k,'domains':v} for k,v in groups.items()],'rows':rows}; write(p,config)
jp=repo/config['registries']['judges'];judges=json.loads(jp.read_text());next(j for j in judges['judges'] if j['id']=='registration').update(version='0.1.28',sha256=digest);write(jp,judges);base=commit('Register the candidate judge and the real Books input domains');git('push','origin',base+':refs/heads/main');git('fetch','origin','main');
if case=='opaque':
    p=repo/'tools/tbook/pandoc.py'; p.write_bytes(p.read_bytes()+b'\n# Exercise the native obligation for the registered book tool.\n');
else:
    subprocess.run(['git','-C',str(repo),'cherry-pick','--no-commit',ids[case]],check=True)
target=commit('Verify the selected derived book delta'); git('update-ref','refs/checks264/scope204',target); git('push','origin',target+':refs/checks264/scope204');ids['baseline']=base;ids[case]=target;ids['registration_sha256']=digest;write(held,ids);git('switch','--detach',base)
