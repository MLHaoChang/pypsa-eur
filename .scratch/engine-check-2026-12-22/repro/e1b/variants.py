# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The changed inputs of the exchange check: name -> (template, the PATCH for dump_case.py). `python variants.py <name>` prints
the template and the patch on two lines (one-line Python)."""
import sys

PPA = dict(type="ppa", id="p1", kind="pay_as_produced", price=40.0, indexation_pct_per_year=2.0, base_year=2025, tenor_years=15,
           seller="market", buyer="site", asset_ids=["wind_farm"], changes_dispatch=True)
DEMAND = dict(id="peak", kind="demand", unit="per_kw_month", measured_on="peak_import", direction="cost", settlement="h",
              periods=[dict(name="all", rate=0.05)])
CURVE = dict(committable=True, start_up_cost=500.0, fuel_curve_no_load=0.5, fuel_curve_slope=2.4, fuel_price=80.0,
             om_cost_per_run_hour=20.0, p_min_pu=0.3)
TWO_LINES = ("n.add('Bus', ['far', 'near'], v_nom=110.0, carrier='AC', x=10.0, y=50.0); "
             "n.add('Line', ['line_a', 'line_b'], bus0='far', bus1='near', x=[10.0, 20.0], r=0.01, s_nom=10.0, carrier='AC'); "
             "n.add('Generator', 'cheap', bus='far', carrier='diesel', p_nom=100.0, marginal_cost=10.0); "
             "n.add('Generator', 'dear', bus='near', carrier='diesel', p_nom=100.0, marginal_cost=100.0); "
             "n.add('Load', 'town', bus='near', carrier='AC', p_set=14.0)")
RESERVE = ("import pandas as pd; from models import reserve_products as RP; from models.commercial import PriceSeriesRef; "
           "from services.commercial import settlement_inputs as SI; "
           "ref = PriceSeriesRef(id='typed', version=1, hash='0' * 64, source='typed'); "
           "p = RP.ReserveProduct(id='up1', kind='secondary', direction='up', sustain_h=1.0, capacity_price=ref, storages=[]); "
           "cfg.commercial['reserve_no_backup_storages'] = ['bess']; cfg.commercial['reserve_products'] = [p.model_dump(mode='json')]; "
           "SI.write_reference_series(n, {RP.price_column('up1'): (pd.Series([5.0 + (i % 24) for i in range(len(n.snapshots))], index=n.snapshots), ref)}, frame=RP.PRICE_FRAME)")
# The same case with a yes/no variable per hour: the battery charges or discharges, never both.
ONE_WAY = ("\nimport services.solver_service as S\nreal = S._wrap_with_reserve_products\n"
           "def wrapped(net, extra, config, **kw):\n    fn = real(net, extra, config, **kw)\n"
           "    def rows(net2, sns):\n        fn(net2, sns)\n        m = net2.model\n"
           "        d, c = m['StorageUnit-p_dispatch'].sel(name='bess'), m['StorageUnit-p_store'].sel(name='bess')\n"
           "        u = m.add_variables(binary=True, coords=[sns], name='one_way')\n"
           "        m.add_constraints(d - 50 * u <= 0, name='one_way_out')\n        m.add_constraints(c + 50 * u <= 50, name='one_way_in')\n"
           "    return rows\nS._wrap_with_reserve_products = wrapped\n")
V = {
    "scaled_loads": ("eh_microgrid_staged", "cfg.load_scalers = {'2027': 1.0, '2030': 1.2, '2035': 1.5}"),
    "fuelcell_sunk": ("eh_h2_hub", "n.links.loc['fuel_cell',['overnight_cost','p_nom_extendable']] = [0.0, False]"),
    "co2_cap": ("eh_microgrid", "cfg.co2_limit_t_per_yr = 2850.0"),
    "ren_share": ("eh_microgrid", "cfg.min_renewable_fraction = 0.82"),
    "reserve": ("eh_ipp_hybrid", RESERVE),
    "reserve_one_way": ("eh_ipp_hybrid", RESERVE + ONE_WAY),
    "h2_as_shipped": ("eh_h2_hub", "pass"),
    "cfe": ("eh_h2_hub", "cfg.min_cfe_share = 0.97"),
    "n1_off": ("eh_microgrid", TWO_LINES),
    "n1_on": ("eh_microgrid", TWO_LINES + "; cfg.sclopf = True; cfg.sclopf_include_all_lines = True"),
    "scuc": ("eh_microgrid", "n.generators.loc[['diesel_1', 'diesel_2', 'diesel_3'], 'committable'] = True; cfg.scuc = True"),
    "co2_lp": ("eh_microgrid", "cfg.co2_price = 100.0"),
    "co2_off": ("eh_microgrid", "pass"),
    "curve": ("eh_microgrid", "g = n.generators; " + "; ".join(f"g[{k!r}] = g[{k!r}] if {k!r} in g else float('nan')" for k in CURVE if k.startswith(("fuel", "om")))
              + "; " + "; ".join(f"g.loc['diesel_1', {k!r}] = {v!r}" for k, v in CURVE.items())),
    "ppa_dispatch": ("eh_h2_hub", f"cfg.commercial['contracts'] = [{PPA!r}]"),
    "ppa_floorcap": ("eh_ipp_hybrid", "c = cfg.commercial['contracts'][0]; c.update(settlement='physical', pricing='market_plus_premium', "
                     "premium_eur_per_mwh=5.0, floor=40.0, cap=80.0, suspend_on_negative_price=None, volume_cap_mwh_per_year=60000.0)"),
    "ppa_baseload": ("eh_ipp_hybrid", "c = cfg.commercial['contracts'][0]; c.update(settlement='physical', kind='baseload', baseload_mw=20.0, "
                     "share=1.0, suspend_on_negative_price=None, indexation_pct_per_year=2.0, base_year=2028)"),
    "demand": ("eh_ipp_hybrid", f"cfg.commercial['import_tariff']['items'].append({DEMAND!r})"),
    "connection": ("eh_h2_hub", "cfg.commercial['connection'] = dict(kind='firm', import_cap_mw=30.0, available_from='2020-01-01', "
                   "capacity_fee=dict(id='fee', kind='capacity', unit='per_kw_year', measured_on='peak_import', direction='cost', settlement='h', "
                   "periods=[dict(name='all', rate=50.0)]))"),
    "shed": ("eh_h2_hub", "n.links.loc['grid_import','p_nom'] = 5.0; n.links.loc['fuel_cell','p_nom_max'] = 10.0; n.generators.loc[['wind_new','solar_new'],'p_nom_max'] = 1.0; "
             "n.storage_units.loc['bess_new','p_nom_max'] = 1.0"),
}
if __name__ == "__main__":
    print("\n".join(V[sys.argv[1]]))
