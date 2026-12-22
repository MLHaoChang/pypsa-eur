import pypsa
import warnings

warnings.filterwarnings("ignore")
import pandas as pd

pd.set_option("display.width", 220, "display.max_columns", 60)
n = pypsa.Network("/tmp/claude-0/s/235147101268/scratchpad/rev-b/ipp.nc")
c = [
    "carrier",
    "bus",
    "p_nom",
    "p_nom_opt",
    "p_nom_extendable",
    "capital_cost",
    "marginal_cost",
    "lifetime",
]
print(
    n.generators[
        c
        + [
            x
            for x in ("overnight_cost", "discount_rate", "fom_cost")
            if x in n.generators
        ]
    ].T
)
print(n.storage_units.T.loc[lambda d: d.nunique(axis=1) > 0].to_string()[:2500])
print(n.links.T.to_string()[:3500])
print(n.loads.T)
