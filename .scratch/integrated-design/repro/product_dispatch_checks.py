# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# fmt: off
# usage: product_dispatch_checks.py mc | runin <template> <period> lp|uc 8760 | ends good|bad lp|uc <draws> | meas <template> <period> <window> <draws> [good|bad] | hand | big <template> <period> <draws> [window] | hyb <draws>
import os, sys; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from product_dispatch import *
from multiprocessing import Pool
def work(a):
    tid,per,kw,rk,draws,b=a; n=pypsa.Network(NETS+tid+".nc"); s=Site(n,per,**kw); H=8760+720+rk.pop("runin",0); ri=H-9480
    t=time.time(); out=[s.run(p,H,score=(ri,ri+8760),**rk) for p in s.paths(H,1,b,draws)]
    return out,time.time()-t,dict(s.stat),{k:v[:2] for k,v in s.fail.items()}
def many(tid,per=None,kw={},rk={},draws=5,procs=4):
    with Pool(procs) as p: r=p.map(work,[(tid,per,kw,dict(rk),draws,b) for b in range(procs)])
    res=[x for y in r for x in y[0]]; tm=sum(y[1] for y in r)/len(res); st=collections.Counter()
    for y in r: st.update(y[2])
    return res,tm,dict(st),r[0][3]
def show(tag,res,tm,st,f=None):
    print("##",tag,f"n={len(res)} {tm:.2f} core-s/draw",st,flush=True)
    for x in res[0]:
        for k in ("share","share_no_makeup"):
            v=np.array([r[x][k] for r in res])*100; print("  ",x,k,f"{v.mean():.3f} ±{1.96*v.std(ddof=1)/len(v)**.5:.3f} worst {v.min():.2f}",f"missed {np.mean([r[x]['missed'] for r in res]):.1f} short h {np.mean([r[x]['hours'] for r in res]):.1f}" if k!="share" else "")
