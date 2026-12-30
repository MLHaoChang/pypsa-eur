# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A Link that draws power (an electrolyser) has a reactive demand: the same in the load flow, the converter sizing and
the campus study. 20 MW at power factor 0.95 draw 6.574 Mvar, worked out by hand."""

import json
import math
import queue

import pandas as pd
import pytest
import yaml

from gridspine.producers.campus import draft_campus
from services import ac_pf_service, load_reactive
from services.results import stored_flow
from services.solver import pf_parts, pf_seed
from services.solver_service import SolverConfig
from tests.test_load_reactive import _campus, _flow, _net, ctx  # noqa: F401
from tests.test_load_reactive_sizing import _digests, _write, folder  # noqa: F401
from tests.test_load_reactive_sizing import _net as _site
from tests.test_pcs_statcom import _solve

Q20 = 6.574  # 20 MW x tan(acos 0.95)
OUTPUTS = ("buses_t.v_mag_pu", "lines_t.q0", "lines_t.p0")


def _with_electrolyser(n, name="electrolyser"):
    """It draws 20 MW from bus b in the first hour and is idle in the second."""
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", name, bus0="b", bus1="h2", p_nom=30.0, efficiency=0.7)
    n.add("Load", "offtake", bus="h2", p_set=[14.0, 0.0])
    n.optimize(solver_name="highs", log_to_console=False)
    return n


def _as_a_load(mvar):
    """The same network with a Load of the electrolyser's MW and ``mvar`` in its place."""
    n = _net(q_set=20.0)
    n.add("Load", "electrolyser", bus="b", p_set=[20.0, 0.0], q_set=[mvar, 0.0])
    n.loads["q_set_source"] = "file"  # also its idle hour is stated
    n.optimize(solver_name="highs", log_to_console=False)
    return n


def _same_flow(a, b):
    for key in OUTPUTS:
        x, y = a["ac_pf_results"][key], b["ac_pf_results"][key]
        cols = y.columns.intersection(x.columns)
        assert len(cols) and (x[cols] - y[cols]).abs().max().max() < 1e-3, key


def _row(out):
    (row,) = [r for r in out["ac_pf_load_mvar"]["rows"] if r.get("component")]
    return row


def test_the_flow_carries_the_mvar_of_an_electrolyser(ctx):  # noqa: F811
    out, said = _flow(_with_electrolyser(_net(q_set=20.0)))
    _same_flow(out, _flow(_as_a_load(Q20))[0])
    row = _row(out)
    assert (row["load"], row["component"], row["source"], row["pf"]) == (
        "electrolyser",
        "Link",
        "assumed",
        0.95,
    )
    assert out["ac_pf_load_mvar"]["links"] == []
    line = "1 of 2 loads and links that draw power"
    assert (
        f"{line} has no reactive power in the project; its power factor is assumed"
        in said
    )
    assert load_reactive.assumed_line(out) == f"Assumes a power factor for {line}."


@pytest.mark.parametrize(("pf", "mvar"), [(0.8, 15.0), (1.0, 0.0)])
def test_a_typed_power_factor_counts_also_when_it_is_one(ctx, pf, mvar):  # noqa: F811
    _campus(ctx, pf, "user", pypsa_name="electrolyser")
    out, _ = _flow(_with_electrolyser(_net(q_set=20.0)))
    _same_flow(out, _flow(_as_a_load(mvar))[0])
    assert (_row(out)["source"], _row(out)["pf"]) == ("campus file", pf)
    assert load_reactive.assumed_line(out) is None


