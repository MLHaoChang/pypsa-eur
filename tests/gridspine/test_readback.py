"""PowerFactory read-back against a HANDOFF BUNDLE (increment 6, spec stage 6).

The engineer imports a bundle's .raw into PowerFactory, runs the load flow,
exports the bus and branch CSVs the fixture runbook specifies, and uploads
them in the study view. Read-back joins them onto the bundle's OWN load-flow
results (`lf_bus.csv`, `lf_branch_flow.csv` — written when the bundle was
made, so nothing is re-solved and the comparison is against exactly what was
handed over) and applies the phase-1 gate per element: |Vm| within 1 %, angle
within 0.5°, P within 1 % (floored at 1 MW), Q within 5 Mvar.

Everything here is pandas on CSVs — the engine cage keeps `readback/` free of
pandapower — so the fixtures are written by hand rather than solved.
"""
import json

import pandas as pd
import pytest

from gridspine.drivers import readback as rb
from gridspine.drivers.status import stage_status
from gridspine.readback.pf_compare import BUS_VALUES, check_pf_rows, listed, quoted
from gridspine.readback.results import (
    READBACK_JSON,
    load_bundle_lf,
    read_back,
    readback_figure,
    readback_summary,
)
from gridspine.schema.contracts import ContractError

HOUR = 19


def make_bundle(run_dir, hour=HOUR, converged=True):
    b = run_dir / f"bundle_h{hour}"
    b.mkdir(parents=True)
    pd.DataFrame({"vm_pu": [1.030, 0.985, 1.010], "va_degree": [0.0, -5.2, 3.1]},
                 index=pd.Index(["BUS_01", "BUS_02", "BUS_03"], name="bus")).to_csv(b / "lf_bus.csv", index_label="bus")
    pd.DataFrame({
        "from_bus": ["BUS_01", "BUS_02"], "to_bus": ["BUS_02", "BUS_03"], "ckt": ["1", "1"],
        "p_from_mw": [120.0, -40.0], "q_from_mvar": [10.0, -3.0], "loading_percent": [40.0, 15.0],
    }).to_csv(b / "lf_branch_flow.csv", index=False)
    (b / "manifest.json").write_text(json.dumps({"case": "case39", "hour": hour, "converged": converged, "files": []}))
    return b


def pf_bus(path, bus02_vm=0.9846):
    path.write_text(f"bus_name,vm_pu,va_degree\nBUS_01,1.0305,0.01\nBUS_02,{bus02_vm},-5.15\nBUS_03,1.0098,3.3\n")
    return path


def pf_branches(path, p2=-40.2):
    path.write_text(
        "from_bus,to_bus,ckt,p_from_mw,q_from_mvar,loading_percent\n"
        f"BUS_01,BUS_02,1,120.5,11.0,40.2\nBUS_02,BUS_03,1,{p2},-2.0,15.1\n"
    )
    return path


@pytest.fixture
def run_dir(tmp_path):
    make_bundle(tmp_path / "run")
    return tmp_path / "run"


# --------------------------------------------------------------------------
# the bundle's own load flow is the reference
# --------------------------------------------------------------------------

def test_the_bundle_load_flow_loads_with_the_shapes_pf_compare_expects(run_dir):
    lf = load_bundle_lf(run_dir / "bundle_h19")
    assert lf.converged and list(lf.bus.index) == ["BUS_01", "BUS_02", "BUS_03"]
    assert list(lf.branch_flow.columns) == ["from_bus", "to_bus", "ckt", "p_from_mw", "q_from_mvar", "loading_percent"]
    assert lf.hour == HOUR


def test_a_bundle_without_its_load_flow_files_is_refused(tmp_path):
    b = tmp_path / "bundle_h7"
    b.mkdir()
    (b / "manifest.json").write_text(json.dumps({"hour": 7, "converged": True}))
    with pytest.raises(ContractError, match="lf_bus.csv"):
        load_bundle_lf(b)


# --------------------------------------------------------------------------
# read_back: summary, files, the gate
# --------------------------------------------------------------------------

