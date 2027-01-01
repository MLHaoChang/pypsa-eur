"""
I9b of the campus island plan: the island report reads the island-hours
results (I4, I5, I5b and I6) of the campus run.

The drivers write them beside the ranked run (``gridspine.drivers.
campus_study``): ``island_static_campus`` the ``ISLAND_STATIC_CSV`` tables
and ``campus_island_summary.json``, ``island_frequency_campus`` the
``campus_freq_*`` tables and ``campus_freq_summary.json``. The report shows
each as a table under the plan's rules (I9): the screening caveat, the model
behind it (the summary's ``models``, the frequency ``label``), and the rows
that rest on an ``assumed`` input marked (the static tables' ``assumed``
column). What the run does not hold is listed in ``missing``; a file whose
columns are not the contract's is listed there too, never shown.

The files here are written by hand, to the contracts' column tuples, so
each expectation is exact.
"""
import json

import pandas as pd
import pytest

from gridspine.drivers import campus_study as cs
from gridspine.static import frequency as F
from gridspine.static import island_hours as IH
from services import campus_electrical_service as ce
from services import campus_island_report
from services.campus_island_report import CAVEAT, KEEP_NOTE, island_report
from services.solver import held_reserves
from tests.test_campus_island_service import _config, project, user_and_db  # noqa: F401

STATIC_MISSING = "island steady state and short circuit at the island hours"
FREQ_MISSING = "island frequency check"


def _tables(report):
    return {t["id"]: t for t in report["tables"]}


def _run_dir(project):
    run = ce.campus_dir(project) / "run"
    run.mkdir(parents=True, exist_ok=True)
    (run / held_reserves.RUN_FILE).write_text(json.dumps({"state": held_reserves.HELD}))
    return run


def _write(run, fname, columns, rows=()):
    pd.DataFrame([dict(zip(columns, r)) for r in rows], columns=list(columns)).to_csv(run / fname, index=False)


def _row(columns, **values):
    return tuple(values.get(c) for c in columns)


def _static(run, flow_rows=(), relay_rows=(), summary=None):
    """Every static table, header only unless given rows, and the summary."""
    for name, columns in IH.TABLES:
        rows = {"flow": flow_rows, "relays": relay_rows}.get(name, ())
        _write(run, cs.ISLAND_STATIC_CSV[name], columns, rows)
    s = {"label": IH.LABEL, "ledger": ["sc: a ledger line", IH.CASE_NOTE],
         "models": {cs.ISLAND_STATIC_CSV[n]: IH.MODELS[n] for n, _ in IH.TABLES},
         "island_hours": [[0, 3]], "not_viable_hours": [], "gate_failing_hours": [],
         "blind_relay_hours": [[0, 3, "islanding", "R1"]], "blind_earth_relay_hours": [],
         "earth_lost_hours": [], "not_determinable_hours": []}
    s.update(summary or {})
    (run / cs.ISLAND_STATIC_SUMMARY_JSON).write_text(json.dumps(s))
    return s


_FREQ = ((cs.FREQ_EVENTS_CSV, F.EVENT_COLUMNS),
         (cs.FREQ_LOSSES_CSV, F.LOSSES_COLUMNS), (cs.FREQ_BRIDGE_CSV, F.BRIDGE_COLUMNS),
         (cs.FREQ_PLANNED_CSV, F.PLANNED_COLUMNS), (cs.FREQ_UPS_CSV, F.UPS_COLUMNS),
         (cs.FREQ_WHOLE_GENSET_CSV, F.EVENT_COLUMNS))


def _freq(run, event_rows=(), summary=None):
    for fname, columns in _FREQ:
        _write(run, fname, columns, event_rows if fname == cs.FREQ_EVENTS_CSV else ())
    s = {"label": F.LABEL, "ledger": ["frequency: a ledger line"], "scenarios": ["seamless"],
         "island_hours": [[0, 3]], "hours_judged": 11, "hours_total": 12,
         "not_judged_hours": [[0, 9, "the island load flow does not hold"]], "failing_hours": [[0, 3], [0, 7]],
         "bridge_failing_hours": [], "planned_infeasible_hours": []}
    s.update(summary or {})
    (run / cs.FREQ_SUMMARY_JSON).write_text(json.dumps(s))
    return s


@pytest.fixture
def saved(project):  # noqa: F811
    ce.save_island(project, _config())
    return project


def test_without_the_island_hours_files_the_report_says_so(saved):
    report = island_report(saved)
    assert STATIC_MISSING in report["missing"]
    assert FREQ_MISSING in report["missing"]
    assert not [t for t in report["tables"] if t["id"].startswith(("static_", "freq_"))]


def test_every_static_table_is_shown_with_the_contract_columns_and_its_model(saved):
    _static(_run_dir(saved))
    tables = _tables(island_report(saved))
    for name, columns in IH.TABLES:
        t = tables[f"static_{name}"]
        assert t["columns"] == list(columns), name
        assert t["model"] == IH.MODELS[name], name
        assert t["caveat"] == CAVEAT
        assert t["group"] == "static", name
        assert t["rows"] == [] and t["assumed_rows"] == []
    assert STATIC_MISSING not in island_report(saved)["missing"]


