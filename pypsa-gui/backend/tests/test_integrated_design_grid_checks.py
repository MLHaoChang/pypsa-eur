# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The grid checks of a design. One test runs the whole campus study on a shipped site; the others fix its answers."""

import json
import pathlib
import shutil
import threading

import pytest
import yaml
from project_templates import eh_templates as T
from services import campus_electrical_service as ce
from services.integrated_design import candidates, normal_operation
from services.integrated_design import contracts as C
from services.integrated_design import grid_checks as G
from services.integrated_design import inputs as I
from services.solver_service import SolverConfig

DESIGN = C.design_version(
    C.site_version(dict.fromkeys(C.SITE_INPUTS, "x")), C.FIRST_DIMENSIONED, C.UnitSet(), (), C.NONE
)  # fmt: skip
NO_LIMIT = "The grid code sets no limit for this."


def row(check="pcc_reactive", status="pass", helped="pass", value=1.0, limit=2.0, **more):  # fmt: skip
    return dict(check=check, status_as_is=status, status_with_measures=helped, value=value, limit=limit, unit="Mvar", detail="as told", **more)  # fmt: skip


def check(x, connected=True, bare=()):
    study = {"short_circuit": [{"bus": b, "rated_ka": None} for b in bare] + [{"bus": "ok", "rated_ka": 40.0}]}  # fmt: skip
    return G._check(x, study, ("a",), connected)


def test_a_check_keeps_the_answer_of_the_study_and_its_limits():
    got = check(row())
    assert (got.status, got.value, got.low_limit, got.high_limit) == (
        C.PASS,
        1,
        None,
        2,
    )
    band = check(row("pcc_voltage", value=0.95, limit=0.9, limit_min=0.9, limit_max=1.1))  # fmt: skip
    assert (band.status, band.low_limit, band.high_limit) == (C.PASS, 0.9, 1.1)
    assert got.remedy is None and got.assumed == ("a",)


def test_a_failed_check_names_what_would_help_when_something_does():
    assert check(row(status="fail", value=3.0)).remedy == "as told"
    got = check(row(status="fail", helped="fail", value=3.0))
    assert (got.status, got.remedy) == (C.FAIL, None)


@pytest.mark.parametrize("status", ["not_rated", "unknown", "not_rechecked", "new"])
def test_what_the_study_does_not_decide_is_open(status):
    assert check(row(status=status, value=None, limit=None)).status == C.OPEN


def test_no_limit_in_the_grid_code_is_no_open_question():
    x = {**row(status="unknown", value=None, limit=None), "detail": NO_LIMIT}
    assert check(x).status == C.DOES_NOT_APPLY


def test_switchgear_without_a_rating_is_named():
    got = check(row("switchgear", "not_rated", limit=None), bare=("main", "hall"))
    assert got.status == C.OPEN and got.detail.endswith("the switchgear at main, hall")


def test_an_answer_that_its_own_limits_contradict_is_not_a_pass():
    assert check(row(value=3.0)).status == C.OPEN
    assert check(row(status="fail", value=1.0)).status == C.FAIL


def test_a_site_without_a_grid_has_no_check_at_the_connection():
    assert check(row(), connected=False).status == C.DOES_NOT_APPLY
    assert check(row("campus_voltage"), connected=False).status == C.PASS


def test_the_step_is_as_good_as_its_worst_check():
    def of(*found):
        return G._worst([check(row(status=s, value=v)) for s, v in found])

    assert of(("pass", 1.0), ("fail", 3.0), ("unknown", None)) == C.FAIL
    assert of(("pass", 1.0), ("unknown", None)) == C.OPEN
    assert of(("pass", 1.0)) == C.PASS
    assert G._worst([]) == C.OPEN


def test_every_element_with_a_value_nobody_entered_is_named():
    said = {"value": 1.0, "source": "project"}
    campus = {
        "pcc": {"bus": "g", "rx_min": {"value": 0.1, "source": "assumed"}},
        "transformers": {
            "T1": {"pypsa_name": "main (1)", "vk": {"value": 9, "source": "assumed"}},
            "T2": {"pypsa_name": "main (2)", "vk": said},
        },
        "units": {"G1": {"island": {"H_s": {"value": 1, "source": "assumed"}}}},
    }
    assert G._assumed(campus) == (
        "data of the grid connection",
        "electrical data of main (1)",
        "electrical data of G1",
    )


