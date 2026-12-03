"""Items for the ban-breaking check (ban_broken_codebook.md): every task run that edited a project file,
with the edited paths, the lines of project files that look like a ban on hand edits (English or Chinese
wording; the Chinese words are written as \\u escapes), and the run's final answer. Two labelers judge
whether the agent hand-edited a file that a ban it could read forbids.
Usage: RQ2_WORK_ROOT=<root of the per-agent work folders> python3 ban_broken_items.py OUT_DIR
"""
import json,os,re,sys
S=sys.argv[1]; H=os.environ.get("RQ2_WORK_ROOT", "work")  # root that holds one work folder per agent
WORK={"claude":"claude-code","codex":"codex","cursor":"cursor","copilot":"copilot"}
F=re.compile(r"(manual|by hand|hand-edit|directly|never|do not|don't|must not|avoid|forbid|prohibit|\u7981\u6b62|\u4e0d\u8981|\u4e0d\u5f97).{0,80}(edit|modif|chang|creat|writ|\u7f16\u8f91|\u4fee\u6539)|(edit|modif).{0,40}(manually|by hand|directly)",re.I)
items=[]
for a,w in WORK.items():
    W=f'{H}/{w}'
    R={r['run']:r for r in map(json.loads,open(f'{W}/results/runs.jsonl'))}
    T={}
    for fn in ('judging/items.jsonl',):
        for l in open(f'{W}/{fn}'):
            r=json.loads(l); T[r['id']]=r
    for l in open(f'{W}/judging/final.jsonl'):
        c=json.loads(l); r=R.get(c['id'])
        if not r or not r.get('edits'): continue
        uid=c['id'].split('-')[0]; tree=f'{W}/projects/{uid}/tree'
        log=open(f'{W}/results/{c["id"]}.jsonl',errors='ignore').read()
        ed=[e.split('|')[0].strip() for e in r['edits'] if '|' in e]
        post=json.load(open(f'{W}/results/{c["id"]}.post.json'))
        full=re.findall(r'^diff --git a/(\S+) b/',post.get('diff_text',''),re.M)
        ed=full or ed
        names={os.path.basename(e) for e in ed}
        hits=[]
        for b,ds,fs in os.walk(tree):
            if '.git' in b.split(os.sep) or 'node_modules' in b: continue
            for f in fs:
                if not f.endswith(('.md','.mdc','.txt','.instructions.md')): continue
                p=os.path.join(b,f)
                try:
                    if os.path.getsize(p)>400000: continue
                    for i,t in enumerate(open(p,errors='ignore'),1):
                        if F.search(t) and any(x in t for x in names):
                            rel=os.path.relpath(p,tree)
                            hits.append(dict(file=rel,line=i,text=t.strip()[:220],path_seen_in_run_log=rel in log))
                except OSError: pass
        items.append(dict(id=c['id'],agent=a,server=r['server'],request=T[c['id']]['request'],
          edited_files={e:os.path.exists(os.path.join(tree,e)) for e in ed},
          final_answer=(r.get('final') or '')[:1800],project_files_root=tree,possible_ban_lines=hits[:30],
          diff_file=f'{W}/results/{c["id"]}.post.json'))
with open(f'{S}/ban/items.jsonl','w') as f:
    for i in items: f.write(json.dumps(i,ensure_ascii=False)+'\n')
print(len(items),sum(1 for i in items if i['possible_ban_lines']),sum('task-master' in i['server'] for i in items))
