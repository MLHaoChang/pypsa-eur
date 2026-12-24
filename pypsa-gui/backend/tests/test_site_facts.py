# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The site facts (package G, G1): what each load of a site is, from the template's own statement, never from a name.

Hand-listed per template, not read from ``SITE_LOADS``.
"""

from __future__ import annotations

import json
import pathlib
import sys

import pypsa
import pytest

from gridspine.ingest import campus
from gridspine.producers.campus import draft_campus
from services import site_facts as S

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "project_templates"))
import eh_site  # noqa: E402
import eh_templates as T  # noqa: E402

from tests._year_base import build_for_solve  # noqa: E402

DC = {"it_load": "it", "cooling": "cooling", "offices": "offices"}
ISLAND = {"residential": "residential", "hospital_load": "hospital"}
HUB = {"process_load": "process", "electrolyser": "electrolysis"}
NEW = {f"electrolyser_new_{y}": "electrolysis" for y in (2027, 2030, 2035)}
KINDS = {
    "eh_datacenter": DC,
    "eh_datacenter_staged": DC,
    "eh_microgrid": ISLAND,
    "eh_microgrid_staged": ISLAND,
    "eh_h2_hub": HUB,
    "eh_h2_hub_staged": HUB | NEW,
    "eh_ammonia_staged": HUB | NEW | {"haber_bosch": "process"},
    "eh_concentrator_staged": dict.fromkeys(
        ("crusher", "mill_1", "mill_2", "mill_3", "flotation", "flotation_2035"),
        "process",
    )
    | {"site_services": "other"},
    "eh_ipp_hybrid": {},
}


def _marker(tid):
    return json.loads(
        (HERE / "project_templates" / tid / "eh_template.json").read_text()
    )


def _sized(n):
    """``n`` with a size for every element it would build, so that a draft holds each of them (no solve)."""
    for table, col in (("generators", "p_nom"), ("links", "p_nom"), ("storage_units", "p_nom"), ("stores", "e_nom")):  # fmt: skip
        df = getattr(n, table)
        df[f"{col}_opt"] = df[col].where(df[col] > 0, 5.0)
    return n


@pytest.fixture(scope="module")
def networks():
    return {}


def _network(networks, tid):
    if tid not in networks:
        networks[tid] = _sized(build_for_solve(T, tid))
    return networks[tid]


def test_every_template_is_listed_here():
    assert set(KINDS) == set(T.BUILDERS)


def test_the_kinds_are_the_campus_files():
    assert S.LOAD_KINDS == campus.LOAD_KINDS


@pytest.mark.parametrize("tid", sorted(KINDS))
def test_each_electrical_load_of_a_template_has_its_kind(networks, tid):
    n = _network(networks, tid)
    units = draft_campus(n).spec["campus"]["units"]
    loads = {u: d["pypsa_name"] for u, d in units.items() if d["kind"] == "load"}
    assert set(loads.values()) == set(KINDS[tid])
    assert _kinds(_marker(tid), n, units) == {
        u: KINDS[tid][name] for u, name in loads.items()
    }


@pytest.mark.parametrize("tid", sorted(set(KINDS) - {"eh_ipp_hybrid"}))
def test_a_project_made_before_the_block_reads_its_templates(networks, tid):
    n, marker = _network(networks, tid), _marker(tid)
    old = {k: v for k, v in marker.items() if k != "site"}
    assert S.load_facts(old, n) == S.load_facts(marker, n)
    assert any(f.kind for f in S.load_facts(old, n))


def _net(loads=(), links=(), periods=()):
    n = pypsa.Network()
    n.add("Bus", "b")
    if periods:
        n.set_investment_periods(list(periods))
    for x in loads:
        n.add("Load", x, bus="b")
    for x in links:
        n.add("Link", x, bus0="b", bus1="b")
    return n


def _kinds(marker, n, units):
    return S.kinds_of_units(S.kinds_by_name(marker, n), units)


def _unit(name, **more):
    return {"kind": "load", "pypsa_name": name, **more}


def test_a_load_the_user_renamed_or_added_is_not_stated():
    n = _net(["it_load_2", "server_hall"])
    units = {"A": _unit("it_load_2"), "B": _unit("server_hall")}
    assert _kinds(_marker("eh_datacenter"), n, units) == {}
    assert {f.kind for f in S.load_facts(_marker("eh_datacenter"), n)} == {None}


def test_a_name_that_is_a_load_and_a_link_is_not_stated():
    n = _net(["electrolyser", "process_load"], ["electrolyser"])
    units = {"E": _unit("electrolyser"), "P": _unit("process_load")}
    assert _kinds(_marker("eh_h2_hub"), n, units) == {"P": "process"}


def test_a_load_named_as_a_stated_link_is_not_stated():
    n = _net(["electrolyser"])
    assert _kinds(_marker("eh_h2_hub"), n, {"E": _unit("electrolyser")}) == {}


def test_a_link_named_as_a_stated_load_is_not_stated():
    n = _net(links=["it_load"])
    assert S.load_facts(_marker("eh_datacenter"), n) == ()


def test_every_part_of_a_split_load_gets_its_kind_whatever_the_file_says():
    units = {
        "IT1": _unit("it_load", pypsa_share=0.5),
        "IT2": _unit("it_load", pypsa_share=0.3),
        "IT3": _unit("it_load", pypsa_share=0.2, load_kind="other"),
        "UPS": {"kind": "ups", "pypsa_name": "it_load"},
    }
    assert _kinds(_marker("eh_datacenter"), _net(["it_load"]), units) == {
        "IT1": "it",
        "IT2": "it",
        "IT3": "it",
    }


def test_a_unit_that_names_no_element_gets_no_kind():
    n = _net(["it_load"])
    units = {"A": {"kind": "load"}, "B": _unit(["it_load"]), "C": _unit("gone"), "D": 3}
    assert _kinds(_marker("eh_datacenter"), n, units) == {}


def test_the_year_in_a_name_is_one_of_the_projects_own_periods():
    n = _net(links=["electrolyser_new_2031", "electrolyser_new_2032"], periods=[2031])
    assert S.load_facts(_marker("eh_h2_hub_staged"), n) == (
        S.LoadFact("Link", "electrolyser_new_2031", "electrolysis"),
    )


def test_the_generic_site_and_an_imported_network_state_nothing():
    p = eh_site.site_params({})
    n = eh_site.build_eh_site(p)
    for marker in (eh_site.template_meta(p), None):
        assert {(f.name, f.kind) for f in S.load_facts(marker, n)} == {
            ("critical_load", None),
            ("general_load", None),
        }


@pytest.mark.parametrize(
    "marker",
    [
        [],
        {},
        {"id": 3},
        {"id": "../eh_datacenter"},
        {"id": "no_such_template"},
        {"id": "eh_datacenter", "site": None, "x": 1} | {"id": "gone"},
        {"id": "eh_datacenter", "site": []},
        {"id": "eh_datacenter", "site": {"loads": 1}},
        {"site": {"loads": [{"component": ["Load"], "name": "it_load", "kind": "it"}]}},
        {
            "site": {
                "loads": [
                    3,
                    {"component": "Load", "name": "it_load", "kind": "server"},
                    {"component": "Bus", "name": "it_load", "kind": "it"},
                    {"component": "Load", "name": 1, "kind": "it"},
                ]
            }
        },
    ],
)
def test_a_marker_that_cannot_be_read_states_nothing(marker):
    assert S.load_facts(marker, _net(["it_load"])) == (
        S.LoadFact("Load", "it_load", None),
    )


def test_the_rows_that_cannot_be_read_are_one_line_in_the_log(caplog):
    rows = [3, 4, {"component": "Load", "name": "it_load", "kind": "it"}]
    (fact,) = S.load_facts({"site": {"loads": rows}}, _net(["it_load"]))
    assert fact.kind == "it"
    (record,) = [r for r in caplog.records if r.name == S.__name__]
    assert record.getMessage().endswith("left out: 2")


def test_the_reader_names_no_template():
    text = (HERE / "services" / "site_facts.py").read_text()
    assert not [tid for tid in KINDS if tid in text]
