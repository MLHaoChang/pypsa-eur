"""
The system-prompt fragments live in `harness/prompts/*.md` (chat harness
issue 02). Moving them out of `chat_service.py` must not move a byte: the
prompt is cached by prefix and the default prompt is pinned by hash
(`test_chat_profile_binding.test_default_prompt_bytes_unchanged`). These
hashes were captured from the constants BEFORE the move, on 2026-10-05
(commit 43b36fb), for every fragment and every half — not just the six the
older test pins. The stance/chaining pins were updated for the approved
companion navigation guidance in master b8bc079f (PR 113), and the style pin
for the plain-names line (expert-catalogue 05, RAW-NAMES-1), and the
confirmation-card contract for the "unverified" outcome sentence (assistant
assurance issue 11 S2); all other hashes remain the pre-move values.
"""

from __future__ import annotations

import hashlib

import pytest

EXPECTED_SHA256 = {
    "_BASE_IDENTITY_FACTS": "bfcb3cf8f7f5eeb6b857aab7f1f89a9998239fbcbadaa7571c377ab32959ff32",
    "_BASE_IDENTITY_CHAINING": "4c8f6574926078a5fb9639e88d19eb510a9b6445e6c6b59f9925de50965ca1f7",
    "_BASE_IDENTITY": "aa4112c6f2a69e05304e044f4ed4c413545bd32ca9f76acd784282a1c10b12d2",
    "_CONFIRMATION_CARD_CONTRACT_TEMPLATE": "a7e33e86ec1cc2f144afbe0b4319b42fb1bd862a78422ea427a4a12c58d19ede",
    "_STYLE_GUIDANCE": "d693bdff574a4b296149dfbed73547c405ac7f625bc6e0383880e0061b6f9729",
    "_ASSISTANT_STANCE_FACTS": "18137511a7024922e0c648edc3110c39d09621d8fcf3ad1b458ee8374b320cb0",
    "_ASSISTANT_STANCE_CHAINING": "c98f5e856e5325af0d70194ba1d1656cde0c0c3ece50e4c13f4032f81e5fc723",
    "_ASSISTANT_STANCE": "7f7ad3efbd93136d9ea17fad812d804d4d2b8dce6f104fa68d196acf9f56ae3d",
    "_DOMAIN_GUIDE_FACTS": "8ce3002dae7b4b8897d07f876eb661c700ddfd74707fb7b56208f16190bfd7c8",
    "_DOMAIN_GUIDE_CHAINING": "9cab8c228ba6e980e26d747cb0047d3b515850c8e3f157d3d3b4d79e2700ca50",
    "_DOMAIN_GUIDE": "3e6f420d74fea27240186cc520718dd401fd7b18a6e0fef1262630f053256f8f",
    "_SOLVER_ERROR_DECODER": "bd4de84083da126945d36c23a0e10bb0823d157ce8befb9aecf7c1b899c029db",
    "_SOLVER_ERROR_DECODER_FACTS": "66a66dd1cfc4f25113aac2128b29b37c781362f8fe16636a81b03398a281d8ae",
    "_SOLVER_ERROR_DECODER_CHAINING": "456e4a7243f53aa2c162e0988b8e96eb0823d8054bf6317a684622d2ba929dc4",
    "_PRICE_CONGESTION_GUIDE_FACTS": "49a3ea00147d9c9a7d86a2abd1a67c525b065d19a354db5d80d9d95028ac3c1f",
    "_PRICE_CONGESTION_GUIDE_CHAINING": "b7fc611146ea2e0afe60d9d4c54f17d84e9e21e283f9fa38a0d1ab292f6f2360",
    "_PRICE_CONGESTION_GUIDE": "a65668e11eee7e3f30007ffc91cc7f3197e2a6938c7e8ea6e1fd647b5aa25129",
    "_NEXT_STEP_RUBRIC": "991709d96f9cb8b42db7b03d0b28cb5bc3aeeab7e6de57ab63dff962cc79fe1b",
    "_NEXT_STEP_RUBRIC_FACTS": "ab90f78e639bc63ee74e88d9b062166feca0e69a3a1dda3438a9f8f526b70e43",
    "_NEXT_STEP_RUBRIC_CHAINING": "c1715cc5982b23ad9c6cfa5434350f6db0b6375bd2a85a63eac5af7dd6ba38b6",
    "_ADEQUACY_GUIDE_FACTS": "38ef34134e9036e787d12718a5a86dc1f46d42be743f25a689c991480f9f1219",
    "_ADEQUACY_GUIDE_CHAINING": "ff4e22f1f7e360f8f21a833b10a3cb6ff918161dfb63f171ff64c3c1c29ff622",
    "_ADEQUACY_GUIDE": "84604d385100a9c9956e20c622e7de159763ceb0a4d4b88778ae696cf24478ea",
    "_EH_GUIDE_FACTS": "ca495a300a1bd8700025a50c27d49cb325d6655ee04215ea6fd561d64773f510",
    "_EH_GUIDE_CHAINING": "1e693728cf7d7fe3a9a5a0d12c59bc75fef1cf21587bfe1b1c977644f89dd052",
    "_EH_GUIDE": "1b9fc45244265b489e37c3d8420b389e842dfd9b2871c130ff13415563d20a27",
    "_UNTRUSTED_DATA_CLAUSE": "4909db27d7388788b3457f74a9f927a19173f0d5903eda36d55a88c8f81ba867",
    # LC-10, a new tools-on part (2026-10-19); pinned from its first version.
    "_REFERENCE_LADDER": "d45c3a30b4dab5cd9f2052e2a4880482e58a60f18fdd1e3e489beaf6e0609c17",
    # LC-15, a new tools-on part (2026-10-19); pinned from its first version.
    "_PROJECT_OVERVIEW": "2a9eba38855e6dd8fb3cd0cfa3e41f3fa84b601abcc256db9f774709bd22dd7b",
    # LC-03, a tools-on part (2026-10-19); re-pinned on purpose with each LC-03 slice (W10 R2: where a view's read is listed).
    # A5.2 S3b-2 (2026-11-26): a read of some parts of a multi-part view says "showing" with those parts only.
    # LC-20/K: approved native plausibility screening and strict unsupported-coverage guidance.
    "_RESULTS_WALK": "a2a182ec7a6fdb9e5c08eaac56073f0e941d15f6c45f6d8846d58337ab1702c1",
    # LC-04, a new tools-on part (2026-10-20); re-pinned on purpose for data-to-model
    # slice 2 (2026-10-22: PDF values are cited by page and quote; document text is data).
    "_EDIT_CARD": "e3e06a3f9700420d9f4cef5846f7e83a050d6eec2d9e211e99d3ee16c51b1b39",
}


