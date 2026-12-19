"""
The five value-flow templates of spec §7 (Edge Investment Case P3 WP3.2).

Plan: docs/superpowers/plans/2026-09-29-edge-investment-case-p3.md WP3.2.
A builder reads the network and the commercial config and returns a
`TemplateResult(config, draft_contracts, notes)`; nothing is saved. It never
changes `site_party` (the participant with that id gets the template's role),
never invents a saved contract (a missing one is an unsaved draft whose money
fields are null, so it cannot be saved until priced), lists every contract
party that is not a participant as an external, and pins its
`template_version`; `built_digest` / `built_inputs_digest` let the ledger say
`template_edited` / `template_stale` / `template_outdated`. A template config,
with its drafts priced and saved, passes the value-flows route — and, on V1,
solves and closes the ledger through the real routes (WP3.2 review #1–#3).
"""

from __future__ import annotations

import copy
import json
import queue
import threading
from pathlib import Path

import pytest

from models.commercial import CommercialConfig, ValueFlowConfig
from services.commercial import participants as P
from services.commercial import value_flow_templates as T
from tests.fixtures.investment_case.edge_15min import build_edge_15min

FIXTURE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "investment_case"
    / "value_flow_templates.json"
)
TARIFF = {
    "id": "t",
    "name": "t",
    "jurisdiction": "DE",
    "valid_from": "2029-01-01",
    "items": [
        {
            "id": "energy",
            "kind": "energy",
            "unit": "per_kwh",
            "periods": [{"name": "all", "rate": 0.2}],
        }
    ],
}
PPA = {
    "type": "ppa",
    "id": "ppa1",
    "kind": "pay_as_produced",
    "price": 20.0,
    "tenor_years": 10,
    "seller": "Solar BV",
    "buyer": "site",
    "asset_ids": ["pv"],
}
LEASE = {
    "type": "lease",
    "id": "lease1",
    "lessor": "Leasing GmbH",
    "lessee": "site",
    "annual_payment": 120_000.0,
    "tenor_years": 10,
    "asset_ids": ["bess"],
}
# What a user types into a draft's null money fields before saving it.
FILL = {
    "ppa": {"price": 20.0},
    "lease": {"annual_payment": 50_000.0},
    "dr": {
        "availability_eur_per_mw_year": 1_000.0,
        "activation_eur_per_mwh": 100.0,
        "contracted_mw": 2.0,
    },
    "eaas": {"fee_eur_per_year": 30_000.0},
}
EAAS = {
    "type": "eaas",
    "id": "eaas1",
    "provider": "BatteryCo",
    "customer": "site",
    "fee_eur_per_year": 40_000.0,
    "tenor_years": 12,
    "asset_ids": ["bess"],
}


def _commercial(**extra) -> CommercialConfig:
    return CommercialConfig.model_validate(
        {"poc_link": "import", "import_tariff": TARIFF, **extra}
    )


def _hub_network():
    n = build_edge_15min()
    n.add("Bus", "poc2", carrier="AC")
    n.add("Link", "import2", bus0="grid", bus1="poc2", p_nom=10.0)
    n.add("Generator", "pv2", bus="poc2", carrier="solar", p_nom=3.0)
    n.add("Load", "load2", bus="poc2", p_set=1.0)
    return n


def _priced(drafts: list[dict]) -> list[dict]:
    return [{**d, **FILL[d["type"]]} for d in drafts]


def _saved(result, commercial: CommercialConfig) -> CommercialConfig:
    """The commercial config with the template's drafts priced and confirmed."""
    raw = commercial.model_dump(mode="json")
    raw["contracts"] = [*raw["contracts"], *_priced(result.draft_contracts)]
    return CommercialConfig.model_validate(raw)


def _build(name, n, commercial, **kw):
    result = T.build(name, n, commercial, **kw)
    assert result.config.template == name
    assert result.config.template_version == f"{name}@{T.TEMPLATES[name].version}"
    saved = _saved(result, commercial)
    assert P.value_flows_problems(result.config, saved, n) == [], result.config
    assert T.template_status(result.config, n, saved) == []  # the normal flow is clean
    return result


# ── the registry is pinned ─────────────────────────────────────────────────


def test_every_template_of_the_spec_is_registered():
    assert set(T.TEMPLATES) == {
        "single_owner",
        "btm_ppa",
        "landlord_tenant",
        "dso_developer",
        "energy_hub",
        "data_centre",
        "c_and_i",
        "e_mobility",
        "ipp",
    }


def test_a_template_code_change_needs_a_version_bump():
    """The fixture pins a hash of the template module and the classifier code
    it relies on (review #7), with the versions at that hash. A code change
    appends an entry; an entry that bumps no version fails."""
    history = json.loads(FIXTURE.read_text())["history"]
    current = {name: t.version for name, t in T.TEMPLATES.items()}
    assert history[-1]["code_sha"] == T.code_sha(), (
        "template code changed: bump the version of every builder whose output may "
        "change and append {code_sha, versions} to the fixture"
    )
    assert history[-1]["versions"] == current
    for before, after in zip(history, history[1:]):
        assert before["versions"] != after["versions"], after["code_sha"]


def test_the_code_hash_covers_the_meter_side_classifier(monkeypatch):
    before = T.code_sha()

    def classify_buses(n, commercial):  # a different classifier
        return None

    monkeypatch.setattr(T.P, "classify_buses", classify_buses)
    assert T.code_sha() != before


# ── each template ──────────────────────────────────────────────────────────


def test_single_owner_owns_every_site_side_asset():
    n = build_edge_15min()
    r = _build("single_owner", n, _commercial())
    assert [p.id for p in r.config.participants] == ["site"]
    assert r.config.participants[0].role == "site_owner"
    owned = {(o.component, o.asset_id) for o in r.config.asset_owners}
    assert {("Generator", "pv"), ("StorageUnit", "bess")} <= owned
    assert ("Generator", "grid_supply") not in owned  # grid side: never owned
    assert r.draft_contracts == []


def test_single_owner_keeps_a_custom_site_party():
    r = _build("single_owner", build_edge_15min(), _commercial(site_party="Acme DC"))
    assert [p.id for p in r.config.participants] == ["Acme DC"]


def test_a_stale_poc_is_noted_not_silent():
    """Review #9: an unknown poc_link leaves nothing site-side — say so."""
    r = T.build("single_owner", build_edge_15min(), _commercial(poc_link="nope"))
    assert r.config.asset_owners == [] and "no_site_side_assets" in r.notes


@pytest.mark.parametrize(
    "name",
    [
        "single_owner",
        "btm_ppa",
        "landlord_tenant",
        "dso_developer",
        "data_centre",
        "c_and_i",
        "e_mobility",
    ],
)
def test_every_template_lists_the_v1_contract_parties_as_externals(name):
    """Review #1: a config with contracts (V1: a PPA and a lease) passes the
    value-flows route — each party is a participant or an external, never both."""
    commercial = _commercial(contracts=[PPA, LEASE])
    r = _build(name, build_edge_15min(), commercial)
    ids = {p.id for p in r.config.participants}
    assert not ids & set(r.config.externals)
    for party in ("Solar BV", "Leasing GmbH"):
        assert party in ids | set(r.config.externals), (name, party)


def test_energy_hub_lists_the_v1_contract_parties_as_externals():
    commercial = _commercial(
        contracts=[PPA, LEASE],
        group_contract="hub",
        group_members=["import", "import2"],
        group_cap_mw=60.0,
    )
    r = _build("energy_hub", _hub_network(), commercial)
    assert {"Solar BV", "Leasing GmbH"} <= set(r.config.externals)


def test_a_party_that_is_a_default_external_is_not_listed_twice():
    ppa = {**PPA, "seller": "retailer"}
    r = _build("single_owner", build_edge_15min(), _commercial(contracts=[ppa]))
    assert r.config.externals.count("retailer") == 1
    r = _build("btm_ppa", build_edge_15min(), _commercial(contracts=[ppa]))
    assert "developer_is_default_external:retailer" in r.notes


def test_btm_ppa_with_its_ppa_gives_the_developer_only_the_ppa_assets():
    ppa = {**PPA, "kind": "as_consumed_btm", "seller": "SunCo", "tenor_years": 15}
    r = _build("btm_ppa", build_edge_15min(), _commercial(contracts=[ppa]))
    roles = {p.id: p.role for p in r.config.participants}
    assert roles == {"site": "offtaker", "SunCo": "developer"}
    owners = {o.asset_id: o.owner for o in r.config.asset_owners}
    assert owners["pv"] == "SunCo" and owners["bess"] == "site"
    assert r.config.export_revenue_to == "asset_owner"
    assert r.draft_contracts == []
    assert "site_keeps_assets_developer_needs_eaas_or_lease:bess" in r.notes


def test_btm_ppa_without_a_ppa_drafts_one_with_no_price():
    """Review #3: the draft's price is null — it cannot be saved (or solve at
    a silent 0) until the user prices it."""
    commercial = _commercial()
    r = _build("btm_ppa", build_edge_15min(), commercial)
    (draft,) = r.draft_contracts
    assert draft["type"] == "ppa" and draft["kind"] == "as_consumed_btm"
    assert draft["seller"] == "developer" and draft["buyer"] == "site"
    assert draft["asset_ids"] == ["pv"] and draft["price"] is None
    assert commercial.contracts == []  # nothing was saved
    assert f"draft_needs:{draft['id']}:price" in r.notes
    assert "developer" in {p.id for p in r.config.participants}
    raw = commercial.model_dump(mode="json")
    with pytest.raises(ValueError):
        CommercialConfig.model_validate({**raw, "contracts": [draft]})


