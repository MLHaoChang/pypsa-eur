# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
While a project does not say whether two opposite links are one connection,
the campus study calls neither half large enough and buys nothing for them
(integrated design, issue 24, condition 7).
``test_one_connection.py`` holds the plant and the checks before these.
"""

import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study
from gridspine.drivers.campus_study import (
    COMPLIANCE_INVESTED_CSV,
    INVESTED_YAML,
    INVESTMENT_CSV,
    SIZING_TRAFO_CSV,
    SPLIT_BAYS_NOTE,
    SPLIT_FAIL_NOTE,
    SPLIT_SIZE_NOTE,
    UNJUDGED_NOTE,
    _reactive_not_judged,
    _sizing_not_judged,
    invest_campus,
)
from gridspine.producers.campus import draft_campus
from tests.gridspine.test_one_connection import ONE, REASON, plant, run

METHODS = ("least_cost", "milp")


def site(texts, grid_kv=132.0, pair_mva=None):
    """
    A 33 kV site with a load of 70 MW that imports 50 MW over links of 90 and 100 MW, and a wind farm of 20 MW
    behind an 11 kV transformer of 16 MVA, which is too small; and its campus file. All sizes are in the library.
    ``pair_mva`` is the rating of each transformer of the connection.
    """
    n = plant(texts, site_kv=33.0, load=70.0)
    n.buses.loc["grid", "v_nom"] = grid_kv
    n.links.loc[["grid_import", "grid_export"], "p_nom"] = [90.0, 100.0]
    n.add("Bus", "park", v_nom=11.0)
    n.add("Link", "park_transformer", bus0="park", bus1="poi", p_nom=20.0)
    n.generators.loc["wind", ["bus", "p_nom"]] = ["park", 20.0]
    (
        n.generators_t.p["wind"],
        n.storage_units_t.p["bess"],
        n.generators_t.p["market"],
    ) = 20.0, 0.0, 50.0
    n.links_t.p0 = pd.DataFrame(
        {"grid_import": 50.0, "grid_export": 0.0, "park_transformer": 20.0},
        index=n.snapshots,
    )
    n.links_t.p1 = -n.links_t.p0
    spec = draft_campus(n).spec
    for tr in spec["campus"]["transformers"].values():
        if tr.get("pypsa_name") == "park_transformer":
            tr["sn_mva"]["value"] = 16.0
        elif pair_mva:
            tr["sn_mva"]["value"] = pair_mva
    return n, spec


def halves(spec, section="transformers"):
    """The elements of the connection in a campus file."""
    return {
        k: e
        for k, e in spec["campus"][section].items()
        if e.get("pypsa_name") in ("grid_import", "grid_export")
    }


# ── the sizing table ───────────────────────────────────────────────────────


def test_a_group_that_may_be_half_a_connection_is_not_called_adequate(tmp_path):
    n, spec = site(None)
    table = pd.read_csv(run(tmp_path, n, spec=spec) / SIZING_TRAFO_CSV)
    pair = table["note"].notna()
    assert pair.sum() == 1 and table.loc[pair, "adequate"].isna().all()
    assert table.loc[pair, "note"].item().startswith(f"{UNJUDGED_NOTE}{REASON}")
    assert table.loc[~pair, "adequate"].astype(str).tolist() == [
        "False"
    ]  # the wind farm's own transformer


def test_an_empty_sizing_table_stays_as_it_is():
    """A site without a transformer, whose two cables may be one connection."""
    table = pd.DataFrame(columns=["group", "adequate"])
    assert _sizing_not_judged(None, table, {"A": ["a", "b"]}) is table


def test_a_group_that_is_too_small_even_as_two_halves_stays_too_small(tmp_path):
    n, spec = site(None, pair_mva=20.0)
    table = pd.read_csv(run(tmp_path, n, spec=spec) / SIZING_TRAFO_CSV)
    assert (
        not table["adequate"].astype(str).eq("True").any()
        and table["adequate"].notna().all()
    )
    assert table["note"].dropna().item().startswith(f"{SPLIT_FAIL_NOTE}{REASON}")


@pytest.mark.parametrize("texts", [(ONE, ONE), ("a", "b")])
def test_the_sizing_table_of_a_stated_connection_is_as_before(tmp_path, texts):
    n, spec = site(texts)
    table = pd.read_csv(run(tmp_path, n, spec=spec) / SIZING_TRAFO_CSV)
    assert "note" not in table.columns and table["adequate"].notna().all()


# ── the purchases ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("pair_mva", [None, 40.0, 20.0])
def test_nothing_is_bought_for_two_transformers_that_may_be_one(
    tmp_path, method, pair_mva
):
    """Whether or not the two are overloaded; the wind farm's own transformer is replaced as usual."""
    n, spec = site(None, pair_mva=pair_mva)
    out = run(tmp_path, n, spec=spec)
    result = invest_campus(out, method=method)
    said, *more = [
        u
        for u in result["unresolved"]
        if u["reason"].startswith(f"{UNJUDGED_NOTE}{REASON}")
    ]
    assert said["need"].startswith("transformer ") and [u["need"] for u in more] == (
        ["reactive"] if pair_mva != 20.0 else []
    )
    table = pd.read_csv(out / INVESTMENT_CSV)
    rows = table[table["need"] == said["need"]]
    assert set(rows["status"]) == {"unresolved"} and rows["capex_eur"].sum() == 0
    assert rows["reason"].str.contains(REASON).all()
    others = table[
        table["need"].str.startswith("transformer ") & (table["need"] != said["need"])
    ]
    assert (others["status"] == "chosen").any() and others["capex_eur"].sum() > 0
    bought = yaml.safe_load((out / INVESTED_YAML).read_text())
    assert halves(bought) == halves(spec) and len(halves(spec)) == 2
    assert not table.duplicated().any()
    if method == "milp" and pair_mva != 20.0:
        # 40 MVA: overloaded with one half out, which keeps no point from being feasible; at 20 MVA one half alone
        # cannot hold the voltage either
        assert result["summary"]["c8_feasible"]
        assert result["summary"]["stop"] == "converged"


