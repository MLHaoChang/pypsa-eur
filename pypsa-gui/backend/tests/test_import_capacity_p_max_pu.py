# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""template-e2e 51: the connection limit is each import Link's ``p_nom`` times
its largest ``p_max_pu`` (the series where the Link has one, else the static
value), per period on a staged plan, summed over the import Links. A tie that
carries no power (``p_max_pu`` 0) is "none, the site runs off the grid" (te 18's
words), never its rating."""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from project_templates.eh_templates import build_eh_microgrid
from services import flow_service as F
from services.adequacy import eh_report as R
from services.reports import evidence as E

GRID_ROW = "Grid connection (import limit, not counted)"
OFF_GRID = "none, the site runs off the grid"
WEAK = {"archetype": "weak_flexible"}


def _site(*, periods=None, p_max_pu=1.0):
    """A grid bus with a supply, a 20 MW import Link into the site bus, a
    site load; ``periods`` makes it a staged plan of two snapshots each."""
    n = pypsa.Network()
    if periods:
        n.set_snapshots(pd.MultiIndex.from_product([periods, [0, 1]]))
        n.investment_periods = periods
    else:
        n.set_snapshots(range(3))
    n.add("Bus", "grid", carrier="AC")
    n.add("Bus", "site", carrier="AC")
    n.buses["eh_poc"] = [True, False]
    n.add("Generator", "grid_supply", bus="grid", carrier="grid", p_nom=500.0)
    n.add("Load", "it", bus="site", p_set=5.0)
    n.add(
        "Link", "grid_import", bus0="grid", bus1="site", p_nom=20.0, p_max_pu=p_max_pu
    )
    n.links["eh_role"] = ["grid_import"]
    return n


def _series(n, values):
    n.links_t.p_max_pu = pd.DataFrame({"grid_import": values}, index=n.snapshots)


def _solved(n, flow):
    n._objective = 1.0
    n.links_t.p0 = pd.DataFrame({"grid_import": flow}, index=n.snapshots)
    return R.sizing_summary_from_network(n)


# ── case 1: p_max_pu 0, static and in every series value ────────────────────


def test_the_island_microgrids_tie_reads_off_the_grid_not_its_rating():
    n = build_eh_microgrid()
    cap = F.import_capacity(n, {"archetype": "off_grid"})
    assert cap.links == ("subsea_tie",)
    assert (cap.mw, cap.refusal, cap.rating_mw) == (0.0, None, 20.0)
    assert cap.off_grid
    p = R.sizing_summary_from_network(n, {"archetype": "off_grid"})
    assert p["grid_connection_mw"] == 0.0 and p["connection_check"] == "off_grid"
    assert dict(E._t_sizing(p).rows)[GRID_ROW] == OFF_GRID


def test_a_zero_series_on_a_zero_static_tie_is_off_the_grid():
    n = _site(p_max_pu=0.0)
    _series(n, [0.0, 0.0, 0.0])
    cap = F.import_capacity(n, WEAK)
    assert (cap.mw, cap.off_grid) == (0.0, True)
    p = _solved(n, [0.0, 0.0, 0.0])
    assert p["connection_check"] == "off_grid"
    assert dict(E._t_sizing(p).rows)[GRID_ROW] == OFF_GRID


def test_a_weak_grid_study_refuses_an_off_grid_tie_in_its_own_words():
    n = _site(p_max_pu=0.0)
    with pytest.raises(F.ImportCapacityError) as exc:
        F.with_network_import(WEAK, n)
    assert (
        str(exc.value)
        == F.CAP_OFF_GRID_STUDY
        == (
            "Grid connection: none, the site runs off the grid. Choose another site type."
        )
    )
    assert F.CAP_OFF_GRID == "Grid connection: none, the site runs off the grid."


def test_a_zero_rating_still_asks_for_one():
    n = _site()
    n.links.loc["grid_import", "p_nom"] = 0.0
    assert F.import_capacity(n, WEAK).refusal == F.CAP_ZERO


# ── case 2: static p_max_pu 0.5 ─────────────────────────────────────────────


def test_a_half_static_tie_limits_at_half_its_rating():
    n = _site(p_max_pu=0.5)
    cap = F.import_capacity(n, WEAK)
    assert (cap.mw, cap.rating_mw, cap.by_period, cap.off_grid) == (
        10.0,
        20.0,
        None,
        False,
    )
    p = _solved(n, [4.0, 12.0, 0.0])
    assert p["grid_connection_mw"] == 10.0 and p["connection_check"] == "exceeds"
    assert "exceeds the limit by 2.0 MW" in dict(E._t_sizing(p).rows)[GRID_ROW]


def test_the_weak_grid_study_keeps_the_rating_it_writes_as_p_nom():
    """The weak pack writes ``import_p_nom_mw`` back as the Link's p_nom and
    keeps its p_max_pu: it takes the rating, so the study's limit is 10 MW,
    derated once, never 5 (GK A 46 (a))."""
    from services.adequacy import archetypes as arch
    from services.adequacy.eh_study_runner import (
        EhStudyRequest,
        _with_network_import_cap,
    )

    n = _site(p_max_pu=0.5)
    body = F.with_network_import(WEAK, n)
    assert body["pack_overrides"]["import_p_nom_mw"] == 20.0
    req, pack = _with_network_import_cap(
        EhStudyRequest.model_validate(
            {"archetype": "weak_flexible", "pack_overrides": {"import_p_nom_mw": 20.0}}
        ),
        "weak_flexible",
        n,
    )
    assert req.pack_overrides["import_p_nom_mw"] == 20.0
    arch.apply_archetype_pack_detailed(n, pack)
    assert n.links.at["grid_import", "p_nom"] == 20.0
    assert n.links.at["grid_import", "p_max_pu"] == 0.5
    assert F.import_capacity(n, WEAK).mw == 10.0


def test_a_series_overrides_the_static_value():
    n = _site(p_max_pu=0.0)
    _series(n, [0.25, 0.5, 0.1])
    assert F.import_capacity(n, WEAK).mw == 10.0


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_a_non_finite_static_p_max_pu_is_unreadable_never_zero(bad):
    n = _site()
    n.links.loc["grid_import", "p_max_pu"] = bad
    cap = F.import_capacity(n, WEAK)
    assert (cap.refusal, cap.mw, cap.off_grid) == (F.CAP_UNREADABLE, None, False)


def test_a_non_finite_series_value_is_unreadable_never_off_grid():
    n = _site(p_max_pu=0.0)
    _series(n, [0.0, float("nan"), 0.0])
    cap = F.import_capacity(n, WEAK)
    assert (cap.refusal, cap.off_grid) == (F.CAP_UNREADABLE, False)


def test_several_import_links_sum_their_effective_limits():
    n = _site(p_max_pu=0.5)
    n.add("Link", "grid_import_b", bus0="grid", bus1="site", p_nom=8.0)
    n.links.loc["grid_import_b", "eh_role"] = "grid_import"
    cap = F.import_capacity(n, WEAK)
    assert (cap.mw, cap.rating_mw) == (18.0, 28.0)


# ── case 3: a p_max_pu series with max 0.5, per period on a staged plan ─────


def test_a_series_limit_is_per_period_on_a_staged_plan():
    n = _site(periods=[2030, 2040])
    _series(n, [0.2, 0.5, 0.25, 0.1])
    cap = F.import_capacity(n, WEAK)
    assert cap.by_period == {2030: 10.0, 2040: 5.0}
    assert cap.mw == 10.0 and cap.rating_mw == 20.0


def test_each_periods_peak_is_checked_against_that_periods_limit():
    n = _site(periods=[2030, 2040])
    _series(n, [0.5, 0.2, 0.25, 0.1])  # limits 10, 4 | 5, 2
    # 2030 imports 9 then 3 (within); 2040 imports 7 at its first hour (2 over).
    p = _solved(n, [9.0, 3.0, 7.0, 0.0])
    assert p["connection_check"] == "exceeds"
    assert p["grid_connection_by_period"] == {"2030": 10.0, "2040": 5.0}
    assert p["grid_connection_breaches"] == [
        {"period": "2040", "at": "time step 0", "margin_mw": 2.0}
    ]
    assert dict(E._t_sizing(p).rows)[GRID_ROW] == (
        "2030: peak import 9.0 MW of 10.0 MW · 2040: peak import 7.0 MW of 5.0 MW · "
        "exceeds the limit in 2040 by 2.0 MW at time step 0"
    )


def test_every_period_within_its_own_limit_reads_within():
    n = _site(periods=[2030, 2040])
    _series(n, [0.5, 0.2, 0.25, 0.1])
    p = _solved(n, [9.0, 3.0, 5.0, 2.0])
    assert p["connection_check"] == "within" and p["grid_connection_breaches"] == []
    assert dict(E._t_sizing(p).rows)[GRID_ROW] == (
        "2030: peak import 9.0 MW of 10.0 MW · 2040: peak import 5.0 MW of 5.0 MW · "
        "within each period's limit"
    )


def test_a_low_pu_at_the_peak_hour_never_passes():
    """GK A 46 T1: max 0.5 off-peak, 0.2 at the peak hour; the 6 MW peak is
    below the 10 MW max but above the 4 MW the tie carries then."""
    n = _site()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    _series(n, [0.5, 0.5, 0.2])
    p = _solved(n, [3.0, 2.0, 6.0])
    assert p["grid_connection_mw"] == 10.0 and p["connection_check"] == "exceeds"
    assert "grid_connection_by_period" not in p
    assert dict(E._t_sizing(p).rows)[GRID_ROW] == (
        "up to 10.0 MW · peak import 6.0 MW · exceeds the limit by 2.0 MW at 1 Jan 2030, 02:00"
    )


def test_a_link_counts_only_in_the_periods_it_is_active():
    """GK A 46 T2: a second tie built in 2040 adds to 2040's limit only."""
    n = _site(periods=[2030, 2040])
    n.add(
        "Link",
        "grid_import_b",
        bus0="grid",
        bus1="site",
        p_nom=8.0,
        build_year=2040,
        lifetime=50,
    )
    n.links.loc["grid_import_b", "eh_role"] = "grid_import"
    cap = F.import_capacity(n, WEAK)
    assert cap.by_period == {2030: 20.0, 2040: 28.0}
    assert list(cap.limit_t) == [20.0, 20.0, 28.0, 28.0]