def test_btm_ppa_keeps_only_the_site_side_assets_of_its_ppa():
    """Review #4: an off-site or missing asset of the PPA is noted, never owned."""
    n = build_edge_15min()
    ppa = {**PPA, "asset_ids": ["pv", "grid_supply", "ghost"]}
    r = T.build("btm_ppa", n, _commercial(contracts=[ppa]))
    owners = {o.asset_id: o.owner for o in r.config.asset_owners}
    assert owners["pv"] == "Solar BV" and "grid_supply" not in owners
    assert "ppa_assets_not_on_site:ppa1:grid_supply,ghost" in r.notes


def test_btm_ppa_notes_which_of_several_ppas_it_used():
    n = build_edge_15min()
    a, b = {**PPA, "id": "a"}, {**PPA, "id": "b", "seller": "WindCo"}
    r = _build("btm_ppa", n, _commercial(contracts=[a, b]))
    assert "several_btm_ppas_first_used:a,b" in r.notes
    assert {"Solar BV": "developer"}.items() <= {
        p.id: p.role for p in r.config.participants
    }.items()
    assert "WindCo" in r.config.externals


def test_btm_ppa_refuses_to_draft_over_a_ppa_the_site_does_not_buy():
    """Review #4: the site SELLS pv under a PPA — a second PPA on it would
    double-contract the same output."""
    sold = {**PPA, "seller": "site", "buyer": "Offtaker AG"}
    with pytest.raises(T.TemplateRefused) as exc:
        T.build("btm_ppa", build_edge_15min(), _commercial(contracts=[sold]))
    assert exc.value.code == "template_conflicting_ppa"


def test_landlord_tenant_uses_an_existing_lease():
    lease = {**LEASE, "lessor": "Estates Ltd", "asset_ids": ["pv", "bess"]}
    r = _build("landlord_tenant", build_edge_15min(), _commercial(contracts=[lease]))
    roles = {p.id: p.role for p in r.config.participants}
    assert roles == {"Estates Ltd": "landlord", "site": "tenant"}
    owners = {o.asset_id: o.owner for o in r.config.asset_owners}
    assert owners["pv"] == owners["bess"] == "Estates Ltd"
    assert owners["import"] == "site"  # the connection stays the tenant's
    assert "connection_costs_on_tenant" in r.notes
    assert r.draft_contracts == []


def test_landlord_owns_only_the_leased_assets():
    """Review #5: a lease on the battery alone leaves the PV with the tenant."""
    r = _build("landlord_tenant", build_edge_15min(), _commercial(contracts=[LEASE]))
    owners = {o.asset_id: o.owner for o in r.config.asset_owners}
    assert owners["bess"] == "Leasing GmbH" and owners["pv"] == "site"


def test_landlord_tenant_without_a_lease_drafts_one_with_no_payment():
    r = _build("landlord_tenant", build_edge_15min(), _commercial())
    (draft,) = r.draft_contracts
    assert (draft["type"], draft["lessor"], draft["lessee"]) == (
        "lease",
        "landlord",
        "site",
    )
    assert set(draft["asset_ids"]) == {"pv", "bess"} and draft["annual_payment"] is None
    assert f"draft_needs:{draft['id']}:annual_payment" in r.notes


def test_dso_developer_drafts_a_dr_with_every_money_field_open():
    """Review #2: `contracted_mw` is part of the draft (null, like the prices)
    and DSR that is off on the load's bus is noted."""
    r = _build("dso_developer", build_edge_15min(), _commercial())
    roles = {p.id: p.role for p in r.config.participants}
    assert roles == {"site": "developer", "dso": "dso"}
    assert "dso" not in r.config.externals
    (draft,) = r.draft_contracts
    assert (draft["type"], draft["counterparty"], draft["load_ids"]) == (
        "dr",
        "dso",
        ["site_load"],
    )
    assert (
        draft["contracted_mw"] is None and draft["availability_eur_per_mw_year"] is None
    )
    assert (
        f"draft_needs:{draft['id']}:availability_eur_per_mw_year,"
        "activation_eur_per_mwh,contracted_mw"
    ) in r.notes
    assert "dsr_not_enabled:site" in r.notes
    on = T.build(
        "dso_developer", build_edge_15min(), _commercial(), dsr_buses=("site",)
    )
    assert not any(x.startswith("dsr_not_enabled") for x in on.notes)


def test_dso_developer_reuses_an_existing_dso_counterparty():
    dr = {
        "type": "dr",
        "id": "dr1",
        "availability_eur_per_mw_year": 1.0,
        "activation_eur_per_mwh": 1.0,
        "load_ids": ["site_load"],
        "counterparty": "Netz AG",
    }
    r = _build("dso_developer", build_edge_15min(), _commercial(contracts=[dr]))
    roles = {p.id: p.role for p in r.config.participants}
    assert roles == {"site": "developer", "Netz AG": "dso"}
    assert r.draft_contracts == []
    assert "dr_needs_contracted_mw:dr1" in r.notes


def test_dso_developer_never_makes_the_retailer_the_dso():
    """Review #6: a DR bought by the retailer leaves the retailer external
    (its tariff flows stay external); a DR with no counterparty is noted, not
    drafted over."""
    base = {
        "type": "dr",
        "availability_eur_per_mw_year": 1.0,
        "activation_eur_per_mwh": 1.0,
        "contracted_mw": 1.0,
        "load_ids": ["site_load"],
    }
    drs = [{**base, "id": "r", "counterparty": "retailer"}, {**base, "id": "x"}]
    r = _build("dso_developer", build_edge_15min(), _commercial(contracts=drs))
    roles = {p.id: p.role for p in r.config.participants}
    assert roles == {"site": "developer", "dso": "dso"}
    assert "retailer" in r.config.externals
    assert "dr_counterparty_not_a_dso:r:retailer" in r.notes
    assert "dr_without_counterparty:x" in r.notes
    assert r.draft_contracts == []


def test_energy_hub_gives_each_member_the_assets_behind_its_link():
    n = _hub_network()
    commercial = _commercial(
        group_contract="hub", group_members=["import", "import2"], group_cap_mw=60.0
    )
    r = _build("energy_hub", n, commercial)
    members = {m.link: m.participant for m in r.config.hub_members}
    assert set(members) == {"import", "import2"}
    owners = {o.asset_id: o.owner for o in r.config.asset_owners}
    assert owners["pv"] == members["import"] and owners["pv2"] == members["import2"]
    roles = {p.id: p.role for p in r.config.participants}
    assert roles["site"] == "site_owner"
    assert {roles[members[k]] for k in members} == {"hub_member"}
    assert r.config.allocation is not None and r.config.allocation.basis == "energy"


def test_energy_hub_member_ids_never_collide_with_the_site_party():
    commercial = _commercial(
        site_party="member_import",
        group_contract="hub",
        group_members=["import", "import2"],
        group_cap_mw=60.0,
    )
    r = _build("energy_hub", _hub_network(), commercial)
    members = {m.link: m.participant for m in r.config.hub_members}
    assert members["import"] == "member_import_2"


def test_energy_hub_needs_a_group_contract():
    with pytest.raises(T.TemplateRefused) as exc:
        T.build("energy_hub", build_edge_15min(), _commercial())
    assert exc.value.code == "template_needs_group_contract"


# ── sector templates (site-commercial-ux 04, K6a; owner decision K6-PARTIES-1) ──


def _owners(r) -> dict[str, str]:
    return {o.asset_id: o.owner for o in r.config.asset_owners}


def test_data_centre_operator_owns_the_assets_and_the_it_tenant_pays_the_bill():
    commercial = _commercial()
    r = _build("data_centre", build_edge_15min(), commercial)
    assert [(p.id, p.name, p.role) for p in r.config.participants] == [
        ("site", "site", "site_owner"),
        ("it_tenant", "IT tenant", "tenant"),
    ]
    assert _owners(r) == {
        "pv": "site",
        "bess": "site",
        "import": "site",
        "poc_site": "site",
    }
    assert [(s.stream, s.shares) for s in r.config.splits] == [
        ("bill", {"it_tenant": 1.0})
    ]
    assert r.config.export_revenue_to == "site_party"
    assert r.config.connection_fee_payee is None
    assert r.draft_contracts == [] and commercial.contracts == []
    assert r.notes == ["it_tenant_pays_bill_pass_through"]


def test_data_centre_tenant_id_never_collides_with_the_site_party():
    r = _build("data_centre", build_edge_15min(), _commercial(site_party="IT_Tenant"))
    assert [p.id for p in r.config.participants] == ["IT_Tenant", "it_tenant_2"]
    assert r.config.splits[0].shares == {"it_tenant_2": 1.0}


def test_data_centre_without_site_assets_says_so():
    r = T.build("data_centre", build_edge_15min(), _commercial(poc_link="nope"))
    assert r.config.asset_owners == [] and "no_site_side_assets" in r.notes


