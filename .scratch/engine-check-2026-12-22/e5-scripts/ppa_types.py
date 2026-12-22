"""Contract types on the hybrid plant: how each line grows, and what the case is worth when the market part grows with the market."""
import pickle,sys,numpy as np
P="/tmp/e5/e5n/out/"
def cont(name,fix=None):
    o=pickle.load(open(P+name+".pkl","rb")); c,r=o["case"],o["result"]; T=c.templates[0]; L=[l for l in T.lines if l.source=="contract" or "export_price" in l.key or "ppa" in l.key]
    print("==",name,"NPV",round(r.metrics["project_post_tax_npv"]),"IRR",r.metrics["project_post_tax_irr"])
    for l in L: print("  ",l.key,l.stream,round(l.amount),"idx",l.indexation,"esc",l.esc_class,"yr1..yr10",[round(x) for x in r.op.lines[l.key][2:12:3]] if l.key in r.op.lines else None,[f for f in getattr(l,"flags",[])])
    print("  flags",[f for f in r.flags if any(w in f for w in("ppa","contract","export","single","offtake","double"))]); return o
for t in sys.argv[1:] or ["eh_ipp_hybrid","ipp_phys","ipp_mpp","ipp_base"]: cont(t)