def test_a_transformer_beside_the_pair_is_held_with_its_group(tmp_path):
    """Overloaded at 16 MVA each, and nothing can be bought for it: it keeps no plan of the joint method open."""
    n, spec = site(None, pair_mva=16.0)
    trafos = spec["campus"]["transformers"]
    trafos["SPARE"] = {
        k: v for k, v in next(iter(halves(spec).values())).items() if k != "pypsa_name"
    }
    out = run(tmp_path, n, spec=spec)
    assert invest_campus(out)["state"].not_judged == {*halves(spec), "SPARE"}
    result = invest_campus(out, method="milp")
    assert result["summary"]["stop"] == "converged"


def test_a_plan_of_the_joint_method_names_what_it_did_not_judge(tmp_path, monkeypatch):
    """The step-by-step choice priced at twice its cost, so that the joint method's own plan is the result."""
    from gridspine.static import campus_joint, campus_milp

    real, least = campus_milp.ranked_annual, []
    monkeypatch.setattr(campus_milp, "ranked_annual", lambda inv: 2 * real(inv))

    def first_twice(inv):  # over every hour, the step-by-step choice is priced first
        least.append(real(inv))
        return real(inv) * (2 if len(least) == 1 else 1)

    monkeypatch.setattr(campus_joint, "ranked_annual", first_twice)
    n, spec = site(None)
    out = run(tmp_path, n, spec=spec)
    result = invest_campus(out, method="milp")
    assert result["summary"]["fallback"] is False
    pair = "transformer GRID_EXPORT+GRID_IMPORT"
    assert pair in {u["need"] for u in result["unresolved"]}
    table = pd.read_csv(out / INVESTMENT_CSV)
    assert not table["need"].duplicated().any()
    row = table.set_index("need").loc[pair]
    # what is not judged has no cost: an empty amount, never 0 (E6-09)
    assert row["status"] == "unresolved" and pd.isna(row["capex_eur"])


@pytest.mark.parametrize("method", METHODS)
def test_nothing_is_bought_for_two_cables_that_may_be_one(tmp_path, method):
    n, spec = site(None, grid_kv=33.0)
    for cable in halves(spec, "cables").values():
        cable["max_i_ka"]["value"] = 0.3  # 50 MW at 33 kV on two halves: 0.46 kA each
    out = run(tmp_path, n, spec=spec)
    result = invest_campus(out, method=method)
    said = {
        u["need"]
        for u in result["unresolved"]
        if u["reason"].startswith(f"{UNJUDGED_NOTE}{REASON}")
    }
    assert said == {f"cable {c}" for c in halves(spec, "cables")} | {"reactive"}
    if method == "milp":
        # an overload that is not judged keeps no point from being feasible
        assert (
            result["summary"]["c8_feasible"]
            and result["summary"]["stop"] == "converged"
        )
    table = pd.read_csv(out / INVESTMENT_CSV)
    assert table.loc[table["need"].isin(said), "capex_eur"].sum() == 0
    assert (
        table.loc[table["need"].str.startswith("transformer "), "status"] == "chosen"
    ).any()
    bought = yaml.safe_load((out / INVESTED_YAML).read_text())
    assert halves(bought, "cables") == halves(spec, "cables")