def test_a_rebuild_keeps_the_data_centre_split_unless_a_stored_one_names_its_stream():
    """K4 + K6a: a stored board split wins on its stream; the template's own
    pass-through split stays on every other stream."""
    built = T.build("data_centre", build_edge_15min(), _commercial()).config
    split = lambda stream, shares: {"stream": stream, "shares": shares}  # noqa: E731
    parts = [p.model_dump() for p in built.participants]
    stored = {
        "participants": parts,
        "splits": [
            split("bill", {"site": 0.5, "it_tenant": 0.5}),
            split("connection", {"it_tenant": 1.0}),
        ],
    }
    out, notes = P.carry_splits(built, stored)
    assert [(x.stream, x.shares) for x in out.splits] == [
        ("bill", {"site": 0.5, "it_tenant": 0.5}),
        ("connection", {"it_tenant": 1.0}),
    ]
    assert notes == []  # the stored split won: nothing added
    only_conn = {
        "participants": parts,
        "splits": [split("connection", {"it_tenant": 1.0})],
    }
    out, notes = P.carry_splits(built, only_conn)  # another stream is left as stored
    assert [(x.stream, x.shares) for x in out.splits] == [
        ("connection", {"it_tenant": 1.0}),
        ("bill", {"it_tenant": 1.0}),
    ]
    assert notes == ["split_from_template:bill"]
    gone = {
        "participants": parts,
        "splits": [split("bill", {"site": 0.5, "ghost": 0.5})],
    }
    out, notes = P.carry_splits(built, gone)
    assert [(x.stream, x.shares) for x in out.splits] == [("bill", {"it_tenant": 1.0})]
    assert notes == ["split_dropped:bill", "split_from_template:bill"]
    for nothing in (None, {"participants": parts}, "not a config"):
        out, notes = P.carry_splits(built, nothing)
        assert out.splits == built.splits and notes == ["split_from_template:bill"]