def test_read_back_writes_the_summary_the_uploads_and_the_per_element_tables(run_dir, tmp_path):
    b = run_dir / "bundle_h19"
    summary = read_back(b, pf_bus(tmp_path / "bus.csv"), pf_branches(tmp_path / "br.csv"))
    assert summary["hour"] == HOUR and summary["pass"] is True
    assert summary["bus"]["n"] == 3 and summary["bus"]["n_ok"] == 3
    assert summary["branches"]["n"] == 2 and summary["branches"]["n_ok"] == 2
    assert summary["bus"]["max_vm_rel_err"] == pytest.approx(0.0005 / 1.0305, rel=1e-3)
    assert summary["sources"]["bus_csv"]["sha256"] and summary["sources"]["branch_csv"]["sha256"]
    for name in ("pf_bus.csv", "pf_branches.csv", "readback_bus.csv", "readback_branches.csv", READBACK_JSON):
        assert (b / name).is_file(), name
    assert (b / "pf_bus.csv").read_bytes() == (tmp_path / "bus.csv").read_bytes()     # byte-for-byte, like a resume
    assert readback_summary(b) == summary


def test_one_bus_outside_the_gate_fails_the_read_back_and_names_it(run_dir, tmp_path):
    b = run_dir / "bundle_h19"
    summary = read_back(b, pf_bus(tmp_path / "bus.csv", bus02_vm=1.100))
    assert summary["pass"] is False
    assert summary["bus"]["n_ok"] == 2 and summary["bus"]["worst"] == "BUS_02"
    assert summary["branches"] is None                  # no branch export: not judged, not assumed


def test_a_branch_outside_the_gate_fails_even_when_every_bus_passes(run_dir, tmp_path):
    b = run_dir / "bundle_h19"
    summary = read_back(b, pf_bus(tmp_path / "bus.csv"), pf_branches(tmp_path / "br.csv", p2=-60.0))
    assert summary["bus"]["pass"] is True and summary["branches"]["pass"] is False
    assert summary["pass"] is False
    assert summary["branches"]["worst"] == ["BUS_02", "BUS_03", "1"]


def test_a_non_converged_bundle_is_refused_before_anything_is_written(tmp_path):
    b = make_bundle(tmp_path / "run", converged=False)
    with pytest.raises(ContractError, match="not converged"):
        read_back(b, pf_bus(tmp_path / "bus.csv"))
    assert not (b / READBACK_JSON).exists()


def test_a_bad_export_is_refused_and_an_earlier_read_back_survives(run_dir, tmp_path):
    b = run_dir / "bundle_h19"
    first = read_back(b, pf_bus(tmp_path / "bus.csv"))
    bad = tmp_path / "bad.csv"
    bad.write_text("bus_name,vm_pu,va_degree\nBUS_01,1.03,0.0\n")           # two buses missing
    with pytest.raises(ContractError, match="bus set"):
        read_back(b, bad)
    assert readback_summary(b) == first


# --------------------------------------------------------------------------
# an imperfect export: a refusal that names the file, the row and the column
# --------------------------------------------------------------------------

BUS_HEADER = "bus_name,vm_pu,va_degree\n"
GOOD_BUS = BUS_HEADER + "BUS_01,1.0305,0.01\nBUS_02,0.9846,-5.15\nBUS_03,1.0098,3.3\n"
BRANCH_HEADER = "from_bus,to_bus,ckt,p_from_mw,q_from_mvar,loading_percent\n"
GOOD_BRANCH = BRANCH_HEADER + "BUS_01,BUS_02,1,120.5,11.0,40.2\nBUS_02,BUS_03,1,-40.2,-2.0,15.1\n"


