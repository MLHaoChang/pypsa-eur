"""DC 05 wiring: every accepted utilisation kind builds, ai_training is pinned to
master's literal values, stored specs stay byte-equal, the compute block is inert,
and a dropped waste_heat_export is reported (GK A W1, W2, W4, W5, W6)."""

from __future__ import annotations

import hashlib
import json
import sys
import pathlib

import numpy as np
import pandas as pd
import pytest

from models import flex_archetypes as F
from models.flex_archetypes import DataCentreLoadSpec
from services import dc_load_profile as P

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parents[1] / "project_templates")
)
import eh_templates as T  # noqa: E402

#: A master-era spec: none of the DC 05 inputs, waste_heat_export at its default.
MASTER_ERA = {
    "phases": [
        {"cod": "2027-01-01", "it_mw": 100},
        {"cod": "2028-01-01", "it_mw": 250},
    ],
    "utilisation": "ai_training",
    "pue_at_design": 1.3,
    "pue_temperature_slope_per_k": 0.02,
    "redundancy": "N+1",
    "critical_share": 0.75,
    "curtailable_share": 0.0,
}
#: Master's sha256 of the same dump with the key still present.
MASTER_DUMP_SHA = "f0ddb7acf4a7c6e959b98ab11e2072861ce5e47f894b0f57fbe08def26e682b5"

IDX = pd.date_range("2027-07-01", periods=24, freq="h")
HOURS = [0, 4, 8, 12, 16, 20]
#: master's hourly_profile (MW) at those hours for IT 100 and 250 MW, ai_training.
MASTER_FACILITY = {
    100.0: [
        120.683333333,
        120.683333333,
        120.683333333,
        124.595203909,
        126.997907378,
        120.683333333,
    ],
    250.0: [
        301.708333333,
        301.708333333,
        301.708333333,
        311.488009773,
        317.494768445,
        301.708333333,
    ],
}


def spec(**over):
    return DataCentreLoadSpec.model_validate({**MASTER_ERA, **over})


@pytest.mark.parametrize("it", [100.0, 250.0])
def test_ai_training_hourly_series_is_masters_literal_values(it):
    got = P.hourly_profile(spec(), IDX, it)[HOURS]
    assert got == pytest.approx(MASTER_FACILITY[it], abs=1e-8)


def test_master_era_spec_dumps_and_hashes_to_masters_literal():
    d = spec().model_dump(mode="json")
    assert d["waste_heat_export"] is False  # kept, as master dumped it
    assert "workload_mix" not in d and "compute" not in d
    assert (
        hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()
        == MASTER_DUMP_SHA
    )


@pytest.mark.parametrize("kind", ["ai_training", "inference", "mixed", "flat"])
def test_every_accepted_kind_builds_through_the_template_check(kind):
    s = T.dc_load_spec("eh_datacenter", {"utilisation": kind})
    assert s.utilisation == kind


def test_kinds_change_the_series_ai_training_does_not():
    base = P.utilisation(spec(), IDX)
    for kind in ("inference", "mixed", "flat"):
        assert not np.allclose(P.utilisation(spec(utilisation=kind), IDX), base)


def test_waste_heat_export_true_is_stored_and_ledgered_as_not_modelled():
    s = spec(waste_heat_export=True)
    assert (
        s.model_dump(mode="json")["waste_heat_export"] is True
    )  # stored, as master did
    rows = P.ledger(s, None)
    assert any("waste heat export is not modelled" in r["item"] for r in rows)


def test_waste_heat_export_false_says_nothing():
    assert not any(
        "waste heat" in r["item"] for r in P.ledger(spec(waste_heat_export=False), None)
    )
    assert not any("waste heat" in r["item"] for r in P.ledger(spec(), None))


@pytest.mark.parametrize("junk", ["maybe", [1], {"a": 1}, 2])
def test_waste_heat_export_junk_is_refused_by_name(junk):
    with pytest.raises(Exception, match="waste_heat_export"):
        spec(waste_heat_export=junk)


def test_compute_block_counts_must_match_phases():
    with pytest.raises(Exception, match="one count per phase"):
        spec(
            compute={
                "kw_per_accelerator": 1.5,
                "utilisation": 0.8,
                "accelerator_counts": [1000],
            }
        )


