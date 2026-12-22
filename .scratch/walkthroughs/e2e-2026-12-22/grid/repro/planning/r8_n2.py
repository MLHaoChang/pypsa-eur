# ruff: noqa: E402, E731, F403, F405, F811, F841
import copy
import warnings

from common import *

warnings.filterwarnings("ignore")
import pandapower as pp

from gridspine.static.loadflow import apply_snapshot, branch_keys

run = D / "run2"
d = pd.read_csv(run / "dispatch.csv")
l = pd.read_csv(run / "loads.csv")
net = load_case39_res()
reg = registry_from_net(net)
apply_snapshot(net, d, l, hour=1, registry=reg)
S = pd.read_csv(run / "screening_h1.csv").set_index("contingency_id")
K = branch_keys(net)
K["id"] = K.from_bus + "-" + K.to_bus + "-" + K.ckt
e = []
n = 0
rng = np.random.default_rng(0)
ids = [i for i in S.index if S.converged[i]]
for cid in list(rng.choice(ids, 60, replace=False)):
    w = copy.deepcopy(net)
    for p in cid.split("--"):
        if p in set(K.id):
            r = K[K.id == p].iloc[0]
            w[r.element_type].at[r.element_index, "in_service"] = False
        else:
            for t in ("gen", "sgen"):
                w[t].loc[w[t].name == p, "in_service"] = False
    pp.runpp(w)
    e.append(abs(w.res_bus.vm_pu.min() - S.min_vm_pu[cid]))
print("60 random N-1/N-2 rows vs pandapower, max |min_vm| diff", max(e))
print(S[~S.converged & ~S.islanded].shape, "non-islanded non-converged")