def test_a_static_row_resting_on_an_assumed_input_is_marked(saved):
    cols = IH.FLOW_COLUMNS
    _static(_run_dir(saved), flow_rows=[
        _row(cols, period=0, hour=3, viable=True, reason="", df_hz=-0.1, gate_ok=True,
             assumed="g.droop_pct; bess.i_max_pu"),
        _row(cols, period=0, hour=5, viable=False, reason="no grid-forming unit", gate_ok=True, assumed=""),
    ])
    flow = _tables(island_report(saved))["static_flow"]
    assert flow["assumed_rows"] == [0]
    at = {c: i for i, c in enumerate(flow["columns"])}
    assert flow["rows"][0][at["assumed"]] == "g.droop_pct; bess.i_max_pu"
    assert flow["rows"][1][at["viable"]] is False
    assert flow["rows"][1][at["reason"]] == "no grid-forming unit"
    assert flow["rows"][1][at["df_hz"]] is None             # an empty cell reads as None, not NaN


def test_a_file_off_the_contract_is_listed_missing_and_not_shown(saved):
    run = _run_dir(saved)
    _static(run)
    _write(run, cs.ISLAND_STATIC_CSV["relays"], ("period", "hour", "relay"), [(0, 3, "R1")])
    report = island_report(saved)
    assert "static_relays" not in _tables(report)
    assert f"{cs.ISLAND_STATIC_CSV['relays']} (columns differ from the contract)" in report["missing"]
    assert "static_flow" in _tables(report)


@pytest.mark.parametrize("fname, columns, table", [
    (cs.FREQ_EVENTS_CSV, F.EVENT_COLUMNS, "freq_events"),
    (cs.FREQ_WHOLE_GENSET_CSV, F.EVENT_COLUMNS, "freq_whole_genset"),
])
def test_a_frequency_table_written_before_trip_s_still_shows_with_it_empty(saved, fname, columns, table):
    # a run made before the trip floor (#269) has no trip_s, which sat next to collapse_s mid-header: it reads as
    # empty, and the report says the run predates the floor so an empty trip_s is not read as "no trip"
    run = _run_dir(saved)
    _freq(run)
    old = [c for c in columns if c != "trip_s"]
    assert old.index("collapse_s") + 1 < len(old)                      # trip_s was in the middle, not at the end
    _write(run, fname, old, [_row(old, period=0, hour=3, scenario="seamless", event="E1", ok=False)])
    report = island_report(saved)
    shown = _tables(report)[table]
    assert shown["columns"] == list(columns) and not any("columns differ" in m for m in report["missing"])
    assert shown["rows"][0][list(columns).index("trip_s")] is None
    assert f"{fname} was written by an earlier version: re-run for trip times" in report["missing"]
    # a current file carries no such note, and any other difference is still off the contract
    _freq(run)
    assert not any("earlier version" in m for m in island_report(saved)["missing"])
    _write(run, fname, [c for c in old if c != "binding"], [])
    assert f"{fname} (columns differ from the contract)" in island_report(saved)["missing"]


def test_the_static_summary_names_what_fails_and_carries_the_ledger_and_case_note(saved):
    _static(_run_dir(saved), summary={"not_viable_hours": [[0, 5, "no grid-forming unit"]],
                                           "fault_rule": "a-rule-1"})
    t = _tables(island_report(saved))["static_summary"]
    assert t["model"] == IH.LABEL
    assert t["columns"] == ["item", "value"]
    rows = {r[0]: r[1] for r in t["rows"] if r[0] != "ledger"}
    assert rows["island_hours"] == "p0 h3"
    assert rows["not_viable_hours"] == "p0 h5 no grid-forming unit"
    assert rows["blind_relay_hours"] == "p0 h3 islanding R1"
    assert rows["gate_failing_hours"] == "none"
    assert "models" not in rows and "label" not in rows and "fault_rule" not in rows
    ledger = [r[1] for r in t["rows"] if r[0] == "ledger"]
    assert ledger == ["sc: a ledger line", IH.CASE_NOTE]


def test_a_run_of_chosen_hours_says_so_at_what_fails_and_not_as_a_row(saved):
    """The island load flow; the frequency check judges every hour and has no such note."""
    words = "Judged at the chosen hours only, 5 of 168."
    run = _run_dir(saved)
    _static(run, summary={"hours_note": words})
    _freq(run)
    tables = _tables(island_report(saved))
    assert {t: tables[t]["hours_note"] for t in tables if "hours_note" in tables[t]} == {"static_summary": words}
    assert "hours_note" not in [r[0] for r in tables["static_summary"]["rows"]]
    _static(run, summary={"hours_note": None})
    assert "hours_note" not in _tables(island_report(saved))["static_summary"]