# ── T4: a static p_max_pu of 1 reads as before ──────────────────────────────


def test_a_full_static_tie_keeps_masters_payload_and_cell():
    n = _site()
    p = _solved(n, [4.0, 12.0, 0.0])
    assert {k: v for k, v in p.items() if "connection" in k or "import" in k} == {
        "grid_connection_mw": 20.0,
        "grid_connection_refusal": None,
        "grid_import_peak_mw": 12.0,
        "grid_import_peak_by_period": None,
        "connection_check": "within",
    }
    assert dict(E._t_sizing(p).rows)[GRID_ROW] == (
        "20.0 MW · peak import 12.0 MW · within the limit"
    )


# ── readiness ───────────────────────────────────────────────────────────────


def test_readiness_names_an_open_tie_off_the_grid_never_0_mw():
    from types import SimpleNamespace

    n = _site(p_max_pu=0.0)
    facts = SimpleNamespace(
        connection_links=["grid_import"], import_cap=F.import_capacity(n, WEAK)
    )
    assert F._summary("connection", facts).endswith(
        ", none, the site runs off the grid"
    )
    facts.import_cap = F.import_capacity(_site(p_max_pu=0.5), WEAK)
    assert F._summary("connection", facts).endswith(", 10 MW")


# ── mutant gaps (GK A 46 T7) ────────────────────────────────────────────────


