"""
LG-13: supply-quality references stay apart from component outage data.

Characterisation tests through the native consumers only (GK A (61) L1):
the ``OutageBasis`` schema, ``asset_health``, ``resolve_outage_params`` ->
``fleet_and_residual`` -> ``build_copt``. No source value is admitted by this
ticket; the research record is
``.scratch/library-gap-implementation/research/lg13-reliability-sources.md``.

Every expected value below is a hand literal, never recomputed from the code
under test (L2, L4, L7).
"""

from __future__ import annotations

import math
import numpy as np
import pandas as pd
import pydantic
import pypsa
import pytest

from models import schemas
from services.adequacy import asset_health
from services.adequacy import copt as C
from services.adequacy import occurrence as O

# The whole per-carrier library as shipped on master c762ac51: rate, basis,
# MTTR hours and citation text. Pinned byte for byte (G13-5, L7): LG-13 admits
# no new default and re-cites none.
SHIPPED_DEFAULTS = {
    "gas": (
        0.05,
        "EFORd",
        50.0,
        "≈ NERC GADS 2019–2023 gas CT/CC fleet class average (EFORd)",
    ),
    "ccgt": (
        0.04,
        "EFORd",
        50.0,
        "≈ NERC GADS 2019–2023 combined-cycle fleet class average (EFORd)",
    ),
    "ocgt": (
        0.06,
        "EFORd",
        40.0,
        "≈ NERC GADS 2019–2023 simple-cycle CT fleet class average (EFORd)",
    ),
    "coal": (
        0.07,
        "EFORd",
        60.0,
        "≈ NERC GADS 2019–2023 coal fleet class average (EFORd)",
    ),
    "lignite": (
        0.07,
        "EFORd",
        60.0,
        "≈ coal-fleet class average applied to lignite (EFORd)",
    ),
    "nuclear": (
        0.02,
        "EFORd",
        150.0,
        "≈ NERC GADS 2019–2023 nuclear fleet class average (EFORd)",
    ),
    "oil": (
        0.08,
        "EFORd",
        50.0,
        "≈ NERC GADS 2019–2023 oil/petroleum fleet class average (EFORd)",
    ),
    "biomass": (
        0.06,
        "EFORd",
        60.0,
        "≈ ENTSO-E ERAA thermal availability assumptions, biomass class",
    ),
    "hydro": (
        0.02,
        "EFORd",
        40.0,
        "≈ NERC GADS 2019–2023 conventional hydro class average (EFORd)",
    ),
    "battery": (
        0.02,
        "FOR",
        24.0,
        "≈ utility-scale BESS availability surveys (FOR; sparse public data)",
    ),
}


def _defaults_as_tuples() -> dict:
    return {
        k: (v.rate, v.basis, v.mttr_hours, v.source)
        for k, v in O.CARRIER_DEFAULTS.items()
    }


def _net() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=60.0)
    return n


def _states(dist) -> dict[float, float]:
    """The COPT's non-zero states as {available MW: probability}."""
    return {k * dist.delta_mw: float(p) for k, p in enumerate(dist.probs) if p > 0}


# ── LG-13-01 ─────────────────────────────────────────────────────────────


def test_lg13_01_no_default_is_derived_from_a_service_index():
    """SAIDI/SAIFI are display/screening references: nothing in the default
    library is converted from them. (The EIA-861 load/refuse/CAIDI parts stay
    planned: no consumer exists, GK A (61) L1.)"""
    for carrier, (_, _, _, source) in _defaults_as_tuples().items():
        for word in ("SAIDI", "SAIFI", "CAIDI", "EIA-861", "EIA861"):
            assert word not in source.upper(), (carrier, source)


# ── LG-13-02 ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("basis", ["EAF", "EUOF", "EFOR"])
def test_lg13_02_schema_refuses_a_non_forced_basis_by_name(basis):
    """A metric that is not FOR/EFORd (planned/maintenance-inclusive EAF, EUOF,
    or the ambiguous EFOR) never reaches the engines as a forced rate."""
    with pytest.raises(pydantic.ValidationError) as exc:
        schemas.GeneratorCreate(
            name="g", bus="b", outage_rate_value=0.05, outage_rate_basis=basis
        )
    assert f"'{basis}'" in str(exc.value)


@pytest.mark.parametrize("basis", ["EAF", "EUOF", "EFOR"])
def test_lg13_02_asset_health_refuses_a_non_forced_basis_by_name(basis):
    entry = {
        "component": "generators",
        "name": "g",
        "outage_rate_value": 0.05,
        "outage_rate_basis": basis,
        "method": "operating_history",
    }
    with pytest.raises(asset_health.AssetHealthValidationError) as exc:
        asset_health.validate_entries([entry])
    assert f"(got '{basis}')" in str(exc.value)


@pytest.mark.parametrize(
    "schema_cls",
    [
        schemas.GeneratorCreate,
        schemas.StorageUnitCreate,
        schemas.StoreCreate,
        schemas.LinkCreate,
        schemas.LineCreate,
    ],
)
def test_lg13_02_components_accept_no_planned_or_maintenance_rate(schema_cls):
    """Characterises what the API accepts: no component schema takes a
    planned or maintenance rate, so a typed planned rate cannot sit next to
    ``MCInputs.planned_out`` windows (G13-2)."""
    fields = {
        f
        for f in schema_cls.model_fields
        if any(k in f for k in ("outage", "maint", "planned", "mttr"))
    }
    expected = {"outage_rate_value", "outage_rate_basis", "mttr_hours"}
    if schema_cls is schemas.GeneratorCreate:
        expected |= {"p_max_pu_includes_outages"}
    if schema_cls is not schemas.LineCreate:
        # The kind of machine whose assumed forced outages stand in for a rate.
        expected |= {"outage_range"}
    assert fields == expected