def test_every_frequency_table_is_shown_with_the_frequency_model(saved):
    _freq(_run_dir(saved))
    report = island_report(saved)
    tables = _tables(report)
    for fname, columns in _FREQ:
        tid = "freq_" + fname.removeprefix("campus_freq_").removesuffix(".csv")
        t = tables[tid]
        assert t["columns"] == list(columns), fname
        assert t["model"] == F.LABEL, fname
        assert t["caveat"] == CAVEAT
        assert t["group"] == "frequency", fname
    assert FREQ_MISSING not in report["missing"]


def _hours(table, column="hour"):
    return [r[table["columns"].index(column)] for r in table["rows"]]


def test_the_failing_rows_come_first_the_worst_at_the_top(saved):
    cols = F.EVENT_COLUMNS
    worst = {3: 0.5, 5: 0.2, 7: float("inf")}
    _freq(_run_dir(saved), event_rows=[
        _row(cols, period=0, hour=h, scenario="seamless", event="E2", ok=h not in worst, worst=worst.get(h, 0.0))
        for h in range(9)])
    t = _tables(island_report(saved))["freq_events"]
    assert _hours(t) == [7, 3, 5, 0, 1, 2, 4, 6, 8]
    assert t["title"] == "Frequency events at every hour (E1–E6) (3 of 9 rows fail)"


def test_a_long_table_is_cut_and_says_how_many_rows_there_are(saved, monkeypatch):
    import services.campus_island_report as R

    monkeypatch.setattr(R, "FREQ_ROWS_SHOWN", 3)
    cols = F.EVENT_COLUMNS
    _freq(_run_dir(saved), event_rows=[
        _row(cols, period=0, hour=h, scenario="seamless", event="E2", ok=h != 8, worst=float(h == 8)) for h in range(9)])
    t = _tables(island_report(saved))["freq_events"]
    assert _hours(t) == [8, 0, 1]
    assert t["title"].endswith(
        "(1 of 9 rows fail; 3 shown, failing rows first, and all of them are in the run's campus_freq_events.csv)")


@pytest.mark.parametrize("fname, columns, column", [
    (cs.FREQ_LOSSES_CSV, F.LOSSES_COLUMNS, "i4_viable"), (cs.FREQ_PLANNED_CSV, F.PLANNED_COLUMNS, "feasible"),
    (cs.FREQ_UPS_CSV, F.UPS_COLUMNS, "autonomy_ok"), (cs.FREQ_BRIDGE_CSV, F.BRIDGE_COLUMNS, "ok"),
    (cs.FREQ_BRIDGE_CSV, F.BRIDGE_COLUMNS, "pickup_complete"), (cs.FREQ_EVENTS_CSV, F.EVENT_COLUMNS, "pickup_complete")])
def test_each_table_puts_its_own_failures_first(saved, fname, columns, column):
    run = _run_dir(saved)
    _freq(run)
    _write(run, fname, columns, [_row(columns, period=0, hour=h, **{"ok": True, column: h != 2} if "ok" in columns else {
        column: h != 2}) for h in range(4)])
    key = fname.removeprefix("campus_freq_").removesuffix(".csv")
    assert _hours(_tables(island_report(saved))[f"freq_{key}"]) == [2, 0, 1, 3]


def test_a_summary_names_twenty_hours_and_counts_the_rest(saved):
    _freq(_run_dir(saved), summary={"failing_hours": [[0, h] for h in range(25)]})
    rows = {r[0]: r[1] for r in _tables(island_report(saved))["freq_summary"]["rows"]}
    assert rows["failing_hours"].endswith("p0 h18; p0 h19; and 5 more") and "h20" not in rows["failing_hours"]
    _freq(_run_dir(saved), summary={"failing_hours": [[0, h] for h in range(20)]})
    rows = {r[0]: r[1] for r in _tables(island_report(saved))["freq_summary"]["rows"]}
    assert rows["failing_hours"].endswith("p0 h18; p0 h19")


def test_the_frequency_summary_names_what_fails(saved):
    _freq(_run_dir(saved))
    t = _tables(island_report(saved))["freq_summary"]
    assert t["model"] == F.LABEL
    rows = {r[0]: r[1] for r in t["rows"] if r[0] != "ledger"}
    assert rows["failing_hours"] == "p0 h3; p0 h7"
    assert (rows["hours_judged"], rows["hours_total"]) == (11, 12)
    assert rows["not_judged_hours"] == "hour 9 of 0: the island load flow does not hold"
    assert rows["scenarios"] == "seamless"
    assert [r[1] for r in t["rows"] if r[0] == "ledger"] == ["frequency: a ledger line"]


def test_each_governor_note_is_a_row_of_the_frequency_summary(saved):
    notes = ["GEN1: a note", "GEN2: another, with a comma"]
    _freq(_run_dir(saved), summary={"governor_notes": notes})
    t = _tables(island_report(saved))["freq_summary"]
    assert [r[1] for r in t["rows"] if r[0] == "governor_notes"] == notes