def test_an_unbounded_staged_connection_carries_no_limit_by_period():
    n = _site(periods=[2030, 2040])
    n.add("Bus", "poc2", carrier="AC")
    n.buses.loc["poc2", "eh_poc"] = True
    n.add("Generator", "poc_supply", bus="poc2", carrier="grid", p_nom=100.0)
    p = R.sizing_summary_from_network(n)
    assert p["connection_check"] == "unbounded"
    assert "grid_connection_by_period" not in p


def test_an_import_exactly_at_a_moving_limit_is_within(monkeypatch):
    monkeypatch.setattr(R, "CONNECTION_TOL_MW", 0.0)
    n = _site()
    _series(n, [1.0, 0.5, 0.25])  # limits 20, 10, 5
    p = _solved(n, [20.0, 10.0, 5.0])
    assert p["connection_check"] == "within" and p["grid_connection_breaches"] == []


def test_a_tie_closed_in_one_period_only_is_not_off_the_grid():
    """GK A 46 ask 2: 0 in 2030, 1 in 2040 reads 20 MW, and an import in 2030
    exceeds 2030's limit of 0."""
    n = _site(periods=[2030, 2040])
    _series(n, [0.0, 0.0, 1.0, 1.0])
    cap = F.import_capacity(n, WEAK)
    assert (cap.mw, cap.off_grid, cap.by_period) == (
        20.0,
        False,
        {2030: 0.0, 2040: 20.0},
    )
    p = _solved(n, [3.0, 0.0, 5.0, 0.0])
    assert p["connection_check"] == "exceeds"
    assert dict(E._t_sizing(p).rows)[GRID_ROW] == (
        "2030: peak import 3.0 MW of 0.0 MW · 2040: peak import 5.0 MW of 20.0 MW · "
        "exceeds the limit in 2030 by 3.0 MW at time step 0"
    )


def test_a_constant_staged_limit_carries_no_per_period_key():
    """GK A 46 ask 1 (T4): a staged plan with a static p_max_pu reads as master."""
    n = _site(periods=[2030, 2040])
    p = _solved(n, [3.0, 0.0, 5.0, 0.0])
    assert "grid_connection_by_period" not in p and "grid_connection_breaches" not in p


@pytest.mark.parametrize(
    "breaches",
    [[{"period": "2030"}], [{"at": "x", "margin_mw": "2"}], "x", [None]],
)
def test_a_malformed_stored_breach_reads_unreadable_never_raises(breaches):
    p = {
        "grid_connection_mw": 10.0,
        "grid_import_peak_mw": 12.0,
        "connection_check": "exceeds",
        "grid_connection_breaches": breaches,
    }
    assert E._connection_cell(p) == E.BREACHES_UNREADABLE
