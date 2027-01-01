# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Pin of the hub run files (DC review 09, GK A ask 7).

The ratings work adds ``campus_lf_line.csv`` to a sized run and must leave
every other file of prepare -> rank -> size -> invest as master wrote it
before the change. The literal hashes below were computed on master
(a812e21e) with :func:`run_hashes`, in a fresh worktree, with and without a
cable. They hash the content, not the bytes: floats are written to six
significant digits, so a solver's last-digit noise between platforms does
not move them, and a changed figure does. ``campus_manifest.json`` is
pinned without ``network_path`` and ``network_sha256``, which name the
temporary network file of each run.

E9-01 (the sizing judges every hour) changed five of them on purpose: the
per-hour PCC, bus and reactive tables hold more hours, and both compliance
tables count them. The sizes, the purchases and
their cost are still the ones of a812e21e.

``campus_invest_scope.json`` is pinned again since it holds the distance to the
reactive limit (CAP-RESERVE-1). ``campus_compliance_invested.csv`` too: a purchase is
judged at every hour, so its rows count 12 hours and no longer say "chosen hours only".

`campus_invest_scope.json` is pinned again since it names the rule that judges cables
(``cable_judging``), so that a run judged before it reads as out of date.

Issue 24 gave the switchgear row a sentence in place of a Python list. The
hash is taken with that one sentence put back, so everything else in the
compliance files is still held to master's pins. The same holds for the
reason of a cable need that no library cable meets, which now names the
equipment schedule's checks (engine check E2-10).

E6-10 (one rule for switchgear bays) adds ``campus_feeder_currents.csv`` and
changes the purchase table: in the hub the transformer (1617 A with the
margin) and the load (1444 A) need two bays of 1250 A each, 4 -> 6 bays at
45,800 EUR, and the cost table follows. With the cable the counts and costs
stay, as its three runs share two bays; only the reason is new. The pins of
those three files are from that change, everything else is master's.

E6-09 (step B) adds the count ``not_costed`` to ``campus_invest_scope.json``. The hash is taken without it, and the
count is tested by itself: in the hub every item has a cost. With the cable
no library cable carries the current, so that need has empty costs where it had
0: the pin of its purchase table is from that change, and with the 0 put back
it is the one from before (8f92bcc88f8adfd7).

Changed since: ``campus_short_circuit.csv`` (E2-08) has the minimum at the end
temperature (``ikss_min_end_ka``), and the cable's own minimum is a little lower.

The draft writes ``p_existing_mw`` of each unit since a board that stands is charged only for the bays the design
adds, and a board's row names the grid fault level it rests on. The hashes are taken without the two, and both are
tested by themselves.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pandas as pd
import pytest
import yaml

_CABLE_CHECKS = ", at 80% of its rated current as laid, within the voltage drop and the short-circuit withstand"

#: Library review G3 and G4 (#3604) added a scope sentence to seven clauses of the European grid-code profile
#: (the profile's new ``notes`` text reaches no run file). The hash is taken with both sentences left out, so
#: the values, sources and every other word of the requirement files are still held to master's pins.
_SCOPE_SENTENCES = (
    "; that is the demand side: the RfG binds generating modules from type A on any grid (Art. 13(1)(a))",
    "; that is the demand side: the RfG binds type D generating modules on any grid (Art. 16(2)(a))",
    "; the DCC binds new sites connected to the transmission system (Art. 3(1)); on a distribution grid the "
    "value is indicative and the national rule decides",
    "; for PV; the RfG leaves storage out (Art. 3(2)(d), except pump storage), so for the battery the national "
    "rule decides and this is the nearest analogue",
)
_REQUIREMENT_FILES = {"campus_requirement.json", "campus_reported_requirements.json"}


