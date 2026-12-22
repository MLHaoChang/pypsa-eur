"""A plant that is built, costs money every year and never runs: its cost per MWh in the comparison and the asset table."""
import pandas as pd,pypsa
n=pypsa.Network(); n.set_snapshots(pd.date_range("2030-01-01",periods=24,freq="h")); n.snapshot_weightings.loc[:,:]=365.
n.add("Bus","b"); n.add("Carrier",["gas","grid"]); n.add("Load","l",bus="b",p_set=10.)
n.add("Generator","cheap",bus="b",carrier="grid",p_nom=20,marginal_cost=50.)
n.add("Generator","standby",bus="b",carrier="gas",p_nom_extendable=True,p_nom_min=5,p_nom_max=5,capital_cost=100000.,marginal_cost=200.)
n.optimize(solver_name="highs",log_to_console=False)
from services.compare.economics import _compute_economics_summary as E
r=E(n,[],False,True,prices_from_state=False,cfg=None)
for c,x in r.by_carrier.items(): print(c,"capex MEUR",x.capex_meur.total,"GWh",x.dispatch_gwh.total,"LCOE",x.lcoe_eur_per_mwh.total)
