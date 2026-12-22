"""The FMECA per investment period (gridspine-coherence 04, slice 2).

Owner decision STAGED-OUTAGE-1: the worst period is the headline, every period
is listed. GK A (67) ruling B: each has its own single points of failure,
``truncated`` and ``capped``. S8: a common-cause group with fewer than two
members in service in a period, or a maintenance window on an element out of
service, is named and not applied, never refused.
"""

from __future__ import annotations

import io
import json
import math
import pathlib
import warnings
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from services.adequacy import common_cause as CC
from services.adequacy import fmea_sweep_runner as F
from services.adequacy import ram_inputs as RI
from services.adequacy import rbd
from services.adequacy.maintenance import MaintenanceError
from services.study_chain import mix as M
from services.study_chain.availability import NO_LOAD_REASON, eue_mwh, lole_hours
from tests.test_adequacy_rbd_periods import (
    PERIODS,
    _unsupplied,
    _without_load,
    exchange,
    flat,
    only,
    staged,
    varied,
)

GENSETS = ("genset_1", "genset_2")
STAGED_KEYS = {
    "period", "periods", "availability_basis", "common_cause_counted", "assumed_values",
}  # fmt: skip


def group(name, *members, beta=0.1):
    return CC.CommonCauseGroup(name, CC.KINDS[0], members, beta)


def window(component, start=100, end=148):
    return RI.Window(component, start, end)


def payload(n, groups=(), windows=()):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return F.build_fmeca_payload(
            n,
            SimpleNamespace(voll=10000.0),
            sweep_record=None,
            groups=groups,
            windows=windows,
        )


def by_period(p) -> dict:
    return {r["period"]: r for r in p["periods"]}


# ── each period is its own network ────────────────────────────────────────


@pytest.mark.parametrize("build", [staged, varied])
def test_each_period_reads_as_a_network_holding_only_that_period(build):
    in_2027 = (group("Gensets", *GENSETS, beta=0.5),)
    got = by_period(payload(build(), in_2027, (window("genset_1"),)))
    assert list(got) == list(PERIODS)
    for period in PERIODS:
        here = period == 2027
        want = payload(
            only(build(), period),
            in_2027 if here else (),
            (window("genset_1"),) if here else (),
        )
        row = got[period]
        a = want["system_availability"]
        assert row["availability"] == pytest.approx(a, rel=1e-12)
        assert row["lole_hours_per_year"] == pytest.approx(lole_hours(a), rel=1e-9)
        peak = want["critical_peak_mw"]
        assert row["critical_peak_mw"] == peak
        assert row["eue_mwh_per_year"] == pytest.approx(eue_mwh(a, peak), rel=1e-9)
        assert sorted(row["spofs"]) == sorted(want["spofs"]) and row["spofs"]
        assert (row["truncated"], row["capped"]) == (want["truncated"], want["capped"])
        if here:
            assert row["maintenance"] == pytest.approx(want["maintenance"])
    # The three lists differ, so one period's list cannot stand for another's.
    assert len({tuple(sorted(r["spofs"])) for r in got.values()}) == 3


def test_the_headline_is_the_worst_periods_whole_worksheet():
    p = payload(staged())
    want = payload(only(staged(), 2035))
    assert p["period"] == 2035
    assert p["system_availability"] == pytest.approx(0.962848, abs=1e-6)
    assert p["critical_peak_mw"] == want["critical_peak_mw"]
    assert [r["name"] for r in p["rows"]] == [r["name"] for r in want["rows"]]
    assert [r["path"] for r in p["rbd_rows"]] == [r["path"] for r in want["rbd_rows"]]
    assert p["spofs"] == by_period(p)[2035]["spofs"]
    assert "genset_1" not in {r["name"] for r in p["rows"]}


def _close_call():
    """2030 is the worst period of the mix; a strong common cause on the
    gensets makes 2027 the worst of the FMECA."""
    n = _without_load(staged(), 2035)
    n.links_t["eh_energization_mw"].loc[2027, "grid_import"] = 10.0
    return n


def test_the_worst_period_counts_the_common_cause_and_says_so():
    strong = (group("Gensets", *(f"genset_{k}" for k in range(1, 5)), beta=0.9),)
    assert M._availability(_close_call(), 0.98)["period"] == 2030
    assert payload(_close_call())["period"] == 2030
    p = payload(_close_call(), strong)
    assert p["period"] == 2027
    assert "Gensets" in "".join(p["spofs"])
    assert p["availability_basis"] == F.PERIOD_BASIS_TEXT
    assert "common-cause groups included" in F.PERIOD_BASIS_TEXT


