"""LC-06 S11, LC-D03: leap day, a DST date and out-of-order timestamps.

The seam is the copilot's ``set_snapshots`` and ``upload_timeseries`` tools. The
oracles are counted by hand and read from the network the tools built, solved on a
copy with ``pypsa`` alone.

Hand oracle, one bus, G1 20 MW at 10 EUR/MWh, L1 5 MW, unit weights:
- 2028-02-28 00:00 to 2028-03-01 23:00 hourly is three days of 24 h = 72 snapshots,
  and 2027's same dates are two days = 48: the leap day is there only in 2028. The
  solved objective is 10 · 5 · 72 = 3600 EUR (2400 for 2027).
- Snapshots are wall-clock and zone-free: 2026-03-28 to 2026-03-30 (the EU spring
  change falls on 29 March) has 72 hourly snapshots, no hour is dropped or doubled.
- A CSV whose rows are out of order is aligned by its timestamps: 03:00 -> 4, 01:00 -> 2,
  00:00 -> 1, 02:00 -> 3 puts 1, 2, 3, 4 on 00:00 to 03:00, an objective of 10 · (1+2+3+4) = 100.

Upload guards (ticket 33, ``LC-D03.upload_guards``), on a four-snapshot network:
- a repeated timestamp is refused as ``timeseries_duplicate_timestamp`` and the stored
  series is unchanged;
- a CSV missing 02:00 is stored and the gap is forward-filled (1, 2, 2, 4), named in
  ``filled_snapshots``;
- a CSV wholly outside the horizon is refused as ``timeseries_outside_horizon`` and the
  snapshots are unchanged, unless ``replace_horizon=True`` confirms the replacement;
- the first upload to a blank network (PyPSA's placeholder ``now`` snapshot) is accepted
  and the snapshots become the CSV's.
"""

# ruff: noqa: F811 -- shared public harness fixtures
import pandas as pd
import pypsa
import pytest

from services import chat_tools
from services.pypsa_service import PyPSAService
from tests.test_workflow_tools import helpers_state  # noqa: F401

REL = 1e-9


@pytest.fixture
def alpha(client, session_ctx, install_network):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2026-01-01", periods=2, freq="h"))
    n.add("Bus", "B1", v_nom=110)
    n.add("Generator", "G1", bus="B1", p_nom=20, marginal_cost=10)
    n.add("Load", "L1", bus="B1", p_set=5)
    install_network(n)
    response = client.post("/api/projects/Alpha")
    assert response.status_code == 200, response.text
    binding = PyPSAService.bind_request_context(session_ctx(client))
    cell = PyPSAService.bind_turn_cell()
    try:
        yield
    finally:
        PyPSAService._turn_cell.reset(cell)
        PyPSAService.reset_request_context(binding)


def _objective():
    n = PyPSAService.get_network().copy()
    status, _ = n.optimize(solver_name="highs")
    assert status == "ok"
    return n.objective


@pytest.mark.parametrize(
    "start, end, hours, objective",
    [
        ("2028-02-28 00:00", "2028-03-01 23:00", 72, 3600.0),
        ("2027-02-28 00:00", "2027-03-01 23:00", 48, 2400.0),
        ("2026-03-28 00:00", "2026-03-30 23:00", 72, 3600.0),
    ],
)
def test_the_horizon_has_the_hand_counted_hours_and_cost(
    alpha, start, end, hours, objective
):
    assert chat_tools.set_snapshots(start, end, "h") == {"count": hours}
    snaps = PyPSAService.get_network().snapshots
    assert len(snaps) == hours and snaps.is_unique and snaps.is_monotonic_increasing
    assert (snaps[1:] - snaps[:-1] == pd.Timedelta("1h")).all()
    assert _objective() == pytest.approx(objective, rel=REL)


