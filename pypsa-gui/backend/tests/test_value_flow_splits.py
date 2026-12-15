# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Party-board splits on the value-flow ledger (site-commercial-ux 04, K4).

A split names a shared source (`bill`, `bill:<item>`, `connection`,
`export_price`) and the parties' shares; each non-site party pays the site its
share, signed by the source (a revenue share runs site → party). Hand oracles
on the flat one-period inputs of `test_value_flow_ledger`.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from models.commercial import StreamSplit, ValueFlowConfig
from services.commercial import participants as P
from tests.test_value_flow_ledger import VF, _inputs, _lines

PARTIES = [
    {"id": "landlord", "name": "Landlord", "role": "site_owner"},
    {"id": "tenant", "name": "Tenant", "role": "offtaker"},
]


def _vf(splits, site_in=True, **over):
    parts = (
        [{"id": "site", "name": "Site", "role": "site_owner"}] if site_in else []
    ) + PARTIES
    return ValueFlowConfig.model_validate(
        {"participants": parts, "splits": splits, **over}
    )


def _split(led):
    return {
        (
            ln.source_id,
            ln.payer,
            ln.payee,
            None if ln.amount is None else round(ln.amount, 9),
        )
        for ln in _lines(led, source="split")
    }


# ── the store ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "bad",
    [
        {"stream": "fees", "shares": {"a": 1.0}},
        {"stream": "connection:x", "shares": {"a": 1.0}},
        {"stream": "bill:", "shares": {"a": 1.0}},
        {"stream": "bill", "shares": {}},
        {"stream": "bill", "shares": {"a": 0.7, "b": 0.2}},
        {"stream": "bill", "shares": {"a": 1.2, "b": -0.2}},
        {"stream": "bill", "shares": {"a": float("nan"), "b": 1.0}},
        {"stream": "bill", "shares": {"a": -0.1, "b": 0.6, "c": 0.5}},
    ],
)
def test_an_invalid_split_does_not_parse(bad):
    with pytest.raises(ValidationError):
        StreamSplit.model_validate(bad)


def test_a_zero_share_beside_the_whole_parses():
    sp = StreamSplit.model_validate({"stream": "bill", "shares": {"a": 0.0, "b": 1.0}})
    assert sp.shares == {"a": 0.0, "b": 1.0}


def test_splits_default_to_none_and_round_trip():
    assert ValueFlowConfig().splits == []
    vf = _vf([{"stream": "bill:energy", "shares": {"landlord": 0.7, "tenant": 0.3}}])
    assert ValueFlowConfig.model_validate(vf.model_dump()).splits == vf.splits


def test_a_split_edit_changes_the_digest():
    raw = _vf([]).model_dump(mode="json")
    split = {
        **raw,
        "splits": [{"stream": "bill", "shares": {"landlord": 0.7, "tenant": 0.3}}],
    }
    other = {
        **raw,
        "splits": [{"stream": "bill", "shares": {"landlord": 0.6, "tenant": 0.4}}],
    }
    assert (
        len(
            {
                P.value_flows_digest(raw),
                P.value_flows_digest(split),
                P.value_flows_digest(other),
            }
        )
        == 3
    )


# ── the problems ────────────────────────────────────────────────────────────


def _problems(splits, vf=None):
    import pypsa

    from models.commercial import CommercialConfig
    from tests.test_value_flow_config import DEMAND, TOU

    com = CommercialConfig.model_validate(
        {
            "poc_link": "x",
            "site_party": "site",
            "import_tariff": {
                "id": "t",
                "name": "t",
                "jurisdiction": "US",
                "valid_from": "2029-01-01",
                "items": [TOU, DEMAND],
            },
        }
    )
    vf = vf if vf is not None else _vf(splits)
    return P.value_flows_problems(vf, com, pypsa.Network())


def test_a_valid_split_has_no_problems():
    assert (
        _problems(
            [
                {"stream": "bill", "shares": {"landlord": 0.7, "tenant": 0.3}},
                {"stream": "bill:energy", "shares": {"site": 0.5, "tenant": 0.5}},
            ]
        )
        == []
    )