def test_the_calendar_headline_is_the_lowest_calendar_availability():
    n = _close_call()
    p = payload(n, windows=(window("genset_1", 0, 4000), window("genset_2", 0, 4000)))
    rows = by_period(p)
    assert p["period"] == 2030 and p["maintenance"]["period"] == 2027
    # Its text names both periods on top (the next test).
    text = p["maintenance"]["text"]
    assert p["maintenance"] == {
        **rows[2027]["maintenance"],
        "period": 2027,
        "text": text,
    }
    assert rows[2027]["maintenance"]["availability"] < rows[2030]["availability"]
    assert rows[2027]["maintenance"]["windows"] == 2


def test_a_calendar_of_another_period_names_both_in_every_output(monkeypatch):
    from services import chat_tools
    from services.chat_dispatchers import study_chain_reads as D
    from services.reports import chapters as C
    from services.study_chain import chat_scope

    windows = (window("genset_1", 0, 8000),)
    p = payload(_close_call(), windows=windows)
    assert (p["period"], p["maintenance"]["period"]) == (2030, 2027)
    text = p["maintenance"]["text"]
    assert text.startswith(F.MAINTENANCE_TEXT)
    assert "calendar figures are those of investment period 2027" in text
    assert (
        "availability. The rows and the system availability above are those of 2030"
        in text
    )
    assert text in _cells(F.fmeca_workbook(p), "About")
    src = {"state": "current", "figures": p, "network_revision": 1, "digests": {}}
    said = "\n".join(
        C.study_ram_disclosures(C.study_ram_payload(C.STUDY_RAM_FMECA, src))
    )
    assert text in said and "investment period 2027. " in said
    monkeypatch.setattr(chat_scope, "active_project", lambda: None)
    monkeypatch.setattr(chat_tools, "_route", lambda _h: p)
    assert D.get_fmeca()["maintenance"]["text"] == text
    # The same period, or none: the text stays as it is.
    same = payload(staged(), windows=(window("genset_new_2035"),))
    assert same["period"] == same["maintenance"]["period"] == 2035
    flat_block = payload(flat(), windows=windows)["maintenance"]
    assert same["maintenance"]["text"] == flat_block["text"] == F.MAINTENANCE_TEXT


@pytest.mark.parametrize("in_service", [3, 2, 1])
def test_a_group_is_whole_partial_or_not_applied_never_two_of_them(in_service):
    members = ("genset_1", "genset_2", "genset_3")
    n = flat()
    n.generators.loc[list(members[in_service:]), "active"] = False
    p = payload(n, (group("G", *members),))
    partial = [{"group": "G", "out_of_service": list(members[in_service:])}]
    assert p.get("common_cause_partial") == (partial if in_service == 2 else None)
    assert p.get("common_cause_not_applied") == (["G"] if in_service == 1 else None)


def test_a_period_without_critical_load_is_listed_with_its_reason():
    rows = by_period(
        payload(_without_load(staged(), 2030), windows=(window("genset_1"),))
    )
    assert rows[2030].pop("reason") == NO_LOAD_REASON
    assert rows[2030].pop("period") == 2030
    # Never an empty list, which would read as no single point of failure.
    assert set(rows[2030].values()) == {None}


def test_a_period_with_load_and_no_diagram_refuses_the_worksheet_by_name():
    with pytest.raises(F.FmecaRefusal, match="in 2030, nothing supplies"):
        payload(_unsupplied(staged(), 2030))


def _no_feeder(n):
    n.links.loc[n.links.bus1 == "it_bus", "p_nom"] = 0.0
    n.links.loc[n.links.bus1 == "it_bus", "p_nom_extendable"] = False


def _two_sources(n):
    n.add("Bus", "other")
    n.add("Link", "second_feed", bus0="other", bus1="it_bus", p_nom=10.0)


def _two_critical(n):
    n.buses.loc["dc_mv", "eh_critical"] = True


@pytest.mark.parametrize(
    ("edit", "cause", "names"),
    [
        (_no_feeder, "feeder", ["it_bus"]),
        (_two_sources, "source_buses", ["dc_mv", "other"]),
        (_two_critical, "critical_bus", ["dc_mv", "it_bus"]),
    ],
)
def test_every_cause_reaches_the_refusal_as_data(edit, cause, names):
    n = staged()
    edit(n)
    with pytest.raises(F.FmecaRefusal) as exc:
        payload(n)
    assert exc.value.periods == [
        {"period": p, "cause": cause, "names": names} for p in PERIODS
    ]
    # The text reaches the report and the chat: names, not a Python list.
    text = str(exc.value)
    assert ", ".join(names) in text and "[" not in text