def test_an_out_of_order_csv_is_aligned_by_its_timestamps(alpha):
    chat_tools.set_snapshots("2026-01-01 00:00", "2026-01-01 03:00", "h")
    csv = "snapshot,L1\n2026-01-01 03:00,4\n2026-01-01 01:00,2\n2026-01-01 00:00,1\n2026-01-01 02:00,3\n"
    assert chat_tools.upload_timeseries("loads", "L1", "p_set", csv)["rows"] == 4
    series = PyPSAService.get_network().loads_t.p_set["L1"]
    assert {str(t): v for t, v in series.items()} == {
        "2026-01-01 00:00:00": 1.0,
        "2026-01-01 01:00:00": 2.0,
        "2026-01-01 02:00:00": 3.0,
        "2026-01-01 03:00:00": 4.0,
    }
    assert _objective() == pytest.approx(100.0, rel=REL)


def _four(alpha):
    chat_tools.set_snapshots("2026-01-01 00:00", "2026-01-01 03:00", "h")
    ok = "snapshot,L1\n" + "".join(f"2026-01-01 0{h}:00,{h + 1}\n" for h in range(4))
    chat_tools.upload_timeseries("loads", "L1", "p_set", ok)
    return list(PyPSAService.get_network().loads_t.p_set["L1"])


def _kind(result):
    detail = result.get("detail", result) if isinstance(result, dict) else result
    return detail.get("error_kind") if isinstance(detail, dict) else None


def _refused(csv):
    from fastapi import HTTPException

    try:
        chat_tools.upload_timeseries("loads", "L1", "p_set", csv)
    except HTTPException as exc:
        return exc.detail
    pytest.fail("the upload was accepted")


def test_a_repeated_timestamp_is_refused_and_stores_nothing(alpha):
    before = _four(alpha)
    csv = "snapshot,L1\n2026-01-01 00:00,9\n2026-01-01 01:00,2\n2026-01-01 01:00,7\n2026-01-01 03:00,4\n"
    detail = _refused(csv)
    assert detail["error_kind"] == "timeseries_duplicate_timestamp"
    assert "2026-01-01 01:00" in detail["message"]
    assert (
        list(PyPSAService.get_network().loads_t.p_set["L1"])
        == before
        == [1.0, 2.0, 3.0, 4.0]
    )


def test_a_missing_snapshot_is_forward_filled_and_named(alpha):
    _four(alpha)
    csv = "snapshot,L1\n2026-01-01 00:00,1\n2026-01-01 01:00,2\n2026-01-01 03:00,4\n"
    result = chat_tools.upload_timeseries("loads", "L1", "p_set", csv)
    assert result["rows"] == 3
    assert result["filled_snapshots"] == ["2026-01-01 02:00:00"]
    assert list(PyPSAService.get_network().loads_t.p_set["L1"]) == [1.0, 2.0, 2.0, 4.0]
    assert _objective() == pytest.approx(10 * (1 + 2 + 2 + 4), rel=REL)


def test_an_off_horizon_csv_is_refused_and_keeps_the_snapshots(alpha):
    before = _four(alpha)
    snaps = list(PyPSAService.get_network().snapshots)
    csv = "snapshot,L1\n2026-06-01 00:00,8\n2026-06-01 01:00,9\n"
    assert _refused(csv)["error_kind"] == "timeseries_outside_horizon"
    n = PyPSAService.get_network()
    assert list(n.snapshots) == snaps and list(n.loads_t.p_set["L1"]) == before


def test_an_off_horizon_csv_replaces_the_snapshots_once_confirmed(alpha):
    import io

    from fastapi import UploadFile

    from routers.network import upload_timeseries as route

    _four(alpha)
    csv = "snapshot,L1\n2026-06-01 00:00,8\n2026-06-01 01:00,9\n"
    upload = UploadFile(filename="L1.csv", file=io.BytesIO(csv.encode()))
    result = chat_tools._sync(
        route(component="loads", attribute="p_set", file=upload, replace_horizon=True)
    )
    assert result["rows"] == 2
    assert len(PyPSAService.get_network().snapshots) == 2


def test_the_first_upload_to_a_blank_network_adopts_the_csv_range(
    alpha, install_network
):
    n = pypsa.Network()
    n.add("Bus", "B1", v_nom=110)
    n.add("Load", "L1", bus="B1", p_set=5)
    assert not isinstance(n.snapshots, pd.DatetimeIndex)
    install_network(n)
    csv = "snapshot,L1\n2026-06-01 00:00,8\n2026-06-01 01:00,9\n"
    assert chat_tools.upload_timeseries("loads", "L1", "p_set", csv)["rows"] == 2
    assert [str(t) for t in PyPSAService.get_network().snapshots] == [
        "2026-06-01 00:00:00",
        "2026-06-01 01:00:00",
    ]


