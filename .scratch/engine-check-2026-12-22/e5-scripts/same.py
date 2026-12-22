"""Engine result = report = workbook = chapter, for five cases; cash lines add up to the EBITDA of every year."""
import pickle,io,sys,math,numpy as np,openpyxl
from collections import defaultdict
from models.finance import InvestmentCaseReport,export_investment_case
from services.finance.export_xlsx import build_workbook
from services.reports import chapters as K
P="/tmp/e5/e5n/out/"
for t in sys.argv[1:] or ["eh_ipp_hybrid","eh_datacenter","eh_microgrid","eh_microgrid_staged","mg_start","ipp_base"]:
    o=pickle.load(open(P+t+".pkl","rb")); rep=o["report"]; r=o["result"]; body=rep.get("report",rep); bad=[]
    try: M=InvestmentCaseReport.model_validate({k:v for k,v in body.items() if k in InvestmentCaseReport.model_fields})
    except Exception as e: print(t,"model",str(e)[:300]); print(list(rep)[:40]); continue
    ex=export_investment_case(M); m=r.metrics; names={"project_post_tax_npv":"npv","project_post_tax_irr":"irr"}
    n=0
    for k,v in ex.items():
        for c in (k,{"npv":"project_post_tax_npv","irr":"project_post_tax_irr","equity_irr":"equity_post_tax_irr","equity_npv":"equity_post_tax_npv","lcoe_eur_per_mwh":"lcoe_nominal_per_mwh","lcos_eur_per_mwh":"lcos_nominal_per_mwh"}.get(k)):
            if c in m:
                n+=1
                if (m[c] is None)!=(v is None) or (v is not None and abs(v-m[c])>1e-9*max(1,abs(v))): bad.append((k,v,m[c]))
    ws=openpyxl.load_workbook(io.BytesIO(build_workbook(M))); S={a.value:b.value for a,b in ws["Summary"].iter_rows(min_row=2,max_col=2)}
    for k,v in S.items():
        if k in ex and not (v=="not_established" and ex[k] is None) and not (isinstance(v,(int,float)) and isinstance(ex[k],(int,float)) and abs(v-ex[k])<=1e-14*max(1,abs(v))*10) and v!=ex[k]: bad.append(("xlsx",k,v,ex[k]))
    y=defaultdict(float)
    for a in M.cashflow_lines: y[a.year]+=a.amount or 0
    f=dict(zip([int(x) for x in r.tl.years],r.cash["project_post_tax"])); Y={k:round(y.get(k,0)-f[k],2) for k in f if abs(y.get(k,0)-f[k])>.01}
    e=np.array(r.cash["equity_post_tax"]); cum=np.cumsum(e); pb=None; c0=o["case"].cod.year-int(r.tl.years[0])
    j=[i for i in range(len(e)) if cum[i]>=0 and i>0 and cum[i-1]<0]
    if j: pb=j[0]-1+(-cum[j[0]-1]/e[j[0]])
    print(f"{t:20s} headline figures compared {n}, differences {bad}; cash lines against project cash after tax: {Y or 'equal in every year'}; payback by hand {pb} engine {m['payback_years']} cod index {c0}")
    p=K.investment_payload(body); a=[(p['npv_at_wacc_eur'],m['project_post_tax_npv']),(p['project_irr_post_tax_pct'],None if m['project_post_tax_irr'] is None else 100*m['project_post_tax_irr']),(p['lcoe_eur_per_mwh'],m['lcoe_nominal_per_mwh']),(p['payback_years'],m['payback_years'])]; print("   chapter equal:",[x==z or (x is not None and z is not None and abs(x-z)<1e-3) for x,z in a], "tables:",[r2 for r2 in K.investment_table(p,"x").rows][:7])