@pytest.mark.parametrize("name", sorted(EXPECTED_SHA256))
def test_prompt_fragment_bytes_unchanged(name):
    from services import chat_service

    value = getattr(chat_service, name)
    assert isinstance(value, str)
    assert hashlib.sha256(value.encode()).hexdigest() == EXPECTED_SHA256[name], (
        f"{name} changed bytes; the system prompt is pinned (see module docstring)"
    )


def test_the_golden_is_red_on_a_planted_byte():
    value = "x"
    assert (
        hashlib.sha256(value.encode()).hexdigest() != EXPECTED_SHA256["_STYLE_GUIDANCE"]
    )


def _status(monkeypatch, running, armed):
    from routers import simulation
    from services import chat_tools

    monkeypatch.setattr(
        simulation, "get_status", lambda: {"running": running, "status": "x"}
    )
    monkeypatch.setattr(chat_tools, "_continuation_armed_here", lambda: armed)
    return chat_tools.get_simulation_status()


def test_running_unarmed_status_never_promises_a_follow_up(monkeypatch):
    """LC-24: with no continuation armed, the status says so."""
    assert "Do not say you will" in _status(monkeypatch, True, False)["follow_up"]


def test_running_armed_status_has_no_hint(monkeypatch):
    """Killed mutant: dropping the armed check would add the hint here."""
    assert "follow_up" not in _status(monkeypatch, True, True)


def test_not_running_status_has_no_hint(monkeypatch):
    assert "follow_up" not in _status(monkeypatch, False, False)


def test_continuation_armed_reads_this_conversations_steps(monkeypatch):
    from types import SimpleNamespace as NS
    from services import assistant_tasks

    task = {
        "steps": [
            {"job": {"job_id": "fg:1", "session_id": "s1", "continuation": "armed"}}
        ]
    }
    monkeypatch.setattr(assistant_tasks, "_owned_tasks", lambda: [("p", task)])
    assert assistant_tasks.continuation_armed(NS(session_id="s1"))
    assert not assistant_tasks.continuation_armed(NS(session_id="s2"))
    task["steps"][0]["job"]["continuation"] = "withdrawn"
    assert not assistant_tasks.continuation_armed(NS(session_id="s1"))


def test_continuation_armed_ignores_a_plan_on_another_kind_of_job(monkeypatch):
    """U1: an ad:-armed study plan does not cover the foreground solve; kills the dropped-filter mutant."""
    from types import SimpleNamespace as NS
    from services import assistant_tasks

    task = {
        "steps": [
            {"job": {"job_id": "ad:7", "session_id": "s1", "continuation": "armed"}}
        ]
    }
    monkeypatch.setattr(assistant_tasks, "_owned_tasks", lambda: [("p", task)])
    assert not assistant_tasks.continuation_armed(NS(session_id="s1"))
