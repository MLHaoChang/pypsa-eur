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
        # moved by #2600 (THD limit clause wording) and #2591 (SCR text "at the PoC" -> "at the connection point"); and #2616 (TRGC clause numbers dropped from the readiness names under a non-TRGC code)
        "scorecard": "8251fc72c95f2807cbb6352225d6904a234bbe4b63b3a7845792602230e6831e",
        # moved by #2600 (THD limit clause wording) and #2591 (SCR text "at the PoC" -> "at the connection point"); and #2616 (TRGC clause numbers dropped from the readiness names under a non-TRGC code)
        "chapter": "0ff6e12c35b0ad0ce5cbdc196555e1aa684cbc0f14c67bf41f2c197c8871b271",
        "settings": "94c9abea905204f610365f212c1c2a80f2ab3578520fd460813fe1ab5e64b67f",
    },
    "us_ieee2800_nerc": {
        # moved by #2591: SCR requirement text "at the PoC" -> "at the connection point"; and #2616: TRGC clause numbers dropped from the readiness names
        "scorecard": "45748f27d84846f5ddb991d0ab75933570b84ea791d9e1346a26ab11db419907",
        # moved by #2591: SCR requirement text "at the PoC" -> "at the connection point"; and #2616: TRGC clause numbers dropped from the readiness names
        "chapter": "e4e8f23fbcd9561a0b615de66361c41e9ff5ce6e771e21e972870546bf4f8353",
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