@pytest.mark.parametrize("content, words", [
    (GOOD_BUS.replace("0.9846", "----"), ("vm_pu", "BUS_02", "“----” is not a finite number")),
    (GOOD_BUS.replace("-5.15", "n.c."), ("va_degree", "BUS_02", "“n.c.” is not a finite number")),
    (GOOD_BUS.replace("0.9846", "inf"), ("vm_pu", "BUS_02", "finite")),
    (GOOD_BUS.replace("1.0098", ""), ("vm_pu", "BUS_03", "blank")),
    (GOOD_BUS.replace("3.3", ""), ("va_degree", "BUS_03", "blank")),
    (GOOD_BUS.replace("0.9846", "0"), ("vm_pu", "BUS_02", "0")),
    (GOOD_BUS.replace("0.9846", "-1e-320"), ("vm_pu", "BUS_02", "de-energised")),
    (GOOD_BUS + "BUS_02,0.9846,-5.15\n", ("BUS_02", "more than once")),
    (GOOD_BUS.replace("BUS_02,", ","), ("bus_name", "row 2", "blank")),
    ("", ("empty",)),
    (GOOD_BUS + "BUS_04,1.0,0.0,9\n", ("could not be read as a CSV", "same columns as the header")),
    (GOOD_BUS.encode("utf-16"), ("UTF-8",)),
    (GOOD_BUS.replace("BUS_02", "B\u00dcS").encode("latin-1"), ("UTF-8",)),
], ids=["dashes", "text", "inf", "blank-vm", "blank-va", "zero-vm", "near-zero-vm", "duplicate", "blank-name", "empty", "ragged",
        "utf-16", "latin-1"])
def test_an_imperfect_bus_export_is_refused_by_file_bus_and_column(run_dir, tmp_path, content, words):
    b = run_dir / "bundle_h19"
    first = read_back(b, pf_bus(tmp_path / "bus.csv"))
    bad = tmp_path / "from_pf.csv"
    bad.write_bytes(content if isinstance(content, bytes) else content.encode())
    with pytest.raises(ContractError) as exc:
        read_back(b, bad)
    for word in ("from_pf.csv", *words):
        assert word in str(exc.value)
    assert readback_summary(b) == first                  # and the earlier read-back survives


@pytest.mark.parametrize("content, words", [
    (GOOD_BRANCH.replace("-40.2", "----"), ("p_from_mw", "BUS_02", "BUS_03", "“----” is not a finite number")),
    (GOOD_BRANCH.replace("-2.0", ""), ("q_from_mvar", "BUS_02", "BUS_03", "blank")),
    (GOOD_BRANCH.replace("120.5", "-inf"), ("p_from_mw", "BUS_01", "BUS_02", "finite")),
    ("", ("empty",)),
    (GOOD_BRANCH.encode("utf-16"), ("UTF-8",)),
], ids=["dashes", "blank", "inf", "empty", "utf-16"])
def test_an_imperfect_branch_export_is_refused_by_file_branch_and_column(run_dir, tmp_path, content, words):
    bad = tmp_path / "br_pf.csv"
    bad.write_bytes(content if isinstance(content, bytes) else content.encode())
    with pytest.raises(ContractError) as exc:
        read_back(run_dir / "bundle_h19", pf_bus(tmp_path / "bus.csv"), bad)
    for word in ("br_pf.csv", *words):
        assert word in str(exc.value)
    assert not (run_dir / "bundle_h19" / READBACK_JSON).exists()


@pytest.mark.parametrize("bus, branch", [
    ("\ufeff" + GOOD_BUS, "\ufeff" + GOOD_BRANCH),
    (GOOD_BUS.replace("\n", "\r\n"), GOOD_BRANCH.replace("\n", "\r\n")),
    (GOOD_BUS + "\n\n", GOOD_BRANCH + "\n"),
    (GOOD_BUS.replace(",0.9846", ", 0.9846"), GOOD_BRANCH),
    (GOOD_BUS, GOOD_BRANCH.replace("15.1", "")),           # loading_percent is carried, never judged
    (GOOD_BUS, GOOD_BRANCH.replace("15.1", "----")),
], ids=["bom", "crlf", "blank-line", "space", "blank-loading", "dashed-loading"])
def test_exports_that_were_accepted_before_still_are(run_dir, tmp_path, bus, branch):
    (tmp_path / "b.csv").write_bytes(bus.encode())
    (tmp_path / "br.csv").write_bytes(branch.encode())
    summary = read_back(run_dir / "bundle_h19", tmp_path / "b.csv", tmp_path / "br.csv")
    assert summary["pass"] is True and summary["bus"]["n_ok"] == 3 and summary["branches"]["n_ok"] == 2


