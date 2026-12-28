"""The week-based staged templates are unchanged by the `year` time base (grid-to-process 09).

Every staged template's objective, solved as `test_eh_ammonia_staged._lin_plan` does (energization applied, HiGHS,
linearised UC), pinned to the unit from master 610f1c78, before `stage_network` took a time base.
"""
from __future__ import annotations

import pathlib
import sys

import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]
TPL_DIR = BACKEND / "project_templates"
sys.path.insert(0, str(TPL_DIR))
import eh_site as S  # noqa: E402
import eh_templates as T  # noqa: E402

# A year-base template's week build is refused, so it has no week objective to pin (its own tests pin its plan).
from tests._year_base import YEAR_BASE  # noqa: E402

#: EUR, master 610f1c78; each a 3-period plan of one 168 h week per period.
#: The ammonia hub was 171928188.451 before its existing NH3 tank (checked below).
PINS = {
    "eh_datacenter_staged": 455703702.708,
    "eh_h2_hub_staged": 160095471.207,
    "eh_microgrid_staged": 50409867.987,
    "eh_ammonia_staged": 171815527.226,
    "eh_site": 87313774.84,
}


def _build(tid):
    return S.build_eh_site() if tid == "eh_site" else T.BUILDERS[tid]()


def test_every_staged_template_is_pinned():
    assert {t for t in T.BUILDERS if t.endswith("_staged")} | {"eh_site"} == set(PINS) | YEAR_BASE
    assert not YEAR_BASE & set(PINS)


@pytest.mark.live_solve
@pytest.mark.parametrize("tid", sorted(PINS))
def test_week_template_objective_is_unchanged(tid, monkeypatch):
    from tests.test_energy_hub_template_staged import at_the_nominal_rate
    from tests.test_library_defaults_pack_gas_engine import before_the_engine

    before_the_engine(monkeypatch, T)  # E5-31 made the gas gensets engines; the pins are older
    # REAL-RATE-1 changed only the batteries' yearly cost: at 7 % the pins stand.
    n = at_the_nominal_rate(_build(tid))
    _assert_objective(n, PINS[tid])


def test_the_ammonia_hub_without_its_existing_tank_keeps_the_earlier_objective():
    from tests.test_energy_hub_template_staged import at_the_nominal_rate

    n = at_the_nominal_rate(_build("eh_ammonia_staged"))
    n.remove("Store", "nh3_tank_existing")
    _assert_objective(n, 171928188.451)


def _assert_objective(n, pin):
    from services.adequacy.energization import apply_energization

    assert len(n.snapshots) == 3 * T.HOURS
    n.snapshots.name = "snapshot"
    apply_energization(n)
    status, cond = n.optimize(solver_name="highs", multi_investment_periods=True,
                              linearized_unit_commitment=True)
    assert (status, cond) == ("ok", "optimal")
    assert n.objective == pytest.approx(pin, abs=1.0)
