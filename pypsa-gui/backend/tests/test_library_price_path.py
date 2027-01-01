import subprocess
import sys

import numpy as np
import pytest

from services.library.price_path import (
    PricePathError,
    check_path,
    effective,
    fingerprint,
    in_year,
    over_period,
    sentences,
)


PATH = [
    {
        "year": 2027,
        "value": 10.0,
        "kind": "projection",
        "sources": ("alpha",),
        "assumptions": ("a",),
    },
    {
        "year": 2028,
        "value": 20.0,
        "kind": "projection",
        "sources": ("alpha",),
        "assumptions": ("a",),
        "low": 18.0,
        "high": 22.0,
    },
    {
        "year": 2029,
        "value": 30.0,
        "kind": "projection",
        "sources": ("beta",),
        "assumptions": ("b",),
    },
]


def test_check_path_sorts_without_mutating_and_rejects_invalid_paths():
    original = list(reversed(PATH))
    assert [p.year for p in check_path(original)] == [2027, 2028, 2029]
    assert original == list(reversed(PATH))
    for bad in ([], PATH + [PATH[0]], [dict(PATH[0], value=float("inf"))]):
        with pytest.raises(PricePathError):
            check_path(bad)


def test_in_year_cases_gaps_and_holding_are_explicit():
    r = in_year(PATH, 2028, "high")
    assert (r.value, r.year_used, r.held, r.missing_case) == (22.0, 2028, False, False)
    r = in_year(PATH, 2027, "low")
    assert (r.value, r.missing_case) == (10.0, True)
    assert any(
        "The requested case has no value" in s for s in sentences(r, "EUR/MWh", 2025)
    )
    r = in_year(PATH, 2031)
    assert (r.value, r.year_used, r.held) == (30.0, 2029, True)
    assert any(
        "Held at the value of 2029 for 2030 to 2031." in s
        for s in sentences(r, "EUR/MWh", 2025)
    )
    with pytest.raises(PricePathError, match="2027"):
        in_year(PATH, 2026)
    with pytest.raises(PricePathError):
        in_year([PATH[0], PATH[2]], 2028)
    with pytest.raises(PricePathError):
        in_year(PATH, 2028, "median")


def test_period_mean_uses_exact_period_years_and_validates_boundaries():
    one = over_period(PATH, 2028, 1)
    assert one.value == one.per_year[0].value == 20.0
    period = over_period(PATH, 2028, 3)
    assert [x.value for x in period.per_year] == [20.0, 30.0, 30.0]
    assert period.value == 80.0 / 3
    assert period.held_years == (2030,)
    assert over_period(PATH, 2028, 2).value == 25.0
    for years in (0, -1, 1.5, True):
        with pytest.raises(PricePathError):
            over_period(PATH, 2028, years)
    with pytest.raises(PricePathError):
        over_period(PATH, 2026, 2)


def test_effective_typed_zero_wins_and_invalid_typed_prices_are_refused():
    assert effective(PATH, 2028, 0).value == 0
    assert effective(PATH, 2028, None).value == 20
    assert effective(PATH, 2028, 0).origin == "typed"
    assert effective(PATH, 2028, None).origin == "path"
    for typed in (True, "0"):
        with pytest.raises(PricePathError):
            effective(PATH, 2028, typed)


