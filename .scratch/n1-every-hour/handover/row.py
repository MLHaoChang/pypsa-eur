# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import json, sys
from pathlib import Path
import pandas as pd
from services.adequacy import grid_readiness as G
from services import campus_electrical_service as ce

S = Path(__file__).parent
run = S / "campus/run"
meta = json.loads((run / ce.PLANNING_META).read_text())
t = pd.read_csv(run / "campus_planning.csv")
v, note = G._planning_counts(meta, t)
row = G._row(
    G.PLANNING_ID,
    G._PLANNING_REQ,
    limit=None,
    unit="violations",
    section="connection",
    target=G._target("connection"),
    source="EU RfG and DCC: thermal, voltage and angle limits after each contingency",
    project_value=meta["failures"],
    verdict=v,
    assumed=True,
    note=f"Contingencies from {meta['source']}. {note}",
)
d = json.loads((S / "state.json").read_text().replace("NaN", "null"))
d["row"] = row
(S / "state2.json").write_text(json.dumps(d, default=str))
print(row["note"])