def test_a_cause_without_a_code_and_a_flat_refusal_name_no_more_than_they_know():
    exc = rbd.PeriodDiagramError({2030: ValueError("odd")}, {})
    assert exc.periods == [{"period": 2030, "cause": None, "names": []}]
    assert str(exc) == "in 2030, odd"
    n = flat()
    n.buses["eh_critical"] = False
    with pytest.raises(F.FmecaRefusal) as flat_exc:
        payload(n)
    assert flat_exc.value.periods == []
    assert str(flat_exc.value).endswith("found none")
    unloaded = staged()
    unloaded.loads_t.p_set["it_load"] = 0.0
    with pytest.raises(F.FmecaRefusal, match="no load in any period") as no_load:
        payload(unloaded)
    assert no_load.value.periods == [
        {"period": p, "cause": "load", "names": []} for p in PERIODS
    ]


def test_every_other_reader_of_a_refused_diagram_names_the_cause():
    """GK A2 condition 3c: the refusals are data now, and each ``except
    ValueError`` around them still gives its reason, never a figure or a 500.
    ``bundle_chain._run_ram`` and the routes have their own tests."""
    from services.adequacy.mc_loop_runner import _diagram_names
    from services.solver import contingency_dispatch as CD
    from services.study_chain import feedback_template as FT

    def feedback(n):
        t = SimpleNamespace(network=n, caps={}, target=0.9, run_id="t")
        return FT.Template.ram(t, {}, {"round": 1})

    one = _unsupplied(staged(), 2030)
    every = staged()
    _two_critical(every)
    for n, text in (
        (one, "in 2030, nothing supplies the source bus dc_mv"),
        (every, "in 2027, template RBD needs exactly one bus"),
    ):
        fig = M._availability(n, 0.98)
        assert fig["value"] is None and text in fig["reason"]
        got = feedback(n)
        assert got["ok"] is False and got["evaluated"] == 0
        assert got["skipped"].startswith(f"no reliability diagram ({text}")
    # One refused period leaves the others' elements known; none leaves none.
    assert "genset_1" in _diagram_names(one)
    assert _diagram_names(every) == set()

    unfed = flat()
    _no_feeder(unfed)
    with pytest.raises(CD.ContingencyDispatchError, match="no rated branch feeds"):
        CD.common_cause_rates(unfed, (group("Gensets", *GENSETS),))


REFUSED_2030 = [{"period": 2030, "cause": "supply", "names": ["dc_mv"]}]


# ── S8: groups and windows as they stand in a period ──────────────────────


def test_a_group_with_fewer_than_two_members_in_service_is_named_not_applied():
    n = staged()
    p = payload(n, (group("Across years", "genset_1", "genset_new_2035"),))
    plain = by_period(payload(n))
    for period, row in by_period(p).items():
        assert row["common_cause_not_applied"] == ["Across years"]
        assert row["availability"] == plain[period]["availability"]
    assert p["common_cause_not_applied"] == ["Across years"]


def test_a_group_counts_its_members_in_service_and_no_other():
    n = varied()
    three = by_period(payload(n, (group("G", *GENSETS, "genset_new_2035"),)))
    two = by_period(payload(n, (group("G", *GENSETS),)))
    partial = three[2027].pop("common_cause_partial")
    assert partial == [{"group": "G", "out_of_service": ["genset_new_2035"]}]
    assert three == two
    assert "common_cause_not_applied" not in three[2027]
    assert three[2030]["common_cause_not_applied"] == ["G"]
    assert three[2027]["availability"] < by_period(payload(n))[2027]["availability"]


def test_a_group_short_of_a_member_says_which_one_everywhere():
    n = flat()
    n.generators.loc["genset_3", "active"] = False
    p = payload(n, (group("G", *GENSETS, "genset_3"),))
    line = (
        "Common-cause group “G” is counted without “genset_3”, which is not in service."
    )
    assert F.not_applied_lines(p) == [line]
    assert line in _cells(F.fmeca_workbook(p), "About")
    from services.reports import chapters as C

    src = {"state": "current", "figures": p, "network_revision": 1, "digests": {}}
    for kind in C.RAM_CHAPTERS:
        assert line in C.study_ram_disclosures(C.study_ram_payload(kind, src))


