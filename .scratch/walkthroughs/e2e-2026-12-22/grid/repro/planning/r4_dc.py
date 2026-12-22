# ruff: noqa: E402, E731, F403, F405, F811, F841
import copy
import warnings

from common import *

warnings.filterwarnings("ignore")
import logging

logging.disable(50)
from gridspine.schema.dispatch import *
from gridspine.static.capacity import *
from gridspine.static.capacity import _headroom
from gridspine.static.loadflow import apply_snapshot
from gridspine.static.lodf import dc_base, dc_loading_pct

run = D / "run4"
if not (run / "dispatch.csv").exists():
    from gridspine.drivers.year_study import dispatch_year

    dispatch_year(run, hours=24, window=24, overlap=0)
d = validate_dispatch(pd.read_csv(run / "dispatch.csv"))
l = validate_loads(pd.read_csv(run / "loads.csv"))
net = load_case39_res()
reg = registry_from_net(net)
for h in (3, 8, 12, 19):
    apply_snapshot(net, d, l, hour=h, registry=reg)
    for kind in KINDS:
        room = _headroom(net, kind).sum()
        dc = capacity_dc(net, list(net.bus.name), kind)
        worst = []
        for bus, r in dc.iterrows():
            if r.dc_binding_element is None or r.dc_binding_preexisting:
                continue
            w = copy.deepcopy(net)
            apply_connection(w, bus, r.dc_estimate_mw, kind)
            st = dc_base(w)
            ids = [
                f"{k.from_bus}-{k.to_bus}-{k.ckt}" for k in st.branch_keys.itertuples()
            ]
            f = st.flows_mw
            if r.dc_binding_contingency:
                k = ids.index(r.dc_binding_contingency)
                f = f + st.lodf[:, k] * f[k]
            worst.append(
                (
                    bus,
                    r.dc_estimate_mw,
                    dc_loading_pct(st, f)[ids.index(r.dc_binding_element)],
                )
            )
        worst.sort(key=lambda x: -abs(x[2] - 100))
        n = (dc.dc_estimate_mw > room).sum()
        print(
            "hour",
            h,
            kind,
            "headroom",
            round(room, 1),
            "MW; buses with estimate>headroom",
            n,
            "worst binding loading at estimate",
            [(a, round(b, 1), round(c, 1)) for a, b, c in worst[:3]],
        )