@pytest.mark.parametrize(
    ("splits", "needle"),
    [
        (
            [
                {"stream": "bill", "shares": {"landlord": 0.7, "tenant": 0.3}},
                {"stream": "bill", "shares": {"landlord": 0.5, "tenant": 0.5}},
            ],
            "stream bill is split twice",
        ),
        (
            [{"stream": "bill:peak", "shares": {"landlord": 0.7, "tenant": 0.3}}],
            "split names bill item peak, which the import tariff does not have",
        ),
        (
            [{"stream": "connection", "shares": {"landlord": 0.7, "ghost": 0.3}}],
            "split of connection: ghost is not a participant",
        ),
        (
            [{"stream": "bill", "shares": {"tenant": 0.7, "Tenant ": 0.3}}],
            "split of bill: Tenant  is named twice",
        ),
    ],
)
def test_the_problems_name_a_bad_split(splits, needle):
    probs = _problems(splits)
    assert len([x for x in probs if needle in x]) == 1, probs


@pytest.mark.parametrize("drop", ["hub_members", "allocation"])
def test_a_split_beside_half_a_hub_key_applies_and_is_no_problem(drop):
    # Only a whole key (an allocation AND hub members) splits the shared
    # sources; beside half of one the board split is the split.
    from tests.test_value_flow_allocation import MEMBERS, _v5_inputs
    from tests.test_value_flow_allocation import _vf as _hub_vf

    hub = _hub_vf("energy")
    vf = hub.model_copy(
        update={
            drop: [] if drop == "hub_members" else None,
            "splits": [
                StreamSplit.model_validate(
                    {"stream": "bill", "shares": {"hub": 0.5, MEMBERS[0]: 0.5}}
                )
            ],
        }
    )
    probs = _problems([], vf=vf)
    assert not any("hub allocation key already splits" in x for x in probs), probs
    inputs, _g, _hp = _v5_inputs()
    led = P.build_ledger(inputs, vf)
    legs = _lines(led, source="split")
    assert legs and {frozenset((ln.payer, ln.payee)) for ln in legs} == {
        frozenset((MEMBERS[0], "hub"))
    }
    assert not any(
        f.startswith("split_skipped_hub_allocated")
        for ln in led.periods["_"]
        for f in ln.flags
    )


# ── the ledger: hand oracles ────────────────────────────────────────────────


def test_a_bill_split_recharges_each_party_its_share_of_each_item():
    # Site pays energy 100, export −20 (revenue), demand 30, levy 5 = 115.
    led = P.build_ledger(
        _inputs(), _vf([{"stream": "bill", "shares": {"landlord": 0.7, "tenant": 0.3}}])
    )
    got = _split(led)
    assert ("bill:energy:landlord", "landlord", "site", 70.0) in got
    assert ("bill:energy:tenant", "tenant", "site", 30.0) in got
    # The export item is a revenue: the site pays the parties their share.
    assert ("bill:export:tenant", "site", "tenant", 6.0) in got
    assert len(got) == 8
    paid = sum(a if pay != "site" else -a for _s, pay, _p, a in got)
    assert paid == pytest.approx(115.0)


def test_the_site_party_keeps_its_own_share():
    vf = ValueFlowConfig.model_validate(
        {
            "participants": [
                {"id": "site", "name": "Landlord", "role": "site_owner"},
                PARTIES[1],
            ],
            "splits": [
                {"stream": "bill:energy", "shares": {"site": 0.7, "tenant": 0.3}}
            ],
        }
    )
    led = P.build_ledger(_inputs(), vf)
    assert _split(led) == {("bill:energy:tenant", "tenant", "site", 30.0)}


def test_an_item_split_wins_over_the_whole_bill_split():
    vf = _vf(
        [
            {"stream": "bill", "shares": {"landlord": 0.7, "tenant": 0.3}},
            {"stream": "bill:energy", "shares": {"landlord": 0.5, "tenant": 0.5}},
        ]
    )
    led = P.build_ledger(_inputs(), vf)
    energy = {
        (pay, a) for sid, pay, _p, a in _split(led) if sid.startswith("bill:energy:")
    }
    assert energy == {("landlord", 50.0), ("tenant", 50.0)}
    demand = {
        (pay, a) for sid, pay, _p, a in _split(led) if sid.startswith("bill:demand:")
    }
    assert demand == {("landlord", 21.0), ("tenant", 9.0)}