def test_the_report_says_none_after_a_capped_search_with_the_note():
    from services.reports import chapters as C

    p = payload(staged())
    p["rows"] = [{**r, "spof": False} for r in p["rows"]]
    for capped in (False, True):
        figs = {**p, "spofs": [], "capped": capped}
        src = {
            "state": "current",
            "figures": figs,
            "network_revision": 1,
            "digests": {},
        }
        lines = C.study_ram_disclosures(C.study_ram_payload(C.STUDY_RAM_SPOFS, src))
        (line,) = [x for x in lines if x.startswith("Flagged by the worksheet")]
        assert "failure: none. " in line
        assert (f"none. {F.CAPPED_NOTE} The table" in line) is capped


def test_a_tie_claims_no_lowest_period_and_the_lines_name_every_element():
    p = payload(staged())
    low = by_period(p)[p["period"]]["availability"]
    by_period(p)[2027]["availability"] = low
    tied = "investment period 2035. No other period has a lower availability"
    assert F.period_words(p).endswith(f"{tied}.")
    p["common_cause_counted"] = ["G"]
    assert F.period_words(p).endswith(f"{tied}, with common-cause groups counted.")
    # Judged as computed: the last digit is no tie.
    by_period(p)[2027]["availability"] = math.nextafter(low, 1.0)
    assert ", the one with the lowest availability, with" in F.period_words(p)
    six = [f"g{k}" for k in range(1, 7)]
    partial = {"common_cause_partial": [{"group": "G", "out_of_service": six}]}
    assert F.not_applied_lines(partial) == [
        "Common-cause group “G” is counted without “g1”, “g2”, “g3”, “g4”, “g5” and "
        "“g6”, which are not in service."
    ]


def test_the_panel_and_the_files_give_one_sentence_per_reason():
    """The panel words the period, the capped search and the groups itself, in
    ``FmecaPeriods.tsx``; the clauses it shares with the files are the same."""
    panel = (
        pathlib.Path(__file__).parents[2]
        / "frontend/src/pages/results/FmecaPeriods.tsx"
    ).read_text(encoding="utf-8")
    p = payload(staged())
    p["common_cause_counted"] = ["G"]
    apart = F.period_words(p)
    by_period(p)[2027]["availability"] = by_period(p)[2035]["availability"]
    tied = F.period_words(p)
    idle, partial = F.not_applied_lines({
        "common_cause_not_applied": ["A"],
        "common_cause_partial": [{"group": "G", "out_of_service": ["g1"]}],
    })  # fmt: skip
    for said, clause in (
        (apart, "the lowest availability"),
        (tied, "No other period has a lower availability"),
        (tied, ", with common-cause groups counted"),
        (F.CAPPED_NOTE, F.CAPPED_NOTE[1:]),
        (idle, "Common-cause groups not counted"),
        (idle, ", because fewer than "),
        (idle, "two members are in service: "),
        (partial, "is counted without "),
        (partial, "not in service."),
    ):
        assert clause in said and clause in panel, clause


def test_the_payload_says_whether_groups_and_assumed_values_count(monkeypatch):
    in_2027 = group("Gensets", *GENSETS, beta=0.5)
    p = payload(staged(), (in_2027,))
    assert p["period"] == 2035 and p["common_cause_counted"] == []
    assert F.period_words(p).endswith("the one with the lowest availability.")
    strong = group("Gensets", *(f"genset_{k}" for k in range(1, 5)), beta=0.9)
    p = payload(_close_call(), (strong,))
    assert p["period"] == 2027 and p["common_cause_counted"] == ["Gensets"]
    assert F.period_words(p).endswith(
        "the one with the lowest availability, with common-cause groups counted."
    )
    p = payload(_without_load(_without_load(staged(), 2030), 2035), (in_2027,))
    assert F.period_words(p).endswith("the only one with critical load.")
    # Assumed values: from the diagrams, of any period that has one.
    assert p["assumed_values"] is True
    real = rbd.period_rbds

    def bare(n):
        models = real(n, balance_of_plant=False)
        for m in models.values():
            if m is not None:
                m.assumptions["assumed_failed"] = []
        return models

    monkeypatch.setattr(rbd, "period_rbds", bare)
    n = _without_load(staged(), 2035)
    assert payload(n)["assumed_values"] is False

    def one_failed(n):
        models = bare(n)
        models[2030].assumptions["assumed_failed"] = ["genset_1"]
        return models

    monkeypatch.setattr(rbd, "period_rbds", one_failed)
    assert payload(n)["assumed_values"] is True