@pytest.mark.parametrize(
    "csv",
    [
        "snapshot,L1\n2026-01-01 00:00+01:00,9\n2026-01-01 01:00+01:00,9\n",
        "snapshot,L1\n2026-01-01T00:00:00+00:00,9\n2026-01-01T01:00:00+00:00,9\n"
        "2026-01-01T02:00:00+00:00,9\n2026-01-01T03:00:00+00:00,9\n",
        "snapshot,L1\n2026-01-01 00:00+01:00,9\n2026-01-01 01:00+02:00,9\n",
        "snapshot,L1\n2026-01-01 00:00 Europe/Berlin,9\n2026-01-01 01:00 Europe/Berlin,9\n",
    ],
    ids=["offset", "utc", "mixed_offsets", "named_zone"],
)
def test_a_timezone_aware_csv_is_refused_typed_and_stores_nothing(alpha, csv):
    before = _four(alpha)
    snaps = list(PyPSAService.get_network().snapshots)
    assert _refused(csv)["error_kind"] == "timeseries_timezone_aware"
    n = PyPSAService.get_network()
    assert list(n.snapshots) == snaps and list(n.loads_t.p_set["L1"]) == before


@pytest.mark.parametrize(
    "csv",
    [
        "snapshot,L1\nEurope/Berlin 2026-01-01 00:00,9\nEurope/Berlin 2026-01-01 01:00,9\n",
        "snapshot,L1\nUTC 2026-01-01 00:00,9\nUTC 2026-01-01 01:00,9\n",
        "snapshot,L1\nCET 2026-01-01 00:00,9\nCET 2026-01-01 01:00,9\n",
        "snapshot,L1\n2026-01-01 00:00 CEST,9\n2026-01-01 01:00 CEST,9\n",
        "snapshot,L1\n2026-01-01 00:00 EST,9\n2026-01-01 01:00 EST,9\n",
        "snapshot,L1\n2026-01-01 00:00 PST,9\n2026-01-01 01:00 PST,9\n",
    ],
    ids=[
        "zone_before_time",
        "utc_before_time",
        "cet_before",
        "cest_after",
        "est_after",
        "pst_after",
    ],
)
def test_a_zone_name_before_the_time_is_refused_as_timezone_aware(alpha, csv):
    before = _four(alpha)
    detail = _refused(csv)
    assert detail["error_kind"] == "timeseries_timezone_aware"
    assert list(PyPSAService.get_network().loads_t.p_set["L1"]) == before


@pytest.mark.parametrize(
    "first, second",
    [
        ("Thu 2026-01-01 00:00", "Jan 1 2026 01:00"),
        ("Jan 1 2026 00:00", "Thu 2026-01-01 01:00"),
        ("2026-01-01 00:00 Mon", "Jan 1 2026 01:00"),
        ("1/1/2026 12:00 PM", "Thu 2026-01-01 01:00"),
        ('"January 1, 2026 00:00"', "Thu 2026-01-01 01:00"),
    ],
    ids=[
        "weekday_then_month",
        "month_then_weekday",
        "weekday_after",
        "am_pm_after",
        "month_name_then_weekday",
    ],
)
def test_a_naive_timestamp_led_by_a_weekday_or_month_is_not_called_timezone_aware(
    alpha, first, second
):
    import io

    csv = f"snapshot,L1\n{first},7\n{second},8\n"
    # Mixed formats keep the index object-typed, the only path that reaches the zone-name guard.
    assert (
        pd.read_csv(io.StringIO(csv), index_col=0, parse_dates=True).index.dtype
        == object
    )
    before = _four(alpha)
    # Mixed-format strings are never parsed to times, so the CSV cannot align to the
    # horizon: it is refused as off-horizon (pre-existing), not as a zone.
    assert _refused(csv)["error_kind"] == "timeseries_outside_horizon"
    assert list(PyPSAService.get_network().loads_t.p_set["L1"]) == before


