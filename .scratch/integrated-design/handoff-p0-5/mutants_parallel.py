# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Mutants on the changed lines of contracts.py, four at a time: python mutants_parallel.py <base>. Paths at the top."""
import ast,sys,os,subprocess,tempfile,shutil,re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import queue
W=Path('/home/user/wt-records'); sys.path.insert(0,str(W/'scripts/coord'))
import mutants as M
SRC='pypsa-gui/backend/services/integrated_design/contracts.py'
T='tests/test_integrated_design_contracts.py'
os.chdir(W)
source=(W/SRC).read_text()
base=sys.argv[1]
lines=set()
d=subprocess.run(['git','diff','-U0',base,'--',SRC],capture_output=True,text=True).stdout
for a,n in re.findall(r'^@@ -\S+ \+(\d+)(?:,(\d+))? @@',d,re.M):
    lines|=set(range(int(a),int(a)+int(n or 1)))
todo=[(l,o,m,s) for l,o,m,s in M.mutants(source,lines)]
sl=source.splitlines(keepends=True)
for n in ast.walk(ast.parse(source)):
    if isinstance(n,ast.Expr) and isinstance(n.value,ast.Call) and any(k in lines for k in range(n.lineno,n.end_lineno+1)):
        f=n.value.func; name=getattr(f,'id',getattr(f,'attr',''))
        if name.startswith('_'):
            t=sl[:n.lineno-1]+[' '*n.col_offset+'pass\n']+sl[n.end_lineno:]
            todo.append((n.lineno,'check',f'removed {name}',''.join(t)))
print(len(todo),'mutants',flush=True)
q=queue.Queue()
N=4
for k in range(N):
    dst=Path(f'/tmp/mut/w{k}')
    if dst.exists(): shutil.rmtree(dst)
    subprocess.run(['cp','-r',str(W/'pypsa-gui/backend'),str(dst)],check=True)
    (dst/T).write_bytes((W/'pypsa-gui/backend'/T).read_bytes())
    q.put(dst)
def one(x):
    l,o,m,s=x; w=q.get()
    try:
        (w/'services/integrated_design/contracts.py').write_text(s)
        env={**os.environ,'PYTHONPATH':f'{w}:{W}','PYTHONDONTWRITEBYTECODE':'1'}
        try: r=subprocess.run(['/root/.venv-pypsa-gui/bin/python','-m','pytest','-x','-q','-p','no:cacheprovider','--noconftest','-k','not reading_fails',T],cwd=w,env=env,capture_output=True,text=True,timeout=120)
        except subprocess.TimeoutExpired: st='KILLED timeout'
        else:
            f=re.search(r'^FAILED \S+::(\S+)',r.stdout,re.M)
            st='SURVIVED' if r.returncode==0 else 'KILLED '+(f.group(1) if f else f'rc{r.returncode} at load')
    finally: q.put(w)
    print(f'{st} | {l} | {str(o)[:90]!r} -> {str(m)[:90]!r}',flush=True)
with ThreadPoolExecutor(N) as ex: list(ex.map(one,todo))
print('done')