def test_a_window_on_an_element_out_of_service_is_named_not_applied():
    rows = by_period(
        payload(staged(), windows=(window("genset_1"), window("genset_new_2035")))
    )
    assert rows[2027]["maintenance"]["not_applied"] == ["genset_new_2035"]
    assert rows[2035]["maintenance"]["not_applied"] == ["genset_1"]
    assert rows[2035]["maintenance"]["windows"] == 1
    idle = rows[2030]["maintenance"]
    assert idle["not_applied"] == ["genset_1", "genset_new_2035"]
    assert idle["windows"] == 0
    assert idle["availability"] == pytest.approx(rows[2030]["availability"], rel=1e-12)


def test_a_member_or_component_no_longer_in_the_network_still_refuses():
    with pytest.raises(CC.CommonCauseError, match="gone") as cc:
        payload(staged(), (group("G", "genset_1", "gone"),))
    assert cc.value.kind == "cc_member_not_in_diagram"
    with pytest.raises(MaintenanceError, match="gone") as mw:
        payload(staged(), windows=(window("gone"),))
    assert mw.value.kind == "mw_component_not_in_diagram"


def test_an_uncredited_member_still_refuses_with_the_reason():
    battery = staged().storage_units.index[0]
    with pytest.raises(CC.CommonCauseError, match="not credited") as exc:
        payload(staged(), (group("G", "genset_1", battery),))
    assert exc.value.kind == "cc_member_refused"


# ── a flat network ────────────────────────────────────────────────────────


def test_a_flat_worksheet_keeps_every_byte():
    pins = json.loads(
        (pathlib.Path(__file__).parent / "fixtures/flat_fmeca_pins.json").read_text()
    )
    n = flat()
    assert json.loads(json.dumps(payload(n))) == pins["plain"]
    got = payload(n, (group("Gensets", *GENSETS),), (window("genset_1"),))
    # A product over an unordered set: its last digit moves with the hash seed.
    overlap = pins["with_inputs"]["maintenance"].pop("overlap_h")
    assert got["maintenance"].pop("overlap_h") == pytest.approx(overlap, rel=1e-12)
    assert json.loads(json.dumps(got)) == pins["with_inputs"]


def test_a_flat_worksheet_with_a_capped_search_keeps_every_byte_and_word(monkeypatch):
    """``capped`` in the pins: what a cap of 10 changed in ``plain`` on master."""
    from services.adequacy import fmeca
    from services.reports import chapters as C

    pins = json.loads(
        (pathlib.Path(__file__).parent / "fixtures/flat_fmeca_pins.json").read_text()
    )
    want, changed = pins["plain"], pins["capped"]
    moved = changed.pop("rows")
    assert changed["capped"] is True and moved
    want.update(changed)
    want["rows"] = [{**r, **moved.get(r["mode_id"], {})} for r in want["rows"]]
    monkeypatch.setattr(fmeca, "MAX_COMBINATIONS", 10)
    p = payload(flat())
    assert json.loads(json.dumps(p)) == want
    p["rows"], p["spofs"] = [{**r, "spof": False} for r in p["rows"]], []
    src = {"state": "current", "figures": p, "network_revision": 1, "digests": {}}
    got = C.study_ram_payload(C.STUDY_RAM_SPOFS, src)
    assert "capped" not in got
    text = " ".join(C.study_ram_disclosures(got))
    assert "failure: none. The table lists" in text and F.CAPPED_NOTE not in text


@pytest.mark.parametrize(
    ("unit", "availability"), [("grid_supply", 0.8798), ("genset_1", 0.9928)]
)
def test_mix_ram_and_fmeca_count_the_same_assets(unit, availability):
    n = flat()
    n.generators.loc[unit, "active"] = False
    a = payload(n)["system_availability"]
    assert a == pytest.approx(availability, abs=5e-5)
    assert M._availability(n, 0.99)["value"] == a
    assert exchange(n)["check"]["availability"] == a
    assert unit not in {r["name"] for r in payload(n)["rows"]}