def test_fingerprint_tracks_inputs_assumptions_sources_and_metadata_deterministically():
    base = fingerprint("power", 2, "middle", PATH, None, "EUR/MWh", 2025)
    assert base == fingerprint("power", 2, "middle", PATH, None, "EUR/MWh", 2025)
    script = "from services.library.price_path import fingerprint; path = [{'year': 2027, 'value': 10.0, 'kind': 'projection', 'sources': ('alpha',), 'assumptions': ('a',)}]; print(fingerprint('power', 2, 'middle', path, None, 'EUR/MWh', 2025))"
    restarted = subprocess.check_output(
        [sys.executable, "-c", script], text=True
    ).strip()
    single_year = [PATH[0]]
    assert restarted == fingerprint(
        "power", 2, "middle", single_year, None, "EUR/MWh", 2025
    )
    assert len(base) < 65
    variants = [
        ("gas", 2, "middle", PATH, None, "EUR/MWh", 2025),
        ("power", 3, "middle", PATH, None, "EUR/MWh", 2025),
        ("power", 2, "high", PATH, None, "EUR/MWh", 2025),
        ("power", 2, "middle", PATH, 0, "EUR/MWh", 2025),
        (
            "power",
            2,
            "middle",
            [dict(PATH[0], assumptions=("changed",)), *PATH[1:]],
            None,
            "EUR/MWh",
            2025,
        ),
        (
            "power",
            2,
            "middle",
            [dict(PATH[0], sources=("changed",)), *PATH[1:]],
            None,
            "EUR/MWh",
            2025,
        ),
        ("power", 2, "middle", PATH, None, "USD/MWh", 2025),
        ("power", 2, "middle", PATH, None, "EUR/MWh", 2026),
    ]
    assert all(fingerprint(*args) != base for args in variants)


def test_numeric_validation_and_period_mean_are_stable_and_finite():
    cancellation_path = [
        {
            "year": 2027,
            "value": 1e16,
            "kind": "synthetic",
            "sources": (),
            "assumptions": (),
        },
        {
            "year": 2028,
            "value": 1.0,
            "kind": "synthetic",
            "sources": (),
            "assumptions": (),
        },
        {
            "year": 2029,
            "value": -1e16,
            "kind": "synthetic",
            "sources": (),
            "assumptions": (),
        },
    ]
    assert over_period(cancellation_path, 2027, 3).value == pytest.approx(1 / 3)
    large_path = [dict(point, value=1e308) for point in cancellation_path]
    assert over_period(large_path, 2027, 3).value == 1e308
    residual_path = [
        {
            "year": 2030 + index,
            "value": value,
            "kind": "synthetic",
            "sources": (),
            "assumptions": (),
        }
        for index, value in enumerate(
            [
                1.7976931348623157e308,
                1.7976931348623157e308,
                -1.7976931348623157e308,
                -1.7976931348623157e308,
                1e-16,
            ]
        )
    ]
    assert over_period(residual_path, 2030, 5).value == pytest.approx(
        2e-17, rel=1e-15, abs=0
    )
    with pytest.raises(PricePathError):
        check_path([dict(PATH[0], value=True)])
    with pytest.raises(PricePathError):
        check_path([dict(PATH[0], value=10**10000)])
    with pytest.raises(PricePathError):
        effective(PATH, 2028, 0, case="invalid")


def test_whole_numpy_year_inputs_are_accepted_and_non_whole_values_refused():
    numpy_path = [
        dict(PATH[0], year=np.int64(2027)),
        dict(PATH[1], year=np.float64(2028.0)),
        dict(PATH[2], year=np.int32(2029)),
    ]
    assert [point.year for point in check_path(numpy_path)] == [2027, 2028, 2029]
    assert in_year(PATH, np.float64(2028.0)).value == 20.0
    assert over_period(PATH, np.float64(2028.0), np.int64(1)).value == 20.0
    assert fingerprint("power", 2, "middle", PATH, None, "EUR/MWh", np.float64(2025.0))
    assert sentences(in_year(PATH, 2028), "EUR/MWh", np.int64(2025))[0] == (
        "Values are in EUR/MWh of 2025."
    )

    invalid = (True, np.bool_(True), 2028.5, np.float64(np.nan), np.float64(np.inf))
    for value in invalid:
        with pytest.raises(PricePathError):
            check_path([dict(PATH[0], year=value)])
        with pytest.raises(PricePathError):
            in_year(PATH, value)
        with pytest.raises(PricePathError):
            over_period(PATH, value, 1)
        with pytest.raises(PricePathError):
            over_period(PATH, 2028, value)


