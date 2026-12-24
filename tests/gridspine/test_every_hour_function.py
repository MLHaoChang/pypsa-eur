"""
The shared "judge every hour" function (E9-01). Oracle: the plain loop
over the hours.
"""

import math

import pandas as pd
import pytest

from gridspine.static import every_hour as E
from gridspine.static import parallel

HOURS = [(2030, 0), (2030, 1), (2035, 0), (2035, 1)]
LOAD = {(2030, 0): 80.0, (2030, 1): 120.0, (2035, 0): 80.0, (2035, 1): 95.0}


def _context(load):
    return load


def _judge(load, hour):
    return {"loading": load[hour]}


def _explode(load, hour):
    raise RuntimeError(f"no answer at {hour}")


def value(r):
    return r["loading"]


def failed(r):
    return r["loading"] > 100


@pytest.mark.parametrize("workers", [1, 2])
def test_every_hour_has_its_own_result_at_any_worker_count(workers):
    told = []
    ran = E.judge_hours(
        HOURS,
        _judge,
        _context,
        (LOAD,),
        n_workers=workers,
        progress=lambda *a: told.append(a),
        should_stop=lambda: False,
    )
    assert list(ran) == HOURS
    assert {h: r["loading"] for h, r in ran.items()} == LOAD
    assert told[-1] == (4, 4)


def test_the_summary_names_the_worst_and_every_failing_hour():
    found = E.summarise(
        E.judge_hours(HOURS, _judge, _context, (LOAD,)), HOURS, value, failed
    )
    assert (found.hours, found.judged, found.not_judged) == (4, 4, ())
    assert found.failing == ((2030, 1),) and found.ok is False
    assert (found.worst_hour, found.worst_value) == ((2030, 1), 120.0)


def test_with_no_failing_hour_the_worst_is_the_one_nearest_to_the_limit():
    ran = {h: {"loading": v} for h, v in LOAD.items() if v < 100}
    found = E.summarise(ran, list(ran), value, failed)
    assert found.ok is True and found.failing == ()
    assert found.worst_hour == (2035, 1)
    low = E.summarise(ran, list(ran), value, lambda r: r["loading"] < 50, worst=min)
    assert low.ok is True and low.worst_hour == (2030, 0)  # the first of two equal ones


@pytest.mark.parametrize("missing", [None, math.nan, pd.NA])
def test_an_hour_without_a_result_is_named_and_never_a_pass(missing):
    ran = {(2030, 0): {"loading": 80.0}, (2030, 1): {"loading": missing}}
    found = E.summarise(ran, list(ran), value, failed_or_none)
    assert found.not_judged == ((2030, 1),) and found.judged == 1
    assert found.ok is None
    ran[(2030, 2)] = {"loading": 101.0}
    assert E.summarise(ran, list(ran), value, failed_or_none).ok is False


def failed_or_none(r):
    return False if pd.isna(r["loading"]) else r["loading"] > 100


def test_no_hours_is_no_pass():
    found = E.summarise({}, [], value, failed)
    assert found.ok is None and found.worst_hour is None and found.worst_value is None


def test_an_infinite_value_is_a_result():
    found = E.summarise({(2030, 0): {"loading": math.inf}}, [(2030, 0)], value, failed)
    assert found.failing == ((2030, 0),) and found.worst_value == math.inf


def tables():
    rows = [(p, h, u, 5.0) for p, h in HOURS for u in ("a", "b")]
    return pd.DataFrame(rows, columns=["period", "hour", "unit", "p_mw"])


def test_hours_with_the_same_inputs_are_run_once_and_a_period_apart_are_not():
    alike = E.alike_hours(HOURS, [tables()])
    assert alike == {
        (2030, 0): (2030, 0),
        (2030, 1): (2030, 0),
        (2035, 0): (2035, 0),
        (2035, 1): (2035, 0),
    }
    told = []
    ran = E.judge_hours(
        HOURS,
        _judge,
        _context,
        (LOAD,),
        alike=alike,
        progress=lambda *a: told.append(a),
    )
    assert list(ran) == HOURS and told[-1] == (2, 2)


def test_without_the_grouping_every_hour_is_run_even_with_equal_results():
    told = []
    same = dict.fromkeys(HOURS, 80.0)
    E.judge_hours(HOURS, _judge, _context, (same,), progress=lambda *a: told.append(a))
    assert told[-1] == (4, 4)


def test_hours_read_from_a_float_column_are_whole_numbers():
    ran = E.judge_hours([(2030.0, 0.0)], _judge, _context, (LOAD,))
    assert [type(x) for h in ran for x in h] == [int, int]


