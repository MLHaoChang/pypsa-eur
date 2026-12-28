# ruff: noqa  (audit repro script, run by hand)
import sys

sys.path[:0] = ["/home/user/pypsa-eur/pypsa-gui/backend", "/home/user/pypsa-eur"]
from project_templates import eh_templates as T

for k, v in T.TEMPLATE_META.items():
    print(
        ">>",
        k,
        v.get("archetype"),
        v.get("stages"),
        v.get("dtc_attribution"),
        v.get("pack_overrides"),
    )
