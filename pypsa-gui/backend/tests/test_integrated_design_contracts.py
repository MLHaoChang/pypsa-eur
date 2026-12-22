# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The shared records of the integrated design (P0): one design version per result, a source on every figure."""

import dataclasses
import json

import pytest

from services.integrated_design import contracts as C

ASSUMED = C.Source(C.ASSUMED, "template value")
CALC = C.Source(C.CALCULATED, "outage simulation")


def candidate(cid="genset_new", kind="generator", **kw):
    base = dict(
        id=cid,
        component="Generator",
        kind=kind,
        unit_size=10.0,
        unit="MW",
        max_units=4,
        capex_eur=5_813_949.0,
        annual_cost_eur=602_360.0,
        outage_rate=0.03,
        repair_h=24.0,
        sources={"unit_size": ASSUMED, "capex_eur": C.Source("library", "cost pack")},
    )
    return C.Candidate(**{**base, **kw})


def index(value, lo, hi, limit=3.0, name="lole", scope="critical_load"):
    return C.Index(
        name=name,
        scope=scope,
        value=value,
        low=lo,
        high=hi,
        unit="h/yr",
        draws=4000,
        counted=("unit", "grid", "feeder"),
        source=CALC,
        settled=C.settled(lo, hi, limit),
    )


def result(**kw):
    goal = C.Goal(
        "capex", (C.Target("lole", "critical_load", "<=", 3.0, "h/yr", ASSUMED),)
    )
    site = {"network": "n1", "goal": "g1"}
    none, two = C.UnitSet(), C.UnitSet({"genset_new": 2})
    design = C.design_version(site, two)
    base = dict(
        design=design,
        goal=goal,
        candidates=(candidate(),),
        baseline=C.Evaluated(design.id, none, 0.0, 0.0, (index(18.5, 16.5, 20.5),)),
        upgrade=C.Upgrade(
            chosen=C.Evaluated(
                design.id, two, 11_627_898.0, 1_204_720.0, (index(0.2, 0.1, 0.3),)
            ),
            curve=(),
            proof=C.PROVEN,
            settled=True,
            tried=3,
            of=5,
        ),
        compliance=C.Compliance(design.id, two, "fail", ()),
        steps=(),
        verdict=C.Verdict(
            C.NOT_VALIDATED, ("no load flow of the outage states has been run",)
        ),
        left_out=(),
    )
    return C.Result(**{**base, **kw})


def test_a_result_survives_json_unchanged():
    r = result()
    assert C.Result.from_dict(json.loads(json.dumps(r.to_dict()))) == r


def test_every_step_must_name_the_one_design_version():
    r = result()
    other = C.design_version({"network": "n2"}, r.design.units).id
    for field in ("baseline", "compliance"):
        with pytest.raises(C.ContractError, match="design version"):
            result(**{field: dataclasses.replace(getattr(r, field), design_id=other)})
    chosen = dataclasses.replace(r.upgrade.chosen, design_id=other)
    with pytest.raises(C.ContractError, match="design version"):
        result(upgrade=dataclasses.replace(r.upgrade, chosen=chosen))


def test_compliance_must_be_of_the_chosen_units():
    r = result()
    with pytest.raises(C.ContractError, match="chosen units"):
        result(
            compliance=dataclasses.replace(
                r.compliance, units=C.UnitSet({"genset_new": 1})
            )
        )


def test_the_design_version_changes_with_the_site_and_with_the_units():
    a = C.design_version({"network": "n1"}, C.UnitSet({"g": 2}))
    assert a.id == C.design_version({"network": "n1"}, C.UnitSet({"g": 2, "b": 0})).id
    assert a.id != C.design_version({"network": "n2"}, C.UnitSet({"g": 2})).id
    assert a.id != C.design_version({"network": "n1"}, C.UnitSet({"g": 3})).id


