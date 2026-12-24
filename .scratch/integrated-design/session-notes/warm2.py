"""warm.py <worktree> <module> <test file>: every mutant of the module, tested in a fork of one warm process."""
import os, sys, pathlib, importlib, time, signal, secrets
repo=pathlib.Path(sys.argv[1]); be=repo/"pypsa-gui/backend"; os.chdir(be)
sys.path[:0]=[str(be),str(repo),str(repo/"scripts/coord")]
os.environ.setdefault("SECRET_KEY","x"+secrets.token_hex(32))
import mutants as M, pytest
mod=importlib.import_module(sys.argv[2]); src=pathlib.Path(mod.__file__); assert repo in src.parents,src
tests=sys.argv[3]; text=src.read_text()
import subprocess,re
if len(sys.argv)>4:  # only the lines changed since this commit
    d=subprocess.run(["git","diff","-U0",sys.argv[4],"--",str(src)],capture_output=True,text=True,cwd=repo).stdout
    lines={x for a,b in re.findall(r"^@@ \S+ \+(\d+)(?:,(\d+))? @@",d,re.M) for x in range(int(a),int(a)+int(b or 1))}
else: lines=set(range(1,text.count("\n")+2))
def run(code):
    pid=os.fork()
    if pid==0:
        dn=os.open(os.devnull,os.O_WRONLY); os.dup2(dn,1); os.dup2(dn,2)
        try:
            if code is not None: exec(compile(code,str(src),"exec"),mod.__dict__)
            os._exit(int(pytest.main(["-x","-q","-p","no:cacheprovider","-p","no:randomly",tests])))
        except BaseException: os._exit(99)
    end=time.time()+180
    while time.time()<end:
        p,st=os.waitpid(pid,os.WNOHANG)
        if p: return os.waitstatus_to_exitcode(st)
        time.sleep(.05)
    os.kill(pid,signal.SIGKILL); os.waitpid(pid,0); return "TIMEOUT"
import conftest, main  # warm
t=time.time(); print("clean:",run(None),"same code again:",run(text),round(time.time()-t),"s",flush=True)
todo=list(M.mutants(text,lines)); print(len(todo),"mutants",flush=True)
for ln,o,m,new in todo:
    r=run(new); w={0:"SURVIVED",1:"KILLED",99:"NOIMPORT"}.get(r,r)
    print(w,ln,o[:110].replace("\n"," "),"->",m[:110].replace("\n"," "),flush=True)
print("done",flush=True)