@pytest.mark.parametrize("method", METHODS)
def test_two_cables_that_carry_the_flow_as_halves_are_an_open_need(tmp_path, method):
    """
    Each half is loaded to about 76 %; as one cable they would be at about 150 %. Both are built already, so
    without the pair they would be kept, and renewed at the end of their life.
    """
    n, spec = site(None, grid_kv=33.0)
    for cable in halves(spec, "cables").values():
        cable["max_i_ka"]["value"] = 0.6
        cable.update(existing=True, library_id="CB_33_AL400")
    out = run(tmp_path, n, spec=spec)
    result = invest_campus(out, method=method)
    loading = (
        pd.read_csv(out / COMPLIANCE_INVESTED_CSV)
        .set_index("check")
        .loc["cable_loading"]
    )
    assert loading["status_with_measures"] == "unknown" and loading["value"] < 100.0
    assert loading["detail_with_measures"].startswith(f"{UNJUDGED_NOTE}{REASON}")
    said = {
        u["need"]
        for u in result["unresolved"]
        if u["reason"].startswith(f"{UNJUDGED_NOTE}{REASON}")
    }
    pair = {f"cable {c}" for c in halves(spec, "cables")}
    assert pair <= said
    table = pd.read_csv(out / INVESTMENT_CSV)
    rows = table[table["need"].isin(pair)]
    assert (
        set(rows["status"]) == {"unresolved"}
        and len(rows) == 2
        and rows["capex_eur"].sum() == 0
    )


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize(
    ("texts", "status"), [(None, "unresolved"), (("a", "b"), "not_needed")]
)
def test_compensation_is_not_called_unneeded_on_two_halves(
    tmp_path, texts, status, method
):
    n, spec = site(texts)
    out = run(tmp_path, n, spec=spec)
    result = invest_campus(out, method=method)
    table = pd.read_csv(out / INVESTMENT_CSV).set_index("need")
    assert table.loc["reactive", "status"] == status
    said = [u["reason"] for u in result["unresolved"] if u["need"] == "reactive"]
    assert len(said) == (texts is None) and all(
        x.startswith(f"{UNJUDGED_NOTE}{REASON}") for x in said
    )


def test_compensation_that_is_bought_on_two_halves_says_what_may_cause_it(tmp_path):
    n, spec = site(None)
    out = run(tmp_path, n, spec=spec)
    table = pd.DataFrame(
        {
            "need": ["reactive", "switchgear POI"],
            "status": "chosen",
            "reason": ["", ""],
            "capex_eur": 1.0,
        }
    )
    result = {"investment": table, "unresolved": []}
    _reactive_not_judged(out, result)
    assert (
        table["reason"][0].startswith(f"{SPLIT_SIZE_NOTE}{REASON}")
        and table["reason"][1] == ""
    )
    assert set(table["status"]) == {"chosen"} and result["unresolved"] == []


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize(
    ("texts", "bays"), [(None, 3), (("a", "b"), 3), ((ONE, ONE), 2)]
)
def test_the_switchgear_at_two_halves_says_that_its_bays_are_as_drawn(
    tmp_path, texts, bays, method
):
    """A bay for each link and one for the grid: one too many when the two links are one connection."""
    n, spec = site(texts)
    out = run(tmp_path, n, spec=spec)
    invest_campus(out, method=method)
    table = pd.read_csv(out / INVESTMENT_CSV, keep_default_na=False).set_index("need")
    grid = table.loc["switchgear GRID"]
    assert (
        grid["status"] == "chosen"
        and int(grid["units"]) == bays
        and float(grid["capex_eur"]) > 0
    )
    noted = table.index[table["reason"].str.contains(SPLIT_BAYS_NOTE, regex=False)]
    assert set(noted) == (
        {"switchgear GRID", "switchgear POI"} if texts is None else set()
    )
    if texts is None:  # the park's own bus is not at the connection
        assert (
            grid["reason"].startswith(f"{SPLIT_BAYS_NOTE}{REASON}")
            and "switchgear PARK" in table.index
        )


@pytest.mark.parametrize("method", METHODS)
def test_a_connection_stated_as_one_is_bought_when_it_is_too_small(tmp_path, method):
    n, spec = site((ONE, ONE), pair_mva=40.0)
    out = run(tmp_path, n, spec=spec)
    result = invest_campus(out, method=method)
    assert not [u for u in result["unresolved"] if "one connection" in u["reason"]]
    table = pd.read_csv(out / INVESTMENT_CSV)
    assert (
        table.loc[table["need"].str.startswith("transformer "), "status"] == "chosen"
    ).sum() >= 2


# ── what stays unresolved, and names that are numbers ──────────────────────


