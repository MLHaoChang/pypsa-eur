"""GRID-04 byte identity (GK A G4-5): a project with no stored grid code gives the same scorecard payload,
campus run settings and report chapter as master did before the setting existed. The literals were taken
on master e110c37b with this same file's ``_digests``."""

import hashlib
import json

import pytest

from services import campus_electrical_service as ce
from services import project_registry
from services.adequacy import grid_readiness as G
from services.reports import chapters
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401 - fixtures


def _sha(obj) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, default=str).encode()
    ).hexdigest()


def _digests(project, last_run):
    if last_run is not None:
        (ce.campus_dir(project) / ce.SETTINGS_FILE).write_text(
            json.dumps({**ce.DEFAULTS, "profile": last_run})
        )
    card = G.grid_readiness_for(project, source="saved")
    payload = chapters.grid_readiness_payload(card)
    return {
        # Coherence 07 added the card's one `count`; every other key is still master's, byte for byte.
        "scorecard": _sha({k: v for k, v in card.items() if k != "count"}),
        "chapter": _sha(payload),
        "settings": _sha(
            ce._settings(
                {"k": 1}, ce.profiles(project), *([project] if _takes_project() else [])
            )
        ),
    }


def _takes_project() -> bool:
    import inspect

    return "project" in inspect.signature(ce._settings).parameters


MASTER = {
    None: {
        # moved by #2600 (THD limit clause wording) and #2591 (SCR text "at the PoC" -> "at the connection point"); and #2616 (TRGC clause numbers dropped from the readiness names under a non-TRGC code); and #2889 (DC40C-RAMP: with no ledger row the PoC ramp is the PQ profile's 30 MW/min, not 10 % of the connection); and E6-01 (only the reactive range row: its note and rule, read from the campus study)
        "scorecard": "f9fdbf915b0cccd2ccd55d5f378f2d68be51cab40d358b6891210221bfb204e3",
        # moved by #2600 (THD limit clause wording) and #2591 (SCR text "at the PoC" -> "at the connection point"); and #2616 (TRGC clause numbers dropped from the readiness names under a non-TRGC code); and #2889 (DC40C-RAMP: with no ledger row the PoC ramp is the PQ profile's 30 MW/min, not 10 % of the connection)
        "chapter": "20a0b84533567a6f5102c453efaeece6fb8b5db92691c117bb7eb141aa4d69bc",
        "settings": "94c9abea905204f610365f212c1c2a80f2ab3578520fd460813fe1ab5e64b67f",
    },
    "us_ieee2800_nerc": {
        # moved by #2591: SCR requirement text "at the PoC" -> "at the connection point"; and #2616: TRGC clause numbers dropped from the readiness names; and #2889 (DC40C-RAMP: with no ledger row the PoC ramp is the PQ profile's 30 MW/min, not 10 % of the connection); and E6-01 (only the reactive range row: its note and rule, read from the campus study)
        "scorecard": "420511235fce894b30b12b60c057d1a900f0cf69fb402e5193361604083cb3cb",
        # moved by #2591: SCR requirement text "at the PoC" -> "at the connection point"; and #2616: TRGC clause numbers dropped from the readiness names; and #2889 (DC40C-RAMP: with no ledger row the PoC ramp is the PQ profile's 30 MW/min, not 10 % of the connection)
        "chapter": "eb88e80d8b07567afe9922749dd935631b986634c2bc5059c26a9fd3992f3477",
        "settings": "94c9abea905204f610365f212c1c2a80f2ab3578520fd460813fe1ab5e64b67f",
    },
}


@pytest.mark.parametrize("last_run", [None, "us_ieee2800_nerc"])
def test_no_stored_grid_code_is_byte_identical_to_master(hub, last_run):  # noqa: F811
    got = _digests(hub, last_run)
    assert got == MASTER[last_run]
    assert not (
        project_registry.project_dir(hub) / ce.SUBDIR / "grid_code.json"
    ).exists()