def test_stored_inputs_naming_an_inactive_unit_are_named_not_refused():
    n = flat()
    n.generators.loc["genset_1", "active"] = False
    p = payload(n, (group("Gensets", *GENSETS),), (window("genset_1"),))
    assert p["common_cause_not_applied"] == ["Gensets"]
    assert p["maintenance"]["not_applied"] == ["genset_1"]
    assert p["system_availability"] == payload(n)["system_availability"]
    assert not STAGED_KEYS & set(p)
    assert F.not_applied_lines(p) == [
        "Common-cause groups not counted, because fewer than two members are in service: “Gensets”.",
        "Maintenance windows not applied, on elements not in service: “genset_1”.",
    ]


def test_an_element_is_known_when_only_the_periods_have_a_diagram():
    # A second source bus whose feeder is inactive: the whole table has no
    # diagram, the network in service has one.
    n = flat()
    crit = n.buses.index[n.buses["eh_critical"].astype(bool)][0]
    n.add("Bus", "old_bus")
    n.add("Link", "old_feed", bus0="old_bus", bus1=crit, p_nom=10.0, active=False)
    with pytest.raises(ValueError):
        rbd.template_rbd(n)
    p = payload(n, (group("Gensets", *GENSETS),))
    assert p["system_availability"] > 0.9
    # Neither has one: the refusal is the periods' own.
    n.links.loc["old_feed", "active"] = True
    with pytest.raises(ValueError):
        rbd.naming_models(n)
    # Staged, with two critical buses: no period has one either.
    two = staged()
    two.buses.loc["dc_mv", "eh_critical"] = True
    with pytest.raises(rbd.PeriodDiagramError):
        rbd.naming_models(two)
    # Staged, with one period refused: the others still name theirs.
    names = {
        c.name
        for m in rbd.naming_models(_unsupplied(staged(), 2030))
        for c in rbd.components(m.root)
    }
    assert {"genset_1", "grid_import"} <= names


def test_one_diagram_is_enough_to_name_elements_when_a_period_is_refused():
    def names(n):
        return {c.name for m in rbd.naming_models(n) for c in rbd.components(m.root)}

    # The whole table and 2030 have none; 2027 and 2035 do.
    n = _unsupplied(staged(), 2030)
    n.add("Bus", "old_bus")
    n.add("Link", "old_feed", bus0="old_bus", bus1="it_bus", p_nom=10.0, active=False)
    with pytest.raises(rbd.NoDiagram):
        rbd.template_rbd(n)
    assert {"genset_1", "grid_import"} <= names(n)
    # Every period is refused; the whole table still has one, with the gensets
    # retired before the first period.
    n = _unsupplied(staged(), *PERIODS)
    n.generators.loc[["genset_1", "genset_2", "genset_3", "genset_4"], "lifetime"] = 10
    with pytest.raises(rbd.PeriodDiagramError) as exc:
        rbd.period_rbds(n)
    assert list(exc.value.causes) == list(PERIODS)
    assert "genset_1" in names(n)


# ── the editors' routes ───────────────────────────────────────────────────


@pytest.fixture
def ram_dir(tmp_path, monkeypatch):
    import routers.results as rr

    monkeypatch.setattr(rr, "_ram_project_dir", lambda: tmp_path)
    return tmp_path


CC_URL, MW_URL = "/api/results/fmeca/common_cause", "/api/results/fmeca/maintenance"


def test_the_editors_offer_and_save_elements_of_every_period(
    client, install_network, ram_dir
):
    install_network(staged())
    for url in (CC_URL, MW_URL):
        names = [c["name"] for c in client.get(url).json()["candidates"]]
        assert {"genset_1", "genset_new_2035", "grid_import"} <= set(names)
        assert len(names) == len(set(names))
    across = RI.group_dicts((group("Across", "genset_1", "genset_new_2035"),))
    r = client.put(CC_URL, json={"expected_version": 0, "groups": across})
    assert r.status_code == 200, r.text
    windows = RI.window_dicts((window("genset_1"), window("genset_new_2035")))
    r = client.put(MW_URL, json={"expected_version": 0, "windows": windows})
    assert r.status_code == 200, r.text
    assert client.get(CC_URL).json()["unknown_members"] == {}
    assert client.get(MW_URL).json()["unknown_components"] == []
    body = client.get("/api/results/fmeca").json()
    assert body["period"] == 2035 and len(body["periods"]) == 3
    assert body["common_cause_not_applied"] == ["Across"]
    gone = RI.group_dicts((group("Gone", "genset_1", "gone"),))
    r = client.put(CC_URL, json={"expected_version": 1, "groups": gone})
    assert r.json()["detail"]["error_kind"] == "cc_member_not_in_diagram"
    windows = RI.window_dicts((window("gone"),))
    r = client.put(MW_URL, json={"expected_version": 1, "windows": windows})
    assert r.json()["detail"]["error_kind"] == "mw_component_not_in_diagram"