def test_an_export_price_split_is_a_receipt_for_the_party():
    led = P.build_ledger(
        _inputs(),
        _vf([{"stream": "export_price", "shares": {"site": 0.25, "tenant": 0.75}}]),
    )
    assert _split(led) == {("export_price:export_price:tenant", "site", "tenant", 6.0)}


def test_a_one_off_connection_charge_is_split_in_its_own_period_only():
    inp = _inputs(
        periods=["2030", "2031"],
        bill={"2030": {}, "2031": {}},
        bill_flags={"2030": [], "2031": []},
        settlement=[],
        export_revenue={},
        assets=[],
        connection_fee={},
        connection_fixed_fee={"2030": 40.0},
        cost_breakdown_total={},
        lp_commercial={},
        disclosures={},
    )
    led = P.build_ledger(
        inp, _vf([{"stream": "connection", "shares": {"site": 0.5, "tenant": 0.5}}])
    )
    (ln,) = [ln for ln in led.periods["2030"] if ln.source == "split"]
    assert (ln.payer, ln.payee, ln.amount, ln.basis) == ("tenant", "site", 20.0, "cash")
    assert not [ln for ln in led.periods["2031"] if ln.source == "split"]


def test_an_unknown_amount_leaves_every_leg_none_never_zero():
    inp = _inputs(
        bill={"_": {"energy": None, "export": -20.0, "demand": 30.0, "levy": 5.0}}
    )
    led = P.build_ledger(
        inp,
        _vf([{"stream": "bill:energy", "shares": {"landlord": 0.7, "tenant": 0.3}}]),
    )
    got = _lines(led, source="split")
    assert len(got) == 2 and all(ln.amount is None for ln in got)
    assert all("split_not_established:bill:energy" in ln.flags for ln in got)


@pytest.mark.parametrize("stream", ["bill", "connection", "export_price"])
@pytest.mark.parametrize(
    "shares",
    [
        {"site": 0.2, "landlord": 0.5, "tenant": 0.3},
        {"landlord": 0.7, "tenant": 0.3},
        {"site": 1.0},
    ],
)
def test_legs_plus_the_site_remainder_conserve_every_source(stream, shares):
    inp = _inputs(connection_fixed_fee={"_": 4.0})
    led = P.build_ledger(inp, _vf([{"stream": stream, "shares": shares}]))
    shared = [ln for ln in led.periods["_"] if ln.source == stream]
    for src_id in {ln.source_id for ln in shared}:
        amount = sum(
            (ln.amount if ln.payer == "site" else -ln.amount)
            for ln in shared
            if ln.source_id == src_id
        )
        legs = [
            ln
            for ln in _lines(led, source="split")
            if ln.source_id.startswith(f"{stream}:{src_id}:")
        ]
        assert all(ln.amount is not None for ln in legs)
        paid = sum(ln.amount if ln.payee == "site" else -ln.amount for ln in legs)
        assert paid + amount * shares.get("site", 0.0) == pytest.approx(amount)


@pytest.mark.parametrize(
    "splits",
    [
        [{"stream": "bill", "shares": {"landlord": 0.7, "tenant": 0.3}}],
        [
            {"stream": "bill", "shares": {"site": 0.2, "landlord": 0.5, "tenant": 0.3}},
            {"stream": "export_price", "shares": {"landlord": 0.5, "tenant": 0.5}},
            {"stream": "connection", "shares": {"site": 0.5, "tenant": 0.5}},
        ],
    ],
)
def test_the_ledger_still_passes_its_checks_with_splits(splits):
    inputs = _inputs()
    vf = VF.model_copy(
        update={
            "participants": [*VF.participants, *_vf([], site_in=False).participants],
            "splits": [StreamSplit.model_validate(x) for x in splits],
        }
    )
    res = P.check_conservation(P.build_ledger(inputs, vf), inputs, vf)
    assert res.ok is True, res.periods["_"].checks