def test_the_helper_load_never_reaches_the_project(ctx, monkeypatch):  # noqa: F811
    """GK's condition 2: also not after an error in the flow, and not over a load of the same name."""
    n = _with_electrolyser(_net(q_set=20.0))
    n.add("Load", "pf stand-in load 0", bus="a", p_set=[3.0, 4.0], q_set=[1.0, 2.0])
    n.optimize(solver_name="highs", log_to_console=False)
    names, demand = n.loads.copy(), n.loads_t.q_set.copy()
    out, _ = _flow(n)
    own = out["ac_pf_results"]["loads_t.q"]
    assert list(own.columns) == list(names.index)
    assert own["pf stand-in load 0"].tolist() == pytest.approx([1.0, 2.0])
    assert ctx.network_revision == 1

    seen = []

    def fails(m, *_, **__):
        seen.append(len(m.loads))
        raise ValueError("stop")

    monkeypatch.setattr(pf_seed, "run_pf", fails)
    with pytest.raises(ValueError, match="stop"):
        _flow(n)
    assert seen == [len(names) + 1]  # the copy had it
    pd.testing.assert_frame_equal(n.loads, names)
    pd.testing.assert_frame_equal(n.loads_t.q_set, demand)
    assert "pf stand-in" not in " ".join(n.generators.index)


def test_the_chosen_slack_bus_balances_a_flow_with_drawing_links():
    """The flow then runs on a copy: the slack chosen on the project's network holds there too."""

    def at_b(n):
        n.add("Generator", "at b", bus="b", p_nom=100.0, marginal_cost=500.0)
        n.optimize(solver_name="highs", log_to_console=False)
        cfg = SolverConfig(run_ac_pf_after_lopf=True, ac_pf_slack_bus="b")
        return ac_pf_service.run_ac_pf_stage(n, cfg, queue.SimpleQueue())

    out = at_b(_with_electrolyser(_net(q_set=20.0)))
    assert out["ac_pf_slack_bus_used"] == "b"
    _same_flow(out, at_b(_as_a_load(Q20)))
    assert out["ac_pf_results"]["generators_t.q"]["at b"].iloc[0] > 1.0


def test_a_flow_without_drawing_links_is_not_copied(monkeypatch):
    monkeypatch.setattr(pf_parts, "copy_solved", None)
    n = _net()
    none = pd.DataFrame(index=n.snapshots)
    assert pf_parts.solve(n, lambda m: m, none)[:2] == (n, [])
    assert pf_parts.solve(n, lambda m: m)[:2] == (n, [])
    idle = pd.DataFrame({"b": 0.0}, n.snapshots)
    assert pf_parts.solve(n, lambda m: m, idle)[0] is n


def test_a_changed_power_factor_or_an_older_run_is_out_of_date(ctx):  # noqa: F811
    ctx.network = n = _with_electrolyser(_net(q_set=20.0))
    out, _ = _flow(n)
    assert load_reactive.outdated(ctx, out) is None
    _campus(ctx, 0.8, "user", pypsa_name="electrolyser")
    assert load_reactive.campus_changed(ctx, out) == ["electrolyser"]
    typed, _ = _flow(n)
    assert load_reactive.outdated(ctx, typed) is None
    _campus(ctx, 0.8, "user", pypsa_name="other")
    assert load_reactive.campus_changed(ctx, typed) == ["electrolyser"]

    table = out["ac_pf_load_mvar"]
    old = {k: v for k, v in table.items() if k != "links_counted"}
    old |= {"links": ["electrolyser"], "rows": table["rows"][:1]}
    before = {**out, "ac_pf_load_mvar": old}
    assert load_reactive.counted_at_one(ctx, before) == ["electrolyser"]
    assert "links that draw power at power factor 1" in load_reactive.outdated(
        ctx, before
    )
    ctx.network = _net(q_set=20.0)
    ctx.network_revision = 2
    assert load_reactive.outdated(ctx, before) is None


def _site_with_link(runs, name="electrolyser"):
    """The sizing's campus, whose Link runs at ``runs`` x 20 MW: above 0 it draws, below it feeds in."""
    n = _site([30.0, 18.0])
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "h2 grid", bus="h2", p_nom=100.0, p_min_pu=-1.0)
    at = pd.Series(runs, n.snapshots, dtype=float)
    n.add("Link", name, bus0="campus", bus1="h2", p_nom=20.0, p_max_pu=at, p_min_pu=at)
    return n