def test_every_table_names_its_group_in_the_plan_order(saved):
    from gridspine.ranking.campus import ISLAND_CRITERIA

    run = _run_dir(saved)
    _static(run)
    _freq(run)
    reason = ISLAND_CRITERIA[0][0]
    pd.DataFrame({"period": [0], "hour": [3], "reasons": [reason]}).to_csv(run / cs.SELECTED_CSV, index=False)
    tables = island_report(saved)["tables"]
    groups = [t["group"] for t in tables]
    order = ["inputs", "study", "hours", "static", "frequency"]
    assert [order.index(g) for g in groups] == sorted(order.index(g) for g in groups)
    assert {t["id"]: t["group"] for t in tables}["island_hours"] == "hours"
    assert {"inputs", "hours", "static", "frequency"} <= set(groups)


def test_an_infinite_value_reads_as_inf_text_so_the_payload_is_strict_json(saved):
    """A bridge with no end to its autonomy writes ``inf``; the route's JSON
    allows no Infinity, so the report says ``inf`` as text."""
    run = _run_dir(saved)
    _freq(run)
    cols = F.BRIDGE_COLUMNS
    _write(run, cs.FREQ_BRIDGE_CSV, cols, [_row(cols, period=0, hour=3, scenario="seamless", unit="ups",
                                                    kind="ups", ok=True, autonomy_s=float("inf"),
                                                    needed_s=-float("inf"))])
    report = island_report(saved)
    json.dumps(report, allow_nan=False)                    # what the route does
    t = _tables(report)["freq_bridge"]
    at = {c: i for i, c in enumerate(t["columns"])}
    assert t["rows"][0][at["autonomy_s"]] == "inf"
    assert t["rows"][0][at["needed_s"]] == "-inf"


def test_no_title_model_or_missing_item_carries_an_internal_plan_tag(saved):
    import re

    run = _run_dir(saved)
    _static(run)
    _freq(run)
    report = island_report(saved)
    shown = [t["title"] for t in report["tables"]] + [t["model"] for t in report["tables"]] + report["missing"]
    assert not [s for s in shown if re.search(r"\((I\d|Q\d)", s)]


# SH 40: a row at an hour whose solved tie is open was not run; its ok is
# shown as what it means, it is neither a failing nor a passing row.

def test_a_tie_open_row_reads_not_applicable_in_the_event_table(saved):
    ecols = F.EVENT_COLUMNS
    _freq(_run_dir(saved), event_rows=[
        _row(ecols, period=0, hour=1, scenario="seamless", event="E1", ok=None, binding=F.TIE_OPEN_NA),
        _row(ecols, period=0, hour=1, scenario="seamless", event="E2", ok=True, nadir_hz=49.5)],
        summary={"tie_open_hours": [[0, 1]], "e1_bridge_note": None})
    tables = _tables(island_report(saved))
    ev = tables["freq_events"]
    at = {c: i for i, c in enumerate(ev["columns"])}
    assert [(r[at["event"]], r[at["ok"]]) for r in ev["rows"]] == [("E1", "not applicable: tie open"), ("E2", True)]
    assert ev["title"].endswith("(1 not applicable: tie open, not judged)")
    rows = {r[0]: r[1] for r in tables["freq_summary"]["rows"] if r[0] != "ledger"}
    assert rows["tie_open_hours"] == "p0 h1"


def test_a_row_without_a_known_network_reads_not_judged_with_its_reason(saved):
    cols, why = F.EVENT_COLUMNS, "not judged: the campus file gives no build year for “NEW”, which the project has in some periods only"
    row = dict(period=0, scenario="seamless", event="E1")
    _freq(_run_dir(saved), event_rows=[
        _row(cols, hour=1, ok=None, binding=why, **row), _row(cols, hour=2, ok=None, binding=why, **row),
        _row(cols, hour=3, ok=None, binding="not judged: the island settings and the campus file hold different values", **row),
        _row(cols, hour=5, ok=True, nadir_hz=49.9, **row)])
    t = _tables(island_report(saved))["freq_events"]
    at = {c: i for i, c in enumerate(t["columns"])}
    assert t["title"].endswith("(1 not judged, a limit has two values; "
                               "2 not judged, a transformer or cable is counted before or after its years)")
    assert [r[at["ok"]] for r in t["rows"]] == ["not judged"] * 3 + [True] and t["rows"][0][at["binding"]] == why


def test_every_hour_tie_open_is_said_in_the_frequency_summary(saved):
    note = "not evaluated (tie open in every hour)"
    _freq(_run_dir(saved), summary={"tie_open_hours": [[0, 3]], "e1_bridge_note": note})
    rows = {r[0]: r[1] for r in _tables(island_report(saved))["freq_summary"]["rows"] if r[0] != "ledger"}
    assert rows["e1_bridge_note"] == note


def test_a_frequency_summary_from_before_the_tie_state_shows_no_tie_rows(saved):
    _freq(_run_dir(saved))
    rows = {r[0] for r in _tables(island_report(saved))["freq_summary"]["rows"]}
    assert "tie_open_hours" not in rows and "e1_bridge_note" not in rows


#: GK A R3: the text a load flow's CSV carries in ``cable_r_basis`` once a cable has r_basis.
CABLE_R_BASIS = ("conductor R at 90 °C (assumed, XLPE continuous), AC 50 Hz with skin effect; "
                 "upper bound at light load")
