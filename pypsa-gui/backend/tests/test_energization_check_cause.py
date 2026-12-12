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
    assert when.startswith("period 2027, 15 Jan 00:00") and "(weather year 20" in when
    assert not when.startswith("20")


def test_snapshot_words_period_label():
    ts = pd.Timestamp("2030-01-15 00:00")
    assert (
        snapshot_words((2027, ts), period="2027")
        == "period 2027, 15 Jan 00:00 (weather year 2030)"
    )
    assert snapshot_words((2027, ts)) == "2030-01-15 00:00"