def test_the_worst_bus_is_the_one_that_cannot_be_judged(run_dir, tmp_path):
    """A bus the bundle's own load flow left blank (de-energised) fails; it was
    counted as failed but `worst` named the first bus of the file."""
    b = run_dir / "bundle_h19"
    lf = pd.read_csv(b / "lf_bus.csv")
    lf.loc[lf["bus"] == "BUS_03", "vm_pu"] = float("nan")
    lf.to_csv(b / "lf_bus.csv", index=False)
    summary = read_back(b, pf_bus(tmp_path / "bus.csv"))
    assert summary["pass"] is False and summary["bus"]["n_ok"] == 2
    assert summary["bus"]["worst"] == "BUS_03"


def test_the_worst_branch_is_the_one_that_cannot_be_judged(run_dir, tmp_path):
    b = run_dir / "bundle_h19"
    flow = pd.read_csv(b / "lf_branch_flow.csv", dtype={"ckt": str})
    flow.loc[flow["from_bus"] == "BUS_02", "p_from_mw"] = float("nan")
    flow.to_csv(b / "lf_branch_flow.csv", index=False)
    summary = read_back(b, pf_bus(tmp_path / "bus.csv"), pf_branches(tmp_path / "br.csv"))
    assert summary["pass"] is False and summary["branches"]["n_ok"] == 1
    assert summary["branches"]["worst"] == ["BUS_02", "BUS_03", "1"]


DGS_NAMES = """pp_table,pp_index,pp_name,dgs_class,dgs_name,from_bus,to_bus,ckt
bus,0,BUS_01,ElmTerm,T 1,,,
bus,1,BUS_02,ElmTerm,T 2,,,
bus,2,BUS_03,ElmTerm,T 3,,,
line,0,L1,ElmLne,L 1,BUS_01,BUS_02,1
line,1,L2,ElmLne,L 2,BUS_02,BUS_03,1
"""
#: Each compared column: its file, and the good cell of the second data row.
COMPARED = {"vm_pu": ("bus", "0.9846"), "va_degree": ("bus", "-5.15"),
            "p_from_mw": ("branch", "-40.2"), "q_from_mvar": ("branch", "-2.0")}
#: The smallest text pandas reads as more than 1e9 (it rounds a last digit of 1 down).
ABOVE = "1000000000.0000002"
BAD_CELLS = {
    "integer-25-digits": ("1234567890123456789012345", "beyond ±1e+09"), "integer-400-digits": ("9" * 400, "not a finite number"),
    "minus-20-digits": ("-12345678901234567890", "beyond ±1e+09"), "largest-float": ("1.7976931348623157e308", "beyond ±1e+09"),
    "just-above": (ABOVE, "beyond ±1e+09"), "just-below": (f"-{ABOVE}", "beyond ±1e+09"),
    "inf": ("inf", "not a finite number"), "minus-inf": ("-inf", "not a finite number"), "nan": ("nan", "blank"),
    "empty": ("", "blank"), "text": ("abc", "“abc” is not a finite number"), "underscore": ("1_0", "not a finite number"),
    "long-text": ("x" * 5000, "“" + "x" * 60 + "…” is not a finite number"),
}


@pytest.fixture(params=["plain", "dgs"])
def bundle(request, run_dir, tmp_path):
    """``(bundle, bus text, branch text, second bus as the file names it)``
    with a good read-back recorded, for both kinds of bundle."""
    b = run_dir / "bundle_h19"
    bus, branch, second = GOOD_BUS, GOOD_BRANCH, "BUS_02"
    if request.param == "dgs":
        (b / "dgs_names.csv").write_text(DGS_NAMES)
        bus, second = GOOD_BUS.replace("BUS_0", "T "), "T 2"
        branch = ("branch_name,p_from_mw,q_from_mvar,loading_percent\nL 1,120.5,11.0,40.2\nL 2,-40.2,-2.0,15.1\n")
    (tmp_path / "good_b.csv").write_text(bus)
    (tmp_path / "good_br.csv").write_text(branch)
    assert read_back(b, tmp_path / "good_b.csv", tmp_path / "good_br.csv")["pass"] is True
    return b, bus, branch, second


