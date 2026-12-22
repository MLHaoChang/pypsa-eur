import sys,os,json,time,subprocess,signal,re
from pathlib import Path
S=Path(__file__).parent; wt=S/sys.argv[1]; jobs=json.load(open(S/'jobs.json')); C=S/'claims'; C.mkdir(exist_ok=True)
env={**os.environ,'PYTHONPATH':f'{wt}:{wt}/pypsa-gui/backend','PYTHONDONTWRITEBYTECODE':'1'}
for i in sorted(range(len(jobs)),key=lambda i:len(jobs[i][3])):
    lab,f,text,ts=jobs[i]
    if not ts: continue
    try: os.close(os.open(C/str(i),os.O_CREAT|os.O_EXCL))
    except FileExistsError: continue
    p=wt/f; orig=p.read_text(); t0=time.time()
    try:
        p.write_text(text)
        q=subprocess.Popen([sys.executable,'-m','pytest','-x','-o','cache_dir='+str(S/('cc'+sys.argv[1])),*ts],cwd=wt/'pypsa-gui/backend',env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,start_new_session=True)
        try: out,_=q.communicate(timeout=900); st={0:'SURVIVED',1:'KILLED'}.get(q.returncode,f'EXIT{q.returncode}')
        except subprocess.TimeoutExpired: os.killpg(q.pid,signal.SIGKILL); q.communicate(); out='';st='TIMEOUT'
    finally: p.write_text(orig)
    x=re.search(r'^(?:FAILED|ERROR) \S*?::(\S+)',out,re.M)
    with open(S/'mut.log','a') as h: h.write(f"{st:<9} {lab}  [{x[1] if x else ''}] {len(ts)}t {time.time()-t0:.0f}s\n")
