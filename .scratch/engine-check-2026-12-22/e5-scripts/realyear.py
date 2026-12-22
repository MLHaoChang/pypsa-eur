"""In whose money is the real LCOE? One constant-money price that has the same present value, by hand."""
import pickle,numpy as np
for t in("eh_ipp_hybrid","eh_datacenter","eh_microgrid"):
    o=pickle.load(open(f"/tmp/e5/out/{t}.pkl","rb")); r=o["result"]; f=o["case"].inputs; m=r.metrics; Y=np.array(r.tl.years,int); E=np.sum([e for e in r.op.energy_mwh.values()],axis=0); ke=f.cost_of_equity; d=(1+ke)**np.arange(len(Y))
    pvcost=m["lcoe_nominal_per_mwh"]*np.sum(E/d)
    res={yr:pvcost/np.sum(E*(1+f.inflation)**(Y-yr)/d) for yr in(int(Y[0]),o["case"].base_year)}
    print(t,"close",Y[0],"base",o["case"].base_year,"currency_year",f.currency_year,"engine real",m["lcoe_real_per_mwh"],"by hand in money of",res,"nominal",m["lcoe_nominal_per_mwh"],"LCOS real",m.get("lcos_real_per_mwh"),m.get("lcos_nominal_per_mwh"))