def refusal(bundle, tmp_path, bus, branch):
    """The refusal's text; nothing in the bundle may have changed."""
    before = {p.name: p.read_bytes() for p in bundle.iterdir()}
    (tmp_path / "bus_pf.csv").write_text(bus)
    (tmp_path / "br_pf.csv").write_text(branch)
    with pytest.raises(ContractError) as exc:
        read_back(bundle, tmp_path / "bus_pf.csv", tmp_path / "br_pf.csv")
    assert {p.name: p.read_bytes() for p in bundle.iterdir()} == before
    return str(exc.value)


def with_cell(text, col, cell, every=False):
    """``text`` with ``cell`` in ``col`` of its second data row, or of all."""
    head, *rows = [line.split(",") for line in text.splitlines()]
    for row in rows if every else rows[1:2]:
        row[head.index(col)] = cell
    return "\n".join(map(",".join, [head, *rows])) + "\n"


@pytest.mark.parametrize("every", [False, True], ids=["one-cell", "whole-column"])
@pytest.mark.parametrize("fault", BAD_CELLS)
@pytest.mark.parametrize("col", COMPARED)
def test_a_bad_cell_in_any_compared_column_is_refused_before_a_write(bundle, tmp_path, col, fault, every):
    b, bus, branch, second = bundle
    cell, words = BAD_CELLS[fault]
    on_bus = COMPARED[col][0] == "bus"
    given = with_cell(bus if on_bus else branch, col, cell, every)
    said = refusal(b, tmp_path, given if on_bus else bus, branch if on_bus else given)
    assert said.startswith(f"{'bus_pf.csv' if on_bus else 'br_pf.csv'}: {col} at ") and words in said
    assert f"(data row {1 if every else 2})" in said and len(said) < 250
    if not every:  # the element as the file names it
        assert (second if on_bus else ", ".join(branch.splitlines()[2].split(",")[:-3])) in said


@pytest.mark.parametrize("cell", ["1e-320", "-1e-320", "0"])
def test_only_a_voltage_is_refused_near_zero(bundle, tmp_path, cell):
    b, bus, branch, second = bundle
    said = refusal(b, tmp_path, with_cell(bus, "vm_pu", cell), branch)
    assert said.startswith("bus_pf.csv: vm_pu at " + second) and "de-energised" in said
    (tmp_path / "b.csv").write_text(with_cell(bus, "va_degree", cell))
    (tmp_path / "br.csv").write_text(with_cell(with_cell(branch, "p_from_mw", cell), "q_from_mvar", cell))
    json.dumps(read_back(b, tmp_path / "b.csv", tmp_path / "br.csv"), allow_nan=False)


@pytest.mark.parametrize("huge", ["1e9", "-1e9", "1000000000"])
def test_the_largest_numbers_still_give_finite_errors(bundle, tmp_path, huge):
    """What is stored and sent must be a number JSON can carry."""
    b, bus, branch, _ = bundle
    (tmp_path / "b.csv").write_text(with_cell(with_cell(bus, "vm_pu", huge), "va_degree", huge))
    (tmp_path / "br.csv").write_text(with_cell(with_cell(branch, "p_from_mw", huge), "q_from_mvar", huge))
    summary = read_back(b, tmp_path / "b.csv", tmp_path / "br.csv")
    assert summary["pass"] is False
    json.dumps(summary, allow_nan=False)


@pytest.mark.parametrize("cell", ["1234567890123456789012345", "9" * 400, "1e308", "1e-320", "-1", "inf", "nan", "", "abc"])
def test_a_loading_is_carried_whatever_it_says_and_never_judged(bundle, tmp_path, cell):
    b, bus, branch, _ = bundle
    (tmp_path / "b.csv").write_text(bus)
    (tmp_path / "br.csv").write_text(with_cell(branch, "loading_percent", cell))
    summary = read_back(b, tmp_path / "b.csv", tmp_path / "br.csv")
    assert summary["pass"] is True
    json.dumps([summary, readback_figure(b, "branch_p"), readback_figure(b, "branch_q")], allow_nan=False)