if __name__=="__main__":
    what=sys.argv[1]
    if what=="mc":                                   # electricity only: same draws, same short hours as mc.py
        from services.adequacy.copt import CoptUnit
        H=168*4; rng=np.random.default_rng(3)
        for stores in (0,1,2):
            n=pypsa.Network(); n.set_snapshots(range(H)); n.add("Bus","b",carrier="AC")
            load=np.round(70+25*np.sin(np.arange(H)/24*2*np.pi)+rng.normal(0,5,H),3); n.add("Load","l",bus="b",p_set=pd.Series(load,n.snapshots))
            U=[("g1",50,.06,20),("g2",40,.05,30),("g3",30,.08,12)]
            for g,p,q,r in U: n.add("Generator",g,bus="b",p_nom=p,outage_rate_value=q,outage_rate_basis="FOR",mttr_hours=r)
            for k in range(stores): n.add("StorageUnit",f"s{k}",bus="b",p_nom=15+10*k,max_hours=4-2*k,efficiency_store=.95,efficiency_dispatch=.9,outage_rate_value=0.0,outage_rate_basis="FOR",mttr_hours=1.)
            s=Site(n); units=tuple(CoptUnit(name=g,capacity_mw=p,q=q,basis="FOR",mttr_hours=r,source="asset") for g,p,q,r in U)
            inp=mc.MCInputs(units=units,residual=load,weights=np.ones(H),periods=(("A",0,H),),nyears=1.,storage=tuple(mc.StorageSpec(f"s{k}",15+10*k,(15+10*k)*(4-2*k),.95,.9) for k in range(stores)))
            D=12; lole,eue=mc.simulate(inp,draws=D,seed=5); up=mc.sample_unit_states(units,H,D,5)
            got=[s.run({u[0]:~up[i,d] for i,u in enumerate(U)},H)["b"] for d in range(D)]
            h=np.array([g["hours"] for g in got]); e=np.array([g["missed"] for g in got])
            print("stores",stores,"mc h",lole.astype(int).tolist(),"lp h",h.tolist(),"max |EUE diff|",np.abs(e-eue).max(),"of",eue.max(),flush=True)
    if what=="runin":                                # start full against start empty, same outages: when do they meet for good?
        tid,per,uc=sys.argv[2],eval(sys.argv[3]),sys.argv[4]=="uc"; n=pypsa.Network(NETS+tid+".nc"); s=Site(n,per,uc=uc); H=int(sys.argv[5]); 
        for p in s.paths(H,1,0,2):
            a,b={},{}; s.run(p,H,W=24,start=1.,trace=a); s.run(p,H,W=24,start=0.,trace=b)
            gap=np.abs(a["lev"]-b["lev"]).max(1); far=np.flatnonzero(gap>1e-3); print("runin",tid,"levels meet for good after h",far.max()+1 if len(far) else 0,"of",H,"end levels",a["lev"][-1].round(1),"nom",[round(g.nom,1) for g in s.lev],flush=True)
    if what=="ends":
        end=sys.argv[2]; uc=sys.argv[3]=="uc"; k=int(sys.argv[4])
        F=dict(el=((7.3,48),(2,1460)),hb=((2.69,16),(2.69,53.5)),st=((7.4,14),(1.7,1008)))
        e=lambda x:(lambda f,h:(f*h/8760,h))(*F[x][end=="bad"])
        ends={**{f"electrolyser{x}":e("el") for x in("","_new_2027","_new_2030","_new_2035")},"haber_bosch":e("hb"),"h2_storage":e("st")}
        show(f"ammonia 2035 {end} uc={uc}",*many("eh_ammonia_staged",2035,dict(uc=uc,ends=ends),dict(W=24),draws=k,procs=1))
    if what=="meas":
        tid,per,W,k=sys.argv[2],eval(sys.argv[3]),int(sys.argv[4]),int(sys.argv[5])
        ends={}
        if "conc" in tid:
            hi=dict(crusher=(11,205),mill_1=(28.5,22.6),mill_2=(28.5,22.6),mill_3=(28.5,22.6),flotation=(19.5,14.9),flotation_2035=(19.5,14.9),coarse_ore_stockpile=(127.5,3.3))
            lo=dict(crusher=(9.7,7.9),mill_1=(14,2.4),mill_2=(14,2.4),mill_3=(14,2.4),flotation=(5.4,6.3),flotation_2035=(5.4,6.3),coarse_ore_stockpile=(12,1.1))
            ends={i:(f*h/8760,h) for i,(f,h) in (hi if sys.argv[6]=="bad" else lo).items()}
        show(" ".join(sys.argv[2:]),*many(tid,per,dict(ends=ends),dict(W=W),draws=k,procs=1))
    if what=="hand":
        from services.adequacy.process_loss import outage_loss
        def one(store=200.,tier="process_flexible",down=0,uc=False,cap=60.):
            n=pypsa.Network(); n.set_snapshots(range(2400)); n.add("Carrier","H2")
            n.add("Bus","e",carrier="AC"); n.add("Bus","h",carrier="H2",unit="MWh",mwh_per_t=33.33)
            n.add("Generator","g",bus="e",p_nom=100.); n.add("Load","l",bus="h",p_set=25.)
            n.add("Link","el",bus0="e",bus1="h",p_nom=cap,efficiency=.68,eh_process=True,criticality_tier=tier,committable=uc,p_min_pu=.2 if uc else 0.,min_down_time=down,min_up_time=0,outage_rate_value=.04,outage_rate_basis="FOR",mttr_hours=48.)
            n.add("Store","s",bus="h",e_nom=store)
            n.stores_t.e=pd.DataFrame({"s":store},index=n.snapshots); n.links_t.p1=pd.DataFrame({"el":-25.},index=n.snapshots); n.links_t.p0=pd.DataFrame({"el":25/.68},index=n.snapshots); n.loads_t.p=pd.DataFrame({"l":25.},index=n.snapshots)
            return n
        def dn(H,a,z): d=np.zeros(H,bool); d[a:z]=True; return d
        print("one electrolyser (40.8 of 25 MWh/h), store 200 MWh, out 24 h: by hand 24*25-200 = 400 MWh")
        for tag,kw in (("flexible",{}),("restart 8 h, by hand 600",dict(tier="process_critical",down=8,uc=True)),("no store, by hand 600",dict(store=1e-3)),("store larger than the outage, by hand 0",dict(store=2000.))):
            n=one(**kw); s=Site(n); r=s.run({"el":dn(2400,100,124)},2400,W=48)["h"]; pl=outage_loss(n,None,100,24,units=["el"])["products"][0]["undelivered_t"]*33.33
            print(" ",tag,"| dispatch missed",round(r["missed"],3),"made up",round(r["late"],3),"lost",round(r["lost"],3),"| process_loss",round(pl,3))
        # day 29 / day 31: spare only 15.8 MWh/h exists; block it with a second outage pattern: capacity exactly the contract, spare opens at a chosen hour
        for days in (29,31):
            n=one(store=1e-3); pm=np.full(2400,25/.68/60.); pm[110+24*days-10:]=1.; n.links_t.p_max_pu=pd.DataFrame({"el":pm},index=n.snapshots)
            s=Site(n); s.C=2400; r=s.run({"el":dn(2400,100,101)},2400,W=48)["h"]; print("  missed in hour 100, spare opens",days,"days later: made up",round(r["late"],3),"lost",round(r["lost"],3))
        # spare capacity never exceeded; no loss while the store could serve
        n=pypsa.Network(NETS+"eh_h2_hub.nc"); s=Site(n); H=8760; bad=0; ex=0
        for p in s.paths(H,1,0,4):
            tr={}; s.run(p,H,trace=tr); before=np.vstack([[g.nom for g in s.lev],tr["lev"][:-1]]); k=[g.name for g in s.lev].index("h2_storage"); bad+=((tr["h2"]>1e-6)&(tr["lev"][:,k]>1e-3)).sum(); ex+=(tr["x"][:,s.mk["h2"][0]]>60*.68-25+1e-6).sum()
        print("h2 hub, 4 years: hours with a loss while the store still holds product:",bad,"; hours with more make-up than spare electrolyser capacity:",ex)
        # pure function of its inputs: order of draws does not matter
        P=s.paths(H,1,0,4); a=[s.run(p,H)["h2"]["missed"] for p in P]; s2=Site(n); b=[s2.run(p,H)["h2"]["missed"] for p in P[::-1]][::-1]; print("same with the draws in reverse order:",a==b)
    if sys.argv[1]=="big":
        tid,per,k=sys.argv[2],eval(sys.argv[3]),int(sys.argv[4]); t=time.time(); r=many(tid,per,{},dict(W=int(sys.argv[5]) if len(sys.argv)>5 else 48),draws=k,procs=4); show(f"{tid} {per} wall {time.time()-t:.0f}s",*r)
    if sys.argv[1]=="hyb":
        n=pypsa.Network(NETS+"eh_ipp_hybrid.nc"); n.add("Carrier","export"); n.add("Bus","market",carrier="export"); n.links.loc["grid_export","bus1"]="market"; n.add("Load","x",bus="market",p_set=70.)
        print("built",n.generators.p_nom_opt.round(1).to_dict(),n.storage_units.p_nom_opt.round(1).to_dict())
        s=Site(n,makeup=False); a,b=s.fail.pop("grid_import"),s.fail.pop("grid_export"); s.fail["grid connection"]=(a[0],a[1],a[2]+b[2])
        ref=s.run({},8760)["market"]; dref=ref["contract"]-ref["missed"]; t=time.time(); sh=[]
        for p in s.paths(8760,1,0,int(sys.argv[2])): 
            r=s.run(p,8760)["market"]; sh.append((r["contract"]-r["missed"])/dref*100)
        print(f"hybrid export: failure-free {dref:.0f} MWh/yr, share {np.mean(sh):.3f} ±{1.96*np.std(sh,ddof=1)/len(sh)**.5:.3f}, {(time.time()-t)/len(sh):.2f} core-s/draw, only the connection fails",dict(s.stat))
