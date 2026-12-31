src=open(__import__("sys").argv[1]).read().split("for k,cap,smin,kw in")[0]; exec(src)
import linopy
from services.solver import run_deadline as RD, real_starts as RS, built_rings as BR
now=[0.]; RD._now=lambda: now[0]
plain=linopy.Model.solve; lim=[]
def solve(m,*a,**k):
    r=plain(m,*a,**k)
    if k.get("time_limit") and RS.whole_variables(m):
        now[0]+=float(k["time_limit"]); lim.append((round(now[0]/3600,2),k["time_limit"])); r=(r[0],"time_limit") if r[1]=="optimal" else r
    return r
linopy.Model.solve=solve
n=net("ring",20.); n.add("Bus","d",v_nom=110.,carrier="AC"); n.add("Load","dl",bus="d",p_set=5.,carrier="AC")
for i,(a,b) in enumerate((("a","d"),("d","el"),("c","d"))): n.add("Line",f"n{i}",bus0=a,bus1=b,x=10.+3*i,s_nom=2.,s_nom_extendable=True,s_nom_max=50.,capital_cost=20.)
n.add("Generator","lost",bus="nh3",p_nom=1e3,marginal_cost=2000.,carrier="NH3")
try:
    n,s,_,L=_run(n); print("Q",s,"solves with whole numbers",len(lim),"clock at the end, h",round(now[0]/3600,1),"limits",sorted(set(x[1] for x in lim)))
    print("Q",[l for l in L if "Impedance" in l or "rings" in l][-3:])
except Exception as e: print("Q EXC",repr(e)[:300],len(lim),now[0]/3600)