@pytest.mark.parametrize(
    "column,to", [("p_mw", 5.0 + 1e-12), ("unit", "c"), ("new", 1)]
)
def test_any_column_that_differs_makes_an_hour_its_own(column, to):
    t = tables()
    if column not in t:
        t[column] = 0
    t.loc[2, column] = to  # hour (2030, 1)
    alike = E.alike_hours(HOURS, [t])
    assert alike[(2030, 1)] == (2030, 1)


def test_a_mark_and_a_missing_row_make_an_hour_its_own():
    t = tables()
    assert E.alike_hours(HOURS, [t], {(2030, 1)})[(2030, 1)] == (2030, 1)
    assert E.alike_hours(HOURS, [t], None)[(2030, 1)] == (2030, 0)
    gone = t[~((t["period"] == 2030) & (t["hour"] == 1))]
    assert E.alike_hours(HOURS, [gone.reset_index(drop=True)])[(2030, 1)] == (2030, 1)


def test_a_stop_and_an_error_give_no_result():
    with pytest.raises(parallel.Stopped):
        E.judge_hours(HOURS, _judge, _context, (LOAD,), should_stop=lambda: True)
    with pytest.raises(RuntimeError, match=r"\(2030, 0\)"):
        E.judge_hours(HOURS, _explode, _context, (LOAD,))


def test_every_table_and_every_mark_counts():
    other = tables()
    other.loc[2, "p_mw"] = 6.0  # hour (2030, 1), in the second table only
    assert E.alike_hours(HOURS, [tables(), other])[(2030, 1)] == (2030, 1)
    assert E.alike_hours(HOURS, [tables()], set(), {(2030, 1)})[(2030, 1)] == (2030, 1)


@pytest.mark.parametrize("a,b", [(None, ""), (1, "1"), (True, "True"), (0, 0.0)])
def test_cells_that_only_look_the_same_are_not_the_same(a, b):
    t = tables()
    t["note"] = pd.Series([a] * len(t), dtype=object)
    t.loc[2, "note"] = b
    assert E.alike_hours(HOURS, [t])[(2030, 1)] == (2030, 1)


def test_a_table_that_could_lose_a_difference_is_refused():
    named = tables().set_index("unit")
    many = tables().set_index(["period", "hour", "unit"], drop=False)
    numbered = tables().rename_axis("position")
    texts = tables().set_index(pd.Index(list("abcdefgh")))
    lists = tables().assign(curve=[[1.0]] * 8)
    for t, why in (
        (named, "index"),
        (many, "index"),
        (numbered, "index"),
        (texts, "index"),
        (lists, "curve"),
    ):
        with pytest.raises(ValueError, match=why):
            E.alike_hours(HOURS, [t])
    for bad in (0.5, math.nan):
        with pytest.raises(ValueError, match="whole numbers"):
            E.alike_hours(HOURS, [tables().assign(hour=bad)])


def test_hours_and_marks_that_are_text_are_refused_not_ignored():
    with pytest.raises(ValueError, match="whole numbers"):
        E.alike_hours([("2030", "0")], [tables()])
    with pytest.raises(ValueError, match="whole numbers"):
        E.alike_hours(HOURS, [tables()], {("2030", "1")})
    with pytest.raises(ValueError, match="whole numbers"):
        E.judge_hours([(2030, 0.5)], _judge, _context, (LOAD,))


def test_hours_that_share_a_run_can_be_labelled_one_by_one():
    ran = E.judge_hours(
        HOURS, _judge, _context, (LOAD,), alike=E.alike_hours(HOURS, [tables()])
    )
    for hour, result in ran.items():
        result["hour"] = hour
    assert [r["hour"] for r in ran.values()] == HOURS


def test_a_stop_during_the_last_hour_gives_no_result():
    done = []
    with pytest.raises(parallel.Stopped):
        E.judge_hours(
            HOURS,
            _judge,
            _context,
            (LOAD,),
            progress=lambda *a: done.append(a),
            should_stop=lambda: len(done) == 4,
        )


def verdict(r):
    return r["fails"]


@pytest.mark.parametrize("none", [None, math.nan, pd.NA])
def test_an_hour_with_a_figure_and_no_verdict_is_not_judged(none):
    ran = {
        (2030, 0): {"loading": 49.0, "fails": False},
        (2030, 1): {"loading": 47.5, "fails": none},
    }
    found = E.summarise(ran, list(ran), value, verdict, worst=min)
    assert found.ok is None and found.not_judged == ((2030, 1),)
    assert (found.worst_hour, found.worst_value) == ((2030, 0), 49.0)


