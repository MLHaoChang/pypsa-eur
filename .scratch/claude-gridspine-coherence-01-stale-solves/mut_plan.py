"""Make the job list: [label, file, mutated text, tests that reach the line (fastest first)]."""
import sys, os, json, re, ast, sqlite3
from pathlib import Path
R=Path('/home/user/pypsa-eur'); S=Path(__file__).parent; sys.path.insert(0,str(R/'scripts/coord')); os.chdir(R)
sys.path.insert(0,str(S.parent/'covlib'))
import mutants as m, coverage
B='pypsa-gui/backend/'
reach={}
for i in range(4):
    d=coverage.CoverageData(str(S.parent/f'cov.{i}')); d.read()
    for f in d.measured_files():
        r=reach.setdefault(os.path.relpath(f,S.parent/'wt0'),{})
        for ln,ctx in d.contexts_by_lineno(f).items(): r.setdefault(ln,set()).update(ctx)
dur={}
for i in range(4):
    for l in open(S.parent/f'cov{i}.txt'):
        x=re.match(r'([\d.]+)s (?:call|setup|teardown)\s+(\S.*)$',l)
        if x: dur[x[2]]=dur.get(x[2],0)+float(x[1])
ALL=[l.strip() for l in open(S.parent/'ids.txt')]
def tests(f,ln):
    src=(R/f).read_text(); best=None
    for n in ast.walk(ast.parse(src)):
        if isinstance(n,ast.stmt) and n.lineno<=ln<=n.end_lineno and (best is None or (n.end_lineno-n.lineno)<=(best.end_lineno-best.lineno)): best=n
    c=set()
    for l in range(best.lineno,(best.lineno if hasattr(best,'body') else best.end_lineno)+1): c|=reach.get(f,{}).get(l,set())
    if hasattr(best,'body'): c|=reach.get(f,{}).get(ln,set())
    t=[x for x in c if '::' in x]
    if not t and ('' in c or '~outside' in c): t=ALL
    return sorted(t,key=lambda x:dur.get(x,0))
old=(S/'mutants-gates-and-runs.txt').read_text()
norm=lambda s: re.sub(r':\d+  ','  ',s)
old+='\n'.join(l for l in (S/'mutants-pass1-on-05-test-commit.txt').read_text().splitlines() if 'HAND' not in l)
done={norm(re.sub(r'^KILLED\s+','',l).split('  [')[0]) for l in old.splitlines() if l.startswith('KILLED')}
jobs=[]; skipped=0
for f in [B+x for x in ('services/provenance_graph/runs.py','services/solver/partial_dispatch.py','services/gridspine_service.py','services/saved_solve.py','services/campus_electrical_service.py','services/campus_island_cuts.py','harness/edit_card_campus.py')]+['gridspine/drivers/year_study.py']:
    for ln,o,mu,text in m.mutants((R/f).read_text(), m.changed_lines(f,'origin/master')):
        lab=f"{f}:{ln}  {o} → {mu}"
        if 'partial_dispatch' not in f and norm(lab) in done: skipped+=1; continue
        jobs.append((lab,f,text,tests(f,ln)))