@pytest.mark.parametrize(
    "runs", [(1.0, 1.0), (1.0, 0.0), (1.0, -1.0), (-1.0, 1.0), (-1.0, -1.0)]
)
def test_the_sizing_buys_for_what_a_link_draws_and_nothing_for_what_it_feeds_in(
    folder,  # noqa: F811
    runs,
):
    n = _site_with_link(runs)
    bought = _solve(n)["q_ss"]
    _, rows, _ = load_reactive.behind(n, "trafo")
    drew = [Q20 if r > 0 else 0.0 for r in runs]
    assert load_reactive.links_drew(n, "trafo", rows).tolist() == pytest.approx(
        drew, abs=1e-3
    )
    # the same site with those Mvar stated on the load and the link typed as power factor 1
    _write(folder, "electrolyser", 1.0)
    stated = _site_with_link(runs)
    stated.loads_t.q_set["dc"] = [30.0 + drew[0], 18.0 + drew[1]]
    assert bought == pytest.approx(_solve(stated)["q_ss"], abs=1e-3)
    if runs[0] > 0:
        assert bought > _solve(_site_with_link(runs))["q_ss"] + 6.5


def test_a_free_two_way_link_gains_nothing_from_feeding_in(folder):  # noqa: F811
    """The dispatch is the LP's own: whatever it picks, the size covers the exact Mvar of the solved MW."""
    n = _site_with_link((1.0, 1.0))
    n.links_t.p_min_pu["electrolyser"] = -1.0
    bought = _solve(n)["q_ss"]
    q, rows, _ = load_reactive.behind(n, "trafo")
    p, t = n.links_t.p0["trafo"], n.links.loc["trafo"]
    k = t["pq_x_pu"] * t["pq_p_cap_mw"] / (t["pq_pf"] ** 2 * t["pq_s_n_mva"])
    need = q + load_reactive.links_drew(n, "trafo", rows) + k * p.abs()
    need -= math.tan(math.acos(t["pq_pf_req"])) * p
    assert bought == pytest.approx(max(need.max(), 0.0), abs=1e-3)


def test_flow_sizing_and_campus_draft_count_the_same_mvar(ctx, folder):  # noqa: F811
    """GK's condition 3: the same link in the same hour."""
    flow = _with_electrolyser(_net(q_set=20.0))
    drawn, _ = load_reactive.gl.link_mvar(flow)
    assert drawn["b"].tolist() == pytest.approx([Q20, 0.0], abs=1e-3)

    site = _site_with_link((1.0, 0.0))
    _solve(site)
    _, rows, _ = load_reactive.behind(site, "trafo")
    assert load_reactive.links_drew(site, "trafo", rows).tolist() == pytest.approx(
        [Q20, 0.0], abs=1e-3
    )

    flow.generators["carrier"] = "grid"
    flow.buses["eh_poc"] = [True, False, False]
    flow.buses["eh_sk_mva"] = [2000.0, math.nan, math.nan]
    units = draft_campus(flow).spec["campus"]["units"].values()
    (unit,) = [u for u in units if u["pypsa_name"] == "electrolyser"]
    assert 20.0 * math.tan(math.acos(unit["pf"]["value"])) == pytest.approx(
        Q20, abs=1e-3
    )


def test_a_fuel_cell_is_no_load_of_the_sizing(folder):  # noqa: F811
    n = _site_with_link((1.0, 0.0))
    n.add("Link", "fuel cell", bus0="h2", bus1="campus", p_nom=10.0, efficiency=0.5)
    _, rows, _ = load_reactive.behind(n, "trafo")
    assert [r["load"] for r in rows] == ["dc", "electrolyser"]
    assert load_reactive.solve_tags(n, "trafo", folder) == [
        ["electrolyser", 0.95, "Link"]
    ]


