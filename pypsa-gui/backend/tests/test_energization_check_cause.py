# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""template-e2e 02e: on eh_concentrator_staged the 2027 energization check says
why its limit (15 MW, the non-firm envelope) is below the 25 MW schedule, and
labels the binding hour by period, never by a bare weather-year date."""

import numpy as np
import pandas as pd
import pytest

from project_templates import eh_templates as T
from services.adequacy import site_peak as SP
from services.adequacy.site_peak import describe, peak_check, snapshot_words

TID = "eh_concentrator_staged"


@pytest.fixture(scope="module")
def row():
    # The year build holds the envelope events; the default window does not.
    build = T.BUILDERS[TID].__globals__["build_eh_concentrator_staged"]
    rows = peak_check(build(T, time_base="year"), None)
    return next(r for r in rows if r["period"] == "2027")


def test_2027_limit_is_the_envelope_below_the_schedule(row):
    assert row["energized_mw"] == pytest.approx(15.0)
    assert row["schedule_mw"] == pytest.approx(25.0)
    text = describe(row)
    assert (
        "15 MW energized import (the 2027 non-firm envelope, below the 25 MW schedule)"
        in text
    )


def test_binding_hour_is_labelled_by_period(row):
    when = row["binding_when"]
    assert (
        when.startswith("period 2027, 2030-01-15 00:00 (weather-year date)")
        and "(weather-year date)" in when
    )
    assert not when.startswith("20")


def test_snapshot_words_period_label():
    ts = pd.Timestamp("2030-01-15 00:00")
    assert (
        snapshot_words((2027, ts), period="2027")
        == "period 2027, 2030-01-15 00:00 (weather-year date)"
    )
    assert snapshot_words((2027, ts)) == "2030-01-15 00:00"


def test_a_period_at_its_schedule_has_no_cause_suffix():
    build = T.BUILDERS[TID].__globals__["build_eh_concentrator_staged"]
    rows = peak_check(build(T, time_base="year"), None)
    other = next(r for r in rows if r["period"] != "2027")
    assert not other["below_schedule"]
    assert "envelope" not in describe(other)


def test_single_period_axis_keeps_the_plain_date():
    """peak_check on a one-period view of the staged network (the mutant
    ``> 1`` → ``>= 1`` would label it by period)."""
    from unittest import mock

    from services.adequacy import site_peak as SP

    build = T.BUILDERS[TID].__globals__["build_eh_concentrator_staged"]
    n = build(T, time_base="year")
    with (
        mock.patch.object(SP, "_periods", lambda n: SP._periods.__wrapped__(n)[:1])
        if hasattr(SP._periods, "__wrapped__")
        else mock.patch.object(
            SP,
            "_periods",
            lambda n: [("all", __import__("numpy").ones(len(n.snapshots), bool))],
        )
    ):
        row = peak_check(n, None)[0]
    assert row["binding_when"] == row["binding_snapshot"]
    assert not row["binding_when"].startswith("period")


def test_efficiency_and_cause_share_one_bracket(row):
    text = describe({**row, "efficiency": 0.98})
    assert (
        "(the 2027 non-firm envelope, below the 25 MW schedule · × 0.98 efficiency)"
        in text
    )
    assert ") (" not in text
    assert "(× 0.98 efficiency)" in describe(
        {**row, "below_schedule": False, "efficiency": 0.98}
    )


def _year():
    return T.BUILDERS[TID].__globals__["build_eh_concentrator_staged"](
        T, time_base="year"
    )


def _row_2027(n):
    return next(r for r in peak_check(n, None) if r["period"] == "2027")


def test_cause_is_the_rating_when_p_nom_holds_it_under_the_schedule():
    n = _year()
    link = SP.import_links(n)[0]
    n.links.loc[link, "p_nom"] = 10.0
    n.links_t.p_max_pu[link] = 1.0
    r = _row_2027(n)
    assert r["limit_cause"] == "rating" and r["energized_mw"] == pytest.approx(10.0)
    text = describe(r)
    assert "the Link's 10 MW rating, below the 25 MW schedule" in text
    assert "envelope" not in text


def test_cause_is_the_envelope_when_p_max_pu_holds_it_under(row):
    assert row["limit_cause"] == "envelope"
    assert "the 2027 non-firm envelope" in describe(row)


def test_cause_is_neutral_when_links_mix():
    n = _year()
    link = SP.import_links(n)[0]
    n.add(
        "Link",
        "other",
        bus0=n.links.at[link, "bus0"],
        bus1=n.links.at[link, "bus1"],
        p_nom=5.0,
    )
    n.links.loc[link, "p_nom"] = 40.0
    n.links_t.p_max_pu[link] = 0.5  # 20 MW: p_max_pu holds it under 30
    sched = {
        k: np.full(len(n.snapshots), 30.0) for k in (link, "other")
    }  # "other": 5 MW rating
    kind, *_ = SP.limit_cause(n, sched, 0)
    assert kind == "mixed"
    assert "the Link's" not in describe({**_row_2027(_year()), "limit_cause": kind})
    assert "the import Links' own limits, below the 25 MW schedule" in describe(
        {**_row_2027(_year()), "limit_cause": kind}
    )


def test_no_cause_when_nothing_is_under_the_schedule():
    n = _year()
    link = SP.import_links(n)[0]
    sched = {link: np.full(len(n.snapshots), 1.0)}
    assert SP.limit_cause(n, sched, 0) == (None, 0.0, 0)


def test_an_unscheduled_import_link_does_not_fake_a_cause():
    """E1: ``e_t`` sums every import Link, the schedule only the scheduled ones."""
    from unittest import mock

    n = _year()
    link = SP.import_links(n)[0]
    n.add(
        "Link",
        "extra_import",
        bus0=n.links.at[link, "bus0"],
        bus1=n.links.at[link, "bus1"],
        p_nom=20.0,
    )
    with mock.patch.object(SP, "import_links", lambda _n: [link, "extra_import"]):
        r = _row_2027(n)
    # the extra Link lifts the all-Links sum (15 + 20 = 35) above the 25 MW schedule; only the
    # scheduled Link is compared with it
    assert r["limit_cause"] == "envelope" and r["below_schedule"]
    n.links_t.p_max_pu[link] = 1.0
    n.links.loc[link, "p_nom"] = 100.0
    with mock.patch.object(SP, "import_links", lambda _n: [link, "extra_import"]):
        r = _row_2027(n)
    assert not r["below_schedule"] and r["limit_cause"] is None


def test_envelope_needs_p_nom_at_least_the_schedule():
    n = _year()
    link = SP.import_links(n)[0]
    sched = {link: np.full(len(n.snapshots), 25.0)}
    n.links.loc[link, "p_nom"] = 25.0
    n.links_t.p_max_pu[link] = 0.6
    assert SP.limit_cause(n, sched, 0) == ("envelope", 0.0, 0)
    n.links.loc[link, "p_nom"] = 20.0
    n.links_t.p_max_pu[link] = 1.0
    assert SP.limit_cause(n, sched, 0) == ("rating", 20.0, 1)


def _two_links(p_nom_a, p_nom_b, pu_a, pu_b, sched_mw):
    n = _year()
    a = SP.import_links(n)[0]
    n.add(
        "Link",
        "second",
        bus0=n.links.at[a, "bus0"],
        bus1=n.links.at[a, "bus1"],
        p_nom=p_nom_b,
    )
    n.links.loc[a, "p_nom"] = p_nom_a
    n.links_t.p_max_pu[a] = pu_a
    n.links.loc["second", "p_max_pu"] = pu_b
    return n, {k: np.full(len(n.snapshots), sched_mw) for k in (a, "second")}


def test_two_rating_links_sum_and_are_worded_in_the_plural():
    n, sched = _two_links(10.0, 7.0, 1.0, 1.0, 25.0)
    assert SP.limit_cause(n, sched, 0) == ("rating", 17.0, 2)
    row = {
        **_row_2027(_year()),
        "limit_cause": "rating",
        "rating_mw": 17.0,
        "rating_links": 2,
    }
    text = describe(row)
    assert "the Links' 17 MW combined rating, below the 25 MW schedule" in text
    assert "the Link's" not in text


def test_rating_mw_is_zero_unless_the_cause_is_the_rating(row):
    assert row["limit_cause"] == "envelope" and row["rating_mw"] == 0.0
    n, sched = _two_links(40.0, 5.0, 0.5, 1.0, 30.0)
    assert SP.limit_cause(n, sched, 0) == ("mixed", 0.0, 0)


def test_rating_and_p_max_pu_both_holding_it_under_reads_own_limits():
    n = _year()
    link = SP.import_links(n)[0]
    n.links.loc[link, "p_nom"] = 20.0
    n.links_t.p_max_pu[link] = 0.5  # the import is 10 MW against a 25 MW schedule
    sched = {link: np.full(len(n.snapshots), 25.0)}
    assert SP.limit_cause(n, sched, 0) == ("mixed", 0.0, 0)


def test_snapshot_words_period_label_from_a_datetime64():
    ts = np.datetime64("2030-01-15T00:00")
    assert (
        snapshot_words((2027, ts), period="2027", label_period=False)
        == "2030-01-15 00:00 (weather-year date)"
    )


def test_no_cause_words_without_a_schedule_value(row):
    text = describe({**row, "schedule_mw": None})
    assert "envelope" not in text and "schedule" not in text


def test_an_hour_without_a_schedule_value_has_no_schedule_mw():
    """A schedule hour without a value is a supported state: schedule_mw is None
    (never NaN), nothing is below it, and the row serialises."""
    import json
    from unittest import mock

    from services.adequacy import energization as EN

    n = _year()
    real = EN.energization_mw

    def no_value(net, link):
        e = real(net, link)
        return None if e is None else np.full(len(e), np.nan)

    with mock.patch.object(EN, "energization_mw", no_value):
        r = _row_2027(n)
    assert r["schedule_mw"] is None and r["below_schedule"] is False
    assert r["limit_cause"] is None
    json.dumps(r, allow_nan=False)