SS=B+'services/solver_service.py'; OP=B+'services/solver/operational.py'; PD=B+'services/solver/partial_dispatch.py'; CE=B+'services/campus_electrical_service.py'; SQ=B+'services/solve_queue.py'; GS=B+'services/gridspine_service.py'
hand=[(SS,'''        with lock, _writes:
            # Under the lock: it clears records of the last run, and an aborted solve may still be winding down.
            extra_fn = build_lp_chain(network, config, log_queue)
''','''        extra_fn = build_lp_chain(network, config, log_queue)
        with lock, _writes:
'''),(SS,'        with lock, _writes:\n','        with lock:\n'),(SS,'                _writes.undo = _guarded_restore\n',''),(SS,'restore_modelling = _writes.undo = _unfreeze','restore_modelling = _unfreeze'),
 (SS,'                _writes.note()\n',''),(SS,'                _writes.complete()\n','                pass\n'),
 (SS,'with _operational.keep_initial_state(network):','if True:'),
 (OP,'            partial_dispatch.note_write(\n                n\n            )','            (\n                n\n            )'),
 (OP,"n.components[comp].static[INITIAL_ATTR[comp]] = values",'pass'),
 (B+'services/dispatch_status.py','        n.meta.pop(partial_dispatch.KEY, None)\n',''),
 (SQ,'                error = saved_solve.sentence(exc)\n                log_queue.put(f"gridspine','                error = str(exc.__class__)\n                log_queue.put(f"gridspine'),
 (SQ,'                error = saved_solve.sentence(exc)\n                log_queue.put(f"campus','                error = str(exc.__class__)\n                log_queue.put(f"campus'),
 (PD,'        n.meta.pop(key, None)\n    n.meta[KEY] = True','        pass\n    n.meta[KEY] = True'),
 (PD,'    n.meta[KEY] = True\n',''),(PD,'            note_write(self._n)\n        return original','            pass\n        return original'),
 (PD,'        n.meta.clear()\n','        pass\n'),(PD,'                    self.undo()\n','                    pass\n'),
 (PD,'        n.meta.update(self._meta)\n','        pass\n'),(PD,'                setattr(n, key, value)','                pass'),
 (PD,'                delattr(n, key)','                pass'),(PD,'                del tables[key]','                pass'),(PD,'            tables.update(before)\n',''),
 (PD,'                table.loc[values.index, key] = values','                pass'),(PD,'                values = values[values.index.isin(table.index)]\n',''),
 (PD,'                continue  # the sub-networks','                pass  # the sub-networks'),(PD,' | {"sub_network"}',''),(PD,'c.static[k].copy() for k in c.static','c.static[k] for k in c.static'),
 (PD,'copy.deepcopy(dict(n.meta))','dict(n.meta)'),
 (PD,'        self._n.meta.pop(KEY, None)\n','        pass\n'),(PD,'            _watched.pop(id(self._n), None)','            pass'),(PD,'        _watched[id(n)].wrote = True','        pass'),
 (PD,'            self.keep_results()\n','            pass\n'),
 (CE,'    solve = checked_solve(project, nc)\n    with _netcdf_lock():','    solve = None\n    with _netcdf_lock():'),
 (CE,'    _solve_unchanged(project, nc, solve)\n    return',"    return"),
 (CE,'    solve = checked_solve(project, nc)\n    spec','    solve = None\n    spec'),
 (CE,'                _record_solve_check(work, nc, solve)\n',''),
 (CE,'    checked_solve(project, nc)      # here too','    # here too'),
 (CE,'project.name, _sha256_file(nc), *read)','project.name, *read)'),(CE,'project.name, _sha256_file(nc), *read)','project.name, _sha256_file(nc))'),
]
for f,o,n in hand:
    src=(R/f).read_text(); assert src.count(o)==1,(f,o,src.count(o))
    ln=src[:src.index(o)].count('\n')+1
    while not src.splitlines()[ln-1].strip(): ln+=1
    ts=set()
    for l in range(ln,ln+o.rstrip('\n').count('\n')+1): ts|=set(tests(f,l))
    new=src.replace(o,n); ast.parse(new)
    jobs.append((f"HAND {f}:{ln}  {o.strip()[:80]!r} → {n.strip()[:60]!r}",f,new,sorted(ts,key=lambda x:dur.get(x,0))))
json.dump(jobs,open(S/'jobs.json','w'))
print(len(jobs),'jobs,',skipped,'already killed'); c=[sum(dur.get(t,0) for t in j[3]) for j in jobs]
print('worst-case seconds',sum(c)); print('no test reaches:',*[j[0] for j in jobs if not j[3]],sep='\n  ')