def test_the_links_power_factor_enters_the_solves_fingerprint(folder):  # noqa: F811
    before = _digests(_site_with_link((1.0, 0.0)), folder)
    _write(folder, "electrolyser", 0.85)
    after = _digests(_site_with_link((1.0, 0.0)), folder)
    assert before[0] != after[0] and before[1] != after[1]


def test_a_stored_row_of_another_component_is_no_row(ctx):  # noqa: F811
    from services.results import stored_flow

    out, _ = _flow(_with_electrolyser(_net(q_set=20.0)))
    table = json.loads(json.dumps(out["ac_pf_load_mvar"]))
    assert stored_flow.load_table(table) == table
    table["rows"][1]["component"] = "Store"
    assert stored_flow.load_table(table) is None


@pytest.mark.parametrize("low", [0.0, -1.0])
def test_a_link_that_draws_at_two_ports_counts_at_both(folder, low):  # noqa: F811
    """A heat pump whose auxiliaries take 0.5 MW per MW from the same site: 15 MW in all."""

    def site(**kw):
        n = _site([30.0, 18.0])
        n.add("Bus", "h2", carrier="H2")
        n.add("Generator", "h2 grid", bus="h2", p_nom=100.0, p_min_pu=-1.0)
        n.add("Link", "pump", bus0="campus", bus1="h2", p_max_pu=1.0, **kw)
        return n

    two = site(p_nom=10.0, bus2="campus", efficiency2=-0.5, p_min_pu=low)
    two.links_t.p_set = pd.DataFrame({"pump": 10.0}, two.snapshots)
    one = site(p_nom=15.0, p_min_pu=1.0)
    assert _solve(two)["q_ss"] == pytest.approx(_solve(one)["q_ss"], abs=1e-3)


def test_a_reversible_fuel_cell_draws_only_while_it_runs_backwards(folder):  # noqa: F811
    """40 MW of hydrogen at efficiency 0.5: the site gets 20 MW, or gives 20 MW when the cell runs backwards."""
    n = _site([30.0, 18.0])
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "h2 grid", bus="h2", p_nom=100.0, p_min_pu=-1.0)
    at = pd.Series([1.0, -1.0], n.snapshots)
    n.add("Link", "cell", bus0="h2", bus1="campus", p_nom=40.0, efficiency=0.5)
    n.links_t.p_set = pd.DataFrame({"cell": 40.0 * at})
    n.links.at["cell", "p_min_pu"] = -1.0
    bought = _solve(n)["q_ss"]
    _, rows, _ = load_reactive.behind(n, "trafo")
    drew = load_reactive.links_drew(n, "trafo", rows)
    assert drew.tolist() == pytest.approx([0.0, Q20], abs=1e-3)
    _write(folder, "cell", 1.0)
    n.loads_t.q_set["dc"] = [30.0, 18.0 + Q20]
    assert bought == pytest.approx(_solve(n)["q_ss"], abs=1e-3)


def test_a_link_that_stands_in_no_period_draws_nothing(folder):  # noqa: F811
    from tests.test_pcs_statcom import _periodic

    def site(**link):
        n = _periodic([50.0, 100.0], [2030, 2035])
        if link:
            n.add("Bus", "h2", carrier="H2")
            n.add("Generator", "h2 grid", bus="h2", p_nom=100.0, p_min_pu=-1.0)
            n.add("Link", "later", bus0="campus", bus1="h2", p_nom=15.0, **link)
        return _solve(n, multi_investment_periods=True)["q_ss"]

    assert site(build_year=2050, lifetime=10.0) == pytest.approx(site())
    assert site(build_year=2035, lifetime=10.0, p_min_pu=1.0) > site() + 3


def test_the_flow_counts_a_link_where_each_part_has_its_own_generator(ctx):  # noqa: F811
    def flow(pf):
        _campus(ctx, pf, "user", pypsa_name="electrolyser")
        n = _with_electrolyser(_net(q_set=20.0))
        n.add("Generator", "backup", bus="h2", p_nom=20.0, marginal_cost=1e4)
        n.optimize(solver_name="highs", log_to_console=False)
        return _flow(n)[0]

    _same_flow(flow(0.8), _flow(_as_a_load(15.0))[0])


