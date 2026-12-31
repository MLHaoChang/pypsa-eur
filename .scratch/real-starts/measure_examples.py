# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The measurement behind the examples table: copy to pypsa-gui/backend/tests/ and run, alone on the machine,

    TIDS=eh_ammonia_staged,eh_concentrator_staged pytest -p no:cacheprovider -q -s tests/<this file>

Each line starting with Q is: template, plan cost, cost of the site as it stands, NPV before tax, after tax,
NPV before tax without end value, IRR, LCOE (nominal), the precision flags, seconds for the plan and for the case.
"""

import os
import time

import pytest


@pytest.mark.parametrize("TID", os.environ["TIDS"].split(","))
def test_n(reset_backend, monkeypatch, tmp_path, TID):
    from services.finance.engine import run_case
    from services.finance.packs.base import load_pack
    from tests import test_eh_staged_hubs as H

    t = time.time()
    n, cfg, st = H._solve(TID, monkeypatch, tmp_path)
    t1 = time.time()
    b, case = H._h2_case(n, cfg, st)
    f = case.inputs
    m = run_case(
        case,
        load_pack(f.tax_pack_id, as_of=f.financial_close) if f.tax_pack_id else None,
    ).metrics
    flags = [
        x for x in (getattr(case, "flags", None) or []) if "plan_precision" in str(x)
    ]
    print(
        "Q",
        TID,
        n.objective,
        b.network.objective,
        m["project_pre_tax_npv"],
        m["project_post_tax_npv"],
        m["project_pre_tax_npv_without_end_value"],
        m.get("project_pre_tax_irr"),
        m["lcoe_nominal_per_mwh"],
        flags,
        "plan_s",
        round(t1 - t),
        "case_s",
        round(time.time() - t1),
    )
