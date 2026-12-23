import sys, pathlib, time
repo=pathlib.Path(sys.argv[1]).resolve(); k,n=int(sys.argv[2]),int(sys.argv[3])
sys.path.insert(0,str(repo/"scripts/coord")); import mutants as M
src=repo/"pypsa-gui/backend"/sys.argv[4]; text=src.read_text(); lines=set(range(1,text.count("\n")+2))
want=set(pathlib.Path(sys.argv[6]).read_text().splitlines()); sig=lambda t:(t[1][:110].replace("\n"," ")+" -> "+t[2][:110].replace("\n"," ")).strip(); todo=[t for t in M.mutants(text,lines) if sig(t) in want][k::n]; print(len(todo),"mutants",flush=True)
try:
    for ln,o,m,new in todo:
        src.write_text(new); st,who=M.run_target("pypsa-gui/backend/tests/"+sys.argv[5],90)
        print("SURVIVED" if st=="PASS" else "KILLED",ln,o[:110].replace("\n"," "),"->",m[:110].replace("\n"," "),flush=True)
finally: src.write_text(text)
print("done",flush=True)