def _write_both(ctx, **pfs):  # noqa: F811
    """The campus file with a load unit per project name; several of one name are given as ``mill``, ``mill_2``."""
    _campus(ctx, 0.95, "assumed")
    path = ctx.storage_dir.joinpath(*load_reactive.CAMPUS_PATH)
    units = {
        uid.upper(): {
            "kind": "load",
            "pypsa_name": uid.split("_")[0],
            "p_mw": {"value": 20.0, "source": "project"},
            "pf": {"value": pf, "source": "user"},
        }
        for uid, pf in pfs.items()
    }
    path.write_text(yaml.safe_dump({"campus": {"units": units}}))


def test_a_load_and_a_link_of_one_name_count_at_their_defaults_and_the_flow_says_so(
    ctx,  # noqa: F811
):
    n = _with_electrolyser(_net(), name="mill")
    ctx.network = n
    _write_both(ctx, mill=0.9, mill_2=0.8)
    out, said = _flow(n)
    table = out["ac_pf_load_mvar"]
    assert {(r.get("component"), r["pf"], r["source"]) for r in table["rows"]} == {
        (None, 0.95, "assumed"),
        ("Link", 0.95, "assumed"),
    }
    assert table["shared_names"] == ["mill"]
    assert stored_flow.load_table(table)["shared_names"] == ["mill"]
    line = "the campus file's power factor for “mill” is not used, because a load and a link have that name"
    assert line in said
    # it does not read as out of date for ever, and does once one of them has a new name
    assert load_reactive.campus_changed(ctx, out) == []
    n.links = n.links.rename(index={"mill": "ely"})
    assert load_reactive.campus_changed(ctx, out) == ["mill"]


def test_a_flow_that_mixed_the_two_numbers_is_out_of_date(ctx):  # noqa: F811
    n = _with_electrolyser(_net(), name="mill")
    ctx.network = n
    out, _ = _flow(n)
    _write_both(ctx, mill=0.9, mill_2=0.8)
    for r in out["ac_pf_load_mvar"]["rows"]:
        r.update(pf=0.85, source="campus file")
    assert load_reactive.campus_changed(ctx, out) == ["mill"]


def test_the_sizing_says_it_too(folder):  # noqa: F811
    n = _site()
    load = n.loads.index[0]
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", load, bus0=n.loads.at[load, "bus"], bus1="h2", p_nom=20.0)
    _write(folder, load, 0.8)
    _, rows, unused = load_reactive.behind(n, "trafo")
    assert {r["pf"] for r in rows if r["load"] == load} == {0.95}
    assert unused.startswith(f"the campus file's power factor for “{load}” is not used")
    assert unused[1:] in load_reactive.sizing_note(n, "trafo", rows, unused)
    # and nothing of a pair that is not behind this connection
    n.loads.loc[load, "bus"] = n.links.loc[load, "bus0"] = n.links.at["trafo", "bus0"]
    assert load_reactive.behind(n, "trafo")[2] is None


def test_the_sizing_says_what_to_rename():
    assert load_reactive._shared_line(["e"]).endswith(
        "because a load and a link have that name. Rename one of the two in the project, "
        "and give its unit in the campus file the same new name"
    )
    assert load_reactive._shared_line(["e", "f"]).endswith(
        "because a load and a link have each of these names. For each name, rename one of the two in the project, "
        "and give its unit in the campus file the same new name"
    )


def test_a_table_from_before_the_shared_names_can_still_be_read(ctx):  # noqa: F811
    table = _flow(_net(q_set=20.0))[0]["ac_pf_load_mvar"]
    del table["shared_names"]
    assert stored_flow.load_table(table)["shared_names"] == []
