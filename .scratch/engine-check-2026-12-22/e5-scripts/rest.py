"""Three loose ends by hand: break-even price of a business line, grid extension distance, an ENTSO-E day."""
import pickle,inspect
exec(open("/tmp/e5/bc.py").read().split("b=B.build")[0])
from services.finance import grid_extension_breakeven as G
be=B.break_even(ic,mk(L),{},"sale",pack); print("break-even",be)
L2=[dict(x,price=x["price"]*be["price_scale"]) if x["name"]=="sale" else x for x in L] if be["price_scale"] else L
r=run_case(B.build_business_case(ic,mk(L2)).case,pack); c=r.cash["project_post_tax"]; print("NPV at that price, summed here",sum(float(v)/(1+F.wacc_nominal)**i for i,v in enumerate(c)))
print(inspect.signature(G.grid_extension_break_even)); print(inspect.getdoc(G)[:1500])
