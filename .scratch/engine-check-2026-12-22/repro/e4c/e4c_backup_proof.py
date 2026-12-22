# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The backup proof (dc_backup.assess) on the shipped data centre.

A: the grid connection as it is, and split into two of half the size. When the grid is
   lost the site is the same, so the proof must be too.
B: the genset fleet one unit short of its own N+1.
C: one hour of peak outside the four hours of most energy.
Second route for each: a plain dispatch of the window with the import cut and shedding.
"""

import logging
import queue
import threading

logging.disable(logging.CRITICAL)
import eh_templates as T
from models.flex_archetypes import DataCentreLoadSpec
from services.adequacy import dc_backup as B
from services.adequacy.site_peak import import_links, named_load
from services.solver_service import SolverConfig, run_simulation

TID = "eh_datacenter"


def spec(mode, scale=1.0):
    pre = T.dc_load_preset(TID)
    return DataCentreLoadSpec.model_validate(
        {
            **pre,
            "phases": [{**p, "it_mw": p["it_mw"] * scale} for p in pre["phases"]],
            "ai_workload": {},
            "backup": {"mode": mode},
        }
    )


def split(n):
    row = n.links.loc["grid_import"].copy()
    n.add(
        "Link",
        "grid_import_2",
        **{c: row[c] for c in n.links.columns if c not in ("p_nom_opt",)},
    )
    for x in ("grid_import", "grid_import_2"):
        n.links.at[x, "p_nom"] = row.p_nom / 2
    return n


def by_dispatch(n, start, hours, out=(), cut=None):
    """Critical MWh short over the window: every critical MW from what is left on site."""
    m = n.copy()
    m.set_snapshots(n.snapshots[start : start + hours])
    m.snapshot_weightings.loc[:, :] = 1.0
    links = import_links(m) if cut is None else cut
    for l in links:
        m.links.at[l, "p_nom"] = 0.0
        m.links.at[l, "p_nom_extendable"] = False
    for g in out:
        m.generators.at[g, "p_nom"] = 0.0
    crit = B.critical_loads(T.island_config(TID))
    m.remove("Load", [l for l in m.loads.index if l not in crit])
    for l in crit:
        m.add(
            "Generator",
            f"shed {l}",
            bus=m.loads.at[l, "bus"],
            p_nom=1e3,
            marginal_cost=1e5,
        )
    m.storage_units["cyclic_state_of_charge"] = False  # full when the grid is lost
    m.storage_units["state_of_charge_initial"] = (
        m.storage_units.p_nom_opt * m.storage_units.max_hours
    )
    for t in ("generators", "links"):
        getattr(m, t)["p_nom_extendable"] = False
    m.generators["p_nom"] = [
        m.generators.at[g, "p_nom_opt"]
        if g in n.generators.index and g not in out
        else m.generators.at[g, "p_nom"]
        for g in m.generators.index
    ]
    m.storage_units["p_nom_extendable"] = False
    m.storage_units["p_nom"] = n.storage_units.p_nom_opt
    m.optimize(solver_name="highs", log_to_console=False)
    return float(
        sum(m.generators_t.p[f"shed {l}"].sum() for l in crit if l in m.loads.index)
    )


def assess(n, mode="genset"):
    out = B.assess(
        n,
        T.island_config(TID),
        spec(mode),
        years=20,
        prices=B.pack_prices(T.TEMPLATE_PACK_VERSION),
        cfg=SolverConfig(voll=500.0),
        lock=threading.Lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
    )
    return out


def show(label, n, mode="genset", **kw):
    out = assess(n, mode)
    w = out["window"]
    for leg, p in out["proofs"].items():
        print(
            f"> {label} | {leg}: {p['verdict']}, unserved {p['window_unserved_mwh']} MWh, fleet {p['genset_fleet_mw']} MW"
            f" | {p['reason']} | cuts {[r['contingency'] for r in (p['table'] or {}).get('contingencies', [])]}",
            flush=True,
        )
    return w


if __name__ == "__main__":
    n0 = T.BUILDERS[TID](load_spec=spec("genset"))
    isl = T.island_config(TID)
    gens = B.genset_units(n0, isl)
    crit = named_load(n0, B.critical_loads(isl))
    print(
        "> gensets",
        n0.generators.loc[gens, ["p_nom", "p_nom_extendable"]].to_dict("index"),
        "critical peak",
        float(crit.max()),
        "redundancy",
        isl["requirements"].get("genset_redundancy_n"),
        "links",
        import_links(n0),
        "import",
        n0.links.p_nom.to_dict(),
        "generators",
        n0.generators.p_nom.to_dict(),
        "storage",
        n0.storage_units.p_nom.to_dict(),
    )

    run_simulation(
        SolverConfig(voll=500.0),
        n0,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **k: None,
    )
    n0.model.solver_model = None
    print(
        "> solved",
        n0.is_solved,
        "gensets",
        n0.generators.loc[gens, "p_nom_opt"].round(3).to_dict(),
        "storage",
        n0.storage_units.p_nom_opt.round(3).to_dict(),
        n0.storage_units.max_hours.to_dict(),
    )

    def fleet(sizes):
        """The solved plan with these gensets (their solved size too)."""
        n = n0.copy()
        for g, mw in zip(gens, sizes):
            n.generators.loc[g, ["p_nom", "p_nom_opt"]] = mw
            if g == "genset_new":
                n.generators.loc[g, "p_nom"] = 0.0
        return n

    peak = float(crit.max())
    print("> A. gensets carry half of the critical peak")
    for lab, f in (("one connection", lambda n: n), ("two connections", split)):
        n = f(fleet([peak / 10] * 5))
        w = show(lab, n)
        print(
            f">   by dispatch, the whole grid lost: {by_dispatch(n, w['start'], w['snapshots']):.4g} MWh"
        )
    print("> A2. gensets of 30 MW")
    for lab, f in (("one connection", lambda n: n), ("two connections", split)):
        n = f(fleet([6.0] * 5))
        w = show(lab, n)
        print(
            f">   by dispatch, the whole grid lost: {by_dispatch(n, w['start'], w['snapshots']):.4g} MWh"
        )
    print("> B. five gensets of exactly the peak, N+1 asked for")
    n = fleet([peak / 5 + 1e-3] * 5)
    w = show("fleet = N", n)
    print(
        f">   by dispatch: all in {by_dispatch(n, w['start'], w['snapshots']):.4g}, largest out "
        f"{by_dispatch(n, w['start'], w['snapshots'], out=gens[:1]):.4g} MWh"
    )
    print("> B2. one large genset of the peak and none besides")
    n = fleet([peak + 0.1, 0, 0, 0, 0])
    w = show("one genset, N+1 asked", n)
    print(
        f">   by dispatch, that genset out: {by_dispatch(n, w['start'], w['snapshots'], out=gens[:1]):.4g} MWh; firm",
        B.assess.__name__
        and __import__("services.adequacy.site_peak", fromlist=["x"]).firm_genset_mw(
            n, isl
        ),
    )
    print("> D. the battery proof: energy at which it stops passing")
    for scale in (0.6, 1.0):
        sp = spec("bess", scale)
        n = (
            n0.copy()
            if scale == 1.0
            else T.BUILDERS[TID](load_spec=spec("genset", scale))
        )
        crit = named_load(n, B.critical_loads(isl))
        sz = B.size_bess(
            crit,
            firm_genset_mw=0.0,
            backup=sp.backup,
            redundancy=sp.redundancy,
            years=20,
        )
        w = B.network_window(n, crit, sp.backup.autonomy_h)
        k = slice(w["start"], w["start"] + w["snapshots"])
        L = n.get_switchable_as_dense("Load", "p_set")
        pv = n.generators_t.p_max_pu["rooftop_pv"] * 4.0
        need = float((L.it_load / 0.99 + L.cooling - pv).iloc[k].sum())
        have = sz["strings_n"] * sz["e_usable_mwh_per_string"] * sz["eta_dispatch"]
        room = 39.8 + pv - L.it_load / 0.99 - L.cooling - L.offices
        room = room.drop(room.index[k])
        print(
            f">   load x{scale}: strings",
            sz["strings_n"],
            "of",
            sz["strings"],
            "deliver",
            have,
            "MWh, needed by hand",
            need,
            "| import left in the other hours of the week",
            float(room.clip(lower=0).sum()),
            "MWh, short there",
            float((-room).clip(lower=0).sum()),
        )
        for f in (1.0, need / have * 1.01, need / have * 0.99):
            r = B._proof(
                n,
                isl,
                sz,
                sp.backup,
                w,
                cfg=SolverConfig(voll=500.0),
                lock=threading.Lock(),
                stop_event=threading.Event(),
                log_queue=queue.SimpleQueue(),
                energy_scale=f,
            )
            print(
                f">   energy x{f:.4f}: {r['verdict']} {r['window_unserved_mwh']} outside {r['on_grid_unserved_mwh']}"
            )
    crit = named_load(n0, B.critical_loads(isl))
    print("> E. the shipped plan as solved")
    for mode in ("bess", "hybrid"):
        show(mode, n0.copy(), mode)
    print("> C. window of most energy against the hour of the peak")
    n = fleet([0] * 5)
    c = named_load(n, B.critical_loads(isl))
    w = B.network_window(n, c, 4.0)
    a, i = c[w["start"] : w["start"] + 4], int(c.argmax())
    print(
        ">   window", w, "its peak", float(a.max()), "critical peak", peak, "at hour", i
    )