def test_reapplying_the_data_centre_over_a_deleted_split_brings_it_back_and_says_so(
    site, client
):
    """GK B (K6a plan): the board deleted the pass-through split; a rebuild
    adds it back, never silently."""
    r = client.post(
        "/api/simulation/value_flows/template", json={"template": "data_centre"}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["config"]["splits"] == [
        {"stream": "bill", "shares": {"it_tenant": 1.0}}
    ]
    assert "split_from_template:bill" in body["notes"]
    deleted = {**body["config"], "splits": []}
    tag = client.get("/api/simulation/commercial/value_flows").json()["digest"]
    r = client.put(
        "/api/simulation/commercial/value_flows",
        json={"value_flows": deleted},
        headers={"If-Match": tag},
    )
    assert r.status_code == 200, r.text
    again = client.post(
        "/api/simulation/value_flows/template", json={"template": "data_centre"}
    ).json()
    assert again["config"]["splits"] == [
        {"stream": "bill", "shares": {"it_tenant": 1.0}}
    ]
    assert "split_from_template:bill" in again["notes"]


def test_the_older_templates_build_byte_for_byte_as_on_master():
    """K6a: factoring btm_ppa's PPA logic out and leaving splits out of the
    digest change no older template's output (config, digests, drafts,
    notes, refusals). The fixture was dumped by master `bcb4231c` over this grid."""
    btm = {**PPA, "kind": "as_consumed_btm", "seller": "SunCo"}
    dr = {
        "type": "dr",
        "id": "dr1",
        "availability_eur_per_mw_year": 1000.0,
        "activation_eur_per_mwh": 100.0,
        "contracted_mw": 2.0,
        "load_ids": ["site_load"],
        "counterparty": "Netz AG",
    }
    hub = {
        "group_contract": "hub",
        "group_members": ["import", "import2"],
        "group_cap_mw": 60.0,
    }
    sets = {
        "none": [],
        "ppa": [PPA],
        "btm": [btm],
        "lease": [LEASE],
        "ppa_lease": [PPA, LEASE],
        "dr": [dr],
        "other_buyer": [{**PPA, "buyer": "Other AG"}],
    }
    got = {}
    for name in [
        "single_owner",
        "btm_ppa",
        "landlord_tenant",
        "dso_developer",
        "energy_hub",
    ]:
        for key, contracts in sets.items():
            for on_hub in (False, True):
                n = _hub_network() if on_hub else build_edge_15min()
                commercial = _commercial(contracts=contracts, **(hub if on_hub else {}))
                try:
                    r = T.build(name, n, commercial, dsr_buses=("site",))
                    out = {
                        "config": r.config.model_dump(mode="json"),
                        "drafts": r.draft_contracts,
                        "notes": r.notes,
                    }
                except T.TemplateRefused as exc:
                    out = {"refused": exc.code}
                got[f"{name}/{key}/{'hub' if on_hub else 'edge'}"] = out
    golden = json.loads(
        (FIXTURE.parent / "value_flow_templates_k6a_golden.json").read_text()
    )
    assert json.loads(json.dumps(got)) == golden


def test_a_board_split_edit_on_the_data_centre_is_not_a_template_edit():
    n, commercial = build_edge_15min(), _commercial()
    built = T.build("data_centre", n, commercial).config
    for splits in ([], [{"stream": "bill", "shares": {"site": 0.2, "it_tenant": 0.8}}]):
        vf = built.model_copy(update={"splits": splits})
        assert T.template_status(P.template_view(vf), n, commercial) == []
        assert T.template_status(vf, n, commercial) == []


def test_c_and_i_drafts_an_esco_ppa_and_battery_service_with_no_price():
    commercial = _commercial()
    r = _build("c_and_i", build_edge_15min(), commercial)
    assert [(p.id, p.name, p.role) for p in r.config.participants] == [
        ("site", "site", "offtaker"),
        ("esco", "Energy service company", "developer"),
    ]
    assert _owners(r) == {
        "pv": "esco",
        "bess": "esco",
        "import": "site",
        "poc_site": "site",
    }
    assert r.config.export_revenue_to == "asset_owner"
    assert r.draft_contracts == [
        {
            "type": "ppa",
            "id": "ppa_draft",
            "kind": "as_consumed_btm",
            "price": None,
            "tenor_years": 15,
            "seller": "esco",
            "buyer": "site",
            "asset_ids": ["pv"],
        },
        {
            "type": "eaas",
            "id": "eaas_draft",
            "provider": "esco",
            "customer": "site",
            "fee_eur_per_year": None,
            "tenor_years": 15,
            "asset_ids": ["bess"],
        },
    ]
    assert r.notes == [
        "draft_needs:ppa_draft:price",
        "draft_needs:eaas_draft:fee_eur_per_year",
    ]
    assert commercial.contracts == []
    raw = commercial.model_dump(mode="json")
    for draft in r.draft_contracts:  # unpriced: cannot be saved
        with pytest.raises(ValueError):
            CommercialConfig.model_validate({**raw, "contracts": [draft]})


def test_c_and_i_esco_id_never_collides_with_the_site_party():
    r = _build("c_and_i", build_edge_15min(), _commercial(site_party="ESCO"))
    assert [(p.id, p.name) for p in r.config.participants] == [
        ("ESCO", "ESCO"),
        ("esco_2", "Energy service company"),
    ]
    assert {
        d["type"]: d.get("seller") or d.get("provider") for d in r.draft_contracts
    } == {"ppa": "esco_2", "eaas": "esco_2"}


def test_c_and_i_takes_the_esco_from_the_site_s_btm_ppa():
    ppa = {**PPA, "kind": "as_consumed_btm", "seller": "SunCo"}
    r = _build("c_and_i", build_edge_15min(), _commercial(contracts=[ppa]))
    assert [(p.id, p.name) for p in r.config.participants] == [
        ("site", "site"),
        ("SunCo", "SunCo"),
    ]
    assert _owners(r)["pv"] == "SunCo" and _owners(r)["bess"] == "SunCo"
    (draft,) = r.draft_contracts
    assert draft["type"] == "eaas" and draft["provider"] == "SunCo"
    assert r.notes == ["draft_needs:eaas_draft:fee_eur_per_year"]


def test_c_and_i_takes_the_esco_from_the_site_s_battery_service():
    r = _build("c_and_i", build_edge_15min(), _commercial(contracts=[EAAS]))
    assert [p.id for p in r.config.participants] == ["site", "BatteryCo"]
    assert _owners(r)["bess"] == "BatteryCo" and _owners(r)["pv"] == "BatteryCo"
    (draft,) = r.draft_contracts
    assert draft["type"] == "ppa" and draft["seller"] == "BatteryCo"
    assert r.notes == ["draft_needs:ppa_draft:price"]


def test_c_and_i_never_takes_a_battery_another_party_serves():
    ppa = {**PPA, "kind": "as_consumed_btm", "seller": "SunCo"}
    r = _build("c_and_i", build_edge_15min(), _commercial(contracts=[ppa, EAAS]))
    assert _owners(r)["pv"] == "SunCo" and _owners(r)["bess"] == "site"
    assert r.draft_contracts == []
    assert r.notes == ["eaas_of_another_party_site_keeps:eaas1:BatteryCo"]
    assert "BatteryCo" in r.config.externals


def test_c_and_i_never_drafts_over_a_battery_the_site_leases():
    r = _build("c_and_i", build_edge_15min(), _commercial(contracts=[LEASE]))
    assert _owners(r)["bess"] == "site" and _owners(r)["pv"] == "esco"
    assert [d["type"] for d in r.draft_contracts] == ["ppa"]
    assert "lease_of_another_party_site_keeps:lease1:Leasing GmbH" in r.notes


def test_c_and_i_never_drafts_a_generator_another_party_leases_or_serves():
    """Spec review (K6a): a lease or another party's EaaS may name a
    generator; the ESCO's PPA draft leaves it with the site."""
    n = build_edge_15min()
    n.add("Generator", "chp", bus="site", carrier="solar", p_nom=2.0)
    n.add("Generator", "wind", bus="site", carrier="solar", p_nom=2.0)
    lease = {**LEASE, "asset_ids": ["chp"]}
    served = {**EAAS, "asset_ids": ["wind"]}
    r = _build("c_and_i", n, _commercial(contracts=[lease, served]))
    esco = r.config.participants[1].id
    assert esco == "BatteryCo"  # the site's battery-service provider
    r = _build("c_and_i", n, _commercial(contracts=[lease]))
    (ppa, eaas) = r.draft_contracts
    assert ppa["asset_ids"] == ["pv", "wind"] and eaas["asset_ids"] == ["bess"]
    assert _owners(r)["chp"] == "site" and _owners(r)["wind"] == "esco"
    other = {**served, "provider": "WindCo"}
    ppa_sun = {**PPA, "kind": "as_consumed_btm", "seller": "SunCo", "asset_ids": ["pv"]}
    r = _build("c_and_i", n, _commercial(contracts=[ppa_sun, lease, other]))
    assert _owners(r) == {
        "pv": "SunCo",
        "bess": "SunCo",
        "chp": "site",
        "wind": "site",
        "import": "site",
        "poc_site": "site",
    }
    assert [d["asset_ids"] for d in r.draft_contracts] == [["bess"]]


def test_a_new_party_id_never_takes_a_name_a_contract_already_uses():
    """GK B (K6a plan) #7: a lessor called "esco" stays the lessor; the ESCO
    is esco_2, and its battery draft leaves the leased battery alone."""
    lease = {**LEASE, "lessor": "esco"}
    r = _build("c_and_i", build_edge_15min(), _commercial(contracts=[lease]))
    assert [p.id for p in r.config.participants] == ["site", "esco_2"]
    assert _owners(r)["bess"] == "site"
    assert [d["type"] for d in r.draft_contracts] == ["ppa"]
    assert r.draft_contracts[0]["seller"] == "esco_2"
    tenant_lease = {**LEASE, "lessor": "IT_tenant"}
    r = _build("data_centre", build_edge_15min(), _commercial(contracts=[tenant_lease]))
    assert [p.id for p in r.config.participants] == ["site", "it_tenant_2"]


def test_c_and_i_leaves_a_store_with_the_site():
    n = build_edge_15min()
    n.add("Bus", "heat", carrier="AC")
    n.add("Link", "boiler", bus0="site", bus1="heat", p_nom=1.0)
    n.add("Store", "tank", bus="heat", e_nom=5.0)
    r = _build("c_and_i", n, _commercial())
    assert _owners(r)["tank"] == "site"
    assert [d["asset_ids"] for d in r.draft_contracts if d["type"] == "eaas"] == [
        ["bess"]
    ]
    assert "site_keeps_stores_eaas_cannot_name:tank" in r.notes


def test_c_and_i_needs_site_generation_or_a_battery():
    n = build_edge_15min()
    n.remove("Generator", "pv")
    n.remove("StorageUnit", "bess")
    with pytest.raises(T.TemplateRefused) as exc:
        T.build("c_and_i", n, _commercial())
    assert exc.value.code == "template_needs_site_generation_or_storage"


def test_c_and_i_with_only_a_battery_drafts_no_ppa():
    n = build_edge_15min()
    n.remove("Generator", "pv")
    r = _build("c_and_i", n, _commercial())
    assert [d["type"] for d in r.draft_contracts] == ["eaas"]


def test_c_and_i_refuses_to_draft_over_a_ppa_the_site_does_not_buy():
    ppa = {**PPA, "buyer": "Other AG"}
    with pytest.raises(T.TemplateRefused) as exc:
        T.build("c_and_i", build_edge_15min(), _commercial(contracts=[ppa]))
    assert exc.value.code == "template_conflicting_ppa"
    assert "c_and_i would draft" in str(exc.value)


# K6b (K6-PARTIES-1): IPP.
EXPORT_REF = {"id": "px", "version": 1, "hash": "abcdefabcdefabcd", "source": "test"}


def _exporting():
    """The edge site with an export Link, so it can carry an export price series."""
    n = build_edge_15min()
    n.add("Link", "export", bus0="poc", bus1="grid", p_nom=80.0)
    return n


def test_ipp_drafts_a_financial_ppa_to_a_corporate_offtaker_with_no_price():
    """No MWh paid twice: the draft settles (price − ref) against the site's own
    export price series, which the site alone is paid (IPP ticket 01, G2)."""
    commercial = _commercial(export_link="export", export_price_ref=EXPORT_REF)
    r = _build("ipp", _exporting(), commercial)
    assert [(p.id, p.name, p.role) for p in r.config.participants] == [
        ("site", "site", "site_owner"),
        ("offtaker", "Corporate offtaker", "offtaker"),
    ]
    assert _owners(r) == {
        "pv": "site",
        "bess": "site",
        "import": "site",
        "poc_site": "site",
        "export": "site",
    }
    assert r.config.splits == [] and r.config.export_revenue_to == "site_party"
    assert r.config.externals == list(T._DEFAULT_EXTERNALS)
    assert r.draft_contracts == [
        {
            "type": "ppa",
            "id": "ppa_draft",
            "kind": "pay_as_produced",
            "price": None,
            "tenor_years": 10,
            "seller": "site",
            "buyer": "offtaker",
            "asset_ids": ["pv"],
            "settlement": "financial",
            "reference_price": EXPORT_REF,
        }
    ]
    assert r.notes == ["draft_needs:ppa_draft:price"]
    assert commercial.contracts == []
    with pytest.raises(ValueError):  # unpriced: cannot be saved
        CommercialConfig.model_validate(
            {**commercial.model_dump(mode="json"), "contracts": r.draft_contracts}
        )
    saved = _saved(r, commercial).contracts[0]
    assert saved.settlement == "financial" and saved.suspend_on_negative_price is True


def test_ipp_without_an_export_price_drafts_nothing():
    """GK B (K6b plan) #1: a physical PPA sold off site would be paid again by
    the export tariff or the bill, so without the series there is no draft."""
    with pytest.raises(T.TemplateRefused) as exc:
        T.build("ipp", build_edge_15min(), _commercial())
    assert exc.value.code == "template_needs_export_price"
    assert str(exc.value) == (
        "The site has no export price, and the independent power producer template settles "
        "the offtaker's PPA against it. Set Export price in Commercial & parties, Markets & "
        "value streams, then build again."
    )


def test_ipp_takes_the_offtaker_from_the_ppa_the_site_sells():
    sold = {**PPA, "seller": "site", "buyer": "Acme Steel"}
    r = _build("ipp", build_edge_15min(), _commercial(contracts=[sold]))
    assert [(p.id, p.name, p.role) for p in r.config.participants] == [
        ("site", "site", "site_owner"),
        ("Acme Steel", "Acme Steel", "offtaker"),
    ]
    assert r.draft_contracts == [] and r.notes == []
    second = {**sold, "id": "ppa2", "buyer": "Other AG"}
    r = _build("ipp", build_edge_15min(), _commercial(contracts=[sold, second]))
    assert r.config.participants[1].id == "Acme Steel"
    assert r.notes == ["several_sold_ppas_first_used:ppa1,ppa2"]
    assert "Other AG" in r.config.externals
    r = _build("ipp", build_edge_15min(), _commercial(contracts=[second, sold]))
    assert r.config.participants[1].id == "Other AG"  # stored order, first wins
    assert r.notes == ["several_sold_ppas_first_used:ppa2,ppa1"]


def test_ipp_notes_a_sold_physical_ppa_the_export_price_also_pays():
    """GK B (101): a saved PPA the site sells is taken as saved; settled
    physically while the site earns the export price, the same MWh is paid
    twice, which the build says (the preflight's condition), never refuses."""
    export = {"export_link": "export", "export_price_ref": EXPORT_REF}
    physical = {**PPA, "seller": "site", "buyer": "Acme Steel"}
    r = _build("ipp", _exporting(), _commercial(contracts=[physical], **export))
    assert r.notes == ["sold_ppa_export_double_count:ppa1"] and r.draft_contracts == []
    financial = {**physical, "settlement": "financial", "reference_price": EXPORT_REF}
    r = _build("ipp", _exporting(), _commercial(contracts=[financial], **export))
    assert r.notes == []
    r = _build(
        "ipp",
        _exporting(),
        _commercial(contracts=[{**physical, "changes_dispatch": True}], **export),
    )
    assert r.notes == []  # the LP sees the contract
    r = _build("ipp", build_edge_15min(), _commercial(contracts=[physical]))
    assert r.notes == []  # no export earnings


def test_ipp_notes_a_sold_ppa_s_assets_off_the_site():
    sold = {
        **PPA,
        "seller": "site",
        "buyer": "Acme Steel",
        "asset_ids": ["pv", "far_pv"],
    }
    r = _build("ipp", build_edge_15min(), _commercial(contracts=[sold]))
    assert r.notes == ["ppa_assets_not_on_site:ppa1:far_pv"]


def test_ipp_notes_an_offtaker_that_is_a_default_external():
    sold = {**PPA, "seller": "site", "buyer": "retailer"}
    r = _build("ipp", build_edge_15min(), _commercial(contracts=[sold]))
    assert r.config.participants[1].id == "retailer"
    assert "retailer" not in r.config.externals
    assert r.notes == ["offtaker_is_default_external:retailer"]


def test_ipp_offtaker_id_never_collides_with_a_named_party():
    export = {"export_link": "export", "export_price_ref": EXPORT_REF}
    r = _build("ipp", _exporting(), _commercial(site_party="Offtaker", **export))
    assert [p.id for p in r.config.participants] == ["Offtaker", "offtaker_2"]
    assert r.draft_contracts[0]["buyer"] == "offtaker_2"
    lease = {**LEASE, "lessor": "offtaker"}
    r = _build("ipp", _exporting(), _commercial(contracts=[lease], **export))
    assert [p.id for p in r.config.participants] == ["site", "offtaker_2"]
    assert "offtaker" in r.config.externals


def test_ipp_needs_site_generation():
    n = build_edge_15min()
    n.remove("Generator", "pv")
    with pytest.raises(T.TemplateRefused) as exc:
        T.build("ipp", n, _commercial())
    assert exc.value.code == "template_needs_site_generation"
    assert "; " not in str(exc.value) and "ipp" not in str(exc.value)


def test_ipp_refuses_to_resell_generation_a_ppa_the_site_does_not_sell_covers():
    with pytest.raises(T.TemplateRefused) as exc:
        T.build("ipp", build_edge_15min(), _commercial(contracts=[PPA]))
    assert exc.value.code == "template_conflicting_ppa"
    assert str(exc.value) == (
        "Another party's PPA already covers the site's generation, so the independent power "
        "producer template cannot sell it to an offtaker. Remove that PPA, or make the site "
        "its seller, in Contracts & PPAs, then build again."
    )


def test_e_mobility_operator_owns_the_assets_and_the_host_is_paid_on_a_draft_lease():
    """K6-PARTIES-1, K6C-LEASE-1: the operator (the site) owns every site-side
    asset; the host pays the connection fees and is paid its revenue share on
    an unpriced lease naming the site's chargers and batteries."""
    commercial = _commercial()
    r = _build("e_mobility", build_edge_15min(), commercial)
    assert [(p.id, p.name, p.role) for p in r.config.participants] == [
        ("site", "site", "site_owner"),
        ("host", "Site host", "landlord"),
    ]
    assert _owners(r) == {
        "pv": "site",
        "bess": "site",
        "import": "site",
        "poc_site": "site",
    }
    assert [(s.stream, s.shares) for s in r.config.splits] == [
        ("connection", {"host": 1.0})
    ]
    assert r.config.export_revenue_to == "site_party"
    assert r.config.connection_fee_payee is None
    assert r.config.externals == list(T._DEFAULT_EXTERNALS)
    assert r.draft_contracts == [
        {
            "type": "lease",
            "id": "host_lease_draft",
            "lessor": "host",
            "lessee": "site",
            "annual_payment": None,
            "tenor_years": 10,
            "asset_ids": ["pv", "bess"],
        }
    ]
    assert commercial.contracts == []
    assert r.notes == [
        "host_pays_connection",
        "draft_needs:host_lease_draft:annual_payment",
    ]


def test_e_mobility_host_lease_draft_id_never_collides_with_a_saved_contract():
    taken = {
        **LEASE,
        "id": "host_lease_draft",
        "lessee": "someone_else",
        "asset_ids": ["ghost"],
    }
    r = T.build("e_mobility", build_edge_15min(), _commercial(contracts=[taken]))
    assert [d["id"] for d in r.draft_contracts] == ["host_lease_draft_2"]


def test_e_mobility_takes_the_host_from_a_saved_lease_to_the_site():
    """A rebuild after saving the priced draft drafts no second lease."""
    lease = {**LEASE, "lessor": "Car park AG", "asset_ids": ["bess", "ghost"]}
    r = _build("e_mobility", build_edge_15min(), _commercial(contracts=[lease]))
    assert [(p.id, p.name, p.role) for p in r.config.participants] == [
        ("site", "site", "site_owner"),
        ("Car park AG", "Car park AG", "landlord"),
    ]
    assert r.config.splits[0].shares == {"Car park AG": 1.0}
    assert r.draft_contracts == []
    assert set(_owners(r).values()) == {"site"}
    assert r.notes == ["host_pays_connection", "lease_assets_not_on_site:lease1:ghost"]
    own = {**LEASE, "lessor": "site", "lessee": "site", "asset_ids": ["ghost"]}
    r = T.build("e_mobility", build_edge_15min(), _commercial(contracts=[own]))
    assert r.config.participants[1].id == "host" and len(r.draft_contracts) == 1


@pytest.mark.parametrize("order", [("lease1", "lease2"), ("lease2", "lease1")])
def test_e_mobility_takes_the_first_of_several_saved_leases(order):
    leases = {
        "lease1": {**LEASE, "lessor": "Car park AG"},
        "lease2": {**LEASE, "id": "lease2", "lessor": "Mall GmbH", "asset_ids": ["pv"]},
    }
    r = _build(
        "e_mobility",
        build_edge_15min(),
        _commercial(contracts=[leases[i] for i in order]),
    )
    first = leases[order[0]]["lessor"]
    assert r.config.participants[1].id == first and r.config.splits[0].shares == {
        first: 1.0
    }
    assert r.draft_contracts == []
    assert r.notes == [
        "host_pays_connection",
        "several_host_leases_first_used:" + ",".join(order),
    ]


def test_e_mobility_notes_a_host_that_is_a_default_external():
    lease = {**LEASE, "lessor": "retailer"}
    r = _build("e_mobility", build_edge_15min(), _commercial(contracts=[lease]))
    assert r.config.participants[1].id == "retailer"
    assert "retailer" not in r.config.externals
    assert r.notes == ["host_pays_connection", "host_is_default_external:retailer"]


@pytest.mark.parametrize(
    "lessor,lessee", [("site", "Car park AG"), ("Bank AG", "Car park AG")]
)
def test_e_mobility_refuses_a_lease_over_a_site_asset_the_site_does_not_take(
    lessor, lessee
):
    """GK B (101), K6c: a lease the site grants, or one between two other
    parties, over a site asset leaves the operator's ownership unclear."""
    other = {**LEASE, "id": "lease9", "lessor": lessor, "lessee": lessee}
    for contracts in ([other], [LEASE, other]):
        with pytest.raises(T.TemplateRefused) as e:
            T.build("e_mobility", build_edge_15min(), _commercial(contracts=contracts))
        assert e.value.code == "template_conflicting_lease"
        assert "_" not in str(e.value) and "; " not in str(e.value)
    off_site = {**other, "asset_ids": ["ghost"]}  # names no site asset
    assert T.build(
        "e_mobility", build_edge_15min(), _commercial(contracts=[off_site])
    ).draft_contracts


def test_e_mobility_host_id_never_collides_with_a_named_party():
    r = _build("e_mobility", build_edge_15min(), _commercial(site_party="Host"))
    assert [p.id for p in r.config.participants] == ["Host", "host_2"]
    assert r.draft_contracts[0]["lessor"] == "host_2"
    ppa = {**PPA, "seller": "host"}
    r = _build("e_mobility", build_edge_15min(), _commercial(contracts=[ppa]))
    assert [p.id for p in r.config.participants] == ["site", "host_2"]
    assert r.config.splits[0].shares == {"host_2": 1.0}
    assert "host" in r.config.externals


def test_e_mobility_host_owns_nothing_and_the_meter_links_stay_with_the_site():
    """GK B (K6c): the host owns nothing, not even the leased assets, and the
    lease never names a meter link."""
    r = T.build("e_mobility", build_edge_15min(), _commercial())
    assert "host" not in _owners(r).values()
    sides = P.classify_buses(build_edge_15min(), _commercial())
    assert sides.meter_links and all(_owners(r)[m] == "site" for m in sides.meter_links)
    assert not set(r.draft_contracts[0]["asset_ids"]) & set(sides.meter_links)


def test_e_mobility_lease_names_no_fuel_supply():
    """A fuel bought for conversion is not a charger: the site owns it, the
    lease does not name it."""
    n = build_edge_15min()
    n.add("Carrier", "gas")
    n.add("Bus", "gas_site", carrier="gas")
    n.add(
        "Generator",
        "gas_supply",
        bus="gas_site",
        carrier="gas",
        p_nom=10.0,
        marginal_cost=30.0,
    )
    n.add("Link", "chp", bus0="gas_site", bus1="site", p_nom=5.0, efficiency=0.4)
    commercial = _commercial()
    assert ("Generator", "gas_supply") in T._site(n, commercial).assets
    assert P.is_fuel_supply(n, commercial, "gas_supply")
    r = T.build("e_mobility", n, commercial)
    assert "gas_supply" not in r.draft_contracts[0]["asset_ids"]
    assert "chp" in r.draft_contracts[0]["asset_ids"]
    assert _owners(r)["gas_supply"] == "site"


def test_e_mobility_with_only_its_grid_connection_is_refused():
    """GK B (101), K6c #1: the PoC → site connection Link is the host's
    connection, never a charger: a site with nothing else has no lease."""
    n = build_edge_15min()
    n.remove("Generator", "pv")
    n.remove("StorageUnit", "bess")
    commercial = _commercial()
    assert [a for _c, a in T._site(n, commercial).assets] == ["import", "poc_site"]
    with pytest.raises(T.TemplateRefused) as e:
        T.build("e_mobility", n, commercial)
    assert e.value.code == "template_needs_site_assets"


def test_e_mobility_lease_names_no_network_branch():
    """A lease names generators, storage and links only (`lp_bindings`); a
    site-side Line stays with the site, off the lease."""
    n = build_edge_15min()
    n.add("Bus", "site2", carrier="AC", v_nom=20.0)
    n.add("Line", "feeder", bus0="site", bus1="site2", x=0.1, r=0.01, s_nom=50.0)
    commercial = _commercial()
    assert ("Line", "feeder") in T._site(n, commercial).assets
    r = T.build("e_mobility", n, commercial)
    assert "feeder" not in r.draft_contracts[0]["asset_ids"]
    assert _owners(r)["feeder"] == "site"


def test_a_rebuild_keeps_the_host_s_connection_split_unless_a_stored_one_names_it():
    """GK B (K6b plan) #6: the template's connection split goes through
    `carry_splits` as the data centre's bill split does."""
    built = T.build("e_mobility", build_edge_15min(), _commercial()).config
    split = lambda stream, shares: {"stream": stream, "shares": shares}  # noqa: E731
    parts = [p.model_dump() for p in built.participants]
    stored = {
        "participants": parts,
        "splits": [split("connection", {"site": 0.5, "host": 0.5})],
    }
    out, notes = P.carry_splits(built, stored)
    assert [(x.stream, x.shares) for x in out.splits] == [
        ("connection", {"site": 0.5, "host": 0.5})
    ]
    assert notes == []  # the stored split won
    for nothing in (None, {"participants": parts}):
        out, notes = P.carry_splits(built, nothing)
        assert [(x.stream, x.shares) for x in out.splits] == [
            ("connection", {"host": 1.0})
        ]
        assert notes == ["split_from_template:connection"]
    assert (
        "host_pays_connection"
        in T.build("e_mobility", build_edge_15min(), _commercial()).notes
    )


def test_e_mobility_without_a_charger_or_battery_to_lease_is_refused():
    """GK B (K6c): never a host that only carries the connection cost."""
    with pytest.raises(T.TemplateRefused) as e:
        T.build("e_mobility", build_edge_15min(), _commercial(poc_link="nope"))
    assert e.value.code == "template_needs_site_assets"
    assert "_" not in str(e.value) and "; " not in str(e.value)
    assert "site host's lease" in str(e.value)


def test_an_unknown_template_is_refused():
    with pytest.raises(T.TemplateRefused) as exc:
        T.build("co_op", build_edge_15min(), _commercial())
    assert exc.value.code == "template_unknown"


# ── edited / stale / outdated disclosures ──────────────────────────────────


def test_an_untouched_template_is_neither_edited_nor_stale():
    n = build_edge_15min()
    r = T.build("single_owner", n, _commercial())
    assert T.template_status(r.config, n, _commercial()) == []


def test_editing_a_built_config_is_disclosed():
    n = build_edge_15min()
    r = T.build("single_owner", n, _commercial())
    edited = r.config.model_copy(update={"export_revenue_to": "asset_owner"})
    assert T.template_status(edited, n, _commercial()) == ["template_edited"]


def test_reordering_or_restating_a_default_is_not_an_edit():
    """Review #8: canonical order, defaults left out."""
    commercial = _commercial(contracts=[PPA])
    n = build_edge_15min()
    r = T.build("btm_ppa", n, commercial)
    raw = r.config.model_dump(mode="json")
    raw["participants"].reverse()
    raw["asset_owners"].reverse()
    raw["externals"].reverse()
    raw["tariff_payees"] = []
    assert T.template_status(ValueFlowConfig.model_validate(raw), n, commercial) == []


def test_a_changed_network_makes_the_template_stale():
    n = build_edge_15min()
    r = T.build("single_owner", n, _commercial())
    n.add("Generator", "pv_new", bus="site", carrier="solar", p_nom=1.0)
    assert T.template_status(r.config, n, _commercial()) == ["template_stale"]


def test_a_changed_contract_makes_the_template_stale_a_repricing_does_not():
    """Review #9: the builder reads parties and assets, not prices."""
    n = build_edge_15min()
    r = T.build("btm_ppa", n, _commercial(contracts=[PPA]))
    repriced = _commercial(contracts=[{**PPA, "price": 35.0}])
    assert T.template_status(r.config, n, repriced) == []
    moved = _commercial(contracts=[{**PPA, "seller": "SunCo"}])
    assert T.template_status(r.config, n, moved) == ["template_stale"]
    assert T.template_status(
        r.config, n, _commercial(contracts=[PPA], poc_link="poc_site")
    ) == ["template_stale"]


def test_an_unsaved_draft_is_a_changed_input():
    n = build_edge_15min()
    r = T.build("btm_ppa", n, _commercial())
    assert T.template_status(r.config, n, _commercial()) == ["template_stale"]
    assert T.template_status(r.config, n, _saved(r, _commercial())) == []


@pytest.mark.parametrize("name", ["data_centre", "c_and_i", "e_mobility", "ipp"])
def test_a_sector_template_is_edited_stale_and_outdated_as_the_others(name):
    n, commercial = build_edge_15min(), _commercial()
    if name == "ipp":  # its draft settles on the export price
        n, commercial = (
            _exporting(),
            _commercial(export_link="export", export_price_ref=EXPORT_REF),
        )
    r = T.build(name, n, commercial)
    saved = _saved(r, commercial)
    assert T.template_status(r.config, n, saved) == []
    edited = r.config.model_copy(update={"connection_fee_payee": "tso"})
    assert T.template_status(edited, n, saved) == ["template_edited"]
    n.add("Generator", "pv_new", bus="site", carrier="solar", p_nom=1.0)
    assert T.template_status(r.config, n, saved) == ["template_stale"]
    old = r.config.model_copy(update={"template_version": f"{name}@0"})
    assert "template_outdated" in T.template_status(old, n, saved)


def test_a_config_built_by_an_older_builder_is_outdated():
    n = build_edge_15min()
    r = T.build("single_owner", n, _commercial())
    old = r.config.model_copy(update={"template_version": "single_owner@1"})
    assert "template_outdated" in T.template_status(old, n, _commercial())


def test_a_custom_config_has_no_template_status():
    assert T.template_status(ValueFlowConfig(), build_edge_15min(), _commercial()) == []


# ── the route ──────────────────────────────────────────────────────────────


@pytest.fixture
def site(client, install_network):
    install_network(build_edge_15min(), name="tpl_site")
    r = client.put(
        "/api/simulation/solver_config",
        json={"commercial": _commercial().model_dump(mode="json")},
    )
    assert r.status_code == 200, r.text
    return client


def test_the_template_route_builds_without_saving(site):
    r = site.post("/api/simulation/value_flows/template", json={"template": "btm_ppa"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["config"]["template"] == "btm_ppa"
    assert body["draft_contracts"] and body["draft_contracts"][0]["type"] == "ppa"
    stored = site.get("/api/simulation/solver_config").json()["commercial"]
    assert stored["value_flows"] is None and stored["contracts"] == []


def test_an_unpriced_draft_cannot_be_saved(site):
    body = site.post(
        "/api/simulation/value_flows/template", json={"template": "btm_ppa"}
    ).json()
    stored = site.get("/api/simulation/solver_config").json()["commercial"]
    stored.pop("value_flows", None)
    r = site.put(
        "/api/simulation/solver_config",
        json={"commercial": {**stored, "contracts": body["draft_contracts"]}},
    )
    assert r.status_code == 422, r.text


def test_the_e_mobility_draft_lease_cannot_be_saved_unpriced(site):
    body = site.post(
        "/api/simulation/value_flows/template", json={"template": "e_mobility"}
    ).json()
    (draft,) = body["draft_contracts"]
    assert draft["type"] == "lease" and draft["annual_payment"] is None
    stored = site.get("/api/simulation/solver_config").json()["commercial"]
    stored.pop("value_flows", None)
    r = site.put(
        "/api/simulation/solver_config",
        json={"commercial": {**stored, "contracts": [*stored["contracts"], draft]}},
    )
    assert r.status_code == 422, r.text
    assert "annual_payment" in r.text


def test_the_template_route_reads_the_enabled_dsr_buses(site):
    """Only buses the solve actually enables (price > 0, share > 0) count."""

    def notes():
        r = site.post(
            "/api/simulation/value_flows/template", json={"template": "dso_developer"}
        )
        assert r.status_code == 200, r.text
        return r.json()["notes"]

    assert "dsr_not_enabled:site" in notes()
    r = site.put("/api/simulation/solver_config", json={"dsr_buses": ["site"]})
    assert r.status_code == 200, r.text
    assert "dsr_not_enabled:site" in notes()  # share and price still 0
    r = site.put(
        "/api/simulation/solver_config",
        json={"dsr_price_eur_per_mwh": 40.0, "dsr_share_of_load": 0.1},
    )
    assert r.status_code == 200, r.text
    assert "dsr_not_enabled:site" not in notes()


def test_the_template_route_refuses_during_a_solve(site, monkeypatch):
    """Round 2 #10: a solve's VoLL/DSR slacks are on the live network while it
    runs — a build then would own them."""
    import routers.simulation as S

    monkeypatch.setattr(S, "_solver_in_flight_ctx", lambda ctx: True)
    r = site.post(
        "/api/simulation/value_flows/template", json={"template": "single_owner"}
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "solver_in_flight"


def test_the_template_route_refusals(site, client, install_network):
    r = site.post(
        "/api/simulation/value_flows/template", json={"template": "energy_hub"}
    )
    assert (
        r.status_code == 409
        and r.json()["detail"]["code"] == "template_needs_group_contract"
    )
    r = site.post("/api/simulation/value_flows/template", json={"template": "nope"})
    assert r.status_code == 422
    install_network(build_edge_15min(), name="tpl_bare")
    r = client.post(
        "/api/simulation/value_flows/template", json={"template": "single_owner"}
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_commercial_config"


# ── end to end on V1, through the routes (review #1–#3) ────────────────────


def _v1_hub():
    from tests.test_value_flow_reconciliation import _network

    n = _network()
    n.add("Bus", "poc2", carrier="AC")
    n.add("Link", "import2", bus0="grid", bus1="poc2", p_nom=10.0, carrier="AC")
    n.add(
        "Generator", "pv2", bus="poc2", carrier="solar", p_nom=3.0, capital_cost=1000.0
    )
    n.add("Load", "load2", bus="poc2", p_set=1.0)
    return n


def _v1(contracts, **extra):
    from tests.test_value_flow_reconciliation import _commercial as v1

    out = v1(vf=None, contracts=contracts)
    out.pop("value_flows")
    out.update(extra)
    return out


_DSR = {"dsr_price_eur_per_mwh": 40.0, "dsr_share_of_load": 0.1, "dsr_buses": ["site"]}
_HUB = {
    "group_contract": "hub",
    "group_members": ["import", "import2"],
    "group_cap_mw": 60.0,
}
E2E = {  # case: (template, contracts, hub network, solver patch, drafts expected)
    "single_owner": ("single_owner", [PPA, LEASE], False, None, 0),
    "btm_ppa": ("btm_ppa", [PPA, LEASE], False, None, 0),
    "btm_ppa_drafted": ("btm_ppa", [LEASE], False, None, 1),
    "landlord_tenant": ("landlord_tenant", [PPA, LEASE], False, None, 0),
    "landlord_tenant_drafted": ("landlord_tenant", [PPA], False, None, 1),
    "dso_developer": ("dso_developer", [PPA, LEASE], False, _DSR, 1),
    "energy_hub": ("energy_hub", [PPA, LEASE], True, None, 0),
    "data_centre": ("data_centre", [PPA, LEASE], False, None, 0),
    "c_and_i": ("c_and_i", [PPA, LEASE], False, None, 0),
    "c_and_i_drafted": ("c_and_i", [PPA], False, None, 1),
    "ipp_drafted": ("ipp", [LEASE], False, None, 1),
    "e_mobility_drafted": ("e_mobility", [PPA], False, None, 1),
    "single_owner_ppa": ("single_owner", [PPA], False, None, 0),  # e_mobility's twin
}


@pytest.mark.live_solve
@pytest.mark.parametrize("case", list(E2E))
def test_a_template_saved_through_the_routes_solves_and_closes_the_ledger(
    case, client, install_network, session_ctx
):
    """POST template → price and save the drafts → PUT value_flows (If-Match)
    → solve on the session → the ledger closes (conservation ok) and the
    stored config reads as neither edited nor stale."""
    _e2e(case, client, install_network, session_ctx)


@pytest.mark.live_solve
def test_c_and_i_puts_the_battery_s_value_on_one_party_only(
    client, install_network, session_ctx
):
    """GK B (K6a plan) #4: the ESCO owns the battery and sells it as a
    service. V1, 672 quarter-hours = 168 h of 2030 (8760 h); the drafted EaaS
    is priced at 30 000 EUR/yr. The site pays the fee and keeps the bill (the
    battery's savings); the ESCO pays the battery's capex and O&M and, as owner
    under `export_revenue_to="asset_owner"`, is paid its export. No battery
    value reaches both, or neither."""
    body, ledger, n = _e2e("c_and_i_drafted", client, install_network, session_ctx)
    esco = "Solar BV"  # the seller of V1's PPA
    assert float(n.snapshot_weightings.generators.sum()) == 168.0
    lines = [ln for p in ledger.periods for ln in ledger.periods[p]]
    fees = [ln for ln in lines if ln.value_stream == "eaas_fee"]
    assert [(ln.payer, ln.payee, ln.contract_id) for ln in fees] == [
        ("site", esco, "eaas_draft")
    ]
    assert sum(ln.amount for ln in fees) == pytest.approx(
        30_000.0 * 168 / 8760
    )  # 575.34
    battery = [ln for ln in lines if ln.asset == "bess"]
    assert battery and {ln.payer for ln in battery} == {esco}  # capex, O&M: the owner
    assert {ln.value_stream for ln in battery} <= {"capex", "fom", "vom"}
    exports = [ln for ln in lines if ln.value_stream == "energy_export"]
    assert exports and {ln.payee for ln in exports} == {esco}  # never also the site
    bill = [
        ln for ln in lines if ln.source == "bill" and ln.value_stream != "energy_export"
    ]
    assert bill and {ln.payer for ln in bill} == {"site"}  # savings: the site's


@pytest.mark.live_solve
def test_ipp_settles_its_financial_ppa_once_against_the_export_price(
    client, install_network, session_ctx
):
    """GK B (K6b plan) #1: no MWh is paid twice. V1 has an export price series,
    so the drafted PPA is financial against it, priced at 20 EUR/MWh (FILL).
    Per snapshot t (weight w_t): the PPA settles (20 − ref_t) × pv_t × w_t
    between the site (producer) and the offtaker, skipped where ref_t < 0
    (the clause); the site alone is paid the export price on what it exports.
    On V1 the sum Σ (ref_t − 20) × pv_t × w_t is 21 373.24 EUR, so the site
    pays the offtaker on balance (price below the reference)."""
    import numpy as np

    body, ledger, n = _e2e("ipp_drafted", client, install_network, session_ctx)
    lines = [ln for p in ledger.periods for ln in ledger.periods[p]]
    ppa = [ln for ln in lines if ln.contract_id == "ppa_draft"]
    assert {(ln.value_stream, ln.payer, ln.payee) for ln in ppa} == {
        ("ppa_settlement", "site", "offtaker")
    }
    w = n.snapshot_weightings.objective.to_numpy(float)
    ref = n.links_t["ic_export_price"]["export"].to_numpy(float)
    pv = np.clip(n.generators_t.p["pv"].to_numpy(float), 0, None)
    hand = float((w * pv * np.where(ref >= 0, ref - 20.0, 0.0)).sum())
    # Float sums in a different order: equal to the cent, not bit for bit.
    assert sum(ln.amount for ln in ppa) == pytest.approx(hand, abs=0.005)
    assert hand == pytest.approx(21_373.24, abs=0.005)
    # The export price is paid once, by the market, to the site: never to the offtaker.
    exports = [ln for ln in lines if ln.source == "export_price"]
    assert {(ln.payer, ln.payee) for ln in exports} == {("market", "site")}
    got = sum(ln.amount for ln in exports)
    assert got == pytest.approx(
        float((w * n.links_t.p0["export"].to_numpy(float) * ref).sum()), abs=0.005
    )
    # The offtaker appears on no other line: no bill, asset or export value.
    assert {ln.contract_id for ln in lines if "offtaker" in (ln.payer, ln.payee)} == {
        "ppa_draft"
    }
    # Net per party over the PPA alone: site −21 373.24, offtaker +21 373.24.
    net = {"site": 0.0, "offtaker": 0.0}
    for ln in ppa:
        net[ln.payer] -= ln.amount
        net[ln.payee] += ln.amount
    assert net == pytest.approx({"site": -21_373.24, "offtaker": 21_373.24}, abs=0.005)


@pytest.mark.live_solve
def test_e_mobility_host_lease_is_a_payment_only(client, install_network, session_ctx):
    """K6C-LEASE-1, GK B (K6c): the lease naming the site's assets moves money
    only. V1, 168 h of 2030 (8760 h); the drafted lease is priced at
    50 000 EUR/yr (FILL), so the site pays the host 50 000 × 168 / 8760 =
    958.90. The host also pays the site the whole connection charge (the
    `connection: {host: 1.0}` split): V1's firm fee is 45 EUR/kW/yr on the
    import Link's solved capacity, 45 000 × 168 / 8760 × p_nom_opt. Every
    asset's capex, O&M and export, and every bill line, stay with the
    operator (the site); the host is on no other line, so nothing is counted
    for both parties."""
    from tests.test_value_flow_reconciliation import _network

    body, ledger, n = _e2e("e_mobility_drafted", client, install_network, session_ctx)
    assert float(n.snapshot_weightings.generators.sum()) == 168.0
    lease = body["draft_contracts"][0]
    assert (lease["lessor"], lease["lessee"], lease["asset_ids"]) == (
        "host",
        "site",
        ["pv", "bess"],
    )
    # The lease changes no owner and no export payee: byte for byte as a
    # build of the same site with no host (single owner).
    plain = T.build(
        "single_owner", _network(), CommercialConfig.model_validate(_v1([PPA]))
    ).config.model_dump(mode="json")
    assert json.dumps(body["config"]["asset_owners"]) == json.dumps(
        plain["asset_owners"]
    )
    assert body["config"]["export_revenue_to"] == plain["export_revenue_to"]
    lines = [ln for p in ledger.periods for ln in ledger.periods[p]]
    paid = [ln for ln in lines if ln.contract_id == "host_lease_draft"]
    assert [(ln.value_stream, ln.payer, ln.payee, ln.asset) for ln in paid] == [
        ("lease", "site", "host", None)
    ]
    rent = 50_000 * 168 / 8760  # 958.90
    assert sum(ln.amount for ln in paid) == pytest.approx(rent)
    # Ownership and asset value stay with the operator, leased assets included.
    on_assets = [ln for ln in lines if ln.asset is not None]
    assert {ln.asset for ln in on_assets} >= {"pv", "bess"}
    assert {
        ln.payer for ln in on_assets if ln.value_stream in ("capex", "fom", "vom")
    } == {"site"}
    exports = [ln for ln in lines if ln.value_stream == "energy_export"]
    assert exports and {ln.payee for ln in exports} == {"site"}
    # The connection: the site pays the DSO; the host pays the site all of it back.
    fee = 45_000 * 168 / 8760 * float(n.links.at["import", "p_nom_opt"])
    fees = [ln for ln in lines if ln.source == "connection"]
    recharge = [ln for ln in lines if "split:connection" in ln.flags]
    assert fees and {(ln.payer, ln.payee) for ln in fees} == {("site", "dso")}
    assert sum(ln.amount for ln in fees) == pytest.approx(fee)
    assert {(ln.payer, ln.payee) for ln in recharge} == {("host", "site")}
    assert sum(ln.amount for ln in recharge) == pytest.approx(fee)
    # The host is on the lease payment and the connection recharge, and on no
    # capex, O&M, export, bill or asset line.
    host = [ln for ln in lines if "host" in (ln.payer, ln.payee)]
    assert sorted(map(id, host)) == sorted(map(id, paid + recharge))
    assert {(ln.source, ln.value_stream) for ln in host} == {
        ("contract", "lease"),
        ("split", "network_capacity"),
    }
    assert not [ln for ln in host if ln.asset is not None]
    # Each payment counted once: the host's net over every line it is on is
    # the rent less the fee it carries, and the site's net moves by the
    # opposite against the same site solved with no host (single owner; the
    # lease and the split change no dispatch).
    net = _nets(lines)
    assert net["host"] == pytest.approx(rent - fee, rel=1e-12)
    _b, alone, _n = _e2e("single_owner_ppa", client, install_network, session_ctx)
    assert net["site"] - _nets([ln for p in alone.periods for ln in alone.periods[p]])[
        "site"
    ] == pytest.approx(fee - rent, rel=1e-9)


def _nets(lines) -> dict[str, float]:
    net: dict[str, float] = {}
    for ln in lines:
        net[ln.payer] = net.get(ln.payer, 0.0) - ln.amount
        net[ln.payee] = net.get(ln.payee, 0.0) + ln.amount
    return net


def test_every_chat_surface_names_the_registered_templates():
    """GK B (99) ruling 7: a new template is offered wherever chat lists them."""
    import typing

    from harness.catalogue import TOOLS

    names = list(T.TEMPLATES)
    tool = next(t for t in TOOLS if t["name"] == "define_participants")
    assert tool["input_schema"]["properties"]["template"]["enum"] == names
    assert "`template` (" + ", ".join(names) + " —" in tool["description"]
    literal = typing.get_args(ValueFlowConfig.model_fields["template"].annotation)
    assert list(literal) == [*names, "custom"]


def test_the_party_designer_words_every_registered_template():
    """UX (K6a plan) #3: every template the backend builds has board words in
    the picker's map and one picker group, so the id never shows."""
    import re

    src = (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "pages"
        / "commercial"
        / "designerModel.ts"
    ).read_text()
    words = src.split("TEMPLATE_WORDS: Record<TemplateName, string> = {", 1)[1].split(
        "}", 1
    )[0]
    worded = dict(re.findall(r"^\s*(\w+): '([^']+)',$", words, re.M))
    assert list(worded) == list(T.TEMPLATES)
    assert not any("_" in w for w in worded.values())
    listed = re.search(r"export const TEMPLATES = \[([^\]]*)\]", src).group(1)
    assert re.findall(r"'(\w+)'", listed) == list(T.TEMPLATES)


def test_the_party_designer_words_every_template_note():
    """UX review-ux (bh): every note code a builder (or the split carry-over)
    emits has a sentence in the designer's word map, keyed by the full code."""
    import re

    root = Path(__file__).resolve().parents[1]
    codes = set()
    for src in (
        root / "services" / "commercial" / "value_flow_templates.py",
        root / "services" / "commercial" / "participants.py",
    ):
        text = src.read_text()
        if src.name == "participants.py":
            text = text.split("def carry_splits", 1)[1].split("\ndef ", 1)[0]
        codes |= set(
            re.findall(r'notes(?: \+=|\.append\()\s*\[?\s*f?"([a-z_]+)[:"]', text)
        )
        codes |= set(re.findall(r'notes(?:: list\[str\])? = \[f?"([a-z_]+)[:"]', text))
    words = (
        root.parent / "frontend" / "src" / "pages" / "commercial" / "templateNotes.ts"
    ).read_text()
    worded = set(re.findall(r"^  (\w+): (?:\(\)|a) =>", words, re.M)) | {"draft_needs"}
    assert len(codes) >= 18, sorted(codes)
    assert codes <= worded, sorted(codes - worded)


def _e2e(case, client, install_network, session_ctx):
    import routers.results as R
    import routers.simulation as sim_router
    from services.results.value_flows import value_flow_ledger
    from services.solver_service import run_simulation
    from tests.test_value_flow_reconciliation import _network

    name, contracts, hub, solver, n_drafts = E2E[case]
    n = _v1_hub() if hub else _network()
    install_network(n, name=f"tpl_e2e_{case}")
    commercial = _v1(contracts, **(_HUB if hub else {}))
    if hub:
        commercial.pop("connection")
    price = n.links_t["ic_export_price"]["export"]
    ref = client.post(
        "/api/library/series",
        json={
            "name": f"px_{case}",
            "timestamps": [t.isoformat() for t in n.snapshots],
            "values": [float(v) for v in price],
            "meta": {"source": "test"},
        },
    )
    assert ref.status_code in (200, 201), ref.text
    commercial["export_price_ref"] = ref.json()
    r = client.put("/api/simulation/solver_config", json={"commercial": commercial})
    assert r.status_code == 200, r.text
    if solver:
        r = client.put("/api/simulation/solver_config", json=solver)
        assert r.status_code == 200, r.text

    r = client.post("/api/simulation/value_flows/template", json={"template": name})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["draft_contracts"]) == n_drafts, body
    assert not any(x.startswith("dsr_not_enabled") for x in body["notes"])
    if body["draft_contracts"]:
        stored = copy.deepcopy(
            client.get("/api/simulation/solver_config").json()["commercial"]
        )
        stored.pop("value_flows", None)
        stored["contracts"] = [*stored["contracts"], *_priced(body["draft_contracts"])]
        r = client.put("/api/simulation/solver_config", json={"commercial": stored})
        assert r.status_code == 200, r.text
    tag = client.get("/api/simulation/commercial/value_flows").json()["digest"]
    r = client.put(
        "/api/simulation/commercial/value_flows",
        json={"value_flows": body["config"]},
        headers={"If-Match": tag},
    )
    assert r.status_code == 200, r.text

    ctx = session_ctx(client)
    cfg = ctx.solver_state["solver_config"]
    vf = ValueFlowConfig.model_validate(cfg.commercial["value_flows"])
    assert (
        T.template_status(
            vf, ctx.network, CommercialConfig.model_validate(cfg.commercial)
        )
        == []
    )
    status, cond = run_simulation(
        cfg,
        ctx.network,
        ctx.mutation_lock,
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **k: None,
    )
    assert status in ("ok", "optimal"), (status, cond)
    sim_router._state["solver_config"] = cfg
    got = value_flow_ledger(ctx.network, cfg, result_df=R._result_df)
    assert got is not None
    _inputs, _vf, ledger, res = got
    bad = {
        p: [c for c in res.periods[p].checks if c["ok"] is not True]
        for p in res.periods
    }
    assert res.ok is True, bad
    if n_drafts:
        drafted = {
            ln.contract_id
            for p in ledger.periods
            for ln in ledger.periods[p]
            if ln.contract_id
        }
        assert body["draft_contracts"][0]["id"] in drafted
    return body, ledger, ctx.network


def test_a_product_slack_is_never_an_owned_asset():
    """Grid-to-process ticket 06: the buy-in and the shortfall on a product bus are LP terms, found by their
    `process_role` column; no template gives them an owner (so the case asks them for no COD)."""
    n = build_edge_15min()
    n.add("Bus", "nh3", carrier="NH3")
    n.add("Link", "hb", bus0="site", bus1="nh3", p_nom=1.0, efficiency=4.0)
    n.add("Load", "nh3_delivery", bus="nh3", p_set=1.0)
    n.add(
        "Generator",
        "grey",
        bus="nh3",
        carrier="NH3 import",
        p_nom=1.0,
        marginal_cost=97.0,
    )
    n.add(
        "Generator",
        "short",
        bus="nh3",
        carrier="NH3 shortfall",
        p_nom=1.0,
        marginal_cost=155.0,
    )
    n.generators["process_role"] = ""
    n.generators.loc[["grey", "short"], "process_role"] = ["buy_in", "shortfall"]
    cfg = _build("single_owner", n, _commercial()).config
    owned = {(o.component, o.asset_id) for o in cfg.asset_owners}
    assert ("Link", "hb") in owned
    assert "offtaker" in cfg.externals  # the shortfall's payee
    assert not {("Generator", "grey"), ("Generator", "short")} & owned