def test_a_design_version_is_checked_against_its_own_content():
    a = C.design_version({"network": "n1"}, C.UnitSet({"g": 2}))
    with pytest.raises(C.ContractError, match="does not match"):
        C.DesignVersion("0" * 64, a.site, a.units)


@pytest.mark.parametrize("bad", [-1, 1.5, True, "2", None])
def test_unit_counts_are_whole_numbers(bad):
    with pytest.raises(C.ContractError):
        C.UnitSet({"g": bad})


def test_a_larger_set_covers_a_smaller_one():
    small, large = C.UnitSet({"g": 1}), C.UnitSet({"g": 1, "b": 2})
    assert large.covers(small) and small.covers(small)
    assert not small.covers(large)
    assert not C.UnitSet({"g": 2}).covers(C.UnitSet({"b": 1}))


@pytest.mark.parametrize(
    "lo,hi,expect",
    [
        (0.1, 2.9, True),
        (0.1, 3.0, True),
        (3.1, 5.0, True),
        (2.0, 4.0, False),
        (3.0, 4.0, False),
    ],
)
def test_a_goal_is_settled_only_when_the_range_is_on_one_side(lo, hi, expect):
    assert C.settled(lo, hi, 3.0) is expect


def test_figures_and_candidates_carry_a_known_source():
    with pytest.raises(C.ContractError, match="source"):
        C.Source("guess", "x")
    with pytest.raises(C.ContractError, match="source"):
        C.Source("assumed", " ")
    with pytest.raises(C.ContractError, match="names no field"):
        candidate(sources={"colour": ASSUMED})


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0, True, "3"])
def test_figures_are_finite_numbers(bad):
    with pytest.raises(C.ContractError):
        index(bad, 0.0, 1.0)
    with pytest.raises(C.ContractError):
        candidate(unit_size=bad)


def test_a_range_holds_its_value():
    with pytest.raises(C.ContractError, match="range"):
        index(5.0, 0.0, 1.0)


def test_a_stopped_or_failed_step_says_why_and_a_validated_verdict_has_no_reason():
    for status in (C.STOPPED, C.FAILED):
        with pytest.raises(C.ContractError, match="reason"):
            C.Step("upgrade", status, "outage simulation", 1.0)
    with pytest.raises(C.ContractError, match="reason"):
        C.Verdict(C.NOT_VALIDATED, ())
    with pytest.raises(C.ContractError, match="reason"):
        C.Verdict(C.VALIDATED, ("something",))


def test_later_packages_fit_without_a_new_shape():
    """More indices, outage types, stages, electrical assets and switches."""
    tr = candidate(
        "site_transformer_2", "transformer", component="Link", unit="MVA", stage="2030"
    )
    sw = candidate("coupler", "switch", component="Switch", unit="unit", stage="2035")
    freq = dataclasses.replace(
        index(0.4, 0.3, 0.5),
        name="outage_frequency",
        unit="1/yr",
        counted=("switch", "common_cause"),
    )
    r = result(
        candidates=(candidate(), tr, sw),
        goal=C.Goal(
            "capex",
            (
                C.Target("lole", "critical_load", "<=", 3.0, "h/yr", ASSUMED),
                C.Target(
                    "outage_frequency", "critical_load", "<=", 1.0, "1/yr", ASSUMED
                ),
            ),
        ),
        baseline=dataclasses.replace(
            result().baseline, indices=(index(18.5, 16.5, 20.5), freq)
        ),
    )
    assert C.Result.from_dict(r.to_dict()) == r


def test_units_of_a_kind_nobody_offers_are_refused():
    r = result()
    with pytest.raises(C.ContractError, match="not a candidate"):
        result(candidates=(candidate("other"),), upgrade=r.upgrade)


def test_a_stored_result_of_another_schema_is_refused():
    raw = result().to_dict()
    with pytest.raises(C.ContractError, match="schema"):
        C.Result.from_dict({**raw, "schema_version": 99})
    with pytest.raises(C.ContractError):
        C.Result.from_dict({k: v for k, v in raw.items() if k != "goal"})
