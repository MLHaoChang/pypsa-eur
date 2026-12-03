"""DC chain issue 43: the one agreed system availability metric
(``services/study_chain/availability.py``)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from services.adequacy import rbd
from services.adequacy.ram import Support
from services.study_chain import availability as av

BACKEND = Path(__file__).resolve().parents[1]
HOME = BACKEND / "services" / "study_chain" / "availability.py"


# ── conversions ───────────────────────────────────────────────────────────


def test_conversions_by_hand():
    a = 0.9999  # "four nines"
    assert av.percent(a) == pytest.approx(99.99)
    assert av.lole_hours(a) == pytest.approx(0.876)
    assert av.downtime_minutes(a) == pytest.approx(52.56)
    assert av.eue_mwh(a, 50.0) == pytest.approx(43.8)
    assert av.availability_from_lole(0.876) == pytest.approx(a)
    assert av.availability_from_eue(43.8, 50.0) == pytest.approx(a)


@pytest.mark.parametrize("a", [0.0, 0.5, 0.99, 0.999999, 1.0])
def test_round_trips(a):
    assert av.availability_from_lole(av.lole_hours(a)) == pytest.approx(a, abs=1e-15)
    assert av.availability_from_eue(av.eue_mwh(a, 7.5), 7.5) == pytest.approx(
        a, abs=1e-15)


@pytest.mark.parametrize(
    "call, msg",
    [
        (lambda: av.lole_hours(1.01), r"\[0, 1\]"),
        (lambda: av.lole_hours(float("nan")), "not finite"),
        (lambda: av.percent(True), "not a number"),
        (lambda: av.availability_from_lole(-1.0), "LOLE"),
        (lambda: av.availability_from_lole(9000.0), "LOLE"),
        (lambda: av.eue_mwh(0.9, 0.0), "must be positive"),
        (lambda: av.availability_from_eue(1000.0, 0.1), "EUE"),
        (lambda: av.availability_from_eue(-1.0, 1.0), "EUE"),
    ],
)
def test_bad_inputs_are_refused(call, msg):
    with pytest.raises(ValueError, match=msg):
        call()


def test_metric_ref_is_the_one_definition():
    ref = av.metric_ref()
    assert ref["key"] == av.METRIC_KEY == av.AGREED_METRIC.key
    assert ref["unit"] == "%" and ref["basis"] == "operational"
    assert ref["derived"] == list(av.AGREED_METRIC.derived)


# ── the template ──────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def dc_model():
    from project_templates import eh_templates as T

    return rbd.template_rbd(T.BUILDERS["eh_datacenter"]())


def test_template_metric_converts_to_and_from_lole_and_eue(dc_model):
    m = av.system_metric(dc_model, target=0.999)
    a = m["availability"]
    # No support data on the template: issue 14's pin, ≈ 48.3 h/yr.
    assert a == pytest.approx(0.9944870649760871, abs=1e-12)
    assert m["lole_hours_per_year"] == pytest.approx((1 - a) * 8760.0)
    assert m["lole_hours_per_year"] == pytest.approx(48.29, abs=0.01)
    load = dc_model.assumptions["critical_peak_mw"]
    assert m["critical_load_mw"] == load > 0
    assert m["eue_mwh_per_year"] == pytest.approx(m["lole_hours_per_year"] * load)
    assert av.availability_from_lole(m["lole_hours_per_year"]) == pytest.approx(a)
    assert av.availability_from_eue(m["eue_mwh_per_year"], load) == pytest.approx(a)
    assert m["value_pct"] == pytest.approx(100 * a)
    assert m["downtime_minutes_per_year"] == pytest.approx(60 * m["lole_hours_per_year"])
    assert m["meets_target"] is False and m["target_pct"] == pytest.approx(99.9)
    assert av.system_metric(dc_model, target=0.99)["meets_target"] is True
    assert av.system_metric(dc_model)["meets_target"] is None


def test_support_lowers_the_template_metric(dc_model):
    first = rbd.components(dc_model.root)[0].name
    sup = {first: Support(logistic_delay_h=48.0, planned_hours_per_year=24.0,
                          planned_events_per_year=1.0)}
    m = av.system_metric(dc_model, sup)
    assert m["availability"] <= m["inherent_availability"]


def test_a_model_without_a_load_has_no_eue():
    class M:
        root = rbd.Series("S", (rbd.Component("A", 0.01, 10.0),))
        assumptions: dict = {}

    m = av.system_metric(M())
    assert m["eue_mwh_per_year"] is None and m["critical_load_mw"] is None
    assert m["availability"] == pytest.approx(0.99)


# ── one definition (issues 17, 20, 21 read it; none defines its own) ──────

# A function whose name converts between availability and LOLE, EUE or
# downtime, or names the agreed metric.
_CONVERSION = re.compile(
    r"(avail\w*(lole|eue|downtime)|(lole|eue|downtime)\w*avail"
    r"|^(lole_hours|eue_mwh|downtime_minutes|metric_ref|system_metric)$)",
    re.IGNORECASE,
)
_NAMES = {"METRIC_KEY", "AGREED_METRIC", "AvailabilityMetric"}


def _python_files():
    for top in ("services", "routers", "harness"):
        root = BACKEND / top
        if root.is_dir():
            yield from root.rglob("*.py")


def test_no_second_definition_of_the_metric():
    offenders = []
    for path in _python_files():
        if path == HOME:
            continue
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if _CONVERSION.search(node.name):
                    offenders.append(f"{path.relative_to(BACKEND)}: def {node.name}")
            elif isinstance(node, ast.ClassDef) and node.name in _NAMES:
                offenders.append(f"{path.relative_to(BACKEND)}: class {node.name}")
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    if isinstance(t, ast.Name) and t.id in _NAMES:
                        offenders.append(f"{path.relative_to(BACKEND)}: {t.id} =")
            elif isinstance(node, ast.Constant) and node.value == av.METRIC_KEY:
                offenders.append(f"{path.relative_to(BACKEND)}: literal {av.METRIC_KEY!r}")
    assert offenders == [], "import services.study_chain.availability instead"


def test_the_scan_catches_a_second_definition():
    src = "def availability_from_lole(x):\n    return 1 - x / 8760\n"
    tree = ast.parse(src)
    names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    assert any(_CONVERSION.search(n) for n in names)
    for name in ("lole_from_availability", "eue_to_availability", "downtime_minutes"):
        assert _CONVERSION.search(name)