def test_compute_block_leaves_the_lp_load_unchanged():
    comp = {
        "kw_per_accelerator": 1.5,
        "utilisation": 0.8,
        "accelerator_counts": [1000, 9999999],
    }
    a, b = spec(), spec(compute=comp)
    assert np.array_equal(
        P.hourly_profile(a, IDX, 100.0), P.hourly_profile(b, IDX, 100.0)
    )
    from services import dc_it_energy as E

    ea = E.it_energy(a, IDX, 1.0)
    eb = E.it_energy(b, IDX, 1.0)
    assert ea.periods.equals(eb.periods)
    assert eb.phases[0]["compute_it_mw"] == pytest.approx(1.2)


def _fingerprint(n, tid, tmp_path):
    from types import SimpleNamespace

    from services.workflow_tools import _network_input_fingerprint

    return _network_input_fingerprint(
        SimpleNamespace(
            network=n,
            solver_state={"solver_config": T.solver_config(tid)},
            user_ts={},
            storage_dir=str(tmp_path),
        )
    )


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_compute_block_feeds_no_solve_input(tmp_path, tid):
    n_ph = len(T.dc_load_spec(tid, {}).phases)
    comp = {
        "kw_per_accelerator": 1.5,
        "utilisation": 0.8,
        "accelerator_counts": [10000.0] * n_ph,
    }
    other = {**comp, "accelerator_counts": [123456.0] * n_ph}
    a = T.dc_load_spec(tid, {"compute": comp})
    b = T.dc_load_spec(tid, {"compute": other})
    c = T.dc_load_spec(tid, {})
    nets = [T.BUILDERS[tid](load_spec=s) for s in (a, b, c)]
    fps = [_fingerprint(n, tid, tmp_path) for n in nets]
    assert fps[0] == fps[1] == fps[2]
    for i, s in enumerate((a, b, c)):
        T.write_sidecars(tmp_path / str(i), tid, load_spec=s)
    for name in (
        T.SOLVER_FILE,
        *([T.ISLAND_FILE] if (tmp_path / "0" / T.ISLAND_FILE).exists() else []),
    ):
        assert (
            (tmp_path / "0" / name).read_bytes()
            == (tmp_path / "1" / name).read_bytes()
            == (tmp_path / "2" / name).read_bytes()
        )


def test_form_word_map_keys_equal_the_engine_utilisation_values():
    """The Workload select's keys (frontend dcLoadForm.ts) are the schema's values."""
    import re
    from typing import get_args

    from models.flex_archetypes import UtilisationKind

    ts = (
        pathlib.Path(__file__).resolve().parents[2]
        / "frontend/src/pages/hubDesign/dcLoadForm.ts"
    ).read_text()
    block = ts.split("export const UTILISATION_OPTIONS")[1].split(
        "/** The assumed shape inputs"
    )[0]
    keys = re.findall(r"\['(\w+)', '[^']+'\]", block)
    assert keys == list(get_args(UtilisationKind))


def test_mismatch_threshold_is_the_same_in_form_and_engine():
    import re

    from services.dc_compute import MISMATCH_NOTE_ABOVE

    ts = (
        pathlib.Path(__file__).resolve().parents[2]
        / "frontend/src/pages/hubDesign/dcLoadForm.ts"
    ).read_text()
    assert (
        float(re.search(r"MISMATCH_NOTE_ABOVE = ([\d.]+)", ts).group(1))
        == MISMATCH_NOTE_ABOVE
    )


def test_more_counts_than_phases_is_refused():
    comp = {
        "kw_per_accelerator": 1.5,
        "utilisation": 0.8,
        "accelerator_counts": [1000, 2000, 3000],
    }
    with pytest.raises(Exception, match="one count per phase"):
        spec(compute=comp)


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_compute_block_leaves_the_investment_case_digest_unchanged(tmp_path, tid):
    from services.finance.investment_case_runner import assumptions_digest

    n_ph = len(T.dc_load_spec(tid, {}).phases)
    comp = {
        "kw_per_accelerator": 1.5,
        "utilisation": 0.8,
        "accelerator_counts": [10000.0] * n_ph,
    }

    def digest(raw, where):
        T.write_sidecars(tmp_path / where, tid, load_spec=T.dc_load_spec(tid, raw))
        cfg = json.loads((tmp_path / where / T.SOLVER_FILE).read_text())
        rest = {k: v for k, v in cfg.items() if k not in ("finance", "commercial")}
        return assumptions_digest(
            finance=cfg.get("finance"),
            commercial=cfg.get("commercial"),
            dispatch=None,
            packs={},
            solver=rest,
        )[0]

    assert digest({"compute": comp}, "a") == digest({}, "b")


