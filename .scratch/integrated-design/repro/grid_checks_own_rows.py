# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issue 47): the data centre's chosen set with a larger UPS store and a dispatch that keeps room on the import. argv: ups_hours, import share in hours above the import's size
def main():
    import sys, os, json, shutil, pathlib, tempfile, threading, types, time
    sys.path.insert(0, os.getcwd())
    tpl, units = sys.argv[1], json.loads(sys.argv[2])
    import project_templates.eh_templates as T
    from services.integrated_design import engine as EN, inputs, run as RUN, search as S, contracts as C
    from services.solver_service import SolverConfig
    src = pathlib.Path(T.__file__).parent / tpl; folder = pathlib.Path(tempfile.mkdtemp(prefix='m47-'))
    for f in src.iterdir():
        if f.is_file() and f.suffix in ('.json', '.yaml', '.yml'): shutil.copy(f, folder)
    raw = json.loads((src / 'solver_config.json').read_text()); known = SolverConfig.__dataclass_fields__
    cfg = SolverConfig(**{k: v for k, v in raw.items() if k in known})
    n = T.BUILDERS[tpl]()
    goal = RUN.goal_of(n, cfg, folder)
    taken = types.SimpleNamespace(network=n, solver_config=cfg, grid_code=inputs.grid_code(folder), network_fingerprint='net', files=inputs.files(folder), pins={k: 'x' for k in (inputs.SETTINGS, inputs.OUTAGE_INPUTS, inputs.RULES, inputs.GRID_CODE)})
    class Run:
        stop = threading.Event()
        def begin(s, x): pass
        def stopped(s): return False
        def check(s): pass
        def progress(s, *a): pass
    r = Run(); site = EN.read_site(taken, folder, goal, r); judge = EN.Judge(site)
    
    import services.solver.island as I, services.integrated_design.normal_operation as NO
    old, olds = I.dispatch_only, NO.dispatch
    def with_rows(*a, **k):
        I.dispatch_only = lambda *b, **c: None
        try: r = olds(*a, **k)
        finally: I.dispatch_only = old
        print('RES dispatch', r.state, r.reason, r.running_eur)
        if r.solved is not None:
            m = r.solved; print('RES soc', m.storage_units_t.state_of_charge.agg(['min', 'max']).round(2).to_dict()); big = m.generators_t.p.filter(regex='genset|diesel'); print('RES gens on', (big > .1).sum(axis=1).value_counts().to_dict())
        return r
    print('RES before', judge._dispatch(C.UnitSet(units)).running_eur)
    NO.dispatch = with_rows
    row = types.SimpleNamespace(units=C.UnitSet(units), design=site.version.design(C.UnitSet(units)) if hasattr(site.version, 'design') else judge.look(C.UnitSet(units), 1).design); c, _ = EN._compliance(site, judge, types.SimpleNamespace(row=row), taken, r)
    for x in c.checks: print('RES  ', x.id, x.status, x.value, x.high_limit, x.detail[:900])
if __name__ == '__main__': main()
