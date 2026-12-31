"""i4.py from to [eq]: random islanded sites with fixed sizes: the check against an own LP (exact balances, KVL, per lost unit), 1 h outage windows"""
import sys,warnings; warnings.filterwarnings("ignore")
import tests.conftest,collections,itertools,numpy as np,pandas as pd,pypsa
from scipy.optimize import linprog
from tests.test_island_site import _with,_island,_genset,_a,CRIT,_BESS
from services.adequacy import island_survival
from services.solver import island_site
if len(sys.argv)>3:
    import services.solver.island as I
    src=I._row
    def row(m,lhs,rhs,name,coord,*a,**k):
        r=src(m,lhs,rhs,name,coord,*a,**k)
        if name.startswith("Site-balance-") and r: 
            c=m.constraints[name]; c.sign="="
        return r
    I._row=row
C=collections.Counter()
for s in range(int(sys.argv[1]),int(sys.argv[2])):
    r=np.random.default_rng(s); T=6; B=list("ABCDE")[:int(r.integers(3,6))]; k=int(r.integers(0,2)); D=2
    n=pypsa.Network(); n.set_snapshots(pd.date_range("2030-01-01",periods=T,freq="h")); units={}
    for b in B: n.add("Bus",b,v_nom=20.)
    n.add("Bus","grid")
    for b in B: n.add("Link","pcc"+b,bus0="grid",bus1=b,p_nom=1e3); 
    n.links["eh_role"]="grid_import"; n.add("Generator","g0",bus="grid",p_nom=1e4,marginal_cost=1.)
    L={}
    for b in r.choice(B,int(r.integers(1,3)),replace=False): n.add("Load","l"+b,bus=b,p_set=pd.Series(r.uniform(2,12,T),index=n.snapshots)); units["l"+b]=dict(CRIT); L[b]=n.loads_t.p_set["l"+b].to_numpy()
    G={}
    for i in range(int(r.integers(2,4))): b=str(r.choice(B)); n.add("Generator",f"g{i+1}",bus=b,p_nom=float(np.round(r.uniform(3,15),1)),marginal_cost=1e3); units[f"g{i+1}"]=_genset(); G[f"g{i+1}"]=(b,n.generators.p_nom[f"g{i+1}"])
    W={}
    st=[]
    for i in range(int(r.integers(1,3))):
        b=str(r.choice(B)); x=f"s{i}"; n.add("StorageUnit",x,bus=b,p_nom=float(np.round(r.uniform(1,10),1)),max_hours=float(r.choice([1.,2.,8.])),cyclic_state_of_charge=True); units[x]=dict(_BESS); st.append(x); W[x]=(b,n.storage_units.p_nom[x],n.storage_units.max_hours[x])
    E=[]; pairs=list(itertools.combinations(B,2)); r.shuffle(pairs)
    for i,(a,b) in enumerate(pairs[:int(r.integers(len(B)-1,len(B)+2))]):
        a,b=str(a),str(b); cap=float(np.round(r.uniform(2,14),1))
        if r.random()<.65: x=float(r.uniform(.5,2)); n.add("Line",f"e{i}",bus0=a,bus1=b,x=x,r=0.,s_nom=cap); E.append(("L",a,b,cap,x))
        else: ef=float(r.choice([1.,.9])); n.add("Link",f"k{i}",bus0=a,bus1=b,p_nom=cap,efficiency=ef); E.append(("K",a,b,cap,ef))
    n.links["eh_role"]=n.links.eh_role.where(n.links.index.str.startswith("pcc"),"")
    isl=_island(units=units,k=k if len(G)>k else 0,sustained_h=float(D),rt=st); k=k if len(G)>k else 0
    # own: outage starts at t, lasts D; storages full before (cyclic, grid fills); each lost unit separately; window hours linked by energy
    def feasible(lost):
        for t0 in range(T):
            hrs=[(t0+j)%T for j in range(D)]; nv=0; idx={}
            def v(key):
                idx.setdefault(key,len(idx)); return idx[key]
            for h in range(D):
                for g in G: v(("g",g,h))
                for x in W: v(("s",x,h))
                for i,e in enumerate(E): v(("f",i,h))
                for b in B: v(("th",b,h))
            N=len(idx); A=[];y=[];AU=[];yu=[];bd=[None]*N
            for (kd,a,h),j in idx.items():
                bd[j]=(0,0 if a==lost else G[a][1]) if kd=="g" else (0,W[a][1]) if kd=="s" else (None,None) if kd=="th" else ((-E[a][3],E[a][3]) if E[a][0]=="L" else (0,E[a][3]))
            for h,hr in enumerate(hrs):
                for b in B:
                    row=np.zeros(N)
                    for g in G:
                        if G[g][0]==b: row[idx["g",g,h]]=1
                    for x in W:
                        if W[x][0]==b: row[idx["s",x,h]]=1
                    for i,(kk,a,c,cap,q) in enumerate(E):
                        if a==b: row[idx["f",i,h]]-=1
                        if c==b: row[idx["f",i,h]]+=q if kk=="K" else 1
                    A.append(row); y.append(L[b][hr] if b in L else 0.)
                for i,(kk,a,c,cap,q) in enumerate(E):
                    if kk=="L": row=np.zeros(N); row[idx["f",i,h]]=q; row[idx["th",a,h]]-=1; row[idx["th",c,h]]+=1; A.append(row); y.append(0.)
            for x in W:
                row=np.zeros(N)
                for h in range(D): row[idx["s",x,h]]=1
                AU.append(row); yu.append(W[x][1]*W[x][2])
            z=linprog(np.zeros(N),A_ub=np.array(AU) if AU else None,b_ub=yu or None,A_eq=np.array(A),b_eq=y,bounds=bd)
            if z.status!=0: return False
        return True
    mine=all(feasible(g) for g in (G if k else [None]))
    n.add("StorageUnit","gfm",bus=B[0],p_nom=1000.,max_hours=10.,cyclic_state_of_charge=True); units["gfm"]=dict(_BESS)
    isl=_island(units=units,k=k,sustained_h=float(D),rt=st)
    z0=n.optimize(solver_name="highs"); assert z0[0]=="ok",z0
    n.storage_units["p_nom_opt"]=n.storage_units.p_nom; n.generators["p_nom_opt"]=n.generators.p_nom; n.links["p_nom_opt"]=n.links.p_nom; n.lines["s_nom_opt"]=n.lines.s_nom
    try: out=island_survival.survival(n,isl); st_=out["state"]
    except Exception as e: st_=type(e).__name__+str(e)[:150]; out={}
    key=(mine,st_); C[key]+=1
    if (st_=="survives")!=mine: print("Q",s,"own",mine,"app",st_,str(out.get("reason"))[:160],"k",k,"G",G,"W",W,"E",[(e[0],e[1],e[2],e[3],round(e[4],2)) for e in E],"L",{b:float(max(v)) .__round__(1) for b,v in L.items()},flush=True)
print("Q done",dict(C))