def test_a_failure_without_a_figure_is_a_failure_and_the_worst_hour():
    ran = {
        (2030, 0): {"loading": 130.0, "fails": True},
        (2030, 1): {"loading": None, "fails": True},
        (2035, 0): {"loading": math.nan, "fails": True},
    }
    found = E.summarise(ran, list(ran), value, verdict)
    assert found.ok is False and found.failing == tuple(ran)
    assert found.judged == 3 and found.not_judged == ()
    assert (found.worst_hour, found.worst_value) == ((2030, 1), None)


def test_the_worst_hour_is_one_that_fails_when_any_does():
    ran = {
        (2030, 0): {"loading": 49.0, "fails": False},
        (2030, 1): {"loading": 49.9, "fails": True},
        (2035, 0): {"loading": 49.8, "fails": True},
    }
    found = E.summarise(ran, list(ran), value, verdict, worst=min)
    assert (found.worst_hour, found.worst_value) == ((2035, 0), 49.8)


@pytest.mark.parametrize("stored", [None, [], "text", 4])
def test_a_stored_result_that_is_no_summary_is_out_of_date(stored):
    assert E.out_of_date(stored) and not E.judged_every_hour(stored)


@pytest.mark.parametrize(
    "due, judged", [("4", "4"), (True, True), (4.5, 4.5), (-1, -1), (4, None), (4, 5)]
)
def test_odd_counts_in_a_stored_result_are_never_complete(due, judged):
    odd = {"hours_rule": E.HOURS_RULE, "hours_total": due, "hours_judged": judged}
    assert not E.judged_every_hour(odd)


def test_a_verdict_that_is_no_verdict_is_refused():
    with pytest.raises(ValueError, match="True, False or None"):
        E.summarise(
            {(2030, 0): {"loading": 1.0, "fails": "ok"}}, [(2030, 0)], value, verdict
        )


def test_an_hour_that_is_due_and_has_no_result_is_not_judged():
    ran = {(2030, 0): {"loading": 80.0}, (2030, 1): None}
    found = E.summarise(ran, [*HOURS, HOURS[0]], value, failed)
    assert found.ok is None and (found.hours, found.judged) == (4, 1)
    assert found.not_judged == tuple(HOURS[1:])
    with pytest.raises(ValueError, match="not due"):
        E.summarise(ran, HOURS[:1], value, failed)


def test_the_mark_proves_the_hours_and_tells_old_from_incomplete():
    ran = E.judge_hours(HOURS, _judge, _context, (LOAD,))
    whole = E.mark(E.summarise(ran, HOURS, value, failed))
    assert whole == {"hours_rule": E.HOURS_RULE, "hours_total": 4, "hours_judged": 4}
    assert E.judged_every_hour(whole) and not E.out_of_date(whole)
    chosen = E.mark(E.summarise({HOURS[0]: ran[HOURS[0]]}, HOURS, value, failed))
    assert not E.judged_every_hour(chosen) and not E.out_of_date(chosen)
    for old in ({}, {**whole, "hours_rule": "older"}):
        assert E.out_of_date(old) and not E.judged_every_hour(old)
    for bare in (
        {"hours_rule": E.HOURS_RULE},
        E.mark(E.summarise({}, [], value, failed)),
    ):
        assert not E.judged_every_hour(bare)


def test_grouping_on_nothing_is_refused():
    with pytest.raises(ValueError, match="no table"):
        E.alike_hours(HOURS, [], {(2030, 1)})
    with pytest.raises(ValueError, match="without a column"):
        E.alike_hours(HOURS, [tables()[["period", "hour"]]])


def test_an_hour_without_a_row_in_any_table_runs_on_its_own():
    one = tables().query("hour == 0").reset_index(drop=True)
    alike = E.alike_hours([*HOURS, (2030, 2)], [one])
    assert alike[(2030, 1)] == (2030, 1) and alike[(2030, 2)] == (2030, 2)


@pytest.mark.parametrize(
    "index", [[7, 8, 9, 10, 11, 12, 13, 14], [1, 0, 2, 3, 4, 5, 6, 7]]
)
def test_an_unnamed_index_that_is_no_running_number_is_refused(index):
    with pytest.raises(ValueError, match="index"):
        E.alike_hours(HOURS, [tables().set_index(pd.Index(index))])


def test_a_mark_with_values_is_refused():
    values = {h: h[1] for h in HOURS}
    for m in (values, pd.Series(values)):
        with pytest.raises(ValueError, match="set of hours"):
            E.alike_hours(HOURS, [tables()], m)