@pytest.mark.parametrize("side", ["bus", "branch"])
def test_an_export_with_only_its_header_is_refused_before_a_write(bundle, tmp_path, side):
    b, bus, branch, _ = bundle
    header = (bus if side == "bus" else branch).splitlines()[0] + "\n"
    said = refusal(b, tmp_path, header if side == "bus" else bus, branch if side == "bus" else header)
    assert said == f"{'bus' if side == 'bus' else 'br'}_pf.csv has no rows: nothing was compared"


def test_the_branch_file_stays_optional(bundle, tmp_path):
    b, bus, _, _ = bundle
    (tmp_path / "b.csv").write_text(bus)
    summary = read_back(b, tmp_path / "b.csv")
    assert summary["branches"] is None and summary["bus"]["pass"] is True


def test_a_refusal_names_a_few_long_names_only(bundle, tmp_path):
    b, bus, branch, _ = bundle
    extra = "".join(f"{'n' * 5000}{i},1.0,0.0\n" for i in range(9))
    unknown = refusal(b, tmp_path, bus + extra, branch)
    twice = refusal(b, tmp_path, bus + extra + extra, branch)
    for said in (unknown, twice):
        assert said.count("n" * 60 + "…") == 5 and " and 4 more" in said and len(said) < 600
    assert "'" not in unknown + twice


def test_a_branch_refusal_writes_the_branch_in_words(run_dir, tmp_path):
    b = run_dir / "bundle_h19"
    said = refusal(b, tmp_path, GOOD_BUS, GOOD_BRANCH.replace("BUS_02,BUS_03", "BUS_02,BUS_01"))
    assert "only-pandapower=[BUS_02→BUS_03 (1)] only-powerfactory=[BUS_02→BUS_01 (1)]" in said


def test_a_figure_of_a_read_back_stored_with_a_blank_is_refused_by_name(run_dir, tmp_path):
    """Read-backs recorded before blanks were refused are still on disk."""
    b = run_dir / "bundle_h19"
    read_back(b, pf_bus(tmp_path / "bus.csv"))
    cmp = pd.read_csv(b / "readback_bus.csv")
    cmp.loc[cmp["bus"] == "BUS_02", ["vm_pu_pf", "vm_rel_err"]] = float("nan")
    cmp.to_csv(b / "readback_bus.csv", index=False)
    with pytest.raises(ContractError) as exc:
        readback_figure(b, "vm")
    assert "BUS_02" in str(exc.value) and "vm_pu" in str(exc.value) and "hour 19" in str(exc.value)
    assert readback_figure(b, "va")["available"] is True   # the angles are complete


# --------------------------------------------------------------------------
# figures: the comparison as data
# --------------------------------------------------------------------------

def test_figures_carry_both_sides_per_element_and_name_the_tolerance(run_dir, tmp_path):
    b = run_dir / "bundle_h19"
    read_back(b, pf_bus(tmp_path / "bus.csv"), pf_branches(tmp_path / "br.csv"))
    vm = readback_figure(b, "vm")
    assert vm["available"] and vm["hour"] == HOUR and vm["tolerance"] == {"vm_rel_err": 0.01}
    row = next(r for r in vm["rows"] if r["element"] == "BUS_02")
    assert row["pandapower"] == 0.985 and row["powerfactory"] == 0.9846 and row["ok"] is True
    p = readback_figure(b, "branch_p")
    assert [r["element"] for r in p["rows"]] == ["BUS_01→BUS_02 (1)", "BUS_02→BUS_03 (1)"]
    assert set(readback_figure(b, "va")["rows"][0]) == {"element", "pandapower", "powerfactory", "err", "ok"}


def test_an_unknown_figure_is_a_contract_error_and_no_read_back_is_a_typed_answer(run_dir):
    b = run_dir / "bundle_h19"
    assert readback_figure(b, "vm") == {"available": False, "name": "vm", "hour": HOUR,
                                        "reason": "no PowerFactory results uploaded for hour 19 yet"}
    with pytest.raises(ContractError, match="vm, va, branch_p, branch_q"):
        readback_figure(b, "nope")


