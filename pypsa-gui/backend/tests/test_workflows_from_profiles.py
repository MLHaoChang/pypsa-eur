"""Study harness issue 17: the profile-backed workflow files are generated.

A checked-in workflow that differs from the generator output means a profile
or a source changed without `python tools/generate_workflows.py`.
"""

import pytest
import yaml

from harness.workflows.registry import get as get_workflow
from tools import generate_workflows as gen

SOURCES = gen.sources()


def test_the_four_workflows_are_generated():
    assert [s.stem for s in SOURCES] == [
        "dc-study-chain",
        "hub-design",
        "investment-decision",
        "run-study",
    ]


@pytest.mark.parametrize("source", SOURCES, ids=lambda p: p.stem)
def test_checked_in_file_is_byte_equal_to_generator_output(source):
    checked_in = (gen.WORKFLOWS / source.name).read_bytes()
    assert checked_in == gen.generate(source).encode("utf-8"), (
        f"{source.name} is stale: run `python tools/generate_workflows.py` from pypsa-gui/backend"
    )


def test_editing_a_profile_without_regenerating_fails(monkeypatch):
    from services import run_profiles

    source = next(s for s in SOURCES if s.stem == "run-study")
    profile = run_profiles.resolve("eh_site@2")
    profile["stages"]["input_gate"]["rules"].append({"id": "in.extra.rule"})
    monkeypatch.setattr(run_profiles, "resolve", lambda ref: profile)
    assert (gen.WORKFLOWS / source.name).read_bytes() != gen.generate(source).encode(
        "utf-8"
    )


@pytest.mark.parametrize("source", SOURCES, ids=lambda p: p.stem)
def test_stage_steps_name_their_gate_rule_ids(source):
    from services import run_profiles

    wf = get_workflow(source.stem)
    stage_of = {
        s["id"]: s.get("stage")
        for s in yaml.safe_load(source.read_text().split("---\n")[1])["steps"]
    }
    profile = run_profiles.resolve("eh_site@2")
    for step in wf.steps:
        stage = stage_of[step.id]
        if stage is None:
            continue
        for rule in profile["stages"][stage]["rules"]:
            assert rule["id"] in step.done_when


def test_a_source_without_front_matter_is_refused(tmp_path):
    bad = tmp_path / "x.md"
    bad.write_text("no front matter\n")
    with pytest.raises(ValueError, match="missing front matter"):
        gen.generate(bad)


def test_each_study_chain_step_names_its_stage_gate_and_carries_its_gate_file():
    """DC study chain 35: every step's done_when names the ids of its stage's
    rules, and its body carries the stage's gate file."""
    from services import run_profiles

    source = next(s for s in SOURCES if s.stem == "dc-study-chain")
    meta = yaml.safe_load(source.read_text().split("---\n")[1])
    wf = get_workflow("dc-study-chain")
    assert wf.needs_project
    chain = {s["id"]: s["chain_stage"] for s in meta["steps"]}
    assert list(chain.values()) == list(run_profiles.DC_CHAIN_GATES)
    for step in wf.steps:
        stage = chain[step.id]
        for rule in run_profiles.DC_CHAIN_GATES[stage]:
            assert rule["id"] in step.done_when, (step.id, rule["id"])
        gate_file = gen.PROFILES / gen.CHAIN_PROFILE / f"chain_{stage}.md"
        assert gate_file.read_text().strip() in step.body
        assert "`study_chain_gate`" in step.body


def test_a_step_with_both_a_stage_and_a_chain_stage_is_refused(tmp_path):
    bad = tmp_path / "x.md"
    bad.write_text(
        "---\nid: x\nprofile: eh_site@2\nsteps:\n  - id: a\n    title: A\n"
        "    done_when: d\n    stage: setup\n    chain_stage: inputs\n---\n\n## Step: a\nbody\n"
    )
    with pytest.raises(ValueError, match="both a stage and a chain_stage"):
        gen.generate(bad)


@pytest.mark.parametrize("mode", ["guided", "expert"])
def test_the_first_step_says_what_the_app_cannot_finish_in_both_modes(mode):
    """A Guided turn carries the step and not the workflow's preamble, so the step holds the rule. The thread was
    stored under the workflow's old title and gate rules: its id and step still open it."""
    from types import SimpleNamespace

    from harness import compose

    session = SimpleNamespace(workflow={"id": "dc-study-chain", "step": "inputs"})
    text = compose._workflow_addendum(session, {"ui_mode": mode})
    assert "cannot_be_finished_here" in text and "data_centre_load" in text
    assert "dc.chain.template" not in text
    shown = compose._workflow_state_payload(session)["workflow"]
    assert (shown["step"], shown["step_index"], shown["step_count"]) == ("inputs", 1, 8)
