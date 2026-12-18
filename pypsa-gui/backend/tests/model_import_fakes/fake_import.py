"""A fake model importer: the file's first word says what it does (tests only)."""

from __future__ import annotations

import time

import pypsa

from gridspine.ingest.import_result import (
    Assumed,
    ImportFormatError,
    ImportReport,
    ImportResult,
    Suggestion,
    Unmapped,
)


def read_fake(paths, options):
    word = paths[0].read_text().split()[0] if paths[0].read_text().split() else ""
    if word == "refuse":
        raise ImportFormatError(f"{paths[0].name} is not a fake model")
    if word == "boom":
        raise RuntimeError("the reader broke")
    if word == "sleep":
        time.sleep(120)
    if word == "eat":
        hog = bytearray(8 * 1024 * 1024 * 1024)  # past the child's address-space limit
        del hog
    n = pypsa.Network(name=str(options.get("model") or "Fake grid"))
    n.add("Bus", ["North", "South"], v_nom=110.0)
    n.add("Line", "North-South", bus0="North", bus1="South", x=0.1, s_nom=100.0)
    if word == "flagged":  # an out-of-range value and a min above max (01a-3b)
        n.buses.loc["South", "v_nom"] = 0.0
        n.add("Generator", "G1", bus="North", p_nom_min=10.0, p_nom_max=5.0)
    report = ImportReport(
        source_format="fake",
        source_files=[p.name for p in paths],
        counts={"Buses": 2, "Lines": 1},
        unmapped=[Unmapped("Relay R1", "protection relays are not modelled")],
        assumed=[
            Assumed("Line North-South", "Thermal rating", 100.0, "the file gives none")
        ],
    )
    # project-io 05: one to accept, one advice only. "suggest3" also resolves an
    # Assumed row; "shadowed" gives G1 a time-varying p_min_pu, so apply refuses.
    if word in ("suggest", "suggest2", "suggest3", "shadowed"):
        n.add("Generator", ["G1", "G2"], bus="North", p_nom=100.0)
        n.add("StorageUnit", "S1", bus="North", p_nom=10.0)
        report.unmapped.append(
            Unmapped("Generator G1 (Min Stable)", "needs unit commitment")
        )
        resolves = ["Generator G1 (Min Stable)"]
        if word == "suggest3":
            report.assumed.append(
                Assumed("Generator G1", "Unit commitment", False, "the file gives none")
            )
            resolves.append("Generator G1: Unit commitment")
        if word == "shadowed":
            n.set_snapshots(range(2))
            n.generators_t.p_min_pu["G1"] = [0.1, 0.2]
        report.suggestions += [
            Suggestion(
                target="G1",
                parameter="minimum stable level",
                current=0.0,
                proposed=0.4 if word == "suggest" else 0.5,
                why="the file gives 40 %",
                source="Fake Min Stable",
                confidence="high",
                change={
                    "component": "Generator",
                    "name": "G1",
                    "attrs": {
                        "p_min_pu": 0.4 if word == "suggest" else 0.5,
                        "committable": True,
                    },
                },
                resolves=resolves,
            ),
            Suggestion(
                target="G2",
                parameter="ramp limit",
                current=None,
                proposed=0.2,
                why="the file gives a ramp in MW/min",
                source="Fake Ramp",
                confidence="medium",
            ),
            # Out of the app's range (a standing loss above 1): the import refuses it.
            Suggestion(
                target="S1",
                parameter="standing loss",
                current=0.0,
                proposed=1.5,
                why="a test of the range check",
                source="Fake",
                confidence="low",
                change={
                    "component": "StorageUnit",
                    "name": "S1",
                    "attrs": {"standing_loss": 1.5},
                },
            ),
        ]
    sidecars = {"psse_case.json": {"buses": 2}}
    if word == "meta":
        sidecars["metadata.json"] = {"bus_count": 99}
    if word == "importmeta":
        sidecars["metadata.json"] = {
            "import": {"format": "fake", "names": {"North": "N1"}}
        }
    if word == "ownmeta":
        sidecars["metadata.json"] = {"scenario_type": "planning"}
    if word == "stray":
        sidecars["notes.json"] = {"x": 1}
    return ImportResult(network=n, report=report, sidecars=sidecars)
