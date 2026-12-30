"""
Regenerate the bundled project-template networks.

Run from inside the pixi environment:

    pixi run python pypsa-gui/backend/project_templates/_build.py

Each template is written as a bare ``network.nc`` under
``project_templates/<id>/``. The GUI's ``POST /api/projects/from_template/<id>``
endpoint copies that file into a fresh project directory and loads it.

Templates are exported UNSOLVED on purpose — the user imports one, then runs
the LOPF themselves. Feasibility is verified at build time (a throwaway copy
is solved with HiGHS) so a shipped template can never be silently infeasible.
"""
from __future__ import annotations

import pathlib
import sys

import numpy as np
import pandas as pd
import pypsa

HERE = pathlib.Path(__file__).parent
# The Energy Hub templates price their candidates through the backend's
# defaults pack and solve through its energization helper, so the backend
# package must be importable; build-macos.sh puts only the repo root on
# PYTHONPATH, under which every EH template failed to build.
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

# 24-hour hourly horizon shared by both templates. A single representative day
# keeps the LOPF tiny (<1 s) while still exercising a time-varying load.
SNAPSHOTS = pd.date_range("2025-01-01", periods=24, freq="h")

# Normalised daily demand shape — двойной peak (morning + evening), trough at
# night. Multiplied onto each load's nominal MW below.
_HOURS = np.arange(24)