def _unread_rows(s):
    return [
        (r["item"], r["value"], r["note"])
        for r in P.ledger(s, None)
        if r["item"].startswith("ignored:") and "waste" not in r["item"]
    ]


def test_removed_fields_are_gone_from_the_schema_and_the_ledger():
    # DC 05e: nothing reads them, so the spec no longer takes them and the ledger no
    # longer echoes them as ignored.
    assert "workload_shift_window_h" not in F.DataCentreLoadSpec.model_fields
    assert not {"power_mw", "fuel_price_ref"} & set(F.GensetSpec.model_fields)
    assert _unread_rows(spec()) == []
    assert _unread_rows(spec(gensets=[{"fuel": "gas"}])) == []


def test_stored_spec_with_the_removed_keys_loads_and_dumps_without_them():
    old = spec(
        workload_shift_window_h=6.0,
        gensets=[{"power_mw": 2.0, "fuel": "gas", "fuel_price_ref": {"id": "x"}}],
    )
    clean = spec(gensets=[{"fuel": "gas"}])
    assert old.model_dump(mode="json") == clean.model_dump(mode="json")
    assert _unread_rows(old) == []


def test_stored_two_gensets_load_the_first_and_the_ledger_counts_the_rest():
    s = spec(
        gensets=[{"power_mw": 2.0, "fuel": "diesel"}, {"power_mw": 3.5, "fuel": "gas"}]
    )
    assert [g.fuel for g in s.gensets] == ["diesel"]
    assert "legacy_gensets_dropped" not in s.model_dump(mode="json")
    assert _unread_rows(s) == [
        (
            "ignored: stored gensets after the first are not modelled",
            "1 more",
            "as stored; the spec takes one genset: later ones in a stored spec are dropped "
            "on load, refused on a new write, and read by no solve",
        )
    ]


def test_specs_with_zero_or_one_genset_have_no_genset_rows():
    assert _unread_rows(spec()) == []
    assert _unread_rows(spec(gensets=[{"fuel": "gas"}])) == []
    one = spec(gensets=[{"fuel": "gas"}])
    assert "legacy_gensets_dropped" not in one.model_fields_set


@pytest.mark.parametrize(
    "body, field",
    [
        ({"workload_shift_window_h": 6.0}, "dc_load.workload_shift_window_h"),
        ({"legacy_gensets_dropped": 1}, "dc_load.legacy_gensets_dropped"),
        ({"gensets": [{"fuel": "gas"}, {"fuel": "gas"}]}, "dc_load.gensets"),
        ({"gensets": [{"power_mw": 2.0}]}, "dc_load.gensets.0.power_mw"),
        (
            {"gensets": [{"fuel_price_ref": {"id": "x"}}]},
            "dc_load.gensets.0.fuel_price_ref",
        ),
    ],
)
def test_a_new_write_refuses_the_removed_keys_by_name(body, field):
    from services.dc_load_profile import DcLoadError

    with pytest.raises(DcLoadError) as exc:
        T.dc_load_spec("eh_datacenter", body)
    assert exc.value.field == field


def test_a_dumped_spec_goes_back_through_the_write_path():
    # An edit re-checks the stored dump, which carries the removed key as null.
    first = T.dc_load_spec("eh_datacenter", {"gensets": [{"fuel": "gas"}]})
    d = first.model_dump(mode="json")
    assert d["workload_shift_window_h"] is None
    again = T.dc_load_spec("eh_datacenter", d).model_dump(mode="json")
    assert again["gensets"] == d["gensets"] and again["workload_shift_window_h"] is None
