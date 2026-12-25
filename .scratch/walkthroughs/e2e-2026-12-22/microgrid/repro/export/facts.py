# ruff: noqa  (audit repro script, run by hand)
import pypsa

n = pypsa.Network("out/eh_microgrid_staged.nc")
w = n.snapshot_weightings.generators
y = n.generators.at["pv_new_2030", "build_year"]
s = (
    n.generators_t.p_max_pu["pv_new_2030"] * n.generators.at["pv_new_2030", "p_nom_opt"]
    - n.generators_t.p["pv_new_2030"]
).mul(w, axis=0).loc[2027].sum() * 3
print(
    "build_year",
    y,
    "dispatch 2027",
    n.generators_t.p["pv_new_2030"].loc[2027].sum(),
    "phantom curtailed MWh 2027",
    s,
)
c = (
    (
        n.generators_t.p_max_pu
        * n.generators.p_nom_opt.reindex(n.generators_t.p_max_pu.columns)
        - n.generators_t.p[n.generators_t.p_max_pu.columns]
    )
    .clip(lower=0)
    .mul(w, axis=0)
)
yrs = n.investment_period_weightings.years
tot = real = 0
for per in yrs.index:
    v = c.loc[per].sum() * yrs[per]
    tot += v.sum()
    real += v[n.generators.build_year.reindex(v.index) <= per].sum()
print("horizon curtailment shown", tot, "of built plants", real)