#: ... and the sentence the report shows for it (house style).
CABLE_R_SENTENCE = ("Cable resistance in this load flow: conductor resistance at 90 °C, AC 50 Hz, with skin "
                    "effect. The 90 °C is assumed, the continuous rating of XLPE cable. At light load the "
                    "losses and voltage drop are an upper bound.")


def test_an_island_flow_naming_its_cable_r_basis_is_shown_with_the_sentence(saved):
    """LG-05: the flow tables pass the basis through as ``cable_r_basis``; a
    table without it gets no key, and a non-flow table with it stays off the contract."""
    run = _run_dir(saved)
    cols = IH.FLOW_COLUMNS
    _static(run, flow_rows=[_row(cols, period=0, hour=3, viable=True, reason="", gate_ok=True, assumed="")])
    plain = _tables(island_report(saved))
    assert not [t["id"] for t in plain.values() if "cable_r_basis" in t]
    for name in ("flow", "flow_units", "flow_bus", "flow_branch", "sc"):
        path = run / cs.ISLAND_STATIC_CSV[name]
        df = pd.read_csv(path)
        df.assign(cable_r_basis=CABLE_R_BASIS).to_csv(path, index=False)
    report = island_report(saved)
    tables = _tables(report)
    flow = tables["static_flow"]
    assert flow["cable_r_basis"] == CABLE_R_SENTENCE
    assert flow["columns"] == list(cols) and flow["rows"] == plain["static_flow"]["rows"]
    # a header-only flow table has no sentence to show
    assert all("cable_r_basis" not in tables[f"static_{n}"] for n in ("flow_units", "flow_bus", "flow_branch"))
    assert "static_sc" not in tables
    assert f"{cs.ISLAND_STATIC_CSV['sc']} (columns differ from the contract)" in report["missing"]
    assert not any(cs.ISLAND_STATIC_CSV[n] in m for n in ("flow", "flow_units", "flow_bus", "flow_branch")
                   for m in report["missing"])


def test_the_frequency_losses_naming_their_cable_r_basis_show_the_sentence(saved):
    """LG-05 (GK A R3): losses_mw comes from a load flow, so the losses table passes the
    basis through as ``cable_r_basis``; another frequency table with it stays off the contract."""
    run = _run_dir(saved)
    _freq(run)
    _write(run, cs.FREQ_LOSSES_CSV, F.LOSSES_COLUMNS,
           [_row(F.LOSSES_COLUMNS, period=0, hour=3, i4_viable=True, i4_reason="", dp_ac_mw=1.0,
                 import_lossless_mw=0.5, losses_mw=0.02)])
    plain = _tables(island_report(saved))
    assert "cable_r_basis" not in plain["freq_losses"]
    for fname in (cs.FREQ_LOSSES_CSV, cs.FREQ_BRIDGE_CSV):
        path = run / fname
        pd.read_csv(path).assign(cable_r_basis=CABLE_R_BASIS).to_csv(path, index=False)
    report = island_report(saved)
    tables = _tables(report)
    losses = tables["freq_losses"]
    assert losses["cable_r_basis"] == CABLE_R_SENTENCE
    assert losses["columns"] == list(F.LOSSES_COLUMNS) and losses["rows"] == plain["freq_losses"]["rows"]
    assert "freq_bridge" not in tables
    assert f"{cs.FREQ_BRIDGE_CSV} (columns differ from the contract)" in report["missing"]



#: GK A W1: a basis text stored before a wording change, which ``display_note`` does not read.
OLD_CABLE_R_BASIS = "conductor R at 90 °C (assumed), AC 50 Hz; upper bound"
#: ... and the line the report shows for any such text (UX 2: no raw string, no file the app cannot give).
CABLE_R_UNREAD = "Cable resistance basis: this run recorded it in a form this version cannot show."
CABLE_R_SENTENCE_60 = CABLE_R_SENTENCE.replace("50 Hz", "60 Hz")


def _losses_basis(saved, cells):
    """The losses table's basis line for a losses file whose rows carry ``cells``."""
    run = _run_dir(saved)
    _freq(run)
    _write(run, cs.FREQ_LOSSES_CSV, F.LOSSES_COLUMNS,
           [_row(F.LOSSES_COLUMNS, period=0, hour=h, i4_viable=True, i4_reason="", dp_ac_mw=1.0,
                 import_lossless_mw=0.5, losses_mw=0.02) for h in range(len(cells))])
    path = run / cs.FREQ_LOSSES_CSV
    pd.read_csv(path).assign(cable_r_basis=cells).to_csv(path, index=False)
    return _tables(island_report(saved))["freq_losses"].get("cable_r_basis")


