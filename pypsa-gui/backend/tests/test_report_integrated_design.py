# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The report's chapter "Integrated design": it says what the page says, and nothing without a current result.

The examples are those of the page (``test_integrated_design_page_examples``), so both are tested on what the backend
says."""

import copy
import io
import json
import threading
from types import SimpleNamespace

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from PIL import Image

from services.integrated_design import input_values
from services.integrated_design import words as W
from services.integrated_design import store as S
from services.llm_fake import FakeProvider
from services.reports import assemble, docx_writer, figures, report_job
from services.reports import evidence as E
from services.reports import integrated_design_chapter as D
from tests import test_integrated_design_page_examples as P
from tests import test_integrated_design_routes as stored
from tests import test_study_chain_routes as chain
from tests.test_report_job import _PROFILE, _draft

key_of, ctx_of, net_of = chain.key_of, chain.ctx_of, chain.net_of
designed = stored.designed
ALL = json.loads(P.EXAMPLES.read_text(encoding="utf-8"))
CURRENT = [k for k, v in ALL.items() if v["state"] == "current"]


def collect(view, **kw):
    return E.collect_evidence(
        study_report=None, eh_report=None, worksheet=None, integrated_design=view, **kw
    )


def built(view):
    ev = collect(view, no_reliability=True)
    png = D.png(ev)
    pngs = {D.FIGURE_ID: png} if png else {}
    doc = assemble.evidence_only_document(ev, title="t", report_id="r", figure_pngs=pngs)  # fmt: skip
    return doc, pngs


def chapter(doc):
    return next((s for s in doc.sections if s.section_id == D.ID), None)


def printed(view) -> str:
    """The text of the Word file, without the marks of the writer."""
    doc, pngs = built(view)
    file = Document(io.BytesIO(docx_writer.render_document_docx(doc, figure_bytes=pngs)))  # fmt: skip
    cells = [c.text for t in file.tables for r in t.rows for c in r.cells]
    return "\n".join([p.text for p in file.paragraphs] + cells)


def plain(text: str) -> str:
    return D._defuse(text)


def sentences(view) -> list[str]:
    """What the page prints of the answer: every text that is not a key, an id or a link."""
    a = view["answer"]
    c = a["tables"]["checks"]
    out = [a["headline"], a["upgrades"], a["text"], a["goal"], a["validated"]]
    out += [x["text"].rstrip(".") for x in a["marks"]]
    for part in ("why", "switchgear", "beside", "missing"):
        out += [x["text"].rstrip(".") for x in a[part]["rows"]]
        out += [p["name"] for x in a[part]["rows"] for p in x["places"]]
    out += a["not_covered"]["rows"]
    for x in a["added"]["rows"]:
        out += [x["title"].rstrip("."), x["goal"], x["last"]["text"], x["last"]["value"]]  # fmt: skip
        out += [y[k] for y in x["rows"] for k in ("text", "value")]
        out += list((x["first"] or {}).values())
    out += [y for x in a["assumed"]["rows"] for y in (x["name"], x["value"], x["source"])]  # fmt: skip
    out.append(a["assumed"]["note"])
    if len(a["goals"]["rows"]) > 1:
        out += [x[k] for x in a["goals"]["rows"] for k in x if k != "state"]
    t = a["tables"]
    out += [t["before"], t["after"], t["baseline"]]
    for x in t["figures"]["rows"]:
        out += [x[k] for k in ("name", "of", "period", "goal", "word", "source")]  # fmt: skip
        for side in ("before", "after") if t["before"] else ("after",):
            cell = x[side]
            out += [
                f"{cell['value']} {x['unit']}" if cell["value"] else "",
                cell["range"],
                cell["note"],
                *cell["beside"]["rows"],
            ]
    for x in t["costs"]:
        out += [x["name"], x["before"] if t["before"] else "", x["after"], x["note"]]
    for x in t["adds"]["rows"]:
        out += [x["name"], x["size"], x["stage"], x["cost"], *x["without"]["rows"]]
    out.append(t["adds"]["note"])
    if len(t["adds"]["rows"]) > 1:
        out.append(t["adds"]["total"])
    for x in c["rows"]:
        out += [x[k] for k in ("word", "name", "value", "limit", "detail", "remedy", "engine", "period")]  # fmt: skip
        out += x["assumed"]["rows"]
    out += [c["summary"], c["reason"], *c["skipped"]["rows"], c["grid_code"], c["strategy"], c["note"]]  # fmt: skip
    if curve := a["curve"]:
        out += [curve["cost"], curve["count"], *curve["notes"]]
        out += [s[k] for s in curve["sets"] for k in ("name", "tag", "cost", "rules")]
        for g in curve["goals"]["rows"]:
            out += [g["name"], g["limit"], g["unit"], g["better"]]
            out += [p[k] for p in g["points"] for k in ("value", "range", "period", "word")]  # fmt: skip
        out.append(curve["goals"]["rows"][0]["left_out"])
    return [plain(x) for x in out if x]


# ── the same words as the page ───────────────────────────────────────────────


@pytest.mark.parametrize("name", CURRENT)
def test_everything_the_page_says_stands_in_the_word_file(name):
    text = printed(ALL[name])
    assert [x for x in sentences(ALL[name]) if x not in text] == []


@pytest.mark.parametrize("name", CURRENT)
def test_every_table_has_whole_rows_and_no_empty_column(name):
    doc, _ = built(ALL[name])
    ids = [b.table_id for b in chapter(doc).blocks if b.type == "table_ref"]
    assert ids and len(ids) == len(set(ids)) and set(ids) <= set(doc.tables)
    for t in (doc.tables[i] for i in ids):
        assert t.caption.endswith(".") and t.source_path.startswith(f"/sections/{D.ID}/")  # fmt: skip
        assert all(len(r) == len(t.columns) for r in t.rows)
        assert all(any(r[i] for r in t.rows) for i in range(len(t.columns)))


def test_the_chapter_starts_with_the_marks_and_stands_first_under_reliability():
    doc, _ = built(ALL["curve"])
    marks = ". ".join(x["text"] for x in ALL["curve"]["answer"]["marks"])
    assert chapter(doc).blocks[0].md == f"**{marks}.**"
    assert (chapter(doc).heading, chapter(doc).category) == (D.TITLE, "reliability")
    assert chapter(doc).blocks[-1].md == "Run of 23 Dec 2026, 00:00 UTC."


def test_a_line_names_the_place_where_it_can_be_put_right():
    line = {"text": "No price.", "places": [{"name": "Assets"}, {"name": "Goal"}]}
    assert D._line(line) == "No price (in the app: Assets, Goal)."
    assert D._line({"text": "No price.", "places": []}) == "No price."


def test_two_parts_of_a_cell_are_told_apart():
    assert D._join("3 h", "", "of the contract") == "3 h; of the contract"
    assert D._join("Investment", "Without it: 2.") == "Investment. Without it: 2."
    assert D._join("It fails.", "why") == "It fails. why"


def test_what_the_page_leaves_out_is_counted_here_too():
    view = copy.deepcopy(ALL["curve"])
    a = view["answer"]
    for part in (a["missing"], a["not_covered"], a["assumed"], a["tables"]["figures"], a["tables"]["checks"], a["curve"]["goals"]):  # fmt: skip
        part["more"] = 1200
    a["tables"]["adds"]["rows"][0]["without"]["more"] = 2
    text = printed(view)
    for shown, what in (
        (len(a["missing"]["rows"]), "reasons"),
        (len(a["not_covered"]["rows"]), "lines"),
        (len(a["assumed"]["rows"]), "assumed inputs"),
        (len(a["tables"]["figures"]["rows"]), "figures"),
        (len(a["tables"]["checks"]["rows"]), "checks"),
        (1, "goals"),
    ):
        assert f"Showing the first {shown} of {shown + 1200:,} {what}." in text
    assert "and 2 more" in text


def test_a_name_with_marks_of_the_writer_stays_a_name():
    view = json.loads(
        json.dumps(ALL["curve"]).replace("Diesel generator", "**Big** [x](http://a.b)")
    )
    doc, _ = built(view)
    assert not any("**Big" in getattr(b, "md", "") or "[x]" in getattr(b, "md", "") for b in chapter(doc).blocks)  # fmt: skip
    # A cell of a table is never read as marks.
    assert "**Big** [x](http://a.b)" in doc.tables["integrated_design_adds"].rows[0]


# ── every assumed input ──────────────────────────────────────────────────────


def test_the_report_lists_every_assumed_input_and_the_page_the_first_fifty():
    design = S.Design(S.CURRENT, P._many_inputs())
    page = W.view(design)["answer"]["assumed"]
    report = W.view(design, D.MOST_INPUTS)["answer"]["assumed"]
    assert len(page["rows"]) == W.MOST_ROWS and page["more"] > 0
    assert (len(report["rows"]), report["more"]) == (50 + page["more"], 0)


# ── no figure without a current result ───────────────────────────────────────


def test_without_a_stored_design_there_is_no_chapter_and_the_hash_holds():
    assert D.ID not in collect(ALL["none"]).sections
    assert E.evidence_hash(collect(ALL["none"])) == E.evidence_hash(collect(None))


@pytest.mark.parametrize("name", ["out_of_date", "app_updated", "unknown", "other_version", "unreadable"])  # fmt: skip
def test_a_result_that_may_not_fit_the_project_gives_the_reason_and_no_figure(name):
    view = ALL[name]
    doc, pngs = built(view)
    sec = chapter(doc)
    assert (sec.status, len(sec.blocks), pngs) == ("not_established", 1, {})
    assert not [k for k in doc.tables if k.startswith(D.ID)]
    assert f"Not established: {view['text']}" in printed(view)


@pytest.mark.parametrize(
    ("name", "said"),
    [
        ("reached", []),
        ("out_of_date", ["No reliability verdict for this site type."]),
        ("none", [assemble.NO_RELIABILITY_CHAPTERS]),
    ],
)
def test_the_summary_does_not_contradict_the_chapter(name, said):
    """A site type without the older verdict: a current design gives one, any stored design has a chapter."""
    ev = collect(ALL[name], no_reliability=True)
    ev.required_disclosures.append("Something else to say.")
    doc = assemble.evidence_only_document(ev, title="t", report_id="r", figure_pngs={})  # fmt: skip
    texts = [getattr(b, "text", "") for b in doc.sections[0].blocks]
    assert [x for x in texts if x.startswith("No reliability")] == said


def test_the_assumed_inputs_have_a_heading_only_when_there_are_some():
    def before_the_table(view):
        blocks = D.payload(view)["blocks"]
        at = blocks.index({"table": "integrated_design_assumed"})
        return blocks[at - 1]

    assert before_the_table(ALL["reached"]) == {"paragraph": "**Assumed inputs**"}
    bare = copy.deepcopy(ALL["reached"])
    bare["answer"]["assumed"].update(rows=[], more=0)
    assert {"paragraph": "**Assumed inputs**"} not in D.payload(bare)["blocks"]


def test_a_new_result_changes_the_hash_of_the_evidence():
    a, b = collect(ALL["reached"]), collect(ALL["not_reached"])
    assert E.evidence_hash(a) != E.evidence_hash(b)


# ── the picture ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", CURRENT)
def test_the_picture_stands_where_the_page_has_a_curve(name):
    doc, pngs = built(ALL[name])
    refs = [b.figure_id for b in chapter(doc).blocks if b.type == "figure_ref"]
    has = ALL[name]["answer"]["curve"] is not None
    assert (refs, list(pngs)) == (([D.FIGURE_ID],) * 2 if has else ([], []))
    assert all(x.startswith(b"\x89PNG") for x in pngs.values())


def test_the_caption_explains_only_the_marks_that_are_there():
    def caption(name):
        return collect(ALL[name]).sections[D.ID].payload["curve"]["caption"]

    assert "Triangle: breaks a rule" in caption("curve")
    assert "Hollow: another design" in caption("curve")
    assert "Arrow up" not in caption("curve") and "Arrow up" in caption("no_price")
    assert "Triangle" not in caption("no_price")
    assert caption("curve").startswith("Cost against reliability: Expected shortfall of the critical load, 9 designs. Black: “This design”. ")  # fmt: skip


def test_the_caption_says_when_a_design_that_breaks_a_rule_beats_another():
    view, words = copy.deepcopy(ALL["curve"]), "(also one that breaks a rule)"
    assert words not in printed(view)
    view["answer"]["curve"]["goals"]["rows"][0]["beaten_by_broken"] = True
    assert f"Hollow: another design {words} is cheaper" in printed(view)


def two_goals():
    """The curve of one goal, with a second goal beside it."""
    view = copy.deepcopy(ALL["curve"])
    goals = view["answer"]["curve"]["goals"]["rows"]
    goals.append(copy.deepcopy(goals[0]))
    goals[1]["name"], goals[1]["better"] = "Another goal", "For € 1 more, more."
    return view


def test_units_are_added_up_only_when_there_are_several():
    def units(view):
        tables = collect(view).sections[D.ID].payload["tables"]
        return [row[0] for row in tables[f"{D.ID}_adds"]["rows"]]

    assert units(ALL["curve"]) == ["Diesel generator", "Gas engine", "Together"]
    one = copy.deepcopy(ALL["curve"])
    del one["answer"]["tables"]["adds"]["rows"][1:]
    assert units(one) == ["Diesel generator"]
    one["answer"]["tables"]["adds"]["more"] = 1
    assert units(one) == ["Diesel generator", "Together"]


@pytest.mark.parametrize(("n", "drawn"), [(1, False), (2, True)])
def test_two_points_are_enough_for_the_picture(n, drawn):
    view = copy.deepcopy(ALL["curve"])
    for p in view["answer"]["curve"]["goals"]["rows"][0]["points"][n:]:
        p["at"] = None
    assert (collect(view).sections[D.ID].payload["curve"] is not None) == drawn


def table(view, name):
    return collect(view).sections[D.ID].payload["tables"][f"{D.ID}_{name}"]


def test_the_cells_of_the_goals_and_what_was_not_judged():
    view = copy.deepcopy(ALL["two_goals_staged"])
    rows = view["answer"]["goals"]["rows"]
    rows[0]["before"] = rows[1]["after"] = None
    got = table(view, "goals")
    at = [got["columns"].index(x) for x in ("Before", "With this design")]
    assert [[row[i] for i in at] for row in got["rows"]] == [["not judged", "2.1"], ["99.5", "not judged"]]  # fmt: skip


def test_a_figure_without_a_goal_says_so():
    got = table(ALL["not_judged"], "figures")
    n = got["columns"].index("Goal")
    assert [row[n] for row in got["rows"]][:3] == ["at most 3 h a year", "no goal", "no goal"]  # fmt: skip


@pytest.mark.parametrize(("name", "start"), [("reached", "As first sized: "), ("no_upgrade", "As first sized: ")])  # fmt: skip
def test_the_first_dimensioning_is_named(name, start):
    tables = ALL[name]["answer"]["tables"]
    assert (tables["before"] or tables["after"]) == "As first sized"
    assert start + D._defuse(tables["baseline"]) in [b.get("paragraph") for b in collect(ALL[name]).sections[D.ID].payload["blocks"]]  # fmt: skip


def test_the_chosen_design_is_named_in_the_table_of_designs():
    names = [row[0] for row in table(ALL["curve"], "designs")["rows"]]
    assert "Diesel generator + Gas engine (This design)" in names
    assert "As first sized" in names and "Gas engine" in names


def test_figures_stand_on_the_right_in_the_word_file():
    doc, pngs = built(ALL["curve"])
    file = Document(io.BytesIO(docx_writer.render_document_docx(doc, figure_bytes=pngs)))  # fmt: skip
    adds = next(t for t in file.tables if t.cell(0, 0).text == "Unit")
    sides = {c.text: adds.cell(1, n).paragraphs[0].alignment for n, c in enumerate(adds.rows[0].cells)}  # fmt: skip
    assert sides["Cost"] == WD_ALIGN_PARAGRAPH.RIGHT != sides["Unit"]


@pytest.mark.parametrize(("long", "right"), [(40, True), (41, False)])
def test_a_column_with_a_sentence_stands_on_the_left(long, right):
    view = copy.deepcopy(ALL["curve"])
    view["answer"]["tables"]["adds"]["rows"][0]["cost"] = "x" * long
    got = table(view, "adds")
    assert (got["columns"].index("Cost") in got["right"]) == right


def test_a_line_ends_with_one_stop():
    assert [D._stop(x) for x in ("", "a", "a.", "a?")] == ["", "a.", "a.", "a?"]


def test_a_check_counts_its_assumed_values_before_it_names_them():
    of = {"detail": "Close.", "remedy": ""}
    said = [D._note(of | {"assumed": {"rows": rows, "more": more}}) for rows, more in (([], 0), (["a"], 0), (["a", "b"], 13))]  # fmt: skip
    assert "assumed" not in said[0]
    assert "1 assumed value: a" in said[1]
    assert "15 assumed values: a" in said[2] and "and 13 more" in said[2]


def test_without_an_assumed_input_the_chapter_says_so_or_why():
    view, none = copy.deepcopy(ALL["reached"]), "No input is assumed."
    assert none not in printed(view)
    view["answer"]["assumed"] |= {"rows": [], "kinds": []}
    assert none in printed(view)
    view["answer"]["assumed"]["note"] = "The project's own reason."
    text = plain(printed(view))
    assert none not in text and "The project's own reason." in text


def test_only_a_beaten_design_that_is_not_the_chosen_one_is_hollow():
    curve = ALL["curve"]["answer"]["curve"]
    points = collect(ALL["curve"]).sections[D.ID].payload["curve"]["points"]
    assert [p["hollow"] for p in points] == [p["line"] is None for p in curve["goals"]["rows"][0]["points"]]  # fmt: skip
    view = copy.deepcopy(ALL["curve"])
    for p in view["answer"]["curve"]["goals"]["rows"][0]["points"]:
        p["line"] = None
    points = collect(view).sections[D.ID].payload["curve"]["points"]
    assert [p["hollow"] for p in points] == [not p["chosen"] for p in points]


def test_with_several_goals_a_better_design_names_its_goal():
    first = ALL["curve"]["answer"]["curve"]["goals"]["rows"][0]
    assert first["better"] in plain(printed(ALL["curve"])).split("\n")
    text = plain(printed(two_goals())).split("\n")
    assert f"{first['name']}: {first['better']}" in text
    assert "Another goal: For € 1 more, more." in text


def test_without_a_picture_the_chapter_says_why():
    view, why = (
        copy.deepcopy(ALL["curve"]),
        "Too few designs have a figure for a picture.",
    )
    assert why not in printed(view)
    for p in view["answer"]["curve"]["goals"]["rows"][0]["points"]:
        p["at"] = None
    assert why in printed(view)


def test_with_periods_it_says_where_all_of_them_are():
    said = "All periods are under “Figures and cost”."
    text = printed(ALL["two_goals_staged"]).split("\n")
    assert said in text and "Figures and cost" in text
    assert "All periods" not in printed(ALL["export"])


def test_a_table_of_goals_needs_two_and_figures_stand_on_the_right():
    def tables(name):
        return collect(ALL[name]).sections[D.ID].payload["tables"]

    assert f"{D.ID}_goals" not in tables("reached")
    goals = tables("two_goals_staged")[f"{D.ID}_goals"]
    assert "With this design" in [goals["columns"][i] for i in goals["right"]]
    figures_ = tables("reached")[f"{D.ID}_figures"]
    # The names of these two come from the design.
    got = [figures_["columns"][i] for i in figures_["right"]]
    assert got == [x for x in figures_["columns"] if x in ("As first sized", "With upgrades")] != []  # fmt: skip


def test_what_is_not_validated_or_fails_stands_in_the_summary():
    def said(name):
        return [x for x in collect(ALL[name]).required_disclosures if x.startswith(D.TITLE)]  # fmt: skip

    assert said("validated") == said("none") == []
    assert said("out_of_date") == ["Integrated design: not established. This result is out of date: the project has changed since the run. Run the integrated design again."]  # fmt: skip
    assert said("check_fails") == ["Integrated design: Reliability goal reached. 1 grid check fails. Not validated: no load flow of the outages."]  # fmt: skip


@pytest.mark.parametrize("name", [r"$\\foo$ gas", "Grade $a_{b$", "x" * 300 + " y" * 100])  # fmt: skip
def test_any_name_can_stand_in_the_picture(name):
    curve = collect(ALL["curve"]).sections[D.ID].payload["curve"]
    size = Image.open(io.BytesIO(figures.design_curve_png(curve))).size
    got = Image.open(io.BytesIO(figures.design_curve_png({**curve, "x": name}))).size
    # A long name takes more lines, and does not make the drawing small.
    assert got[0] < 1.5 * size[0]


@pytest.mark.parametrize("at", ["0001-01-01T00:00:00+05:00", "no time", None])
def test_a_damaged_time_is_left_out(at):
    view = {**ALL["reached"], "stored_at": at}
    assert "Run of" not in printed(view)


def test_a_design_without_a_figure_or_a_cost_is_not_drawn():
    view = copy.deepcopy(ALL["curve"])
    curve = view["answer"]["curve"]
    curve["sets"][0]["amount"] = None
    curve["goals"]["rows"][0]["points"][1].update(at=None, low=None, high=None)
    drawn = collect(view).sections[D.ID].payload["curve"]
    assert len(drawn["points"]) == len(curve["sets"]) - 2
    for s in curve["sets"][2:-1]:
        s["amount"] = None
    doc, pngs = built(view)
    assert pngs == {} and "integrated_design_designs" in doc.tables


@pytest.mark.parametrize(
    ("amount", "axis", "drawn"),
    [(2.4e9, "(€ bn)", 2.4), (2.4e6, "(€ m)", 2.4), (1e6, "(€ m)", 1), (2400, "(€ k)", 2.4), (24, "(€)", 24)],
)  # fmt: skip
def test_the_axis_of_the_cost_has_short_figures(amount, axis, drawn):
    view = copy.deepcopy(ALL["curve"])
    for s in view["answer"]["curve"]["sets"]:
        s["amount"] = 0
    view["answer"]["curve"]["sets"][3]["amount"] = amount
    got = collect(view).sections[D.ID].payload["curve"]
    assert got["y"].endswith(axis) and got["points"][3]["cost"] == drawn


def test_a_picture_of_a_share_and_of_an_open_figure_can_be_drawn():
    view = copy.deepcopy(ALL["curve"])
    goal = view["answer"]["curve"]["goals"]["rows"][0]
    goal.update(lower=False, unit="%", at=99.0)
    for p in goal["points"]:
        p.update(at=99.5, low=99.5, high=99.5, open=True)
    got = collect(view).sections[D.ID].payload["curve"]
    assert got["x"].endswith("higher is more reliable") and got["percent"]
    assert "Arrow to the side" in got["caption"] and "Bars" not in got["caption"]
    assert D.png(collect(view)).startswith(b"\x89PNG")


# ── no model writes it ───────────────────────────────────────────────────────


def test_no_model_writes_the_chapter(tmp_path):
    ev = collect(ALL["curve"])
    provider = FakeProvider([_draft("executive_summary", "A summary.")])
    kw = dict(
        project_name="P", project_dir=tmp_path, evidence=ev, figure_pngs={D.FIGURE_ID: D.png(ev)},
        profile=_PROFILE, provider=provider,
    )  # fmt: skip
    job = report_job.prepare_report_job(**kw)
    assert D.ID not in job.section_ids
    before = chapter(job.document).model_dump()
    saved = report_job.run_report_job(job)
    assert chapter(saved).model_dump() == before
    with pytest.raises(KeyError):
        report_job.prepare_report_job(**{**kw, "sections": [D.ID]})


# ── the routes ───────────────────────────────────────────────────────────────


def test_a_report_of_a_project_with_a_design_has_the_chapter_and_its_picture(
    client, designed, monkeypatch
):
    from routers import reports

    asked = []

    def current(proj, most_inputs):
        asked.append(most_inputs)
        return ALL["curve"]

    monkeypatch.setattr(reports, "stored_design", current)
    r = client.post(f"/api/projects/{designed[0]}/reports", json={"mode": "evidence_only"})  # fmt: skip
    assert r.status_code == 200, r.text
    got = r.json()
    assert set(asked) == {D.MOST_INPUTS}
    assert D.ID in [s["section_id"] for s in got["document"]["sections"]]
    png = client.get(f"/api/projects/{designed[0]}/reports/{got['report_id']}/figures/{D.FIGURE_ID}")  # fmt: skip
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG")


def test_a_stored_design_that_is_not_known_to_be_current_is_not_established(
    client, designed, monkeypatch
):
    monkeypatch.setattr(input_values, "of", lambda n: 1 / 0)
    r = client.post(f"/api/projects/{designed[0]}/reports", json={"mode": "evidence_only"})  # fmt: skip
    assert r.status_code == 200, r.text
    sec = next(s for s in r.json()["document"]["sections"] if s["section_id"] == D.ID)
    assert (sec["status"], sec["note"]) == ("not_established", W.STATE_WORDS[S.UNKNOWN].rstrip("."))  # fmt: skip


@pytest.mark.parametrize("ends", [True, False])
def test_the_design_is_read_again_after_a_change_in_flight(client, designed, ctx_of, monkeypatch, ends):  # fmt: skip
    """A write of a moment is no reason in a report, and one that does not end is "busy"."""
    from routers import reports
    from services import network_read, study_chain

    name = designed[0]
    ctx, held, go = ctx_of(name), threading.Event(), threading.Event()

    def write():
        with ctx.mutation_lock:
            held.set()
            go.wait(20)

    def read(proj, most_inputs):
        busy = study_chain._quiet(ctx) is None
        if busy and ends:
            go.set()
        return ALL["unknown" if busy else "curve"]

    monkeypatch.setattr(reports, "stored_design", read)
    monkeypatch.setattr(network_read, "WAIT_S", 20 if ends else 0.05)
    project = SimpleNamespace(name=name, registry_key=ctx.registry_key)
    monkeypatch.setattr(study_chain, "_resident", lambda *a: ctx)
    writer = threading.Thread(target=write)
    writer.start()
    try:
        assert held.wait(20)
        if ends:
            assert reports._design_source(project) == ALL["curve"]
        else:
            with pytest.raises(network_read.NetworkBusy):
                reports._design_source(project)
    finally:
        go.set()
        writer.join()


def test_a_write_that_holds_only_its_epoch_is_waited_for_too(designed, ctx_of, monkeypatch):  # fmt: skip
    from routers import reports
    from services import network_read, study_chain

    ctx = ctx_of(designed[0])
    monkeypatch.setattr(reports, "stored_design", lambda *a, **k: ALL["unknown"])
    monkeypatch.setattr(network_read, "WAIT_S", 0.05)
    monkeypatch.setattr(study_chain, "_resident", lambda *a: ctx)
    project = SimpleNamespace(name=designed[0], registry_key=ctx.registry_key)
    ctx.write_epoch.begin()
    try:
        with pytest.raises(network_read.NetworkBusy):
            reports._design_source(project)
    finally:
        ctx.write_epoch.end()
    assert reports._design_source(project) == ALL["unknown"]


def test_a_project_without_a_design_has_no_chapter(client, api_project):
    r = client.post(f"/api/projects/{api_project('bare')}/reports", json={"mode": "evidence_only"})  # fmt: skip
    assert r.status_code == 200, r.text
    assert D.ID not in [s["section_id"] for s in r.json()["document"]["sections"]]


def test_the_title_is_the_same_everywhere():
    assert D.TITLE == E.SECTION_TITLES[D.ID] == docx_writer.SECTION_TITLES[D.ID]
    assert D.ID in assemble.CODE_ONLY
    # The page offers no "Regenerate" where the backend would refuse it.
    card = P.EXAMPLES.parents[2] / "reports" / "SectionCard.tsx"
    listed = ", ".join(f"'{x}'" for x in assemble.CODE_ONLY)
    assert f"CODE_ONLY: readonly string[] = [{listed}]" in card.read_text(encoding="utf-8")  # fmt: skip
