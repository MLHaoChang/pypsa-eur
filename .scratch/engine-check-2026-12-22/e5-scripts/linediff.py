import pickle,sys,re,numpy as np
o=pickle.load(open(f"/tmp/e5/out/{sys.argv[1]}.pkl","rb")); c,r=o["case"],o["result"]; f=c.inputs; Y=[int(y) for y in r.tl.years]
print(f.escalation,f.degradation_by_asset,f.price_basis); 
print({(l.stream,l.esc_class,l.source,l.indexation) for T in (c.templates,c.counterfactual or ()) for t in T for l in t.lines})
src=open("/tmp/e5/rebuild_any.py").read()
for name,T,ops in(("site",c.templates,r.op),("today",c.counterfactual,getattr(r,"op_counterfactual",None))):
    if not T or ops is None: continue
    for k,v in ops.lines.items():
        h=np.zeros(len(Y))
        for i,y in enumerate(Y):
            if y<c.cod.year: continue
            t=[t for t in sorted(T,key=lambda t:t.first_year) if t.first_year<=y]; t=t[-1] if t else T[0]
            for l in t.lines:
                if l.key!=k: continue
                if l.esc_class=="contract": e=l.indexation or 0
                else: e=f.escalation.get(l.esc_class,0)
                a=l.degrades_with; cod=(c.asset_cod.get(a) or c.cod).year if a else 0; d=f.degradation_by_asset.get(a,0) if a else 0; n=y-cod+1
                fac=(1-d)**(n-1) if not isinstance(d,list) and n>=1 else (0 if n<1 else d)
                h[i]+=l.amount*(1+e)**(y-(l.money_year or t.money_year or c.base_year))*fac
        if v is not None and abs(np.array(v)-h).max()>1: print(name,k,"engine",np.round(v[-3:]),"mine",np.round(h[-3:]),"first diff",Y[int(np.argmax(abs(np.array(v)-h)>1))])
