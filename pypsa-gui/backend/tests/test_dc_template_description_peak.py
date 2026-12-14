# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The staged data-centre template's description says why the site peak is above the IT figures (DC COH 10)."""

import json
from pathlib import Path

TEMPLATE = (
    Path(__file__).resolve().parents[1]
    / "project_templates"
    / "eh_datacenter_staged"
    / "eh_template.json"
)


def test_description_explains_peak_versus_it():
    desc = json.loads(TEMPLATE.read_text())["description"]
    assert "IT load times PUE" in desc
    assert "above the IT figures" in desc
