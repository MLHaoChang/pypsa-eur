# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issue 47): the data centre's chosen set with a larger UPS store and a dispatch that keeps room on the import. argv: ups_hours, import share in hours above the import's size
def main():
    import sys, os, json, shutil, pathlib, tempfile, threading, types, time
    sys.path.insert(0, os.getcwd())
    ups, room = float(sys.argv[1]), float(sys.argv[2])
    import project_templates.eh_templates as T
    from services.integrated_design import engine as EN, inputs, run as RUN, search as S, contracts as C
    from services.solver_service import SolverConfig
    src = pathlib.Path(T.__file__).parent / 'eh_datacenter'; folder = pathlib.Path(tempfile.mkdtemp(prefix='m47-'))
    for f in src.iterdir():
        if f.is_file() and f.suffix in ('.json', '.yaml', '.yml'): shutil.copy(f, folder)
    raw = json.loads((src / 'solver_config.json').read_text()); known = SolverConfig.__dataclass_fields__
    cfg = SolverConfig(**{k: v for k, v in raw.items() if k in known})
    n = T.BUILDERS['eh_datacenter'](); n.storage_units.loc['ups_battery', 'max_hours'] = ups; n.generators.loc[[x for x in n.generators.index if x.startswith('genset')], 'p_max_pu'] = .5 if room == 2 else 1
    D = n.loads_t.p_set.sum(axis=1); high = D > 39.8
    if room < 1:
        n.links_t.p_max_pu['grid_import'] = high.map({True: room, False: 1.0}).astype(float)
    goal = RUN.goal_of(n, cfg, folder)
    taken = types.SimpleNamespace(network=n, solver_config=cfg, grid_code=inputs.grid_code(folder), network_fingerprint='net', files=inputs.files(folder), pins={k: 'x' for k in (inputs.SETTINGS, inputs.OUTAGE_INPUTS, inputs.RULES, inputs.GRID_CODE)})
    class Run:
        stop = threading.Event()
        def begin(s, x): pass
        def stopped(s): return False
        def check(s): pass
        def progress(s, *a): pass
    r = Run(); site = EN.read_site(taken, folder, goal, r); judge = EN.Judge(site)
    u = C.UnitSet({'genset_new': 4, 'site_transformer (2)': 1})
    N = judge._dispatch(u); m = N.solved; w = m.snapshot_weightings.objective
    print('RES', ups, room, 'running EUR m', round(N.running_eur / 1e6, 4), 'hours above', int((w * high).sum()), 'snapshots', len(w))
    t = m.snapshots[117]; g = m.generators_t.p.loc[t]; print('RES h117', 'import', round(m.links_t.p0.loc[t, 'grid_import'], 2), g[g.abs() > .01].round(2).to_dict())
    import services.integrated_design.grid_checks as G; old = G._island
    def spy(study, campus):
        import pandas as pd
        for f in sorted(study.glob('*.csv')):
            try: d = pd.read_csv(f)
            except Exception: continue
            z = d[d.apply(lambda q: q.astype(str).str.contains('UPS_BATTERY').any(), axis=1)]
            if len(z) and 'island' in f.name: print('RES csv', f.name, z.iloc[0].dropna().to_dict())
        return old(study, campus)
    G._island = spy
    row = judge.look(u, 1); c, _ = EN._compliance(site, judge, types.SimpleNamespace(row=row), taken, r)
    for x in c.checks: print('RES  ', x.id, x.status, x.value, x.high_limit, x.detail[:900])
if __name__ == '__main__': main()
