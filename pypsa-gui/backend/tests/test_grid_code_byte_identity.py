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
    settings = ce._settings(
        {"k": 1}, ce.profiles(project), *([project] if _takes_project() else [])
    )
    # E2-10 added the usable cable current; every other setting is still master's, byte for byte.
    assert settings.pop("cable_derating") == 0.8
    return {
        # Coherence 07 added the card's one `count`; every other key is still master's, byte for byte.
        "scorecard": _sha({k: v for k, v in card.items() if k != "count"}),
        "chapter": _sha(payload),
        "settings": _sha(settings),
    }


def _takes_project() -> bool:
    import inspect

    return "project" in inspect.signature(ce._settings).parameters


MASTER = {
    None: {
        # moved by #2600 (THD limit clause wording) and #2591 (SCR text "at the PoC" -> "at the connection point"); and #2616 (TRGC clause numbers dropped from the readiness names under a non-TRGC code); and #2889 (DC40C-RAMP: with no ledger row the PoC ramp is the PQ profile's 30 MW/min, not 10 % of the connection); and #3198 (E6-03: the two distortion rows read all of the site's equipment, not the drives and heaters alone); and #3291 (the N-1 row's source says "on the campus as described, without the purchases"); and #3273 (E6-01: the reactive range row is judged from the campus study, so before any run it is not checked)
        "scorecard": "cdd58ce178eb8dea37154283cbae22ceed04059837a8f53d0b34e2cadd128d57",
        # moved by #2600 (THD limit clause wording) and #2591 (SCR text "at the PoC" -> "at the connection point"); and #2616 (TRGC clause numbers dropped from the readiness names under a non-TRGC code); and #2889 (DC40C-RAMP: with no ledger row the PoC ramp is the PQ profile's 30 MW/min, not 10 % of the connection); and #3198 (E6-03: the two distortion rows read all of the site's equipment, not the drives and heaters alone); and #3291 (the N-1 row's source says "on the campus as described, without the purchases")
        "chapter": "37d4550132998ce4533f3e461f3e97c44d1e8adcf43b5b13c9b65f85a1675290",
        "settings": "94c9abea905204f610365f212c1c2a80f2ab3578520fd460813fe1ab5e64b67f",
    },
    "us_ieee2800_nerc": {
        # moved by #2591: SCR requirement text "at the PoC" -> "at the connection point"; and #2616: TRGC clause numbers dropped from the readiness names; and #2889 (DC40C-RAMP: with no ledger row the PoC ramp is the PQ profile's 30 MW/min, not 10 % of the connection); and #3198 (E6-03: the two distortion rows read all of the site's equipment, not the drives and heaters alone); and #3291 (the N-1 row's source says "on the campus as described, without the purchases"); and #3273 (E6-01: the reactive range row is judged from the campus study, so before any run it is not checked)
        "scorecard": "7dd1d0d00b4ab8966d645f81e75730c8dde89bf86622e9331c994abc686ab12e",
        # moved by #2591: SCR requirement text "at the PoC" -> "at the connection point"; and #2616: TRGC clause numbers dropped from the readiness names; and #2889 (DC40C-RAMP: with no ledger row the PoC ramp is the PQ profile's 30 MW/min, not 10 % of the connection); and #3198 (E6-03: the two distortion rows read all of the site's equipment, not the drives and heaters alone); and #3291 (the N-1 row's source says "on the campus as described, without the purchases")
        "chapter": "e79f8510dc8cac8bfb7eae7ec7896e27870c5bb67103cd11b6bdddd988f99fd5",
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