@pytest.mark.parametrize("method", METHODS)
def test_compensation_that_stays_unresolved_names_the_split(tmp_path, method):
    """Two transformers of 20 MVA: the voltage falls to 0.75 pu, and no compensation of the library lifts it."""
    n, spec = site(None, pair_mva=20.0)
    out = run(tmp_path, n, spec=spec)
    result = invest_campus(out, method=method)
    table = pd.read_csv(out / INVESTMENT_CSV).set_index("need")
    assert table.loc["reactive", "status"] == "unresolved"
    (said,) = [u["reason"] for u in result["unresolved"] if u["need"] == "reactive"]
    assert "campus_voltage: " in said
    for text in (said, table.loc["reactive", "reason"]):
        assert text.count(f"{SPLIT_FAIL_NOTE}{REASON}") == 1


def test_the_joint_method_keeps_the_least_cost_result_when_it_does_not_converge(
    tmp_path,
):
    n, spec = site(None, pair_mva=10.0)
    # one hour with a small import has a solution, else the study is refused before the choice
    small = n.snapshots[0]
    n.loads_t.p.loc[small] = 22.0
    n.generators_t.p.loc[small, "market"] = n.links_t.p0.loc[small, "grid_import"] = 2.0
    n.links_t.p1 = -n.links_t.p0
    out = run(tmp_path, n, spec=spec)
    result = invest_campus(out, method="milp")
    assert "did not converge at period 2030" in result["fallback"]


@pytest.mark.parametrize(
    ("need", "reason", "said"),
    [
        (
            "reactive",
            "pcc_voltage: 1.2 pu | campus_voltage: 0.82 pu",
            "pcc_voltage: 1.2 pu | {}; campus_voltage: 0.82 pu",
        ),
        ("reactive", "pcc_voltage: 1.2 pu", "pcc_voltage: 1.2 pu"),
        ("load flow", "does not converge", "{}; does not converge"),
        ("cable c", "no candidate", "no candidate"),
    ],
)
def test_only_what_the_split_can_cause_names_it(tmp_path, need, reason, said):
    n, spec = site(None)
    out = run(tmp_path, n, spec=spec)
    result = {
        "investment": pd.DataFrame(
            {"need": [need], "status": "unresolved", "reason": [reason]}
        ),
        "unresolved": [{"need": need, "reason": reason}],
    }
    _reactive_not_judged(out, result)
    why = campus_study.unstated_reason(campus_study.run_unstated(out))
    said = said.format(f"{SPLIT_FAIL_NOTE}{why}")
    assert result["investment"]["reason"].tolist() == [said]
    assert result["unresolved"] == [{"need": need, "reason": said}]


def numbered(spec):
    """The campus file as YAML reads it when every element and bus is named by a number."""
    c = spec["campus"]
    bus = {b: i for i, b in enumerate(c["buses"], 1)}
    for section, start in (("transformers", 11), ("cables", 21)):
        c[section] = dict(enumerate((c.get(section) or {}).values(), start))
        for e in c[section].values():
            for end in ("hv_bus", "lv_bus", "from_bus", "to_bus"):
                if end in e:
                    e[end] = bus.get(e[end], e[end])
    for u in c["units"].values():
        u["bus"] = bus.get(u["bus"], u["bus"])
    c["buses"] = {bus[b]: e for b, e in c["buses"].items()}
    return yaml.safe_load(yaml.safe_dump(spec))


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("texts", [None, (ONE, ONE)])
def test_transformers_named_by_numbers_are_bought_as_any_other(tmp_path, texts, method):
    results = []
    for name in ("text", "number"):
        n, spec = site(texts)
        spec = numbered(spec) if name == "number" else spec
        (tmp_path / name).mkdir()
        out = run(tmp_path / name, n, spec=spec)
        result = invest_campus(out, method=method)
        table = pd.read_csv(out / INVESTMENT_CSV)
        results.append(
            (
                table["status"].tolist(),
                table["capex_eur"].sum(),
                len(result["unresolved"]),
            )
        )
    assert results[0] == results[1]
    assert "chosen" in results[1][0] and results[1][1] > 0


@pytest.mark.parametrize("method", METHODS)
def test_an_overloaded_cable_named_by_a_number_is_one_need(tmp_path, method):
    n, spec = site(None, grid_kv=33.0)
    for cable in halves(spec, "cables").values():
        cable["max_i_ka"]["value"] = 0.3
    out = run(tmp_path, n, spec=numbered(spec))
    result = invest_campus(out, method=method)
    needs = [u["need"] for u in result["unresolved"]]
    cables = [x for x in needs if x.startswith("cable ")]
    assert len(cables) == 2 == len(set(cables))
