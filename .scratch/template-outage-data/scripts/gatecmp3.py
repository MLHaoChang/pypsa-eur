# ruff: noqa
import sys, importlib.util, numpy as np
from types import SimpleNamespace as N
import services.adequacy.mc as new
sp = importlib.util.spec_from_file_location("services.adequacy.mc_old", sys.argv[1]); old = importlib.util.module_from_spec(sp); sys.modules[sp.name] = old; sp.loader.exec_module(old)
rng = np.random.default_rng(1); k = 0; lim = 0; bad = 0
for t in range(4000):
    S, H, D = rng.integers(1, 5), 4, int(rng.choice([1, 2, 7]))
    b = lambda: None if rng.random() < .4 else rng.random(H) < .6
    most = {g: rng.uniform(0, 15, H) for g in "xy"}
    st = [new.StorageSpec(name=f"s{i}", p_nom_mw=rng.uniform(1, 10), e_nom_mwh=rng.uniform(1, 40), eff_store=.9, eff_dispatch=rng.uniform(.7, 1), connected=b(), chargeable=b(), limits=tuple((g, most[g]) for g in "xy" if rng.random() < .4)) for i in range(S)]
    for bt in (False, True):
        go, gn = (m.store_gate(st, 0, H, any_series=False, by_time=bt) for m in (old, new))
        p = new.block_store_arrays(st, 0, H, any_series=False)
        for h in range(H):
            soc = rng.uniform(0, 1, (S, D)) * np.asarray(p[2])[:, None]; soc[rng.random((S, D)) < .15] = 0
            need = rng.choice([0., -3., 5.], D); pw = np.asarray(p[1], float)
            if pw.ndim == 2: pw = pw[:, h]
            for soc, need in ((soc, need), (soc[:, :1], need)):
              for power in (pw, pw[:, None], pw[:, None] * rng.random((S, D))):
                for given, bp in ((None, False), (rng.uniform(0, 3, soc.shape), False), (None, True), (rng.uniform(0, 3, soc.shape), True)):
                    
                    try: a = go(h, power.copy(), need, soc.copy(), given, by_power=bp)
                    except (ValueError, IndexError): bad += 1; continue
                    c = gn(h, power.copy(), need, soc.copy(), given, by_power=bp)
                    
                    assert np.shape(a) == np.shape(c) and (a == c).all(), (a, c); k += 1; lim += bool((need > 0).any())
print("old code refuses", bad, "identical", k, "with shortfall", lim)
