import subprocess,sys,os
R="/tmp/claude-0/s/349824521385/scratchpad/wt-mut146"; B=R+"/pypsa-gui/backend"
env={**os.environ,"PYTHONPATH":B+":"+R,"OMP_NUM_THREADS":"1"}
K="services/carrier_kind.py";A="services/adequacy/";SA="services/solver/adequacy.py"
M=[(A+"mc.py","if e.bus not in elec_buses:","if False:"),
(K,"n.transformers, imports)","n.transformers)"),
(K,"min(kinds_there)","_MIXED"),
(K,"kind in (ELECTRICITY, _MIXED)}","kind == ELECTRICITY}"),
(K,"if kind in (None, _MIXED):","if kind is None:"),
(K," and bus not in open_]","]"),
(K,"& open_:","& unknown:"),
(K,"open_ = unknown | set(by_loads)","open_ = set(unknown)"),
(K,"(?<![a-z])({names})","({names})"),
(K,"({names})(?![a-z])","({names})"),
(K,'_text(own[load]) != "" and','True and'),
(A+"critical_feeders.py","electric = demand_buses(n)","from services.carrier_kind import electric_buses; electric = electric_buses(n)"),
(A+"sweep.py","electric = demand_buses(n)","from services.carrier_kind import electric_buses; electric = electric_buses(n)"),
(A+"dtc.py","elec = demand_buses(n)","from services.carrier_kind import electric_buses; elec = electric_buses(n)"),
("harness/copt_calculations.py","if str(load) not in electrical:","if False:"),
]
for i,(f,a,b) in list(enumerate(M))[5:]:
    p=B+"/"+f; s=open(p).read()
    if s.count(a)!=1: print(i,"COUNT",s.count(a),a[:70],flush=True); continue
    open(p,"w").write(s.replace(a,b))
    try:
        t=["tests/test_electric_by_bus.py"]+(["tests/test_reliability_engine_revision.py"] if "revision" in f else [])
        r=subprocess.run([sys.executable,"-m","pytest","-q","-x","-p","no:cacheprovider","-W","ignore",*t],cwd=B,env=env,capture_output=True,text=True)
        print(i,"KILLED" if r.returncode else "SURVIVED",f.split("/")[-1],a[:60].strip(),"->",b[:40].strip(),flush=True)
    finally: open(p,"w").write(s)
print("END")