def test_plain_provenance_text_stays_a_whole_label():
    path = [dict(PATH[0], sources="Example source", assumptions="Example note")]
    point = check_path(path)[0]
    assert point.sources == ("Example source",)
    assert point.assumptions == ("Example note",)
    assert "projection for 2027; sources: Example source." in sentences(
        in_year(path, 2027), "EUR/MWh", 2025
    )


@pytest.mark.parametrize("missing_kind", [None, "", " "])
def test_year_point_requires_a_named_kind(missing_kind):
    with pytest.raises(PricePathError, match="kind"):
        check_path([dict(PATH[0], kind=missing_kind)])
    path = [{key: value for key, value in PATH[0].items() if key != "kind"}]
    with pytest.raises(PricePathError, match="kind"):
        check_path(path)


def test_held_period_has_one_sentence_for_the_complete_suffix():
    period = over_period(PATH, 2028, 5)
    held_lines = [
        text
        for text in sentences(period, "EUR/MWh", 2025)
        if text.startswith("Held at")
    ]
    assert held_lines == ["Held at the value of 2029 for 2030 to 2032."]


def test_known_low_value_and_fallback_are_both_kept_in_the_period():
    low = in_year(PATH, 2028, "low")
    assert (low.value, low.missing_case) == (18.0, False)
    period = over_period(PATH, 2028, 2, "low")
    assert (period.value, period.missing_case_years) == (24.0, (2029,))


def test_fingerprint_includes_money_basis_source_and_the_held_anchor_year():
    def digest(path, currency="EUR/MWh", money_year=2025):
        return fingerprint("electric", 1, "low", path, None, currency, money_year)

    one = [PATH[-1]]
    moved = [dict(PATH[-1], year=2030)]
    assert in_year(one, 2031).year_used == 2029
    assert in_year(moved, 2031).year_used == 2030
    assert digest(one) != digest(moved)
    assert digest(one) != digest(one, currency="CAD/MWh")
    assert digest(one) != digest(one, money_year=2026)
    assert digest(one) != digest([dict(PATH[-1], sources=("Another source",))])


def test_held_notice_starts_at_first_requested_year_for_an_entirely_held_period():
    period = over_period(PATH, 2034, 3)
    held_lines = [
        text
        for text in sentences(period, "EUR/MWh", 2025)
        if text.startswith("Held at")
    ]
    assert held_lines == ["Held at the value of 2029 for 2034 to 2036."]


def test_period_provenance_groups_path_years_sources_assumptions_and_fallbacks():
    path = [
        dict(PATH[0], assumptions=("same",)),
        dict(PATH[1], assumptions=("same",)),
        dict(PATH[2], assumptions=("other",), low=None),
    ]
    period = over_period(path, 2027, 4, "low")
    lines = sentences(period, "EUR/MWh", 2025)
    assert lines[2:] == [
        "The requested case has no value for 2027, 2029 to 2030; the middle value is used.",
        "projection for 2027; sources: alpha.",
        "Assumptions: same.",
        "projection for 2028; sources: alpha.",
        "Assumptions: same.",
        "projection for 2029; sources: beta.",
        "Assumptions: other.",
        "Held at the value of 2029 for 2030.",
    ]


def test_single_held_year_uses_singular_year_wording():
    assert "Held at the value of 2029 for 2030." in sentences(
        in_year(PATH, 2030), "EUR/MWh", 2025
    )


@pytest.mark.parametrize("field", ["value", "low", "high", "kind"])
def test_fingerprint_changes_for_each_displayed_path_field(field):
    base = fingerprint("power", 2, "middle", PATH, None, "EUR/MWh", 2025)
    changed = [
        dict(PATH[0], **{field: "changed" if field == "kind" else 99.0}),
        *PATH[1:],
    ]
    assert fingerprint("power", 2, "middle", changed, None, "EUR/MWh", 2025) != base


@pytest.mark.parametrize("field", ["low", "high"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_price_bounds_are_refused(field, value):
    with pytest.raises(PricePathError):
        check_path([dict(PATH[0], **{field: value})])
