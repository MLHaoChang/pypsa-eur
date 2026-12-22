# ruff: noqa: E402, E731, F403, F405, F811, F841
import warnings

from common import *

warnings.filterwarnings("ignore")
for h in (0, 1):
    fl = pd.read_csv(D / f"run2/bundle_h{h}/fault_levels.csv")
    net = load_case39_res()
    v = net.bus.set_index("name").vn_kv
    fl["err"] = (fl.sk_mva - 3**0.5 * fl.bus.map(v) * fl.ikss_ka).abs()
    p = fl.pivot(index="bus", columns="case", values="sk_mva")
    print(
        "max |Sk-sqrt3 V I|",
        fl.err.max(),
        "max/min ratio",
        (p["max"] / p["min"]).describe()[["min", "max"]].to_dict(),
    )
