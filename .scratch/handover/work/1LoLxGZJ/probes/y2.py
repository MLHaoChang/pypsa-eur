import warnings,logging,queue,threading,math; warnings.filterwarnings("ignore"); logging.disable(50)
import inspect
from services.solver import margin_batteries as mb
src=inspect.getsource(mb._planned); print("Q",src[:200].replace("\n"," "))
import pandas as pd,pypsa
n=pypsa.Network(); n.set_snapshots(pd.MultiIndex.from_product([[2030,2040,2060],pd.date_range("2030",periods=2,freq="h")])); n.investment_periods=[2030,2040,2060]
n.add("Carrier",["battery","AC"]); n.add("Bus",["a","b"],carrier="AC")
n.add("Link","feed",bus0="a",bus1="b",p_nom=0.,p_nom_extendable=True,overnight_cost=100.,build_year=2030)
from services.period_utils import active_assets,assumed_life
print("Q life",assumed_life(n),"active_assets",{p:bool(active_assets(n,"Link",p)["feed"]) for p in (2030,2040,2060)})
real=mb._limits; mb._limits=lambda n,c:{"feed":{2030:{"p_nom_max":50.}}}
r=mb._planned(n,"Link","links",{}); print("Q planned",{p:bool(v["feed"]) for p,v in r[1].items()})
