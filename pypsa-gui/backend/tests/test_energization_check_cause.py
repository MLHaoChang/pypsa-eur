# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""template-e2e 02e: on eh_concentrator_staged the 2027 energization check says
why its limit (15 MW, the non-firm envelope) is below the 25 MW schedule, and
labels the binding hour by period, never by a bare weather-year date."""

import pandas as pd
import pytest

from project_templates import eh_templates as T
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
