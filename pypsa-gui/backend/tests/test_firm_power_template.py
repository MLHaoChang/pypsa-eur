"""DC study chain 20 acceptance: the DC template plan meets firm power after the largest-unit trip, and its
per-asset cost split adds up to the objective (``services/solver/firm_power.py``). Kept apart from
``test_firm_power.py`` because it solves the template three times. Generic engineering only (SAGC-1)."""

from __future__ import annotations

import math

import pytest

from services.solver import firm_power as F
from tests.test_firm_power import _run


# ── acceptance: the DC template plan meets firm power after the largest-unit trip ─────────────────


def _template():
    from models.flex_archetypes import DataCentreLoadSpec
    from project_templates import eh_templates as T

    spec = {
        **T.dc_load_preset("eh_datacenter"),
        "ccgt_candidate": True,
        "fuel_cell_candidate": "sofc",
    }
    return T.BUILDERS["eh_datacenter"](
        load_spec=DataCentreLoadSpec.model_validate(spec)
    )


# Assumed module sizes for the template's two candidates without p_nom_mod (generic engineering, SAGC-1):
# a new genset like the existing 10 MW ones, and 5 MW fuel-cell modules.
TEMPLATE_UNITS = {"genset_new": 10.0, "fuel_cell_new": 5.0}


def _firm_after_largest_trip(n) -> float:
    """Independent of the module: the on-site dispatchable fleet plus the credited battery for 2 h, less the
    largest BUILT unit, minus the peak. >= 0 means the plan rides through the trip."""
    g = n.generators
    onsite = [
        x
        for x in g.index
        if g.at[x, "bus"] != "grid"
        and x not in n.generators_t.p_max_pu.columns
        and g.at[x, "carrier"] not in ("load_shedding", "dsr_slack", "dc_curtailment")
    ]
    cap = {x: float(g.at[x, "p_nom_opt"]) for x in onsite}
    firm = sum(cap[x] * float(g.at[x, "p_max_pu"]) for x in onsite)
    units = []
    for x in onsite:
        rating = TEMPLATE_UNITS.get(x) or (
            g.at[x, "p_nom_mod"] if g.at[x, "p_nom_mod"] > 0 else cap[x]
        )
        units += [rating] * int(math.ceil(cap[x] / rating - 1e-6)) if rating > 0 else []
    s = n.storage_units.loc["bess_new"]
    firm += float(s.p_nom_opt) * min(1.0, s.max_hours * s.efficiency_dispatch / 2.0)
    peak = (
        float(n.loads_t.p_set.sum(axis=1).max())
        if not n.loads_t.p_set.empty
        else float(n.loads.p_set.sum())
    )
    return firm - max(units) - peak


def test_the_template_plan_meets_firm_power_after_the_largest_unit_trip():
    from services.solver_service import SolverConfig

    off = _run(_template(), SolverConfig())
    assert (
        _firm_after_largest_trip(off) < -1.0
    )  # the plan without the rule does not ride through
    cfg = SolverConfig(
        firm_power_k=1,
        firm_power_bess_duration_h=2.0,
        firm_power_unit_mw=TEMPLATE_UNITS,
    )
    n = _run(_template(), cfg)
    assert _firm_after_largest_trip(n) >= -1e-6
    per = n.meta[F.META_KEY]["periods"]["ALL"]
    assert per["margin_after_trip_mw"] >= -1e-6
    assert {"ccgt_new", "fuel_cell_new"} <= set(
        per["fleet"]
    )  # both candidates take part
    split = F.cost_split(n, cfg)
    rows_total = sum(r["total_eur"] for r in split["rows"])
    assert rows_total - n.objective_constant == pytest.approx(n.objective, rel=1e-9)
    # Measured at about 6e-6 EUR on the template; pinned at 1e-3 EUR for headroom.
    assert abs(split["residual"]["unexplained"]) <= 1e-3
