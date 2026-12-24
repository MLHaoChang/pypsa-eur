import warnings, logging; warnings.filterwarnings("ignore"); logging.disable(logging.CRITICAL)
from services.adequacy.metrics import electrical_columns as ec
from services.adequacy.site_peak import load_split
from services.process_products import is_product_bus
import project_templates.eh_templates as T
print(list(T.BUILDERS))
bad=0
for t in list(T.BUILDERS)+["eh_site"]:
    try:
        if t in T.BUILDERS: n=T.BUILDERS[t]()
        else:
            from project_templates.eh_site import build_eh_site; n=build_eh_site()
    except Exception as e: print("##",t,"RAISED",type(e).__name__,str(e)[:150]); continue
    ids=[str(x) for x in n.loads.index]; own=set(ec(n,ids)); buses=set(ec(n,sorted({str(b) for b in n.loads.bus}))); el=set(load_split(n)[0])
    print("##",t,"buses:",sorted(set(n.buses.carrier.astype(str))),"loads:",len(ids))
    for l in ids:
        b=str(n.loads.at[l,"bus"]); bc=n.buses.at[b,"carrier"]; oc=n.loads.at[l,"carrier"]
        a,c,d=l in own,b in buses,l in el
        prod=bool(is_product_bus(n,b))
        flag="" if a==c==d or (prod and not a and not d) else "  <<< DIFFERS"
        bad+=bool(flag)
        print(f"   {l:34} bus {bc!r:16} own {oc!r:26} hours:{a!s:5} certification:{c!s:5} peak:{d!s:5} product_bus:{prod}{flag}")
print("DIFFERS total",bad)