def _cpu_stable(x):
    """``eh_templates._cpu_stable`` (the one copy), loaded by file path like ``main`` does."""
    import importlib.util  # noqa: PLC0415

    key = "_eh_templates_for_site"
    mod = sys.modules.get(key)
    if mod is None:
        spec = importlib.util.spec_from_file_location(key, HERE / "eh_templates.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[key] = mod
        spec.loader.exec_module(mod)
    return mod._cpu_stable(x)


# Array np.exp last bit depends on the CPU's SIMD kernel; the exact fingerprint hashes
# float.hex, so round right after the call (#1881, _cpu_stable).
LOAD_SHAPE = (
    0.62
    + 0.18 * _cpu_stable(np.exp(-((_HOURS - 8) ** 2) / 6.0))    # morning peak ~08:00
    + 0.30 * _cpu_stable(np.exp(-((_HOURS - 19) ** 2) / 8.0))   # evening peak ~19:00
)


def _verify_feasible(n: pypsa.Network, label: str, solver_config: dict | None = None) -> None:
    """Solve a copy with HiGHS and assert the LOPF is feasible. A template
    whose solver settings say ``multi_investment_periods`` is solved that way
    (its MultiIndex snapshots need it)."""
    test = n.copy()
    multi = bool((solver_config or {}).get("multi_investment_periods"))
    if isinstance(test.snapshots, pd.MultiIndex):
        # PyPSA's Network.copy() drops a multi-period snapshot index's name,
        # which a storage unit's spillage variables then cannot select on.
        test.snapshots.name = "snapshot"
    # A connection energized in steps is applied the way run_simulation
    # applies it (`services.adequacy.energization`).
    from services.adequacy.energization import apply_energization, wrap_lp

    apply_energization(test)
    # A committable process unit is planned as the app does (process_uc auto): linearised, or plain on
    # the year base; the binary MILP is the operational check's job and takes minutes on the staged plan.
    from services.solver.process_uc import planning_uc_kwargs, relax_for_plan

    relax_for_plan(test, None)
    uc = planning_uc_kwargs(test, None)
    status, condition = test.optimize(solver_name="highs", multi_investment_periods=multi,
                                      extra_functionality=wrap_lp(test, None), **uc)
    if status != "ok" or condition != "optimal":
        raise SystemExit(
            f"[{label}] template is NOT feasible: status={status} condition={condition}"
        )
    print(f"[{label}] feasible — objective {test.objective:,.0f}")


def _export(n: pypsa.Network, template_id: str) -> None:
    out_dir = HERE / template_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "network.nc"
    n.export_to_netcdf(str(out_path))
    print(f"[{template_id}] wrote {out_path}  "
          f"({len(n.buses)} buses, {len(n.lines)} lines, "
          f"{len(n.generators)} generators, {len(n.snapshots)} snapshots)")


def _ohm(per_unit: float, v_nom: float) -> float:
    """An impedance in per unit on 100 MVA as PyPSA's ``Line.r`` and ``Line.x`` hold it, in ohm."""
    return per_unit * v_nom**2 / 100.0


# ── Template 1: 3-Bus Tutorial ───────────────────────────────────────────────
# Minimal AC network — a triangle of 3 buses, 1 generator, 2 loads. The
# smallest network that still has a meaningful power-flow / LOPF result.
def build_3bus() -> pypsa.Network:
    n = pypsa.Network()
    n.name = "3-Bus Tutorial"
    n.set_snapshots(SNAPSHOTS.copy())

    n.add("Carrier", "AC")
    n.add("Carrier", "gas", co2_emissions=0.20)

    # Triangle layout. x/y are schematic here (no real geography) — the GUI's
    # blank canvas uses them as a sensible starting layout.
    n.add("Bus", "Bus 0", v_nom=220.0, x=0.0, y=0.0, carrier="AC")
    n.add("Bus", "Bus 1", v_nom=220.0, x=2.0, y=0.0, carrier="AC")
    n.add("Bus", "Bus 2", v_nom=220.0, x=1.0, y=1.7, carrier="AC")

    # Single dispatchable generator at Bus 0 — large enough to serve the whole
    # network so the LOPF is always feasible.
    n.add("Generator", "Gas 0", bus="Bus 0", carrier="gas",
          p_nom=300.0, marginal_cost=20.0)

    # Two time-varying loads. Bus 1 is the bigger sink.
    n.add("Load", "Load 1", bus="Bus 1", carrier="AC")
    n.add("Load", "Load 2", bus="Bus 2", carrier="AC")
    n.loads_t.p_set = pd.DataFrame(
        {
            "Load 1": 100.0 * LOAD_SHAPE,
            "Load 2": 80.0 * LOAD_SHAPE,
        },
        index=n.snapshots,
    )

    # Triangle of identical lines. x > 0 is required for the LOPF's linearised
    # power flow; s_nom is sized so nothing binds. 0.1 p.u. is about 150 km of
    # a 220 kV line.
    for ln, (b0, b1) in {
        "Line 0-1": ("Bus 0", "Bus 1"),
        "Line 1-2": ("Bus 1", "Bus 2"),
        "Line 0-2": ("Bus 0", "Bus 2"),
    }.items():
        n.add("Line", ln, bus0=b0, bus1=b1,
              x=_ohm(0.1, 220.0), r=_ohm(0.01, 220.0), s_nom=250.0)

    return n


# ── Template 2: IEEE 14-Bus ──────────────────────────────────────────────────
# Classic IEEE 14-bus test case. Bus/branch impedances are the standard
# MATPOWER `case14` values. NOTE: in the original case14, buses 3/6/8 are
# synchronous condensers (no real-power output). For a usable LOPF template
# they are modelled here as real (higher-cost) generators so the case is a
# meaningful economic-dispatch problem rather than a single-generator trivial
# solve. Buses 1 and 2 keep their real generating units. Everything the AC power
# flow reads is the case's own, so its published operating point comes out of it
# (losses 13.39 MW).
def build_ieee14() -> pypsa.Network:
    n = pypsa.Network()
    n.name = "IEEE 14-Bus"
    n.set_snapshots(SNAPSHOTS.copy())

    n.add("Carrier", "AC")
    n.add("Carrier", "coal", co2_emissions=0.34)
    n.add("Carrier", "gas", co2_emissions=0.20)
    n.add("Carrier", "oil", co2_emissions=0.27)

    # Schematic coordinates roughly following the canonical IEEE-14 one-line
    # diagram. Not geographic.
    bus_xy = {
        1: (0.0, 0.0),  2: (2.5, 0.0),  3: (5.0, -0.5),
        4: (3.5, 2.2),  5: (1.2, 2.0),  6: (1.0, 4.2),
        7: (4.2, 3.6),  8: (6.0, 3.8),  9: (4.0, 5.2),
        10: (2.8, 6.0), 11: (1.8, 5.0), 12: (-0.4, 5.2),
        13: (0.8, 6.4), 14: (3.0, 7.2),
    }
    # The voltages that case14's machines hold.
    v_set = {1: 1.06, 2: 1.045, 3: 1.01, 6: 1.07, 8: 1.09}
    for b, (x, y) in bus_xy.items():
        n.add("Bus", f"Bus {b}", v_nom=132.0, x=x, y=y, carrier="AC",
              v_mag_pu_set=v_set.get(b, 1.0))

    # Five generators. Buses 1 & 2 are the real units; 3/6/8 stand in for the
    # condensers as mid/peaker plants. Capacities comfortably exceed the
    # ~259 MW system peak so the LOPF is always feasible; the cost spread
    # makes the dispatch non-trivial.
    gens = {
        "Coal 1": dict(bus="Bus 1",  carrier="coal", p_nom=332.0, marginal_cost=12.0),
        "Gas 2":  dict(bus="Bus 2",  carrier="gas",  p_nom=140.0, marginal_cost=28.0),
        "Gas 3":  dict(bus="Bus 3",  carrier="gas",  p_nom=100.0, marginal_cost=42.0),
        "Oil 6":  dict(bus="Bus 6",  carrier="oil",  p_nom=100.0, marginal_cost=48.0),
        "Oil 8":  dict(bus="Bus 8",  carrier="oil",  p_nom=100.0, marginal_cost=56.0),
    }
    # case14's own reactive limits (Mvar), least and most.
    mvar = {"Coal 1": (0.0, 10.0), "Gas 2": (-40.0, 50.0), "Gas 3": (0.0, 40.0), "Oil 6": (-6.0, 24.0),
            "Oil 8": (-6.0, 24.0)}
    for name, kw in gens.items():
        n.add("Generator", name, control="Slack" if name == "Coal 1" else "PV",
              q_min_mvar=mvar[name][0], q_max_mvar=mvar[name][1], **kw)

    # Standard case14 nominal loads (MW, and Mvar below). 11 load buses. The
    # reactive load follows the active load's daily shape.
    base_loads = {
        2: 21.7, 3: 94.2, 4: 47.8, 5: 7.6, 6: 11.2, 9: 29.5,
        10: 9.0, 11: 3.5, 12: 6.1, 13: 13.5, 14: 14.9,
    }
    base_mvar = {
        2: 12.7, 3: 19.0, 4: -3.9, 5: 1.6, 6: 7.5, 9: 16.6,
        10: 5.8, 11: 1.8, 12: 1.6, 13: 5.8, 14: 5.0,
    }
    load_cols, load_mvar = {}, {}
    for b, mw in base_loads.items():
        lname = f"Load {b}"
        n.add("Load", lname, bus=f"Bus {b}", carrier="AC")
        load_cols[lname] = mw * LOAD_SHAPE
        load_mvar[lname] = base_mvar[b] * LOAD_SHAPE
    n.loads_t.p_set = pd.DataFrame(load_cols, index=n.snapshots)
    n.loads_t.q_set = pd.DataFrame(load_mvar, index=n.snapshots)
    # The case's 19 Mvar capacitor (siemens at 132 kV).
    n.add("ShuntImpedance", "Capacitor 9", bus="Bus 9", b=19.0 / 132.0**2)

    # Standard case14 branch impedances (r, x in p.u. on 100 MVA base), and
    # below them the line charging and the three transformers' tap ratios.
    # s_nom is set uniformly high so no corridor binds.
    branches = [
        (1, 2,  0.01938, 0.05917), (1, 5,  0.05403, 0.22304),
        (2, 3,  0.04699, 0.19797), (2, 4,  0.05811, 0.17632),
        (2, 5,  0.05695, 0.17388), (3, 4,  0.06701, 0.17103),
        (4, 5,  0.01335, 0.04211), (4, 7,  0.0,     0.20912),
        (4, 9,  0.0,     0.55618), (5, 6,  0.0,     0.25202),
        (6, 11, 0.09498, 0.19890), (6, 12, 0.12291, 0.25581),
        (6, 13, 0.06615, 0.13027), (7, 8,  0.0,     0.17615),
        (7, 9,  0.0,     0.11001), (9, 10, 0.03181, 0.08450),
        (9, 14, 0.12711, 0.27038), (10, 11, 0.08205, 0.19207),
        (12, 13, 0.22092, 0.19988), (13, 14, 0.17093, 0.34802),
    ]
    charging = {(1, 2): 0.0528, (1, 5): 0.0492, (2, 3): 0.0438,
                (2, 4): 0.0340, (2, 5): 0.0346, (3, 4): 0.0128}
    taps = {(4, 7): 0.978, (4, 9): 0.969, (5, 6): 0.932}
    # Branches 7-8 and 7-9 have r = 0 in case14. A line
    # with exactly zero resistance trips PyPSA's consistency check ("could
    # break the linear load flow"), so floor r at a tiny epsilon — negligible
    # electrically, but keeps the template warning-free on import.
    for b0, b1, r, x in branches:
        ends = dict(bus0=f"Bus {b0}", bus1=f"Bus {b1}", s_nom=300.0)
        if (b0, b1) in taps:
            # A transformer's impedance is per unit on its own rating.
            n.add("Transformer", f"Transformer {b0}-{b1}", **ends, model="pi",
                  r=r * 3.0, x=x * 3.0, tap_ratio=taps[b0, b1])
        else:
            n.add("Line", f"Line {b0}-{b1}", **ends,
                  r=_ohm(max(r, 1e-4), 132.0), x=_ohm(x, 132.0),
                  b=charging.get((b0, b1), 0.0) / _ohm(1.0, 132.0))

    return n


# ── Template 3: Belgium Grid ─────────────────────────────────────────────────
# Unlike the two synthetic templates above, Belgium is NOT generated — it's
# PyPSA-Eur's own test-config output. The repo's test config is Belgium-only;
# `resources/test-elec/networks/base_s_5_elec_.nc` is the fully-built electricity
# network: the OpenStreetMap-derived Belgian HV grid clustered to 5 nodes, with
# generators (wind / solar / nuclear / CCGT / biomass / ...), batteries, H2
# electrolysis + fuel-cell links and real hourly demand. It solves out of the box.
#
# That .nc is a Snakemake workflow output (gitignored, not present on a fresh
# checkout). When it exists we re-export it here so the template self-identifies
# as "Belgium Grid"; when it doesn't, we leave the already-copied
# project_templates/belgium/network.nc untouched.
def build_belgium() -> pypsa.Network | None:
    repo_root = HERE.parents[2]   # project_templates → backend → pypsa-gui → repo
    src = repo_root / "resources" / "test-elec" / "networks" / "base_s_5_elec_.nc"
    if not src.exists():
        print(f"[belgium] SKIP — workflow output not found at {src}")
        print("          keeping the existing project_templates/belgium/network.nc")
        return None
    n = pypsa.Network(str(src))
    n.name = "Belgium Grid"
    return n


# ── Template 4: IEEE 39-Bus (New England) ───────────────────────────────────
# The detailed grid gridspine's planning → dynamics pipeline studies, as a
# PyPSA network built by gridspine's OWN producer — so a project made from it,
# solved in the GUI and saved, is a valid dispatch source for a study
# (increment 5, D3: the identity map needs case39 unit ids on case39 buses).
# Nine committable thermal units (a 24 h MILP, seconds), one import slack, the
# five RES sites of gridspine's ledger with their synthetic capacity factors.
_CARRIER_BY_PREFIX = {"G_": "thermal", "SLK_": "import", "W_": "wind", "S_": "solar"}


def build_ieee39() -> pypsa.Network | None:
    # Guarded like `build_belgium`'s missing workflow output: gridspine is an
    # editable install in every pixi environment (D5) but not in the frozen
    # app's pip venv, and this script must still build the other templates
    # there. `test_packaging_requirements.py` holds the guard.
    try:
        from gridspine.drivers.year_study import res_cf_for
        from gridspine.ingest.pandapower_source import load_case39_res
        from gridspine.producers.pypsa_nodal import add_ac_data, to_pypsa
    except ImportError as exc:
        print(f"[ieee39] SKIP — gridspine is not importable here ({exc})")
        return None

    net = load_case39_res()
    n = to_pypsa(net, snapshots=SNAPSHOTS.copy(), res_cf=res_cf_for(net, len(SNAPSHOTS)))
    # The dispatch alone gives the AC power flow nothing that holds the voltage.
    add_ac_data(n, net)
    n.name = "IEEE 39-Bus (New England)"
    # Carriers are cosmetic for the study (the identity map is by unit id) but
    # the GUI's asset views and icons key off them.
    n.add("Carrier", "AC")
    for carrier in sorted(set(_CARRIER_BY_PREFIX.values())):
        n.add("Carrier", carrier)
    n.buses["carrier"] = "AC"
    for unit in n.generators.index:
        prefix = next(p for p in _CARRIER_BY_PREFIX if unit.startswith(p))
        n.generators.at[unit, "carrier"] = _CARRIER_BY_PREFIX[prefix]
    return n


def main() -> None:
    # Loaded by file path, as routers/projects.py does: this directory is
    # shipped as data, not as a package.
    import importlib.util  # noqa: PLC0415

    spec = importlib.util.spec_from_file_location(
        "_eh_templates", HERE / "eh_templates.py"
    )
    eh_templates = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(eh_templates)

    builders = (
        ("3bus", build_3bus),
        ("ieee14", build_ieee14),
        ("belgium", build_belgium),
        ("ieee39", build_ieee39),
        *eh_templates.BUILDERS.items(),
    )
    for template_id, builder in builders:
        n = builder()
        if n is None:
            continue
        cfg = (eh_templates.solver_config(template_id)
               if template_id in eh_templates.TEMPLATE_META else None)
        # The template validator's process rules (grid-to-process ticket 03):
        # a refused template never ships.
        from services.process_template_rules import refusals

        refused = refusals(n, cfg)
        if refused:
            raise SystemExit(f"[{template_id}] template refused:\n  " + "\n  ".join(refused))
        _verify_feasible(n, template_id, cfg)
        _export(n, template_id)
        if template_id in eh_templates.TEMPLATE_META:
            # P19: metadata, stress registry and solver settings the
            # from_template route copies into the new project.
            eh_templates.write_sidecars(HERE / template_id, template_id)
    print("done.")


if __name__ == "__main__":
    main()
