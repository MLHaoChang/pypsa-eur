import pickle,sys,numpy as np
o=pickle.load(open(f"/tmp/e5/out/{sys.argv[1]}.pkl","rb")); c,r=o["case"],o["result"]
for n,T in(("T",c.templates),("CF",c.counterfactual or ())):
    for l in T[0].lines: print(n,l.key,l.stream,l.source,None if l.amount is None else round(l.amount),l.esc_class,l.indexation,l.degrades_with,"my",l.money_year)
print("engine inc yr1..3",(np.array(r.cash["ebitda"])-r.op.terminal)[1:4]); print("sum site",sum(np.array(v) for v in r.op.lines.values())[1:4]); 
cf=getattr(r,"op_counterfactual",None); print("sum today",sum(np.array(v) for v in cf.lines.values())[1:4]) if cf else None
print([k for k in r.op.lines],"flags",r.flags)
