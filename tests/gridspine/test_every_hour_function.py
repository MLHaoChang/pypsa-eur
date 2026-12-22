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
    found = E.summarise(E.judge_hours(HOURS, _judge, _context, (LOAD,)), value, failed)
    assert (found.hours, found.judged, found.not_judged) == (4, 4, ())
    assert found.failing == ((2030, 1),) and found.ok is False
    assert (found.worst_hour, found.worst_value) == ((2030, 1), 120.0)


def test_with_no_failing_hour_the_worst_is_the_one_nearest_to_the_limit():
    ran = {h: {"loading": v} for h, v in LOAD.items() if v < 100}
    found = E.summarise(ran, value, failed)
    assert found.ok is True and found.failing == ()
    assert found.worst_hour == (2035, 1)
    low = E.summarise(ran, value, lambda r: r["loading"] < 50, worst=min)
    assert low.ok is True and low.worst_hour == (2030, 0)  # the first of two equal ones


@pytest.mark.parametrize("missing", [None, math.nan, pd.NA])
def test_an_hour_without_a_result_is_named_and_never_a_pass(missing):
    ran = {(2030, 0): {"loading": 80.0}, (2030, 1): {"loading": missing}}
    found = E.summarise(ran, value, lambda r: r["loading"] > 100)
    assert found.not_judged == ((2030, 1),) and found.judged == 1
    assert found.ok is None
    ran[(2030, 2)] = {"loading": 101.0}
    assert E.summarise(ran, value, failed_or_none).ok is False


def failed_or_none(r):
    return r["loading"] is not None and r["loading"] > 100


def test_no_hours_is_no_pass():
    found = E.summarise({}, value, failed)
    assert found.ok is None and found.worst_hour is None and found.worst_value is None


def test_an_infinite_value_is_a_result():
    found = E.summarise({(2030, 0): {"loading": math.inf}}, value, failed)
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
    assert E.alike_hours(HOURS, [gone])[(2030, 1)] == (2030, 1)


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


def test_a_result_reads_as_current_only_with_its_own_mark():
    assert E.judged_every_hour({"hours_rule": E.HOURS_RULE})
    assert not E.judged_every_hour({})
    assert not E.judged_every_hour({"hours_rule": "older"})
