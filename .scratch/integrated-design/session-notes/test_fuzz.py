import random, dataclasses
from services.integrated_design import goal as G, goal_page as P, contracts as C
from tests.test_integrated_design_goal_page import EVERY, after, days_of
A=C.Source(C.ASSUMED,"x"); L=C.Source("library","y")
def test_fuzz():
    r=random.Random(7); n=saved=0
    ids=[x["id"] for g in P.view({},None,EVERY)["groups"] for x in g["rows"]]
    for k in range(6000):
        cfg={}
        if r.random()<.4: cfg["target_lole_h"]=r.choice([3.0,5.0])
        if r.random()<.3: cfg["co2_limit_t_per_yr"]=100.0
        offer=EVERY
        if r.random()<.5:
            offer=dataclasses.replace(EVERY,proposed=EVERY.proposed+(C.Target("lole",C.ALL_LOAD,C.AT_MOST,3.0,"h/yr",A),))
        shown=None
        for step in range(3):
            rows={}
            for i in r.sample(ids,r.randint(0,4)):
                rows[i]=P.RowEdit(on=r.choice([None,True,False]),value=r.choice([None,"","3","3.0","50","99","9000","-1"]),confirmed=r.choice([None,None,True]))
            mk={"h2":P.RowEdit(value=r.choice([None,"7","30","30.0","x"]),confirmed=r.choice([None,True]))} if r.random()<.5 else {}
            v=P.view(cfg,None,offer,(),P.Edits(None,rows,mk)); n+=1
            if v["problem"]: assert v["patch"] is None; continue
            if v["changed"]: assert v["patch"] is not None,(cfg,rows,mk)
            now={**cfg,**(v["patch"] or {})}
            w=P.view(now,None,offer)
            assert w["sentence"]==v["sentence"],(cfg,rows,mk,v["sentence"],w["sentence"])
            assert not w["changed"]
            assert float((days_of(v) or {}).get("value",0))==float((days_of(w) or {}).get("value",0)),(cfg,rows,mk)
            f=lambda q:[(x["id"],x["on"],float(x["value"]),x["source"]) for g in q["groups"] for x in g["rows"] if x["on"]]
            assert f(v)==f(w),(cfg,rows,mk,f(v),f(w))
            cfg=now; saved+=1
    print(n,saved)