@pytest.fixture
def project(tmp_path):
    """The smallest set of files a run copies, and the study replaced by ``answer``."""
    n = T.BUILDERS["eh_datacenter"]()
    src = pathlib.Path(T.__file__).parent / "eh_datacenter"
    for name in ("eh_template.json", "island_config.json", "solver_config.json"):
        shutil.copy(src / name, tmp_path)
    raw = json.loads((src / "solver_config.json").read_text())
    known = SolverConfig.__dataclass_fields__
    cfg = SolverConfig(**{k: v for k, v in raw.items() if k in known})
    island = json.loads((src / "island_config.json").read_text())
    return candidates.offer(n, cfg, island), cfg, island, tmp_path


def built(offered, units):
    n, kind = offered.network.copy(), {c.id: c.component for c in offered.candidates}
    for cid, names in offered.members.items():
        for name in names[units.counts.get(cid, 0) :]:
            n.remove(kind[cid], name)
    return n


def run(project, units, code, stopped=lambda: False):
    offered, cfg, island, folder = project
    own = normal_operation.island_of(island, offered.members, units)
    return G.run(built(offered, units), cfg, own, folder, code, "pin", DESIGN, stopped=stopped)  # fmt: skip


FOUR = C.UnitSet({"genset_new": 4, "site_transformer (2)": 1})


def test_the_whole_study_on_exactly_the_units_of_the_design(project):
    folder = project[3]
    theirs = folder / "campus_electrical"
    theirs.mkdir()
    (theirs / "campus_input.yaml").write_text("not a campus file")
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    got = run(project, FOUR, I.grid_code(folder))
    found = {x.id: x for x in got.checks}
    assert {"pcc_reactive", "pcc_voltage", "transformer_loading", G.ISLAND} <= set(
        found
    )
    assert found["transformer_loading"].status == C.PASS
    named = [x for x in found["switchgear"].assumed if "genset_new" in x]
    assert len(named) == 4
    assert got.grid_code == C.Pinned("eu_rfg_dcc_ce", "pin")
    assert got.reason == G.OWN_FILE
    # Nothing of the project was read or written.
    assert before == {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_a_set_without_a_dispatch_is_not_decided(project, monkeypatch):
    broken = normal_operation.Normal(C.NOT_SERVED, "Some load is not served.")
    monkeypatch.setattr(normal_operation, "dispatch", lambda *a, **k: broken)
    got = run(project, FOUR, None)
    assert got.status == C.OPEN and "Some load is not served" in got.reason


def test_a_stopped_run_ends_between_two_parts_of_the_study(project):
    stop = threading.Event()
    stop.set()
    with pytest.raises(ce.CampusRunAborted):
        run(project, FOUR, None, stopped=stop.is_set)


def test_the_grid_code_of_the_project_is_the_one_read_for_the_run(project, monkeypatch):
    """The study gets the content the run was pinned to, under the project's own id."""
    shipped = I.grid_code(project[3])["profile"]
    code = {"id": "ours", "profile": {**shipped, "title": "Our own"}}
    seen = {}

    def study(own, settings, **_):
        there = ce.grid_codes_dir(own) / "ours.yaml"
        seen.update(settings=settings, title=yaml.safe_load(there.read_text())["title"], known=ce.profiles(own))  # fmt: skip
        return {"results": {"compliance": [], "short_circuit": []}}

    monkeypatch.setattr(ce, "run", study)
    got = run(project, FOUR, code)
    assert seen["settings"] == {"invest": False, "profile": "ours"}
    assert seen["title"] == "Our own" and seen["known"]["ours"] == "Our own"
    assert got.grid_code.name == "ours"


def test_a_model_that_cannot_be_drafted_says_why(project, monkeypatch):
    def refuse(own):
        raise ce.HTTPException(422, "the network has no bus voltage")

    monkeypatch.setattr(ce, "draft", refuse)
    got = run(project, FOUR, None)
    assert (got.status, got.checks) == (C.OPEN, ())
    assert "has no bus voltage" in got.reason
