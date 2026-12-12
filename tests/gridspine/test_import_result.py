"""The shared import contract: report types and the importer registry."""

import ast
import dataclasses
import json
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from gridspine.ingest import import_result as ir
from gridspine.ingest.import_result import (
    Assumed,
    ImporterSpec,
    ImportFormatError,
    ImportReport,
    ImportResult,
    Suggestion,
    Unmapped,
)

ROOT = Path(__file__).resolve().parents[2]


def _report(**over):
    base = dict(
        source_format="psse",
        source_files=["case.raw", "case.dyr"],
        counts={"Buses": 3, "Lines": 2},
        unmapped=[
            Unmapped("Switched shunt 7", "no matching asset type yet"),
            Unmapped("FACTS device 2", "no matching asset type yet"),
        ],
        assumed=[
            Assumed("Line 1-2", "Thermal rating", 100.0, "RATEA was 0"),
            Assumed("Line 2-3", "Thermal rating", 80.0, "RATEA was 0"),
        ],
        warnings=["Area names missing"],
    )
    base.update(over)
    return ImportReport(**base)


def test_report_round_trips_through_a_plain_dict():
    report = _report()
    data = report.to_dict()
    assert data["unmapped"][0] == {
        "source_item": "Switched shunt 7",
        "reason": "no matching asset type yet",
    }
    assert data["assumed"][0]["parameter"] == "Thermal rating"
    assert ImportReport.from_dict(data) == report


def test_report_lists_are_copied_not_shared():
    files = ["a.raw"]
    report = _report(source_files=files)
    files.append("b.raw")
    assert report.source_files == ["a.raw"]


@pytest.mark.parametrize("bad", [-1, 1.5, True, "3"])
def test_counts_must_be_non_negative_ints(bad):
    with pytest.raises(ValueError, match="Buses"):
        _report(counts={"Buses": bad})


@pytest.mark.parametrize(
    "make",
    [
        lambda: _report(source_format=""),
        lambda: _report(counts={"": 1}),
        lambda: _report(source_files=[""]),
        lambda: _report(warnings=[""]),
        lambda: Unmapped("", "why"),
        lambda: Unmapped("Row 3", ""),
        lambda: Assumed("", "Rating", 1, "why"),
        lambda: Assumed("Line", "", 1, "why"),
        lambda: Assumed("Line", "Rating", 1, ""),
    ],
)
def test_empty_names_and_reasons_are_refused(make):
    with pytest.raises(ValueError):
        make()


def test_unmapped_and_assumed_entries_must_be_their_types():
    with pytest.raises(TypeError):
        _report(unmapped=[("Row 3", "why")])
    with pytest.raises(TypeError):
        _report(assumed=[{"asset": "x"}])


def test_import_result_carries_its_parts():
    report = _report()
    result = ImportResult(network=object(), sidecars={"costs.csv": b""}, report=report)
    assert result.report is report
    assert ImportResult(network=object(), report=report).sidecars == {}


def _suggestion(**over):
    base = dict(
        target="Line 1-2",
        parameter="Voltage",
        current=110000,
        proposed=110,
        why="Value looks like volts; other lines are in kV",
        source="other lines in the same file",
        confidence="high",
    )
    base.update(over)
    return Suggestion(**base)


def test_suggestions_round_trip_and_default_to_the_importer():
    s = _suggestion()
    assert s.by == "importer"
    report = _report(suggestions=[s, _suggestion(by="assistant", current=None)])
    assert ImportReport.from_dict(report.to_dict()) == report


@pytest.mark.parametrize(
    "over",
    [
        {"confidence": "certain"},
        {"by": "user"},
        {"source": ""},
        {"why": ""},
        {"target": ""},
        {"parameter": ""},
        {"proposed": float("nan")},
        {"current": float("inf")},
        {"proposed": object()},
    ],
)
def test_suggestion_refuses_bad_fields(over):
    with pytest.raises(ValueError):
        _suggestion(**over)


@pytest.mark.parametrize(
    "bad", [float("nan"), float("inf"), [1.0, float("-inf")], object()]
)
def test_assumed_values_must_be_json_ready_and_finite(bad):
    with pytest.raises(ValueError, match="Assumed.value"):
        Assumed("Line 1", "Rating", bad, "missing")


def test_report_dict_survives_strict_json():
    report = _report(suggestions=[_suggestion()])
    assert json.loads(json.dumps(report.to_dict(), allow_nan=False)) == report.to_dict()


def test_suggestions_must_be_suggestions():
    with pytest.raises(TypeError, match="Suggestion"):
        _report(suggestions=[{"target": "x"}])


def test_import_format_error_is_a_value_error():
    assert issubclass(ImportFormatError, ValueError)


def _spec(fid="psse", exts=(".raw", ".dyr"), package="fake_ingest", name=None):
    return ImporterSpec(
        format_id=fid,
        display_name=name or f"{fid} file",
        extensions=exts,
        help="help",
        package=package,
    )


def test_spec_normalises_extensions_to_lowercase_with_a_dot():
    assert _spec(exts=("RAW", ".Dyr")).extensions == (".raw", ".dyr")


@pytest.mark.parametrize(
    "over",
    [
        {"format_id": "PSS/E"},
        {"format_id": ""},
        {"format_id": None},
        {"display_name": ""},
        {"extensions": ()},
        {"extensions": ("",)},
        {"help": ""},
    ],
)
def test_spec_refuses_bad_fields(over):
    fields = dict(
        format_id="psse", display_name="PSS/E case", extensions=(".raw",), help="h"
    )
    fields.update(over)
    with pytest.raises(ValueError):
        ImporterSpec(**fields)


