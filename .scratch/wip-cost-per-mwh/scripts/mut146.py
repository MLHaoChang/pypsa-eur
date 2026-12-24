import subprocess,sys,os
R="/tmp/claude-0/s/349824521385/scratchpad/wt-mut146"; B=R+"/pypsa-gui/backend"
env={**os.environ,"PYTHONPATH":B+":"+R,"OMP_NUM_THREADS":"1"}
K="services/carrier_kind.py";A="services/adequacy/";SA="services/solver/adequacy.py"
M0=[(K,"if is_product_bus(n, bus):","if False:"),
(K,"for a, b in (*ends, *((b, a) for a, b in ends)):","for a, b in ends:"),
(K,"                moved = True\n","                moved = False\n"),
(K,"for branches in (n.lines, n.transformers)","for branches in (n.lines,)"),
(K,"for branches in (n.lines, n.transformers)","for branches in (n.transformers,)"),
(K,"            sure = kind is not None or said is not None\n","            sure = True\n"),
(K,"            kind = said or ELECTRICITY\n","            kind = ELECTRICITY\n"),
(K,"            kind, sure = ELECTRICITY, False\n","            kind, sure = ELECTRICITY, True\n"),
(K,"        elif kind == BATTERY:","        elif False:"),
(K,"if kind == ELECTRICITY and (sure or not certain) and bus in kinds:","if kind == ELECTRICITY and (sure or not certain):"),
(K,"    if was != now:\n        return True\n",""),
(K,"(str(bus) in was) != (str(load) in loads)\n        or ",""),
(A+"metrics.py","str(col) in buses or str(col) not in bus_names","str(col) in buses"),
(A+"copt.py","            if str(l) not in electric:\n                continue\n",""),
(SA,"electric_loads(n, certain=True)","electric_loads(n)"),
(SA,"elec_buses = demand_buses(n)","elec_buses = electric_buses(n)"),
(SA,"    elec_buses = electric_buses(n)\n","    elec_buses = demand_buses(n)\n"),
(SA,"    elec_loads = electric_loads(n)\n","    elec_loads = electric_loads(n, certain=True)\n"),
(A+"mc.py","electric_buses(n)\n        ctxs","{}\n        ctxs"),
(A+"multi_energy.py",'if key == "electrical" else key','if False else key'),
(A+"engine_revision.py","if n is not None and _loads_read_differently(n):","if False:"),
(A+"engine_revision.py","if _older_than(made_with, 4) and (","if ("),
(A+"dtc.py","if not elec.issuperset(ends):","if False:"),
("services/year_basis.py","if end in electric] == ends[:1]","] == ends[:1]"),
("services/validation_service.py","    issues += _check_bus_carriers(n)\n",""),
]
M=[M0[i] for i in (10,12,13,16,17,19,22,23)]+[("services/adequacy/mc.py","if e.bus not in elec_buses:","if False:"),("services/carrier_kind.py","and (sure or not certain)","and True"),("services/adequacy/multi_energy.py","and carrier_kind(own) in (ELECTRICITY, None)","")]
for i,(f,a,b) in enumerate(M):
    p=B+"/"+f; s=open(p).read()
    if s.count(a)!=1: print(i,"COUNT",s.count(a),a[:70],flush=True); continue
    open(p,"w").write(s.replace(a,b))
    try:
        t=["tests/test_electric_by_bus.py"]+(["tests/test_reliability_engine_revision.py"] if "revision" in f else [])
        r=subprocess.run([sys.executable,"-m","pytest","-q","-x","-p","no:cacheprovider","-W","ignore",*t],cwd=B,env=env,capture_output=True,text=True)
        print(i,"KILLED" if r.returncode else "SURVIVED",f.split("/")[-1],a[:60].strip(),"->",b[:40].strip(),flush=True)
    finally: open(p,"w").write(s)
print("END")