def test_a_recorded_cable_r_basis_the_version_does_not_read_keeps_a_plain_line(saved):
    """LG-05 (GK A W1): a stored run keeps its basis line after a wording change,
    and the raw string never reaches the card."""
    run = _run_dir(saved)
    _static(run, flow_rows=[_row(IH.FLOW_COLUMNS, period=0, hour=3, viable=True, reason="", gate_ok=True,
                                 assumed="")])
    path = run / cs.ISLAND_STATIC_CSV["flow"]
    pd.read_csv(path).assign(cable_r_basis=OLD_CABLE_R_BASIS).to_csv(path, index=False)
    assert _tables(island_report(saved))["static_flow"]["cable_r_basis"] == CABLE_R_UNREAD


def test_a_losses_file_mixing_50_and_60_hz_shows_both_sentences_in_first_seen_order(saved):
    """LG-05 (GK A W1, N2): each recorded text reads on its own, once, in the order first seen."""
    assert _losses_basis(saved, [CABLE_R_BASIS.replace("50 Hz", "60 Hz"), CABLE_R_BASIS,
                                 CABLE_R_BASIS.replace("50 Hz", "60 Hz")]) == f"{CABLE_R_SENTENCE_60} {CABLE_R_SENTENCE}"


def test_a_losses_file_mixing_read_and_unread_texts_shows_the_sentences_and_the_plain_line(saved):
    """LG-05 (GK A W1): an unread text beside read ones still adds the plain line, once."""
    assert _losses_basis(saved, [CABLE_R_BASIS, OLD_CABLE_R_BASIS, CABLE_R_BASIS.replace("50 Hz", "60 Hz"),
                                 "another old wording"]) == " ".join(
        [CABLE_R_SENTENCE, CABLE_R_SENTENCE_60, CABLE_R_UNREAD])


@pytest.mark.parametrize("cells, line", [
    ([None, "  "], None),                                 # empty and whitespace-only cells hold no text
    ([None, CABLE_R_BASIS], CABLE_R_SENTENCE),
    ([7, None], CABLE_R_UNREAD),                          # a non-string value is a text it does not read
])
def test_only_an_empty_basis_cell_counts_as_no_basis(saved, cells, line):
    """LG-05 (GK A W1): only an empty cell is no basis; any other value is shown."""
    assert _losses_basis(saved, cells) == line


# ── only the gensets that run (OFFGRID-DIESEL-1, UNIT-TRIP-1) ───────────────


def _item(saved, key):
    return dict(map(tuple, _tables(island_report(saved))["freq_summary"]["rows"]))[key]


def test_the_summary_says_which_gensets_count_what_fails_and_what_would_help(saved):
    note = "no reference: no grid-forming converter or genset can form the island"
    _freq(_run_dir(saved), summary={
        "running_rule": F.RUNNING_RULE,
        "not_viable_hours": [[2030, 5, note], [2030, 6, "the outer loops did not settle"], [2030, 7, None]],
        "keep_running": [[2030, 5, "GEN1", 2, 1.5, F.KEEP_HELPS], [2030, 6, "GEN2", 1, 0.75, F.KEEP_HELPS],
                         [2030, 7, "GEN3", None, 3.0, F.KEEP_HELPS], [2030, 8, None, None, None, F.KEEP_NONE]]})
    assert _item(saved, "running_rule") == (
        "With the tie open, the load step, unit trip and PV loss count only the genset units that run in that hour. With "
        "the tie closed, they count every built unit. The moment the grid opens counts only the running units.")
    assert _item(saved, "not_viable_hours") == (
        "hour 5 of 2030: the island load flow does not hold (no battery converter or genset can form the island); "
        "hour 6 of 2030: the island load flow gave no result (the calculation did not settle); "
        "hour 7 of 2030: the island load flow does not hold (no reason given)")
    assert _item(saved, "keep_running") == (
        "hour 5 of 2030: this check passes if “GEN1” keeps 2 units running at 1.5 MW in total; "
        "hour 6 of 2030: this check passes if “GEN2” keeps 1 unit running at 0.75 MW; "
        "hour 7 of 2030: this check passes if “GEN3” keeps running at 3 MW; "
        "hour 8 of 2030: keeping a single genset running is not enough, whatever the number of its units")
    assert _tables(island_report(saved))["freq_summary"]["note"] == "Only this check was run again with these units."


def test_the_summary_says_that_every_hour_was_checked(saved):
    _freq(_run_dir(saved), summary={"hours_rule": F.every_hour.HOURS_RULE})
    assert _item(saved, "hours_rule") == "The check goes through every hour of the plan."


def test_nothing_not_viable_and_nothing_to_keep_reads_none(saved):
    _freq(_run_dir(saved), summary={"not_viable_hours": [], "keep_running": []})
    assert (_item(saved, "not_viable_hours"), _item(saved, "keep_running")) == ("none", "none")


def test_the_note_on_the_check_stands_only_where_a_genset_is_named(saved):
    _freq(_run_dir(saved), summary={"keep_running": [[2030, 8, None, None, None, F.KEEP_NONE]]})
    assert "note" not in _tables(island_report(saved))["freq_summary"]


@pytest.mark.parametrize("summary", [{"running_rule": "older"}, {"failing_hours": []}])
def test_a_summary_of_an_earlier_rule_says_so(saved, summary):
    """A run from before the rule was recorded names none."""
    _freq(_run_dir(saved), summary=summary)
    for key in ("running_rule", "hours_rule"):
        assert _item(saved, key) == "An app update changed how the island is checked after this run. Run the campus study again."


