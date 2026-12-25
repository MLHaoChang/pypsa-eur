# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Turn the saved study of ``Data centre 2`` into one saved before PR 3060, for the 5-* shots:
no marker in the file, no reason in the cost per MWh, and master's figure (500.6).
"""

import pathlib
import pickle
import sys

made = 0
for path in pathlib.Path(sys.argv[1]).rglob("results_state.pkl"):
    raw = pickle.loads(path.read_bytes())
    data = raw["data"]
    report = data.get("eh_reference_design_report") or {}
    if report.get("archetype") is None or "ens_by_carrier_mwh" in (
        report["sections"]["multi_energy"]["payload"] or {}
    ):
        continue  # the hydrogen hub
    raw.pop("cost_basis", None)
    for rep in (report, data["eh_study_record"]["report"]):
        for tea in (rep["tea"], rep["sections"]["tea"]["payload"]):
            tea["lcoe_eur_per_mwh"] = 500.6
            tea.pop("lcoe_status", None), tea.pop("lcoe_note", None)
        rep["sections"]["tea"].update(status="ok", note=None)
        rep["completeness"]["tea"] = "ok"
    system = report["sections"]["target"]["payload"]["system"]
    print("made old:", path, "ENS MWh", system["achieved_ens_mwh"])
    path.write_bytes(pickle.dumps(raw))
    made += 1
if not made:
    sys.exit(f"no saved study under {sys.argv[1]}")
