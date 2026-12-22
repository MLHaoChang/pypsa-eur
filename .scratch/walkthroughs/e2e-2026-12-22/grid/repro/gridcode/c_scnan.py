# ruff: noqa: E402, E731, F403, F405, F811, F841
import logging

logging.disable(50)
from gridspine.ingest.campus import build_campus
from gridspine.static.campus_sc import campus_fault_levels, judge
from tests.gridspine.test_campus import campus_spec, t

print(judge(float("nan"), float("nan"), 25.0, 50))
s = campus_spec()
s["campus"]["buses"]["MVX"] = {"vn_kv": 20.0, "ik_rated_ka": t(25.0)}
try:
    print(
        campus_fault_levels(
            build_campus(s), {"DC_LOAD", "BESS1", "PV1", "GEN1"}
        ).to_string()
    )
except Exception as e:
    print(type(e).__name__, e)