def test_the_routes_give_the_refused_periods_as_data(client, install_network, ram_dir):
    install_network(staged())
    r = client.get("/api/results/fmeca.xlsx")
    assert 'filename="fmeca-2035.xlsx"' in r.headers["content-disposition"]
    install_network(flat())
    r = client.get("/api/results/fmeca.xlsx")
    assert 'filename="fmeca.xlsx"' in r.headers["content-disposition"]
    install_network(_unsupplied(staged(), 2030))
    for url in ("/api/results/fmeca", "/api/results/fmeca.xlsx"):
        r = client.get(url)
        assert r.status_code == 422
        d = r.json()["detail"]
        assert d["error_kind"] == "fmeca_period_no_diagram"
        assert d["message"].startswith("in 2030, ") and d["periods"] == REFUSED_2030
    # The editors still have the other periods' elements; with no diagram at
    # all, they name every period.
    assert client.get(CC_URL).status_code == client.get(MW_URL).status_code == 200
    n = staged()
    _two_critical(n)
    install_network(n)
    for url, kind, key in (
        (CC_URL, "cc_no_diagram", "groups"),
        (MW_URL, "mw_no_diagram", "windows"),
    ):
        got = [
            client.get(url),
            client.put(url, json={"expected_version": 0, key: []}),
        ]
        for r in got:
            assert r.status_code == 422, r.text
            d = r.json()["detail"]
            assert d["error_kind"] == kind
            assert [(x["period"], x["cause"]) for x in d["periods"]] == [
                (p, "critical_bus") for p in PERIODS
            ]
    n = flat()
    n.buses["eh_critical"] = False
    install_network(n)
    assert "periods" not in client.get(CC_URL).json()["detail"]
    assert isinstance(client.get("/api/results/fmeca").json()["detail"], str)


def test_the_window_check_runs_on_every_period(client, install_network, ram_dir):
    from services.adequacy import maintenance

    install_network(staged())
    seen = []
    real = maintenance.calendar_availability

    def spy(b, windows, *a, **kw):
        seen.append(sorted(windows))
        return real(b, windows, *a, **kw)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(maintenance, "calendar_availability", spy)
        windows = RI.window_dicts((window("genset_1"),))
        r = client.put(MW_URL, json={"expected_version": 0, "windows": windows})
    assert r.status_code == 200, r.text
    # The whole table, then 2027, 2030 and 2035.
    assert seen == [["genset_1"], ["genset_1"], [], []]


# ── the readers ───────────────────────────────────────────────────────────


def _cells(blob, sheet) -> list:
    ws = load_workbook(io.BytesIO(blob))[sheet]
    return [str(c) for r in ws.iter_rows(values_only=True) for c in r if c is not None]


def test_the_lines_give_every_periods_figure_and_points_of_failure():
    p = payload(_without_load(staged(), 2030), windows=(window("genset_1"),))
    lines = F.period_lines(p)
    assert [line[:4] for line in lines] == ["2027", "2030", "2035"]
    assert "46.274 h per year without supply" in lines[0]
    assert all(s in lines[0] for s in by_period(p)[2027]["spofs"])
    assert "Cut sets above order 3 were left out." in lines[0]
    assert "Calendar availability" in lines[0]
    assert lines[1] == f"2030: {NO_LOAD_REASON}."
    assert "on elements not in service: “genset_1”." in lines[2]
    assert "investment period 2035" in F.period_words(p)


@pytest.mark.parametrize("capped", [False, True])
@pytest.mark.parametrize(
    ("spofs", "words"),
    [
        ([], "no single point of failure."),
        (["site_transformer"], "single points of failure: site_transformer."),
    ],
)
def test_a_capped_search_keeps_its_points_of_failure_and_adds_the_note(
    capped, spofs, words
):
    row = {
        **by_period(payload(staged()))[2030],
        "spofs": spofs,
        "capped": capped,
    }
    (line,) = F.period_lines({"periods": [row], "max_cut_order": 3})
    assert words in line and "not established" not in line
    assert (F.CAPPED_NOTE in line) is capped


