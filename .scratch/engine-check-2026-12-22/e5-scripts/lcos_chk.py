import pickle,numpy as np
o=pickle.load(open("/tmp/e5/e5n/out/eh_ipp_hybrid.pkl","rb")); n,r=o["net"],o["result"]
b=n["storage_units_t"]["p"]["bess"].values; ch,di=np.clip(-b,0,None),np.clip(b,0,None); imp=n["links_t"]["p0"]["grid_import"].values
px=n["links_t"]["ic_export_price"]["grid_export"].values; pm=n["links_t"]["ic_import_price"]["grid_import"].values+20.
g=np.minimum(imp,ch); ci=(g*pm).sum(); cs=((ch-g)*np.clip(px,0,None)).sum(); yrs=np.arange(2028,2055); op=yrs>=2030; e=1.02**(yrs-2030.); d=1.07**-np.arange(27.)
P={"power":(6897151.754419793,10),"energy":(12242443.638682906,None)}
a=[x for x in o["case"].assets if x.name=="bess"][0]; rep=np.zeros(27); term=0; pva=lambda m,q=.07:(1-(1+q)**-m)/q
for p in a.parts:
    L=p.lifetime_years; k=1; last,base=0,p.overnight_cost
    while k*L<25: y=2030+int(k*L)-1; base=p.overnight_cost*1.02**(y-2030); rep[y-2028]+=base; last=k*L; k+=1
    m=last+L-25; term+=base*pva(m)/pva(L) if m>0 else 0
cap=np.zeros(27); C=sum(p.overnight_cost for p in a.parts)*1.05; cap[0],cap[1]=.4*C,.6*C
om=op*e*(23277.887171166803+di.sum()*2); chg=op*e*(ci+cs); num=((cap+rep+om+chg)*d).sum()-term*d[-1]
print("LCOS",num/(op*di.sum()*d).sum(),"engine",r.metrics["lcos_nominal_per_mwh"]); rr=1.07/1.02-1; print("real",num/(op*di.sum()*(1+rr)**-np.arange(27.)).sum(),r.metrics["lcos_real_per_mwh"]); print("import cost, surplus cost",ci,cs)