@pytest.mark.parametrize(
    "component, attribute, name",
    [
        ("loads", "p_set", "L1"),
        ("generators", "p_max_pu", "G1"),
    ],
    ids=["mw_valued", "per_unit"],
)
@pytest.mark.parametrize(
    "stamp",
    [
        "2026-01-01 00:00+01:00",
        "2026-01-01 00:00 Europe/Berlin",
        "Europe/Berlin 2026-01-01 00:00",
    ],
    ids=["offset", "zone_after", "zone_before"],
)
def test_a_timezone_aware_column_is_refused_the_same_for_mw_and_per_unit(
    alpha, component, attribute, name, stamp
):
    from fastapi import HTTPException

    csv = f"snapshot,{name}\n{stamp},1\n"
    with pytest.raises(HTTPException) as exc:
        chat_tools.upload_timeseries(component, name, attribute, csv)
    assert exc.value.status_code == 422
    assert exc.value.detail["error_kind"] == "timeseries_timezone_aware"
    assert (
        name
        not in getattr(PyPSAService.get_network(), f"{component}_t")[attribute].columns
    )


@pytest.fixture
def two_periods(alpha):
    n = PyPSAService.get_network()
    n.set_snapshots(pd.date_range("2026-01-01", periods=2, freq="h"))
    n.set_investment_periods([2030, 2040])
    assert isinstance(n.snapshots, pd.MultiIndex)
    return n


@pytest.mark.parametrize(
    "kwargs", [{}, {"period": 2030}], ids=["broadcast", "per_period"]
)
def test_an_off_horizon_csv_on_a_period_network_is_refused_and_stores_nothing(
    two_periods, kwargs
):
    import io

    from fastapi import HTTPException, UploadFile

    from routers.network import upload_timeseries as route
    from services.user_timeseries import _user_ts

    snaps = list(two_periods.snapshots)
    csv = "snapshot,L1\n2026-06-01 00:00,8\n2026-06-01 01:00,9\n"
    upload = UploadFile(filename="L1.csv", file=io.BytesIO(csv.encode()))
    with pytest.raises(HTTPException) as exc:
        chat_tools._sync(
            route(component="loads", attribute="p_set", file=upload, **kwargs)
        )
    assert exc.value.detail["error_kind"] == "timeseries_outside_horizon"
    assert list(PyPSAService.get_network().snapshots) == snaps
    assert ("loads", "p_set", "L1") not in _user_ts


def test_an_integer_indexed_csv_on_a_range_snapshot_network_is_not_called_timezone_aware(
    alpha,
):
    n = PyPSAService.get_network()
    n.set_snapshots(pd.RangeIndex(4))
    result = chat_tools.upload_timeseries(
        "loads", "L1", "p_set", "snapshot,L1\n0,1\n1,2\n2,3\n3,4\n"
    )
    assert result["rows"] == 4


def _refusal_or_none(csv):
    from fastapi import HTTPException

    try:
        chat_tools.upload_timeseries("loads", "L1", "p_set", csv)
    except HTTPException as exc:
        return exc.detail
    return None


# LC-33d: zone matching. Unambiguous multi-letter abbreviations match in any case;
# an abbreviation that is also an ordinary word or data token when lower-cased
# (cat, eat, wat, wet, west, ut, z, ist) stays case-sensitive, so 'west' or 'z' in
# a data column is not taken for a zone. Unlisted zone-like tokens are refused.
@pytest.mark.parametrize(
    "zone", ["cet", "Cet", "cest", "est", "Est", "pst", "utc", "Utc", "gmt", "aest"]
)
@pytest.mark.parametrize("where", ["after", "before"])
def test_a_lowercase_or_mixed_case_zone_abbreviation_is_refused_as_timezone_aware(
    alpha, zone, where
):
    t0, t1 = ("2026-01-01 00:00", "2026-01-01 01:00")
    rows = (
        [f"{t0} {zone}", f"{t1} {zone}"]
        if where == "after"
        else [f"{zone} {t0}", f"{zone} {t1}"]
    )
    before = _four(alpha)
    assert (
        _refused(f"snapshot,L1\n{rows[0]},9\n{rows[1]},9\n")["error_kind"]
        == "timeseries_timezone_aware"
    )
    assert list(PyPSAService.get_network().loads_t.p_set["L1"]) == before