def test_the_xlsx_names_the_period_and_lists_every_one():
    p = payload(staged(), (group("Across", "genset_1", "genset_new_2035"),))
    blob = F.fmeca_workbook(p)
    assert F.period_words(p) in _cells(blob, "FMECA")[0]
    about = _cells(blob, "About")
    assert F.PERIOD_BASIS_TEXT in about
    assert all(line in about for line in F.period_lines(p))
    n = flat()
    n.generators.loc["genset_1", "active"] = False
    p = payload(n, (group("Gensets", *GENSETS),), (window("genset_2"),))
    about = _cells(F.fmeca_workbook(p), "About")
    assert F.not_applied_lines(p)[0] in about
    assert "Calendar period" not in about and "Investment periods" not in about


def test_the_results_workbook_note_lists_every_period(monkeypatch):
    import contextlib

    from services.results_workbook import views_adequacy as V
    from services.solver_service import SolverConfig

    monkeypatch.setattr(V, "_run_project_dir", lambda run: None)
    n = staged()
    run = SimpleNamespace(network=n, cfg=SolverConfig(voll=10000.0))
    table, note = V._fmeca(run, {}, contextlib.nullcontext)
    p = payload(n)
    assert len(table.frame) == len(p["rows"])
    assert F.period_words(p) in note
    assert all(line in note for line in F.period_lines(p))
    assert F.period_lines(payload(flat())) == []
    run.network = flat()
    assert "nvestment period" not in V._fmeca(run, {}, contextlib.nullcontext)[1]


def test_the_report_chapters_name_the_period_and_list_every_one():
    from services.reports import chapters as C

    p = payload(staged(), (group("Across", "genset_1", "genset_new_2035"),))
    src = {"state": "current", "figures": p, "network_revision": 1, "digests": {}}
    for kind in C.RAM_CHAPTERS:
        got = C.study_ram_payload(kind, src)
        assert got["period"] == 2035 and got["periods"] == p["periods"]
        text = "\n".join(C.study_ram_disclosures(got))
        assert "investment period 2035" in text
        for row in p["periods"]:
            # A report prints a figure as stored, never rounded again.
            assert f"{row['period']}: availability {row['availability']}" in text
            assert all(s in text for s in row["spofs"])
        assert "Across" in text
    table = C.study_ram_fmeca_table(C.study_ram_payload(C.STUDY_RAM_FMECA, src), "x")
    assert table.rows[0][:2] == ["Investment period", "2035"]
    flat_src = {**src, "figures": payload(flat())}
    for kind in C.RAM_CHAPTERS:
        got = C.study_ram_payload(kind, flat_src)
        assert not STAGED_KEYS & set(got)


def test_chat_gets_every_period_with_its_list_capped_and_counted(monkeypatch):
    from services import chat_tools
    from services.chat_dispatchers import study_chain_reads as D
    from services.study_chain import chat_scope

    p = payload(_without_load(staged(), 2030))
    monkeypatch.setattr(chat_scope, "active_project", lambda: None)
    monkeypatch.setattr(chat_tools, "_route", lambda _h: p)
    monkeypatch.setattr(D, "FMECA_SPOF_CAP", 2)
    got = D.get_fmeca()
    assert got["period"] == 2035
    assert [len(r["spofs"] or []) for r in got["periods"]] == [2, 0, 2]
    assert [r.get("spof_total") for r in got["periods"]] == [4, None, 9]
    assert got["periods"][1]["spofs"] is None
    monkeypatch.setattr(chat_tools, "_route", lambda _h: payload(flat()))
    assert "periods" not in D.get_fmeca()


def test_chat_and_report_read_a_refused_period_as_no_diagram(monkeypatch):
    from fastapi import HTTPException

    from services import chat_tools
    from services.chat_dispatchers import study_chain_reads as D
    from services.study_chain import chat_scope

    detail = {
        "error_kind": "fmeca_period_no_diagram",
        "message": "in 2030, nothing supplies the source bus dc_mv",
        "periods": REFUSED_2030,
    }

    def refuse(_h=None):
        raise HTTPException(422, detail)

    monkeypatch.setattr(chat_scope, "active_project", lambda: None)
    monkeypatch.setattr(chat_tools, "_route", refuse)
    with pytest.raises(HTTPException) as exc:
        D.get_fmeca()
    got = exc.value.detail
    assert got["error_kind"] == "fmeca_unavailable"
    assert detail["message"] in got["message"] and got["periods"] == REFUSED_2030


def test_a_monte_carlo_knows_the_elements_of_every_period():
    from services.adequacy.mc_loop_runner import _diagram_names

    assert {"genset_1", "genset_new_2035", "site_transformer"} <= _diagram_names(
        staged()
    )