@pytest.fixture
def fake_package(tmp_path, monkeypatch):
    """A throwaway package standing in for gridspine.ingest."""
    pkg = tmp_path / "fake_ingest"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(tmp_path))
    yield pkg
    for name in [m for m in sys.modules if m.startswith("fake_ingest")]:
        del sys.modules[name]


def _write_importer(pkg, fid, body=None):
    body = body or (
        f"""
        import sys
        from gridspine.ingest.import_result import ImportReport, ImportResult

        LOADED = True

        def read_{fid}(paths, options):
            report = ImportReport(source_format={fid!r}, source_files=[p.name for p in paths])
            return ImportResult(network=dict(options), report=report, sidecars={{"metadata.json": {{}}}})
        """
    )
    (pkg / f"{fid}_import.py").write_text(textwrap.dedent(body))


def test_registry_lists_only_present_importers_without_importing_them(fake_package):
    _write_importer(fake_package, "psse")
    _write_importer(fake_package, "excel")
    declared = (
        _spec("psse"),
        _spec("plexos", (".xml", ".xlsx")),
        _spec("excel", (".XLSX",)),
    )
    found = ir.importers(declared)
    assert [s.format_id for s in found] == ["excel", "psse"]
    assert "fake_ingest.psse_import" not in sys.modules
    assert [s.format_id for s in ir.for_extension("xlsx", declared)] == ["excel"]
    assert [s.format_id for s in ir.for_extension(".RAW", declared)] == ["psse"]
    assert ir.for_extension(".csv", declared) == []
    assert ir.get("psse", declared) is declared[0]


def test_for_extension_returns_every_match(fake_package):
    _write_importer(fake_package, "plexos")
    _write_importer(fake_package, "excel")
    declared = (_spec("plexos", (".xml", ".xlsx")), _spec("excel", (".xlsx",)))
    assert [s.format_id for s in ir.for_extension(".xlsx", declared)] == [
        "excel",
        "plexos",
    ]


def test_get_names_the_available_importers(fake_package):
    _write_importer(fake_package, "psse")
    declared = (_spec("psse"), _spec("plexos"))
    with pytest.raises(ImportFormatError, match="available: psse"):
        ir.get("plexos", declared)
    with pytest.raises(ImportFormatError, match="available: none"):
        ir.get("psse", (_spec("plexos"),))


def test_duplicate_format_ids_are_refused():
    with pytest.raises(ValueError, match="psse"):
        ir.importers((_spec("psse"), _spec("psse")))


def test_read_runs_the_reader_and_checks_the_result(fake_package):
    _write_importer(fake_package, "psse")
    declared = (_spec("psse"),)
    result = ir.read("psse", ["case.raw"], {"base_mva": 100}, declared)
    assert result.report.source_files == ["case.raw"]
    assert result.network == {"base_mva": 100}
    assert ir.read("psse", ["case.raw"], declared=declared).network == {}


def test_read_refuses_a_module_without_its_reader(fake_package):
    _write_importer(fake_package, "psse", "def read_other(paths, options):\n    pass\n")
    with pytest.raises(ImportFormatError, match="read_psse"):
        ir.read("psse", ["case.raw"], declared=(_spec("psse"),))


@pytest.mark.parametrize(
    "returns, error, match",
    [
        ("None", TypeError, "not ImportResult"),
        (
            "ImportResult(network=None, report=ImportReport(source_format='plexos', source_files=[]))",
            ValueError,
            "plexos",
        ),
        (
            "ImportResult(network=None, report=ImportReport(source_format='psse', source_files=[]), sidecars={'': 1})",
            ValueError,
            "sidecar",
        ),
    ],
)
def test_read_refuses_a_broken_result(fake_package, returns, error, match):
    _write_importer(
        fake_package,
        "psse",
        "from gridspine.ingest.import_result import ImportReport, ImportResult\n"
        f"def read_psse(paths, options):\n    return {returns}\n",
    )
    with pytest.raises(error, match=match):
        ir.read("psse", ["case.raw"], declared=(_spec("psse"),))


def test_declared_importers_are_the_four_formats():
    assert [s.format_id for s in ir.DECLARED] == ["excel", "psse", "dgs", "plexos"]
    assert {s.package for s in ir.DECLARED} == {"gridspine.ingest"}
    ir.importers()  # no duplicates; present modules only


def test_declared_importer_modules_are_frozen_into_the_app():
    """
    The registry finds importers with find_spec, so PyInstaller only bundles
    the ones the spec names; a missing one would vanish from the frozen app.
    """
    spec_text = (ROOT / "pypsa-gui" / "pypsa-gui.spec").read_text(encoding="utf-8")
    assert _listed_importers(spec_text) == {s.module for s in ir.DECLARED}


def _listed_importers(spec_text):
    """
    The `gridspine.ingest.*_import` strings in the spec's hiddenimports.

    Parsed as Python, so a commented-out line does not count.
    """
    listed = set()
    for node in ast.walk(ast.parse(spec_text)):
        if isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(
                isinstance(t, ast.Name) and t.id == "hiddenimports" for t in targets
            ):
                for const in ast.walk(node.value):
                    if isinstance(const, ast.Constant) and isinstance(const.value, str):
                        if re.fullmatch(r"gridspine\.ingest\.\w+_import", const.value):
                            listed.add(const.value)
    return listed


def test_listed_importers_ignores_comments_and_other_lists():
    text = (
        'datas = ["gridspine.ingest.x_import"]\n'
        "hiddenimports = [\n"
        '    "gridspine.ingest.a_import",\n'
        '    # "gridspine.ingest.b_import",\n'
        '    "gridspine.ingest.import_result",\n'
        "]\n"
        'hiddenimports += ["gridspine.ingest.c_import"]\n'
    )
    assert _listed_importers(text) == {
        "gridspine.ingest.a_import",
        "gridspine.ingest.c_import",
    }