def test_a_source_with_no_amount_has_no_split_lines():
    inp = _inputs(
        bill={"_": {"energy": 0.0, "export": -20.0, "demand": 30.0, "levy": 5.0}},
        connection_fee={},
    )
    led = P.build_ledger(
        inp,
        _vf(
            [
                {"stream": "bill:energy", "shares": {"landlord": 0.7, "tenant": 0.3}},
                {"stream": "connection", "shares": {"landlord": 0.5, "tenant": 0.5}},
            ]
        ),
    )
    assert _split(led) == set()


def test_a_zero_share_makes_no_line_for_its_party():
    led = P.build_ledger(
        _inputs(),
        _vf([{"stream": "bill:energy", "shares": {"landlord": 0.0, "tenant": 1.0}}]),
    )
    assert _split(led) == {("bill:energy:tenant", "tenant", "site", 100.0)}


# ── beside a hub allocation key ─────────────────────────────────────────────


def test_a_split_beside_a_hub_key_is_flagged_and_leaves_the_allocation_unchanged():
    from tests.test_value_flow_allocation import MEMBERS, _shares, _v5_inputs
    from tests.test_value_flow_allocation import _vf as _hub_vf

    inputs, _g, _hp = _v5_inputs()
    hub = _hub_vf("energy")
    split = hub.model_copy(
        update={
            "splits": [
                StreamSplit.model_validate(
                    {"stream": "bill", "shares": {"hub": 0.5, MEMBERS[0]: 0.5}}
                )
            ]
        }
    )
    plain, both = P.build_ledger(inputs, hub), P.build_ledger(inputs, split)
    assert _shares(both) == _shares(plain)
    assert not _lines(both, source="split")
    bill = [ln for ln in both.periods["_"] if ln.source == "bill"]
    assert bill and all("split_skipped_hub_allocated:bill" in ln.flags for ln in bill)


def test_the_problems_name_a_split_beside_a_hub_key():
    from models.commercial import CommercialConfig
    from tests.test_value_flow_allocation import MEMBERS
    from tests.test_value_flow_allocation import _vf as _hub_vf

    vf = _hub_vf("energy").model_copy(
        update={
            "splits": [
                StreamSplit.model_validate(
                    {"stream": "bill", "shares": {"hub": 0.5, MEMBERS[0]: 0.5}}
                )
            ]
        }
    )
    import pypsa

    probs = P.value_flows_problems(
        vf, CommercialConfig(poc_link="x", site_party="hub"), pypsa.Network()
    )
    assert any("hub allocation key already splits" in x for x in probs)


def test_a_split_edit_is_not_a_template_edit_but_stales_the_case():
    from services.commercial.participants import template_view
    from services.commercial.value_flow_templates import config_digest
    from services.finance.investment_case_runner import assumptions_digest

    plain = _vf([])
    split = _vf([{"stream": "bill", "shares": {"landlord": 0.7, "tenant": 0.3}}])
    assert config_digest(template_view(plain)) == config_digest(template_view(split))
    assert template_view(plain) is plain

    def digest(vf):
        return assumptions_digest(
            finance={},
            commercial={"value_flows": vf.model_dump(mode="json")},
            dispatch=None,
            packs={},
        )

    assert digest(plain) != digest(split)


# ── the owner case's reading of the splits (unit) ───────────────────────────


def _vfl(payer, payee, amount, source="split", basis="cash"):
    return P.ValueFlowLine(
        period="_",
        payer=payer,
        payee=payee,
        amount=amount,
        value_stream="energy_import",
        source=source,
        source_id="x",
        basis=basis,
    )