@pytest.mark.parametrize("word", ["CAT", "EAT", "WAT", "WET", "WEST", "UT", "IST", "Z"])
def test_the_upper_case_form_of_a_case_sensitive_word_is_still_a_zone(alpha, word):
    csv = f"snapshot,L1\n2026-01-01 00:00 {word},9\n2026-01-01 01:00 {word},9\n"
    assert _refused(csv)["error_kind"] == "timeseries_timezone_aware"


def test_a_non_timestamp_row_with_a_zone_like_tail_is_not_called_a_zone(alpha):
    csv = "snapshot,L1\nQ1 Peak,9\nQ2 OFF,9\n"
    assert (_refusal_or_none(csv) or {}).get(
        "error_kind"
    ) != "timeseries_timezone_aware"


@pytest.mark.parametrize(
    "word", ["cat", "eat", "wat", "wet", "west", "ut", "z", "ist", "Cat", "West", "Ist"]
)
def test_an_ordinary_word_or_token_is_not_taken_for_a_zone(alpha, word):
    csv = f"snapshot,L1\n2026-01-01 00:00 {word},9\n2026-01-01 01:00 {word},9\n"
    assert (_refusal_or_none(csv) or {}).get(
        "error_kind"
    ) != "timeseries_timezone_aware"


@pytest.mark.parametrize("token", ["ChST", "CHST", "SAMT", "ChsT", "NCT", "QXZT"])
@pytest.mark.parametrize("where", ["after", "before"])
def test_an_unlisted_zone_like_token_is_refused_with_a_reason_naming_it(
    alpha, token, where
):
    t0, t1 = ("2026-01-01 00:00", "2026-01-01 01:00")
    rows = (
        [f"{t0} {token}", f"{t1} {token}"]
        if where == "after"
        else [f"{token} {t0}", f"{token} {t1}"]
    )
    before = _four(alpha)
    detail = _refused(f"snapshot,L1\n{rows[0]},9\n{rows[1]},9\n")
    assert detail["error_kind"] == "timeseries_timezone_aware"
    assert token in detail["message"]
    assert list(PyPSAService.get_network().loads_t.p_set["L1"]) == before


@pytest.mark.parametrize(
    "token",
    [
        "PM",
        "AM",
        "pm",
        "A.M.",
        "P.M.",
        "Mon",
        "MON",
        "jan",
        "THURS",
        "Thurs",
        "Tues",
        "Thur",
        "Sept",
        "SEPT",
        "Sun",
    ],
)
def test_a_naive_am_pm_weekday_or_month_token_is_not_called_a_zone(alpha, token):
    csv = f"snapshot,L1\n2026-01-01 00:00 {token},9\n2026-01-01 01:00 {token},9\n"
    assert (_refusal_or_none(csv) or {}).get(
        "error_kind"
    ) != "timeseries_timezone_aware"


@pytest.mark.parametrize("token", ["Hr", "LT", "hr", "Xy"])
def test_a_two_letter_token_is_not_an_unlisted_zone(alpha, token):
    csv = f"snapshot,L1\n2026-01-01 00:00 {token},9\n2026-01-01 01:00 {token},9\n"
    assert (_refusal_or_none(csv) or {}).get(
        "error_kind"
    ) != "timeseries_timezone_aware"


def test_chst_is_still_refused_as_an_unlisted_zone(alpha):
    detail = _refused("snapshot,L1\n2026-01-01 00:00 ChST,9\n2026-01-01 01:00 ChST,9\n")
    assert detail["error_kind"] == "timeseries_timezone_aware"
    assert "ChST" in detail["message"]


def test_the_refusal_echoes_at_most_five_tokens_with_a_more_tail(alpha):
    toks = ["ABCT", "BCDT", "CDET", "DEFT", "EFGT", "FGHT", "GHIT"]
    rows = [f"2026-01-01 {h:02d}:00 {t}" for h, t in enumerate(toks)]
    detail = _refused("snapshot,L1\n" + "".join(f"{r},9\n" for r in rows))
    msg = detail["message"]
    assert "ABCT, BCDT, CDET, DEFT, EFGT, +2 more" in msg
    assert "FGHT" not in msg and "GHIT" not in msg