@pytest.mark.parametrize("rule, words", [
    (F.EVENT_RULE, "The rate of change is the steepest one over the window anywhere in the event. Each event runs until it "
     "has settled, and fails when a UPS on its battery is rated below its load or runs out of energy. A battery gives and "
     "takes only what it has stored at the start or the end of the hour, whichever is less. The start from a dead bus picks "
     "up the critical load of its own hour, in the order of the pickup blocks and with the last one cut to what is left, so "
     "the first blocks are the larger steps. All genset units left are synchronised first, one after the other. A load that "
     "rises during a long outage is judged at its own hour. The unit trip is tried for every source that "
     "answers the frequency, one after the other, and the worst outcome is shown. The loss of all PV is its own event."),
    (None, "This run used an earlier rule for how an event is judged. Run the campus study again.")])
def test_the_summary_says_how_the_rate_of_change_is_read(saved, rule, words):
    _freq(_run_dir(saved), summary={"event_rule": rule} if rule else {})
    assert _item(saved, "event_rule") == words


@pytest.mark.parametrize("rule, words", [
    (F.RUNNING_RULE, "The moment the grid opens counts only the genset units that run in that hour. The steady state "
                     "counts every built unit."),
    ("older", "An app update changed how the island is checked after this run. Run the campus study again.")])
def test_the_steady_state_summary_says_which_gensets_count(saved, rule, words):
    path = _run_dir(saved) / cs.ISLAND_STATIC_SUMMARY_JSON
    path.write_text(json.dumps({"running_rule": rule}))
    assert ["running_rule", words] in _tables(island_report(saved))["static_summary"]["rows"]


def test_the_loss_of_a_whole_genset_is_shown_and_in_an_older_run_not_calculated(saved):
    run = _run_dir(saved)
    _freq(run)
    table = _tables(island_report(saved))["freq_whole_genset"]
    assert table["title"] == "Loss of a whole genset at once"
    assert table["note"] == "Shown for comparison with the unit trip. It does not change the verdict."
    assert "note" not in _tables(island_report(saved))["freq_events"]
    (run / cs.FREQ_WHOLE_GENSET_CSV).unlink()
    report = island_report(saved)
    assert "freq_whole_genset" not in _tables(report)
    assert "loss of a whole genset at once (not calculated in this run: run the campus study again)" in report["missing"]


def test_a_run_before_the_unit_trip_names_what_it_lacks(saved):
    run = _run_dir(saved)
    _freq(run)
    old = [c for c in F.EVENT_COLUMNS if c not in ("trips", "pickup_complete")]
    _write(run, cs.FREQ_EVENTS_CSV, old, [_row(old, period=0, hour=3, event="E3", ok=True)])
    report = island_report(saved)
    assert (f"{cs.FREQ_EVENTS_CSV} was written by an earlier version: re-run for how much of a genset the unit trip takes "
            "out, whether the start from a dead bus settled after its last block") in report["missing"]
    assert len(_tables(report)["freq_events"]["rows"]) == 1


@pytest.mark.parametrize("odd", [
    {"keep_running": [[1]]}, {"keep_running": [[1, 2]]}, {"keep_running": [5]}, {"keep_running": 5}, {"not_viable_hours": [[1]]}, {"not_judged_hours": [[]]},
    {"failing_hours": [[]]}, {"ledger": 5}, {"reserve_short": [{}]}, {"plan_reserve": {}}])
def test_an_odd_value_in_the_summary_does_not_stop_the_report(saved, odd):
    """An imported project can hold any value there."""
    run = _run_dir(saved)
    _freq(run)
    path = run / cs.FREQ_SUMMARY_JSON
    path.write_text(json.dumps({**json.loads(path.read_text()), **odd}))
    rows = _tables(island_report(saved))["freq_summary"]["rows"]
    assert [next(iter(odd)), campus_island_report.UNREADABLE_TEXT] in rows


@pytest.mark.parametrize("text", ["[]", "{"])
def test_a_summary_that_cannot_be_read_is_listed_missing(saved, text):
    run = _run_dir(saved)
    _freq(run)
    (run / cs.FREQ_SUMMARY_JSON).write_text(text)
    assert any(cs.FREQ_SUMMARY_JSON in m for m in island_report(saved)["missing"])


def test_rows_not_judged_come_before_the_passing_ones_and_are_counted(saved, monkeypatch):
    monkeypatch.setattr(campus_island_report, "FREQ_ROWS_SHOWN", 2)
    run = _run_dir(saved)
    _freq(run)
    _write(run, cs.FREQ_BRIDGE_CSV, F.BRIDGE_COLUMNS,
           [_row(F.BRIDGE_COLUMNS, period=2030, hour=h, ok=ok) for h, ok in enumerate((True, None, True, False))])
    table = _tables(island_report(saved))["freq_bridge"]
    assert _hours(table) == [3, 1]
    assert "1 of 4 rows fail" in table["title"] and "1 not judged" in table["title"]