# ── LG-13-03 ─────────────────────────────────────────────────────────────


def test_lg13_03_two_unit_copt_matches_the_exhaustive_state_table():
    """Two independent units, q = 0.1 on 50 MW and q = 0.2 on 30 MW. Hand table:
    80 MW 0.9·0.8 = 0.72; 50 MW 0.9·0.2 = 0.18; 30 MW 0.1·0.8 = 0.08;
    0 MW 0.1·0.2 = 0.02."""
    n = _net()
    n.add(
        "Generator",
        "g50",
        bus="b",
        carrier="gas",
        p_nom=50.0,
        outage_rate_value=0.1,
        outage_rate_basis="FOR",
        mttr_hours=50.0,
    )
    n.add(
        "Generator",
        "g30",
        bus="b",
        carrier="gas",
        p_nom=30.0,
        outage_rate_value=0.2,
        outage_rate_basis="FOR",
        mttr_hours=40.0,
    )
    units, _, _ = C.fleet_and_residual(n)
    states = _states(C.build_copt(units, delta_mw=1.0))
    expected = {0.0: 0.02, 30.0: 0.08, 50.0: 0.18, 80.0: 0.72}
    # Whole table at once; tolerance 1e-12 absolute per state.
    assert states == pytest.approx(expected, abs=1e-12)


# ── LG-13-04 ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "flag, rate, expected_states",
    [
        (True, 0.0, {80.0: 1.0}),
        (False, 0.02, {0.0: 0.02, 80.0: 0.98}),
    ],
)
def test_lg13_04_outages_already_in_the_trace_are_not_counted_twice(
    flag, rate, expected_states
):
    n = _net()
    n.add(
        "Generator",
        "nuc",
        bus="b",
        carrier="nuclear",
        p_nom=100.0,
        p_max_pu=0.8,
        p_max_pu_includes_outages=flag,
    )
    O.normalise_flag_column(n)
    resolved = O.resolve_outage_params(n, "generators").loc["nuc"]
    assert resolved["rate"] == rate
    assert resolved["source"] == "carrier_default"
    assert bool(resolved["outages_in_availability"]) is flag
    units, _, _ = C.fleet_and_residual(n)
    states = _states(C.build_copt(units, delta_mw=1.0))
    # Whole table at once; tolerance 1e-12 absolute per state.
    assert states == pytest.approx(expected_states, abs=1e-12)


def test_lg13_04_vre_carriers_have_no_mechanical_default():
    assert set(O.CARRIER_DEFAULTS) == {
        "gas",
        "ccgt",
        "ocgt",
        "coal",
        "lignite",
        "nuclear",
        "oil",
        "biomass",
        "hydro",
        "battery",
    }


# ── LG-13-05 ─────────────────────────────────────────────────────────────


def test_lg13_05_a_private_record_stays_on_its_asset(tmp_path):
    """An org/project maintenance record (asset_health.json) is not promoted
    into the library, and does not move any other asset's resolved params."""
    n = _net()
    n.add(
        "Generator",
        "site_genset",
        bus="b",
        carrier="oil",
        p_nom=10.0,
        outage_rate_value=0.3,
        outage_rate_basis="FOR",
        mttr_hours=12.0,
    )
    n.add("Generator", "other_oil", bus="b", carrier="oil", p_nom=10.0)

    assert _defaults_as_tuples() == SHIPPED_DEFAULTS
    before = O.resolve_outage_params(n, "generators").loc["other_oil"].to_dict()
    assert math.isnan(before["machine_mw"])  # no class, so no machine size
    before["machine_mw"] = None
    assert before == {
        "rate": 0.08,
        "basis": "EFORd",
        "mttr_hours": 50.0,
        "mttr_source": "carrier_default",
        "source": "carrier_default",
        "outages_in_availability": False,
        "range": None,
        "machine_mw": None,
    }

    asset_health.save_asset_health(
        tmp_path,
        [
            {
                "component": "generators",
                "name": "site_genset",
                "outage_rate_value": 0.3,
                "outage_rate_basis": "FOR",
                "mttr_hours": 12.0,
                "method": "operating_history",
                "source_ref": "site CMMS export (private)",
                "measured_at": "2026-06-30",
                "confidence": "low",
            }
        ],
    )
    entries = asset_health.load_asset_health(tmp_path)["entries"]
    report = asset_health.provenance_report(n, entries)
    # The record is ledgered against its own asset only; the rate it
    # documents was typed on that asset, not set by the ledger.
    assert report["counts"] == {
        "sourced": 1,
        "unsourced": 0,
        "drifted": 0,
        "orphaned": 0,
    }
    assert [(r["component"], r["name"]) for r in report["sourced"]] == [
        ("generators", "site_genset")
    ]

    assert _defaults_as_tuples() == SHIPPED_DEFAULTS
    after = O.resolve_outage_params(n, "generators")
    assert after.loc["other_oil"].replace({np.nan: None}).to_dict() == before
    assert after.loc["site_genset"].replace({np.nan: None}).to_dict() == {
        "rate": 0.3,
        "basis": "FOR",
        "mttr_hours": 12.0,
        "mttr_source": "asset",
        "source": "asset",
        "outages_in_availability": False,
        "range": None,
        "machine_mw": None,
    }


# ── G13-5 / L7 ───────────────────────────────────────────────────────────


def test_lg13_shipped_defaults_are_byte_equal():
    assert _defaults_as_tuples() == SHIPPED_DEFAULTS