def _before_the_scope_sentences(x):
    if isinstance(x, str):
        for s in _SCOPE_SENTENCES:
            x = x.replace(s, "")
        return x
    if isinstance(x, dict):
        return {k: _before_the_scope_sentences(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_before_the_scope_sentences(v) for v in x]
    return x


#: Files a run gains with the ratings work, with the bay rule and with the sizing of every hour; everything else is pinned.
NEW_FILES = {
    "campus_lf_line.csv",
    "campus_feeder_currents.csv",
    "campus_hours.json",
    "campus_load_demands.csv",
    "campus_reactive_dispatch.json",
    "campus_study_hours.csv",
    "campus_workers.json",
}
_VOLATILE = {
    "campus_manifest.json": (
        "network_path",
        "network_sha256",
        "load_demands",
        "branch_years",
        "years_rule",
    ),
    "campus_invest_scope.json": ("not_costed",),
}


def _canon(x):
    if isinstance(x, float):
        return float(f"{x:.6g}")
    if isinstance(x, dict):
        return {str(k): _canon(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_canon(v) for v in x]
    return x


def _before_issue_24(x):
    """``no rating for ['A', 'B']``, as master wrote ``No rating for buses “A” and “B”``."""
    if not isinstance(x, str) or not re.match("No rating for bus(es)? “", x):
        return x
    return f"no rating for {re.findall('“(.*?)”', x)}"


GRID_NOTE = r"(?:\. )?Rests on a grid fault level of at most [\d,]+ MVA. Ask the grid operator for the highest value"


def _without_existing(spec: dict) -> None:
    for u in spec["campus"]["units"].values():
        u.pop("p_existing_mw", None)


def content_hash(path: Path, *, original_campus: dict) -> str:
    if path.suffix == ".csv":
        df = pd.read_csv(path)
        if path.name.startswith("campus_compliance"):
            df = df.map(_before_issue_24).map(_before_the_scope_sentences)
        if path.name == "campus_investment.csv":
            df = df.map(
                lambda x: x.replace(_CABLE_CHECKS, "") if isinstance(x, str) else x
            )
            df["reason"] = df["reason"].str.replace(GRID_NOTE, "", regex=True)
        text = df.to_csv(index=False, float_format="%.6g")
    elif path.suffix in (".json", ".yaml"):
        data = (json.loads if path.suffix == ".json" else yaml.safe_load)(
            path.read_text()
        )
        for key in _VOLATILE.get(path.name, ()):
            data.pop(key, None)
        if path.name == "campus_manifest.json":  # it holds the hash of the campus file
            original = yaml.safe_dump(original_campus, sort_keys=False).encode()
            assert data["campus_sha256"] == hashlib.sha256(original).hexdigest(), (
                "campus_sha256"
            )
            spec = yaml.safe_load(path.with_name("campus.yaml").read_text())
            _without_existing(spec)
            text = yaml.safe_dump(spec, sort_keys=False)
            data["campus_sha256"] = hashlib.sha256(text.encode()).hexdigest()
        if path.suffix == ".yaml":
            _without_existing(data)
        if path.name in _REQUIREMENT_FILES:
            data = _before_the_scope_sentences(data)
        text = json.dumps(_canon(data), sort_keys=True)
    else:
        raise AssertionError(f"no content hash for {path.name}")
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _v(x):
    return {"value": x, "source": "assumed"}


def _as_assumed(x):
    """The marks a draft gave when the hashes were made (E7-07): the pin shows that nothing else in it changed."""
    if isinstance(x, dict):
        return (
            _v(x["value"])
            if set(x) == {"value", "source"}
            else {k: _as_assumed(v) for k, v in x.items()}
        )
    return x


def run_hashes(tmp: Path, cabled: bool) -> dict[str, str]:
    from gridspine.drivers.campus_study import (
        draft_from_project,
        invest_campus,
        prepare_campus,
        rank_campus,
        size_campus,
    )
    from tests.gridspine.test_campus_hourly import solved_hub

    nc = tmp / "n.nc"
    solved_hub(periods=[2030, 2040]).export_to_netcdf(str(nc))
    spec = _as_assumed(draft_from_project(nc).spec)
    # The draft's load power factor when the hashes were made. The pin is of the study, not of that default.
    spec["campus"]["units"]["DC_LOAD"]["pf"] = _v(0.98)
    # So had the draft no build years then; every branch here stands from the first period (E3-14).
    for branch in (
        *spec["campus"]["transformers"].values(),
        *spec["campus"].get("cables", {}).values(),
    ):
        assert branch.pop("build_year") == _v(0)
    if cabled:
        c = spec["campus"]
        c["buses"]["MV2"] = {"vn_kv": 20.0}
        c["cables"] = {
            "CB1": {
                "from_bus": "MV",
                "to_bus": "MV2",
                "length_km": _v(1.5),
                "r_ohm_per_km": _v(0.125),
                "x_ohm_per_km": _v(0.11),
                "c_nf_per_km": _v(300.0),
                "max_i_ka": _v(0.4),
                "parallel": 3,
            }
        }
        c["units"]["DC_LOAD"]["bus"] = "MV2"
    run = tmp / "run"
    prepare_campus(run, spec, nc)
    rank_campus(run, k=1)
    size_campus(run)
    invest_campus(run)
    return {
        f.name: content_hash(f, original_campus=spec) for f in sorted(run.iterdir())
    }


# E9-01: the investment is judged at every hour, so its dispatch table has every hour, its scope says how
# many, and the run notes the processes used. The purchases, the cost and the verdicts here are as before.
MASTER = {
    False: {
        "campus.yaml": "84e15adf89828cd6",
        "campus_compliance.csv": "4785df5c51fbf9f5",
        "campus_compliance_invested.csv": "1e9f894c8cc6694c",
        "campus_cost.csv": "28c22894909ddd5b",
        "campus_hourly.csv": "2e8f3414f964249e",
        "campus_invest_dispatch.csv": "c834807693a8058b",
        "campus_invest_history.csv": "c6078fd66c944338",
        "campus_invest_scope.json": "819a3a5602a87c05",
        "campus_invest_taps.csv": "52b585d00d11e42b",
        "campus_invested.yaml": "6f5a2243bebf5f3b",
        "campus_investment.csv": "7d16bcf204cb9fbb",
        "campus_lf_bus.csv": "df2e20fa4eca9c57",
        "campus_lf_pcc.csv": "3a2eac051788b936",
        "campus_lf_trafo.csv": "a585efe1f5e212c9",
        "campus_manifest.json": "c1a9d2322ea9626d",
        "campus_metrics.csv": "df51313862dbfe8e",
        "campus_pcc.csv": "26c86d86f697296d",
        "campus_reactive.csv": "ff8a2aa53b7d9131",
        "campus_reported_requirements.json": "700196ca79a9dfae",
        "campus_requirement.json": "54c5cf021141b40d",
        "campus_selected.csv": "7c6bd957dc229506",
        "campus_short_circuit.csv": "5931dc8a828d648f",
        "campus_sizing_compensation.csv": "3090c7f548810417",
        "campus_sizing_trafo.csv": "bf0e05bf9c738699",
    },
    True: {
        "campus.yaml": "d688948fdd1b5f6c",
        "campus_compliance.csv": "472e128e086d6d6c",
        "campus_compliance_invested.csv": "43393102956aa436",
        "campus_cost.csv": "346e7bc713cbbcf0",
        "campus_hourly.csv": "2e8f3414f964249e",
        "campus_invest_dispatch.csv": "c834807693a8058b",
        "campus_invest_history.csv": "c6078fd66c944338",
        "campus_invest_scope.json": "6e60f75a13a78b55",
        "campus_invest_taps.csv": "52b585d00d11e42b",
        "campus_invested.yaml": "0cb841bf1d3dbc79",
        "campus_investment.csv": "866c30e781fb1dbf",
        "campus_lf_bus.csv": "e1ae3d91122faf5b",
        "campus_lf_pcc.csv": "ea633a0f65b7d384",
        "campus_lf_trafo.csv": "1a73b808b72eb918",
        "campus_manifest.json": "df64bfbccb9a9347",
        "campus_metrics.csv": "df51313862dbfe8e",
        "campus_pcc.csv": "26c86d86f697296d",
        "campus_reactive.csv": "8e6b9d66ffd408f6",
        "campus_reported_requirements.json": "700196ca79a9dfae",
        "campus_requirement.json": "54c5cf021141b40d",
        "campus_selected.csv": "7c6bd957dc229506",
        "campus_short_circuit.csv": "fcd82e78b1a7438f",
        "campus_sizing_compensation.csv": "3090c7f548810417",
        "campus_sizing_trafo.csv": "2fca442a6fa7d81a",
    },
}


@pytest.mark.parametrize("cabled", [False, True], ids=["hub", "hub_with_cable"])
def test_the_run_files_are_as_master_wrote_them(tmp_path, cabled):
    got = run_hashes(tmp_path, cabled)
    scope = json.loads((tmp_path / "run" / "campus_invest_scope.json").read_text())
    assert scope["not_costed"] == int(cabled)
    assert NEW_FILES <= set(got)
    assert {k: v for k, v in got.items() if k not in NEW_FILES} == MASTER[cabled]
    units = yaml.safe_load((tmp_path / "run" / "campus.yaml").read_text())["campus"][
        "units"
    ]
    assert {k: "p_existing_mw" in u for k, u in units.items()} == {
        k: u["kind"] != "load" for k, u in units.items()
    }
    bought = pd.read_csv(tmp_path / "run" / "campus_investment.csv")
    boards = bought[
        bought["need"].str.startswith("switchgear") & bought["library_id"].notna()
    ]
    assert len(boards) and boards["reason"].str.contains(GRID_NOTE).all()


def test_a_corrupt_campus_manifest_digest_is_not_normalized(tmp_path):
    spec = {"campus": {"units": {"load": {"p_existing_mw": {"value": 2}}}}}
    (tmp_path / "campus.yaml").write_text(yaml.safe_dump(spec, sort_keys=False))
    manifest = tmp_path / "campus_manifest.json"
    manifest.write_text(json.dumps({"campus_sha256": "0" * 64}))
    with pytest.raises(AssertionError, match="campus_sha256"):
        content_hash(manifest, original_campus=spec)