def test_contract_module_imports_no_engine():
    code = (
        "import sys, gridspine.ingest.import_result as ir\n"
        "ir.importers()\n"
        "bad = [m for m in ('pypsa', 'pandapower') if m in sys.modules]\n"
        "assert not bad, bad\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True, cwd=ROOT)


def test_zero_counts_are_allowed():
    assert _report(counts={"Transformers": 0}).counts == {"Transformers": 0}


def test_non_string_names_are_refused_as_values():
    with pytest.raises(ValueError):
        Unmapped(7, "why")


def test_round_trip_keeps_every_unmapped_and_assumed_item():
    data = _report().to_dict()
    assert len(data["unmapped"]) == 2 and len(data["assumed"]) == 2
    back = ImportReport.from_dict(data)
    assert len(back.unmapped) == 2 and len(back.assumed) == 2


@pytest.mark.parametrize(
    "change, match",
    [
        (lambda d: d["counts"].update(Buses=True), "Buses"),
        (lambda d: d["counts"].update(Buses=-1), "Buses"),
        (lambda d: d["assumed"][0].update(value=float("nan")), "Assumed.value"),
    ],
)
def test_from_dict_validates_like_the_constructor(change, match):
    data = _report().to_dict()
    change(data)
    with pytest.raises(ValueError, match=match):
        ImportReport.from_dict(data)


def test_get_does_not_import_the_reader(fake_package):
    _write_importer(fake_package, "psse")
    ir.get("psse", (_spec("psse"),))
    ir.for_extension(".raw", (_spec("psse"),))
    assert "fake_ingest.psse_import" not in sys.modules


def test_a_missing_reader_dependency_is_an_import_format_error(fake_package):
    _write_importer(fake_package, "psse", "import not_a_real_dependency_xyz\n")
    with pytest.raises(
        ImportFormatError, match="PSS/E case importer cannot run"
    ) as err:
        ir.read("psse", ["case.raw"], declared=(_spec("psse", name="PSS/E case"),))
    assert isinstance(err.value.__cause__, ModuleNotFoundError)


def test_a_bug_while_loading_a_reader_is_not_hidden(fake_package):
    _write_importer(fake_package, "psse", "raise RuntimeError('bug in the importer')\n")
    with pytest.raises(RuntimeError, match="bug in the importer"):
        ir.read("psse", ["case.raw"], declared=(_spec("psse"),))


@pytest.mark.parametrize(
    "name",
    [
        "a/b.json",
        "a\\b.json",
        "..",
        ".",
        "/abs.json",
        "C:x.json",
        "Network.nc",
        "NETWORK.NC",
        "network.nc.",
        "network.nc ",
        "Results_State.pkl..",
        "\x00a.json",
        "a\x1fb.json",
        "a\x7f.json",
        "a\nb.json",
        "con",
        "CON.json",
        "nul.txt",
        "Aux",
        "prn.",
        "com1.json",
        "COM9",
        "lpt1",
        "LPT9.csv",
        " x.json",
        "network.nc",
        "results_state.pkl",
        "",
        7,
    ],
)
def test_sidecar_names_are_plain_unreserved_file_names(name):
    with pytest.raises(ValueError, match="sidecar"):
        ImportResult(network=None, report=_report(), sidecars={name: {}})


@pytest.mark.parametrize("content", [{"x": float("nan")}, [float("inf")], object()])
def test_sidecar_content_is_json_ready_or_bytes(content):
    with pytest.raises(ValueError, match="sidecar"):
        ImportResult(network=None, report=_report(), sidecars={"user_ts.json": content})


def test_sidecar_bytes_and_json_are_accepted():
    result = ImportResult(
        network=None,
        report=_report(),
        sidecars={"user_ts.json": {"a": [1, 2]}, "layout.json": b"{}"},
    )
    assert set(result.sidecars) == {"user_ts.json", "layout.json"}


def test_result_needs_a_report():
    with pytest.raises(TypeError, match="ImportReport"):
        ImportResult(network=None, report={"source_format": "psse"})


def test_to_dict_revalidates_after_a_late_change():
    value = [1.0]
    report = _report(assumed=[Assumed("Line 1", "Rating", value, "missing")])
    value.append(float("nan"))
    with pytest.raises(ValueError, match="Assumed.value"):
        report.to_dict()
    report = _report()
    report.counts["Buses"] = -1
    with pytest.raises(ValueError, match="Buses"):
        report.to_dict()
    report = _report()
    report.unmapped.append(("Row 3", "why"))
    with pytest.raises(TypeError, match="Unmapped"):
        report.to_dict()


@pytest.mark.parametrize(
    "late_change, error, match",
    [
        ("result.report.counts['Buses'] = True", ValueError, "Buses"),
        ("result.sidecars['network.nc'] = b''", ValueError, "reserved"),
        ("result.report.suggestions.append(None)", TypeError, "Suggestion"),
    ],
)
def test_read_revalidates_what_the_reader_changed_late(
    fake_package, late_change, error, match
):
    _write_importer(
        fake_package,
        "psse",
        "from gridspine.ingest.import_result import ImportReport, ImportResult\n"
        "def read_psse(paths, options):\n"
        "    result = ImportResult(network=None, report=ImportReport("
        "source_format='psse', source_files=[], counts={'Buses': 1}))\n"
        f"    {late_change}\n"
        "    return result\n",
    )
    with pytest.raises(error, match=match):
        ir.read("psse", ["case.raw"], declared=(_spec("psse"),))


@pytest.mark.parametrize(
    "name", ["console.json", "com10.json", "lpt.json", "nulls.json", "a.con"]
)
def test_names_near_windows_devices_are_allowed(name):
    assert (
        name
        in ImportResult(network=None, report=_report(), sidecars={name: {}}).sidecars
    )


def test_missing_dependency_message_names_the_format_and_module(fake_package):
    _write_importer(fake_package, "psse", "import not_a_real_dependency_xyz\n")
    with pytest.raises(ImportFormatError) as err:
        ir.read("psse", ["case.raw"], declared=(_spec("psse", name="PSS/E case"),))
    assert "PSS/E case" in str(err.value)
    assert "'not_a_real_dependency_xyz'" in str(err.value)


def test_inner_spaces_in_sidecar_names_are_allowed():
    result = ImportResult(
        network=None, report=_report(), sidecars={"area map.json": {}}
    )
    assert "area map.json" in result.sidecars


def test_an_import_error_without_a_module_name_names_the_importer(fake_package):
    _write_importer(
        fake_package, "psse", "raise ImportError('broken optional backend')\n"
    )
    with pytest.raises(ImportFormatError, match="'fake_ingest.psse_import'"):
        ir.read("psse", ["case.raw"], declared=(_spec("psse"),))


# --- for_file and sniffs (DGS S3, X6) ----------------------------------------


def test_a_spec_without_a_sniff_never_claims(tmp_path):
    assert not _spec("dgs", (".xlsx",)).claims(tmp_path / "a.xlsx")


def test_a_sniff_whose_module_is_missing_never_claims(tmp_path):
    spec = ir.ImporterSpec(
        format_id="x",
        display_name="X",
        extensions=(".xlsx",),
        help="h",
        sniff="no_such_module_anywhere:check",
    )
    assert not spec.claims(tmp_path / "a.xlsx")
    spec = ir.ImporterSpec(
        format_id="x",
        display_name="X",
        extensions=(".xlsx",),
        help="h",
        sniff="gridspine.ingest.import_result:no_such_function",
    )
    assert not spec.claims(tmp_path / "a.xlsx")


def test_for_file_names_what_this_build_reads(tmp_path, fake_package):
    (fake_package / "psse_import.py").write_text("def read_psse(p, o): pass\n")
    with pytest.raises(
        ImportFormatError,
        match=r"noext: no importer reads files without an extension; this build reads .dyr, .raw",
    ):
        ir.for_file(tmp_path / "noext", (_spec("psse"),))
    with pytest.raises(
        ImportFormatError,
        match=r"a.raw: no importer reads .raw; this build reads nothing",
    ):
        ir.for_file(tmp_path / "a.raw", ())


def test_for_file_falls_back_to_the_one_marked_fallback(tmp_path, fake_package):
    for fid in ("aa", "bb", "cc"):
        (fake_package / f"{fid}_import.py").write_text(
            f"def read_{fid}(p, o): pass\ndef sniff(p): return {fid == 'bb'}\n"
        )

    def spec(fid, fallback=False):
        return ir.ImporterSpec(
            format_id=fid,
            display_name=f"{fid.upper()} file",
            extensions=(".xlsx",),
            help="h",
            package="fake_ingest",
            sniff=f"fake_ingest.{fid}_import:sniff",
            fallback=fallback,
        )

    w = tmp_path / "w.xlsx"
    # a claim wins over the fallback
    assert ir.for_file(w, [spec("aa", True), spec("bb")]).format_id == "bb"
    # no claim: the one importer marked fallback, with or without a sniff
    assert ir.for_file(w, [spec("aa"), spec("cc", True)]).format_id == "cc"
    no_sniff = dataclasses.replace(spec("cc", True), sniff="")
    assert ir.for_file(w, [spec("aa"), no_sniff]).format_id == "cc"
    # no claim and no single fallback: refused naming every candidate
    for specs in ([spec("aa"), spec("cc")], [spec("aa", True), spec("cc", True)]):
        with pytest.raises(ImportFormatError) as e:
            ir.for_file(w, specs)
        assert "importers recognise: AA file, CC file" in str(e.value)


def test_an_ambiguous_file_names_only_the_importers_that_claim_it(
    tmp_path, fake_package
):
    for fid, claims in (("aa", True), ("bb", True), ("cc", False)):
        (fake_package / f"{fid}_import.py").write_text(
            f"def read_{fid}(p, o): pass\ndef sniff(p): return {claims}\n"
        )
    specs = [
        ir.ImporterSpec(
            format_id=fid,
            display_name=f"{fid.upper()} file",
            extensions=(".xlsx",),
            help="h",
            package="fake_ingest",
            sniff=f"fake_ingest.{fid}_import:sniff",
        )
        for fid in ("aa", "bb", "cc")
    ]
    with pytest.raises(ImportFormatError) as e:
        ir.for_file(tmp_path / "w.xlsx", specs)
    assert "more than one format (AA file, BB file)" in str(e.value)


# -- project-io 05: a suggestion's change, and applying accepted ones


def _gen_change(name="G1", **attrs):
    return {
        "component": "Generator",
        "name": name,
        "attrs": attrs or {"p_min_pu": 0.4, "committable": True},
    }


def _applicable(**over):
    base = dict(
        target="G1",
        parameter="minimum stable level",
        current=0.0,
        proposed=0.4,
        why="Min Stable Factor 40 %",
        source="PLEXOS Min Stable Factor",
        confidence="high",
        change=_gen_change(),
        resolves=["Generator 'G1' (Min Stable Factor)"],
    )
    base.update(over)
    return Suggestion(**base)


def _g2(**attrs):
    """A second applicable suggestion, on G2, resolving nothing."""
    return _applicable(
        target="G2", change=_gen_change("G2", **(attrs or {"p_nom": 60.0})), resolves=[]
    )


def _result(*suggestions, **network):
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add("Generator", "G1", bus="b", p_nom=100, **network)
    n.add("Generator", "G2", bus="b", p_nom=50)
    report = _report(
        unmapped=[
            Unmapped("Generator 'G1' (Min Stable Factor)", "needs unit commitment"),
            Unmapped("Switched shunt 7", "no matching asset type yet"),
        ],
        suggestions=list(suggestions),
    )
    return ImportResult(network=n, report=report)


def _frames(n):
    return {
        "static": n.generators.copy(),
        "dynamic": {k: v.copy() for k, v in n.generators_t.items()},
    }


def _same_frames(a, b):
    assert a["static"].equals(b["static"])
    assert a["dynamic"].keys() == b["dynamic"].keys()
    for k in a["dynamic"]:
        assert a["dynamic"][k].equals(b["dynamic"][k])


def test_suggestion_id_is_pinned():
    # A literal, not the code's own hash: a change to the id's recipe shows here.
    assert _applicable().id == "a9f21b20f48391f8"
    assert _suggestion().id == "f1abd79f8c547aaa"


def test_suggestion_id_covers_every_field_and_survives_a_round_trip():
    base = _applicable()
    for over in (
        dict(target="G2"),
        dict(parameter="other"),
        dict(current=0.1),
        dict(proposed=0.5),
        dict(why="other"),
        dict(source="other"),
        dict(confidence="low"),
        dict(by="assistant"),
        dict(change=_gen_change(p_min_pu=0.5, committable=True)),
        dict(change=_gen_change("G2")),
        dict(change=None),
        dict(resolves=[]),
    ):
        assert _applicable(**over).id != base.id, over
    report = ImportReport.from_dict(_report(suggestions=[base]).to_dict())
    assert report.suggestions[0].id == base.id


def test_the_same_suggestion_twice_is_refused():
    with pytest.raises(ValueError, match="twice"):
        _report(suggestions=[_applicable(), _applicable()])


def test_old_reports_without_change_or_applied_still_load():
    data = _report(suggestions=[_suggestion()]).to_dict()
    del data["applied"]
    for s in data["suggestions"]:
        del s["change"], s["resolves"]
    report = ImportReport.from_dict(data)
    assert report.applied == [] and report.suggestions[0].change is None


@pytest.mark.parametrize(
    "change",
    [
        {"component": "Generator", "name": "G1"},
        {"component": "Generator", "name": "G1", "attrs": {}, "extra": 1},
        {"component": "", "name": "G1", "attrs": {"p_min_pu": 0.4}},
        {"component": "Generator", "name": "", "attrs": {"p_min_pu": 0.4}},
        {"component": "Generator", "name": "G1", "attrs": {}},
        {"component": "Generator", "name": "G1", "attrs": {"": 1}},
        {"component": "Generator", "name": "G1", "attrs": {"p_min_pu": None}},
        {"component": "Generator", "name": "G1", "attrs": {"p_min_pu": [0.4]}},
        {"component": "Generator", "name": "G1", "attrs": {"p_min_pu": float("nan")}},
        {"component": "Generator", "name": "G1", "attrs": {"p_min_pu": float("inf")}},
        "Generator G1",
    ],
)
def test_suggestion_refuses_a_bad_change(change):
    with pytest.raises(ValueError, match="Suggestion.change"):
        _applicable(change=change)


def test_suggestion_refuses_an_empty_resolves_entry():
    with pytest.raises(ValueError, match="resolves"):
        _applicable(resolves=[""])


def test_apply_sets_the_values_and_keeps_what_it_replaced():
    s, advice = _applicable(), _applicable(target="G2", change=None, resolves=[])
    result = _result(s, advice)
    ir.apply_suggestions(result, [s.id])
    g = result.network.generators.loc["G1"]
    assert g["p_min_pu"] == 0.4 and bool(g["committable"]) is True
    assert result.network.generators.loc["G2", "p_min_pu"] == 0.0
    (done,) = result.report.applied
    assert done.suggestion == s
    assert done.before == {"p_min_pu": 0.0, "committable": False}
    assert type(done.before["committable"]) is bool
    # The row it resolved leaves "unmapped" but stays disclosed in the applied entry.
    assert done.resolved_unmapped == [
        Unmapped("Generator 'G1' (Min Stable Factor)", "needs unit commitment")
    ]
    assert [u.source_item for u in result.report.unmapped] == ["Switched shunt 7"]
    # A skipped (here advice-only) suggestion stays where it was.
    assert result.report.suggestions == [advice]


def test_applied_round_trips_through_strict_json():
    s = _applicable(
        resolves=["Generator 'G1' (Min Stable Factor)", "Line 1-2: Thermal rating"]
    )
    result = _result(s)
    ir.apply_suggestions(result, [s.id])
    (done,) = result.report.applied
    assert [a.asset for a in done.resolved_assumed] == ["Line 1-2"]
    assert [a.asset for a in result.report.assumed] == ["Line 2-3"]
    data = json.loads(json.dumps(result.report.to_dict(), allow_nan=False))
    assert data["applied"][0]["suggestion"]["resolves"] == list(s.resolves)
    back = ImportReport.from_dict(data)
    assert back == result.report
    assert back.applied[0].suggestion.id == s.id


def test_applied_must_name_what_the_change_set():
    with pytest.raises(ValueError, match="before"):
        ir.Applied(_applicable(), {"p_min_pu": 0.0})
    with pytest.raises(ValueError, match="change"):
        ir.Applied(_suggestion(), {})


def test_apply_with_no_ids_changes_nothing():
    result = _result(_applicable())
    before, frames = result.report.to_dict(), _frames(result.network)
    ir.apply_suggestions(result, [])
    assert result.report.to_dict() == before
    _same_frames(frames, _frames(result.network))


def test_a_repeated_id_applies_once():
    s = _applicable()
    result = _result(s)
    ir.apply_suggestions(result, [s.id, s.id])
    assert [a.suggestion for a in result.report.applied] == [s]


def _p_max_series(n):
    n.generators_t.p_max_pu["G1"] = [0.3, 0.9]


def _p_min_series(n):
    n.generators_t.p_min_pu["G1"] = [0.1, 0.1]


@pytest.mark.parametrize(
    "bad, network, prep, match",
    [
        (dict(change=None), {}, None, "advice only"),
        (
            dict(change={"component": "Nope", "name": "G1", "attrs": {"x": 1}}),
            {},
            None,
            "unknown kind",
        ),
        (
            dict(
                change={
                    "component": "generators",
                    "name": "G1",
                    "attrs": {"p_nom": 1.0},
                }
            ),
            {},
            None,
            "unknown kind",
        ),
        (dict(change=_gen_change("G9", p_nom=1.0)), {}, None, "does not hold"),
        (dict(change=_gen_change(no_such_attr=1.0)), {}, None, "cannot take"),
        (dict(change=_gen_change(committable=1)), {}, None, "cannot take"),
        (dict(change=_gen_change(p_min_pu=True)), {}, None, "cannot take"),
        (dict(change=_gen_change(p_min_pu="0.4")), {}, None, "cannot take"),
        (dict(change=_gen_change(carrier=3)), {}, None, "cannot take"),
        (dict(change=_gen_change(min_up_time=1.5)), {}, None, "cannot take"),
        # G2: a time series for that asset would override the static value
        (dict(), {}, _p_min_series, "time series"),
        # G3: unit commitment on an extendable asset
        (dict(), {"p_nom_extendable": True}, None, "extendable"),
        (
            dict(change=_gen_change(committable=True, p_nom_extendable=True)),
            {},
            None,
            "extendable",
        ),
        # G4: the minimum stays within [0, the maximum], static or a series
        (dict(change=_gen_change(p_min_pu=-0.1)), {}, None, "outside"),
        (dict(change=_gen_change(p_min_pu=0.5)), {"p_max_pu": 0.4}, None, "outside"),
        (dict(change=_gen_change(p_min_pu=0.4, p_max_pu=0.3)), {}, None, "outside"),
        (dict(), {}, _p_max_series, "outside"),
        # G5: a resolves row the report does not list
        (dict(resolves=["Generator 'G1' (Max Ramp Up)"]), {}, None, "does not list"),
    ],
)
def test_apply_refuses_and_leaves_everything_as_it_was(bad, network, prep, match):
    good, s = _g2(), _applicable(**bad)
    result = _result(good, s, **network)
    if prep:
        prep(result.network)
    before, frames = result.report.to_dict(), _frames(result.network)
    with pytest.raises(ImportFormatError, match=match):
        ir.apply_suggestions(result, [good.id, s.id])
    assert result.report.to_dict() == before
    _same_frames(frames, _frames(result.network))


def test_apply_accepts_a_minimum_under_a_series_maximum():
    s = _applicable(change=_gen_change(p_min_pu=0.3, committable=True))
    result = _result(s)
    _p_max_series(result.network)
    ir.apply_suggestions(result, [s.id])
    assert result.network.generators.loc["G1", "p_min_pu"] == 0.3


def test_two_chosen_suggestions_on_the_same_value_are_refused():
    a = _applicable()
    b = _applicable(change=_gen_change(p_min_pu=0.2, committable=True), resolves=[])
    result = _result(a, b)
    before = result.report.to_dict()
    with pytest.raises(ImportFormatError, match="choose one"):
        ir.apply_suggestions(result, [a.id, b.id])
    assert result.report.to_dict() == before


def test_apply_refuses_an_id_the_import_does_not_make():
    result = _result(_applicable())
    with pytest.raises(ImportFormatError, match="preview the files again"):
        ir.apply_suggestions(result, ["0" * 16])


def test_a_refusal_leads_in_plain_words_and_names_the_engine_value():
    s = _applicable()
    result = _result(s)
    result.network.generators_t.p_min_pu["G1"] = [0.1, 0.1]
    with pytest.raises(ImportFormatError) as err:
        ir.apply_suggestions(result, [s.id])
    assert str(err.value) == (
        "The suggestion for G1 (minimum stable level) cannot be applied: "
        "a time series already sets that value (Generator 'G1' p_min_pu)."
    )


def test_making_a_committable_asset_extendable_is_refused():
    s = _applicable(change=_gen_change(p_nom_extendable=True), resolves=[])
    result = _result(s, committable=True)
    before, frames = result.report.to_dict(), _frames(result.network)
    with pytest.raises(ImportFormatError, match="extendable"):
        ir.apply_suggestions(result, [s.id])
    assert result.report.to_dict() == before
    _same_frames(frames, _frames(result.network))


def test_turning_unit_commitment_off_on_an_extendable_asset_is_allowed():
    s = _applicable(change=_gen_change(committable=False), resolves=[])
    result = _result(s, committable=True, p_nom_extendable=True)
    ir.apply_suggestions(result, [s.id])
    assert not result.network.generators.loc["G1", "committable"]


def test_a_missing_old_value_is_kept_as_none():
    s = _applicable(change=_gen_change(efficiency=0.4), resolves=[])
    result = _result(s)
    result.network.generators.loc["G1", "efficiency"] = float("nan")
    ir.apply_suggestions(result, [s.id])
    assert result.report.applied[0].before == {"efficiency": None}
    json.dumps(result.report.to_dict(), allow_nan=False)


def test_a_row_two_accepted_suggestions_resolve_is_disclosed_once():
    a = _applicable()
    b = dataclasses.replace(_g2(), resolves=a.resolves)
    result = _result(a, b)
    ir.apply_suggestions(result, [a.id, b.id])
    first, second = result.report.applied
    assert [u.source_item for u in first.resolved_unmapped] == list(a.resolves)
    assert second.resolved_unmapped == []
    assert [u.source_item for u in result.report.unmapped] == ["Switched shunt 7"]


# -- mutant killers (G8)


def test_change_attrs_must_be_an_object():
    with pytest.raises(ValueError, match="Suggestion.change"):
        _applicable(
            change={"component": "Generator", "name": "G1", "attrs": ["p_min_pu"]}
        )


def test_a_suggestion_keeps_its_own_copy_of_the_change():
    change = _gen_change()
    s = _applicable(change=change)
    change["attrs"]["p_min_pu"] = 0.9
    assert s.change["attrs"]["p_min_pu"] == 0.4


def test_applied_checks_its_parts():
    with pytest.raises(TypeError, match="Suggestion entry"):
        ir.Applied({"target": "G1"}, {})
    with pytest.raises(TypeError, match="Unmapped entry"):
        ir.Applied(_applicable(), {"p_min_pu": 0.0, "committable": False}, ["row"])
    with pytest.raises(TypeError, match="Assumed entry"):
        ir.Applied(_applicable(), {"p_min_pu": 0.0, "committable": False}, [], ["row"])


def test_a_text_value_is_set_and_its_old_value_kept():
    s = _applicable(change=_gen_change(carrier="gas"), resolves=[])
    result = _result(s)
    ir.apply_suggestions(result, [s.id])
    assert result.network.generators.loc["G1", "carrier"] == "gas"
    assert result.report.applied[0].before == {"carrier": ""}


def test_a_zero_minimum_is_allowed():
    s = _applicable(change=_gen_change(p_min_pu=0.0, committable=True))
    result = _result(s)
    ir.apply_suggestions(result, [s.id])
    assert bool(result.network.generators.loc["G1", "committable"])


def test_a_change_that_leaves_commitment_alone_passes_on_a_committed_extendable_asset():
    s = _applicable(change=_gen_change(p_nom=120.0), resolves=[])
    result = _result(s, committable=True, p_nom_extendable=True)
    ir.apply_suggestions(result, [s.id])
    assert result.network.generators.loc["G1", "p_nom"] == 120.0


def test_extendable_on_an_asset_without_unit_commitment_is_allowed():
    s = _applicable(
        target="S",
        change={
            "component": "StorageUnit",
            "name": "S",
            "attrs": {"p_nom_extendable": True},
        },
        resolves=[],
    )
    result = _result(s)
    result.network.add("StorageUnit", "S", bus="b")
    ir.apply_suggestions(result, [s.id])
    assert bool(result.network.storage_units.loc["S", "p_nom_extendable"])


def test_changes_to_different_values_go_together():
    a = _applicable(change=_gen_change(p_min_pu=0.4), resolves=[])
    b = _applicable(target="G1 size", change=_gen_change(p_nom=120.0), resolves=[])
    c = _applicable(target="G2", change=_gen_change("G2", p_min_pu=0.2), resolves=[])
    d = _applicable(
        target="Link G1",
        change={"component": "Link", "name": "G1", "attrs": {"p_min_pu": 0.1}},
        resolves=[],
    )
    result = _result(a, b, c, d)
    result.network.add("Bus", "b2")
    result.network.add("Link", "G1", bus0="b", bus1="b2", p_nom=10)
    ir.apply_suggestions(result, [a.id, b.id, c.id, d.id])
    g = result.network.generators
    assert (g.loc["G1", "p_min_pu"], g.loc["G1", "p_nom"], g.loc["G2", "p_min_pu"]) == (
        0.4,
        120.0,
        0.2,
    )
    assert result.network.links.loc["G1", "p_min_pu"] == 0.1


def test_an_assumed_row_two_suggestions_resolve_is_disclosed_once():
    row = "Line 1-2: Thermal rating"
    a = _applicable(resolves=[row])
    b = _g2()
    b = dataclasses.replace(b, resolves=(row,))
    result = _result(a, b)
    ir.apply_suggestions(result, [a.id, b.id])
    first, second = result.report.applied
    assert [x.asset for x in first.resolved_assumed] == ["Line 1-2"]
    assert second.resolved_assumed == []


def test_a_change_must_be_an_object_not_its_key_names():
    with pytest.raises(ValueError, match="Suggestion.change"):
        _applicable(change=["component", "name", "attrs"])


def test_a_whole_number_column_takes_a_whole_number():
    s = _applicable(change=_gen_change(min_up_time=2), resolves=[])
    result = _result(s)
    ir.apply_suggestions(result, [s.id])
    assert result.network.generators.loc["G1", "min_up_time"] == 2


# -- GK A (51) NOT OK @acf5dc89 asks 1-6


def _unchanged(result, run):
    before, frames = result.report.to_dict(), _frames(result.network)
    with pytest.raises(ImportFormatError) as err:
        run()
    assert result.report.to_dict() == before
    _same_frames(frames, _frames(result.network))
    return str(err.value)


@pytest.mark.parametrize("big", [2**70, -(2**70), 2**63])
def test_an_int_too_large_for_its_column_is_refused_before_any_set(big):
    good, s = _g2(), _applicable(change=_gen_change(min_up_time=big), resolves=[])
    result = _result(good, s)
    msg = _unchanged(result, lambda: ir.apply_suggestions(result, [good.id, s.id]))
    assert "cannot take" in msg


def test_a_failure_while_setting_puts_back_what_was_set(monkeypatch):
    good, s = _g2(), _applicable(change=_gen_change(min_up_time=3), resolves=[])
    result = _result(good, s)
    real = ir._Edit

    # The second queued edit cannot be written: its table refuses the set.
    def edits(network, sug, queue):
        out = original(network, sug, queue)
        if sug is s:
            e = queue[-1]
            queue[-1] = _Broken(e.table, e.name, e.attr, e.value)
        return out

    class _BrokenTable:
        def __init__(self, table):
            self.table = table
            self.at = table.at

        @property
        def loc(self):
            raise RuntimeError("disk full")

    def _Broken(table, name, attr, value):
        return real(_BrokenTable(table), name, attr, value)

    original = ir._check_change
    monkeypatch.setattr(ir, "_check_change", edits)
    msg = _unchanged(result, lambda: ir.apply_suggestions(result, [good.id, s.id]))
    # The refusal names the edit that failed, not the last one put back.
    assert "(min_up_time of G1); nothing was changed" in msg


def test_a_float_too_large_for_a_number_is_refused_as_an_import_error():
    s = _applicable(change=_gen_change(p_nom=10**400), resolves=[])
    result = _result(s)
    assert "cannot take" in _unchanged(
        result, lambda: ir.apply_suggestions(result, [s.id])
    )


def test_commitment_and_extendable_from_two_suggestions_are_refused():
    a = _applicable(change=_gen_change(committable=True), resolves=[])
    b = _applicable(
        target="G1 size", change=_gen_change(p_nom_extendable=True), resolves=[]
    )
    for order in ([a.id, b.id], [b.id, a.id]):
        result = _result(a, b)
        assert "extendable" in _unchanged(
            result, lambda: ir.apply_suggestions(result, order)
        )


@pytest.mark.parametrize(
    "changes, network",
    [
        ([{"p_max_pu": 0.3}], {"p_min_pu": 0.4}),
        ([{"p_min_pu": 0.5}, {"p_max_pu": 0.3}], {}),
        ([{"p_max_pu": 0.3}, {"p_min_pu": 0.5}], {}),
    ],
)
def test_a_maximum_below_the_minimum_is_refused_whichever_changes(changes, network):
    sugs = [
        _applicable(target=f"G1 #{i}", change=_gen_change(**c), resolves=[])
        for i, c in enumerate(changes)
    ]
    result = _result(*sugs, **network)
    msg = _unchanged(result, lambda: ir.apply_suggestions(result, [x.id for x in sugs]))
    assert "outside" in msg


def test_a_maximum_under_a_minimum_series_is_refused():
    s = _applicable(change=_gen_change(p_max_pu=0.3), resolves=[])
    result = _result(s)
    result.network.generators_t.p_min_pu["G1"] = [0.1, 0.5]
    assert "outside" in _unchanged(result, lambda: ir.apply_suggestions(result, [s.id]))


def test_a_negative_minimum_is_allowed_on_a_link_not_on_a_generator():
    link = _applicable(
        target="L",
        change={"component": "Link", "name": "L", "attrs": {"p_min_pu": -1.0}},
        resolves=[],
    )
    result = _result(link)
    result.network.add("Bus", "b2")
    result.network.add("Link", "L", bus0="b", bus1="b2", p_nom=10)
    ir.apply_suggestions(result, [link.id])
    assert result.network.links.loc["L", "p_min_pu"] == -1.0
    gen = _applicable(change=_gen_change(p_min_pu=-0.1), resolves=[])
    result = _result(gen)
    assert "outside 0" in _unchanged(
        result, lambda: ir.apply_suggestions(result, [gen.id])
    )


@pytest.mark.parametrize(
    "spoil",
    [
        lambda d: d["suggestions"][0].update(change={"component": "Generator"}),
        lambda d: d["suggestions"][0].update(unknown_field=1),
        lambda d: d["suggestions"][0].update(change="Generator G1"),
        lambda d: d["applied"].append({"suggestion": {"target": "x"}, "before": {}}),
        lambda d: d["applied"].append({"before": {}}),
        lambda d: d["applied"].append("G1"),
    ],
)
def test_a_malformed_stored_report_is_an_import_format_error(spoil):
    data = _report(suggestions=[_applicable()]).to_dict()
    spoil(data)
    with pytest.raises(ImportFormatError, match="malformed"):
        ImportReport.from_dict(data)


def test_whole_numbers_fit_their_column_width_exactly():
    import numpy as np

    i64, i8, u8 = np.dtype("int64"), np.dtype("int8"), np.dtype("uint8")
    assert ir._fits(i64, 2**40) and ir._fits(i64, -(2**63)) and ir._fits(i64, 2**63 - 1)
    assert not ir._fits(i64, 2**63) and not ir._fits(i64, -(2**63) - 1)
    assert ir._fits(i8, -128) and ir._fits(i8, 127) and not ir._fits(i8, 128)
    assert ir._fits(u8, 0) and ir._fits(u8, 255) and not ir._fits(u8, -1)


def test_a_change_that_leaves_both_bounds_alone_is_not_checked_against_them():
    # The file's own p_min_pu > p_max_pu is the range check's business (01a-3b), not this change's.
    s = _applicable(change=_gen_change(p_nom=120.0), resolves=[])
    result = _result(s, p_min_pu=0.5, p_max_pu=0.4)
    ir.apply_suggestions(result, [s.id])
    assert result.network.generators.loc["G1", "p_nom"] == 120.0


@pytest.mark.parametrize("component", ["Link", "StorageUnit"])
def test_a_link_or_storage_minimum_stops_at_minus_one(component):
    def result_with(value):
        s = _applicable(
            target="X",
            change={"component": component, "name": "X", "attrs": {"p_min_pu": value}},
            resolves=[],
        )
        result = _result(s)
        n = result.network
        if component == "Link":
            n.add("Bus", "b2")
            n.add("Link", "X", bus0="b", bus1="b2", p_nom=10)
        else:
            n.add("StorageUnit", "X", bus="b", p_nom=10)
        return result, s

    result, s = result_with(-1.0)
    ir.apply_suggestions(result, [s.id])
    assert result.network.components[component].static.loc["X", "p_min_pu"] == -1.0
    result, s = result_with(-1.01)
    assert "outside -1 to the maximum" in _unchanged(
        result, lambda: ir.apply_suggestions(result, [s.id])
    )