@pytest.mark.parametrize(
    ("lines", "reason"),
    [
        ([_vfl("tenant", "site", 3.0)], None),
        ([], "party_has_no_lines"),
        (
            [
                _vfl("tenant", "site", 3.0),
                _vfl("tenant", "retailer", 1.0, source="bill"),
            ],
            "party_lines_outside_owner_case",
        ),
        ([_vfl("tenant", "site", None)], "party_amount_unknown"),
    ],
)
def test_the_party_scope_reasons(lines, reason):
    from services.results.finance_case import _party_scope

    led = P.Ledger(
        periods={"_": lines}, tariff_payees={}, notes=[], flags=[], disclosures={}
    )
    vf = _vf([{"stream": "bill", "shares": {"site": 0.7, "tenant": 0.3}}])
    assert dict(_party_scope(led, vf, "site"))["tenant"] == reason


def test_a_party_that_only_receives_money_is_in_scope():
    from services.results.finance_case import _party_scope

    led = P.Ledger(
        periods={"_": [_vfl("site", "tenant", 6.0)]},
        tariff_payees={},
        notes=[],
        flags=[],
        disclosures={},
    )
    vf = _vf([{"stream": "export_price", "shares": {"site": 0.25, "tenant": 0.75}}])
    assert dict(_party_scope(led, vf, "site"))["tenant"] is None


def test_a_bill_item_outside_an_item_split_has_no_recharge():
    from services.results.finance_case import _split_counterfactual, _split_recharges

    vf = _vf([{"stream": "bill:energy", "shares": {"site": 0.7, "tenant": 0.3}}])
    assert _split_recharges(vf, "demand", "site") == []
    assert (
        _split_counterfactual(vf, "site", "demand", "energy_import", 1_000.0, "_", 2030)
        == []
    )
    assert _split_recharges(vf, "energy", "site") == [("tenant", 0.3)]


def test_no_splits_keeps_the_single_owner_view():
    from services.results.finance_case import _party_scope

    led = P.Ledger(
        periods={"_": [_vfl("tenant", "site", 3.0)]},
        tariff_payees={},
        notes=[],
        flags=[],
        disclosures={},
    )
    assert _party_scope(led, _vf([]), "site") == ()


def test_an_item_the_actual_bill_takes_to_zero_still_has_its_counterfactual_recharge():
    from services.results.finance_case import _split_c5_pairs, _split_counterfactual

    vf = _vf([{"stream": "bill", "shares": {"site": 0.7, "tenant": 0.3}}])
    (cf,) = _split_counterfactual(
        vf, "site", "peak", "energy_import", 1_000.0, "_", 2030
    )
    assert (cf.key, cf.amount, cf.counterparty) == (
        "split:bill:peak:tenant",
        300.0,
        "tenant",
    )
    # No actual `bill:peak` line (a zero leg is dropped): the tenant's C5 share
    # is its share of the whole counterfactual cost, g = 0.5.
    from services.finance.case import TemplateLine

    cf_bill = TemplateLine(
        key="bill:peak",
        stream="energy_import",
        amount=-1_000.0,
        esc_class="tariff",
        source="bill",
        source_id="peak",
        period="_",
    )
    deg, base = _split_c5_pairs(
        "pv", 0.5, [], [cf_bill], vf, "site", {"peak"}, "_", 2030
    )
    assert (deg.amount, deg.degrades_with, base.amount) == (-150.0, "pv", 150.0)
    assert {deg.counterparty, base.counterparty} == {"tenant"}


def test_a_party_share_of_export_revenue_fades_with_the_generation():
    from types import SimpleNamespace

    from services.results.finance_case import _Acc, _template_lines

    acc = _Acc(
        stream="energy_export",
        esc_class="export",
        amount=-60.0,
        source="split",
        source_id="export_price:export_price:tenant",
        counterparty="tenant",
    )
    flags: list[str] = []
    out = _template_lines(
        {"split:export_price:export_price:tenant": acc},
        k="_",
        year=2030,
        base_year=2030,
        inputs=SimpleNamespace(export_split=None),
        vf=_vf([]),
        owner="site",
        owned={("Generator", "pv")},
        owner_gens={"pv"},
        contracts={},
        fin=None,
        gen={"pv": 10.0},
        site_gens=["pv"],
        gen_links=[],
        flags=flags,
    )
    (ln,) = out
    assert (ln.amount, ln.degrades_with, ln.counterparty) == (-60.0, "pv", "tenant")
