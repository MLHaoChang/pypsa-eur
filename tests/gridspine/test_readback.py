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
from gridspine.readback.pf_compare import BUS_VALUES, check_pf_rows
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
    (GOOD_BUS.replace("0.9846", "----"), ("vm_pu", "BUS_02", "'----'")),
    (GOOD_BUS.replace("-5.15", "n.c."), ("va_degree", "BUS_02", "'n.c.'")),
    (GOOD_BUS.replace("0.9846", "inf"), ("vm_pu", "BUS_02", "finite")),
    (GOOD_BUS.replace("1.0098", ""), ("vm_pu", "BUS_03", "blank")),
    (GOOD_BUS.replace("3.3", ""), ("va_degree", "BUS_03", "blank")),
    (GOOD_BUS.replace("0.9846", "0"), ("vm_pu", "BUS_02", "0")),
    (GOOD_BUS.replace("0.9846", "-1e-320"), ("vm_pu", "BUS_02", "de-energised")),
    (GOOD_BUS + "BUS_02,0.9846,-5.15\n", ("BUS_02", "more than once")),
    (GOOD_BUS.replace("BUS_02,", ","), ("bus_name", "row 2", "blank")),
    ("", ("empty",)),
    (GOOD_BUS + "BUS_04,1.0,0.0,9\n", ("not a readable CSV",)),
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
    (GOOD_BRANCH.replace("-40.2", "----"), ("p_from_mw", "BUS_02", "BUS_03", "'----'")),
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


@pytest.mark.parametrize("huge", ["1.7976931348623157e308", "-1.7976931348623157e308"])
def test_the_largest_numbers_still_give_finite_errors(run_dir, tmp_path, huge):
    """What is stored and sent must be a number JSON can carry."""
    (tmp_path / "b.csv").write_text(GOOD_BUS.replace("0.9846", huge).replace("3.3", huge))
    (tmp_path / "br.csv").write_text(GOOD_BRANCH.replace("120.5", huge).replace("-2.0", huge))
    summary = read_back(run_dir / "bundle_h19", tmp_path / "b.csv", tmp_path / "br.csv")
    assert summary["pass"] is False
    json.dumps(summary, allow_nan=False)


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