@pytest.mark.parametrize("n, cut", [(2, False), (3, True)])
def test_a_table_is_cut_only_past_the_rows_shown(saved, monkeypatch, n, cut):
    monkeypatch.setattr(campus_island_report, "FREQ_ROWS_SHOWN", 2)
    run = _run_dir(saved)
    _freq(run, event_rows=[_row(F.EVENT_COLUMNS, period=2030, hour=h, event="E2", ok=True) for h in range(n)])
    table = _tables(island_report(saved))["freq_events"]
    assert len(table["rows"]) == 2
    assert ("shown" in table["title"]) == ("0 of" in table["title"]) == cut


def test_the_load_flow_says_how_many_failing_hours_it_leaves_out(saved):
    run = _run_dir(saved)
    _static(run)
    _freq(run, summary={"failing_hours": [[0, 3], [0, 7]], "island_hours": [[0, 3]]})
    note = _tables(island_report(saved))["static_summary"]["note"]
    assert note.startswith("1 more hour fails the frequency check. The load flow")
    _freq(run, summary={"failing_hours": [[0, 3]], "island_hours": [[0, 3]]})
    assert "note" not in _tables(island_report(saved))["static_summary"]


def test_what_was_not_judged_at_a_failing_hour_is_said(saved):
    _freq(_run_dir(saved), summary={"partly_judged_hours": [[0, 3, "the island load flow does not hold: did not settle"]]})
    rows = {r[0]: r[1] for r in _tables(island_report(saved))["freq_summary"]["rows"]}
    assert rows["partly_judged_hours"] == "hour 3 of 0: the island load flow does not hold (did not settle)"


def test_an_hour_without_a_result_names_the_event_and_the_scenario_in_words(saved):
    whys = ["E4 has no result", "the scenario ups_bridged has no result", "the stored energy of BESS1 has no result"]
    _freq(_run_dir(saved), summary={"not_judged_hours": [[0, h, w] for h, w in enumerate(whys)]})
    rows = {r[0]: r[1] for r in _tables(island_report(saved))["freq_summary"]["rows"]}
    assert rows["not_judged_hours"] == (
        "hour 0 of 0: start from a dead bus (E4) has no result; hour 1 of 0: the UPS-bridged scenario has no result; "
        "hour 2 of 0: the stored energy of BESS1 has no result")


def test_hours_not_judged_for_one_reason_share_a_line(saved):
    flow = "the island load flow does not hold"
    left = [[2030, h, flow] for h in range(22)] + [[2035, 4, flow], [2030, 30, "E4 has no result"]]
    _freq(_run_dir(saved), summary={"not_judged_hours": left})
    rows = {r[0]: r[1] for r in _tables(island_report(saved))["freq_summary"]["rows"]}
    assert rows["not_judged_hours"] == (
        f"hours {', '.join(map(str, range(20)))} and 2 more of 2030: {flow}; hour 4 of 2035: {flow}; "
        "hour 30 of 2030: start from a dead bus (E4) has no result")


def _reserve_notes(saved) -> dict:
    starts = ("These sizes", "It is not known", "The hours")
    return {t["id"]: t["note"] for t in island_report(saved)["tables"] if (t.get("note") or "").startswith(starts)}


@pytest.mark.parametrize("ranked", ["an island reason", "another reason", None])
def test_the_page_says_once_why_the_hours_are_run_without_the_reserves(saved, ranked):
    """FIXED-RESERVES-1: in full on the critical hours, in short on the summaries; without that table, or with an
    empty one, which the page hides, in full on the first summary. A run from before it says that nobody knows."""
    run = _run_dir(saved)
    _static(run)
    _freq(run, summary={"keep_running": [[0, 3, "GEN1"]]})
    from gridspine.ranking.campus import ISLAND_CRITERIA

    shown = ranked == "an island reason"
    if ranked:
        reason = ISLAND_CRITERIA[0][0] if shown else "x"
        (run / "campus_selected.csv").write_text(f"period,hour,reasons\n0,3,{reason}\n")
    else:
        (run / "campus_selected.csv").unlink(missing_ok=True)
    assert _reserve_notes(saved) == {}
    first, below = (("island_hours", ["static_summary", "freq_summary"]) if shown
                    else ("static_summary", ["freq_summary"]))
    title = _tables(island_report(saved))[first]["title"]
    for mark, told in (
        ({"state": "not_held", "why": "x"}, f"{held_reserves.NOT_HELD_TEXT} Why: X."),
        (None, held_reserves.UNKNOWN_TEXT),
    ):
        (run / held_reserves.RUN_FILE).write_text(json.dumps(mark))
        notes = _reserve_notes(saved)
        assert set(notes) == {first, *below} and notes[first].startswith(told)
        for name in below:
            assert notes[name].startswith(held_reserves.said_in_short(told, title)), name
        assert notes["freq_summary"].endswith(KEEP_NOTE)
    assert "not known" in held_reserves.said_in_short(held_reserves.UNKNOWN_TEXT, title)