# --------------------------------------------------------------------------
# the driver surface the backend calls
# --------------------------------------------------------------------------

def test_the_driver_finds_the_bundle_by_hour_and_reports_per_hour(run_dir, tmp_path):
    make_bundle(run_dir, hour=7)
    summary = rb.ingest_powerfactory_results(run_dir, 19, pf_bus(tmp_path / "bus.csv"))
    assert summary["hour"] == 19
    assert set(rb.readback_status(run_dir)) == {19}            # hour 7 has no read-back yet
    assert rb.readback_status(run_dir)[19]["pass"] is True
    assert rb.result_figure(run_dir, 19, "vm")["available"] is True
    assert rb.result_figure(run_dir, 7, "vm")["available"] is False


def test_an_hour_without_a_bundle_is_refused(run_dir, tmp_path):
    with pytest.raises(ContractError, match="no handoff bundle for hour 5"):
        rb.ingest_powerfactory_results(run_dir, 5, pf_bus(tmp_path / "bus.csv"))


def test_stage_status_reports_the_read_back_per_hour(run_dir, tmp_path):
    make_bundle(run_dir, hour=7)
    assert stage_status(run_dir)["readback"] == {}
    rb.ingest_powerfactory_results(run_dir, 19, pf_bus(tmp_path / "bus.csv", bus02_vm=1.1))
    status = stage_status(run_dir)["readback"]
    assert set(status) == {"19"}
    assert status["19"]["pass"] is False and status["19"]["bus"] == {"n": 3, "n_ok": 2}
    assert status["19"]["branches"] is None


def test_a_refusal_counts_the_further_bad_rows():
    pf = pd.DataFrame({"bus_name": ["a", "b", "c"], "vm_pu": [None, 1.0, 1.0], "va_degree": 0.0})
    with pytest.raises(ContractError) as exc:
        check_pf_rows(pf, ["bus_name"], BUS_VALUES, "f.csv")
    assert "more" not in str(exc.value)
    pf.loc[1, "vm_pu"] = None
    with pytest.raises(ContractError, match=r"\(and 1 more\)"):
        check_pf_rows(pf, ["bus_name"], BUS_VALUES, "f.csv")


@pytest.mark.parametrize("side, hint", [("pf", True), ("pp", False)])
def test_only_a_missing_powerfactory_value_asks_for_a_new_upload(run_dir, tmp_path, side, hint):
    b = run_dir / "bundle_h19"
    read_back(b, pf_bus(tmp_path / "bus.csv"))
    cmp = pd.read_csv(b / "readback_bus.csv")
    cmp.loc[1, f"vm_pu_{side}"] = float("nan")
    cmp.to_csv(b / "readback_bus.csv", index=False)
    with pytest.raises(ContractError) as exc:
        readback_figure(b, "vm")
    assert ("upload the PowerFactory results again" in str(exc.value)) == hint


@pytest.mark.parametrize("col", ["bus_name", *BUS_VALUES])
def test_a_missing_bus_column_is_refused_by_name(bundle, tmp_path, col):
    b, bus, branch, _ = bundle
    said = refusal(b, tmp_path, bus.replace(col, "other"), branch)
    assert "missing required columns" in said and col in said


def test_a_quote_and_a_list_are_cut_only_past_their_limit():
    assert quoted("x" * 60) == "x" * 60 and quoted("x" * 61) == "x" * 60 + "…"
    assert listed("abcde") == "a, b, c, d, e" and listed("abcdef") == "a, b, c, d, e and 1 more"


def test_a_check_leaves_the_given_table_as_it_was():
    pf = pd.DataFrame({"bus_name": ["a"], "vm_pu": ["1.0"], "va_degree": ["0"]})
    out = check_pf_rows(pf, ["bus_name"], BUS_VALUES, "f.csv")
    assert out["vm_pu"].tolist() == [1.0] and pf["vm_pu"].tolist() == ["1.0"]
