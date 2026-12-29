# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issues 47, 49): microgrid with MG-REPAIR-1's settings, rows held, PV held below the batteries' steady-state gain.
# argv: template, 5, 9, out-folder. Env: SECRET_KEY, LOSS (MW), SET (new batteries), DG (new diesels), SHARE (of the gain). Run in pypsa-gui/backend of #3351 with master merged.
def main():
    import sys, os, json, shutil, pathlib, tempfile, threading, types, time, logging
    sys.path.insert(0, os.getcwd())
    tpl, part, of, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), pathlib.Path(sys.argv[4])
    import project_templates.eh_templates as T
    from services.integrated_design import engine as EN, inputs, run as RUN, search as S, contracts as C, grid_checks as G
    from services.solver_service import SolverConfig
    src = pathlib.Path(T.__file__).parent / tpl
    folder = pathlib.Path(tempfile.mkdtemp(prefix='m47-'))
    for f in src.iterdir():
        if f.is_file() and f.suffix in ('.json', '.yaml', '.yml'): shutil.copy(f, folder)
    raw = json.loads((src / 'solver_config.json').read_text()); raw['island_constraints'] = True
    q = folder / 'island_config.json'; j = json.loads(q.read_text()); j['requirements'].update(island_loss_mw=dict(source='assumed', value=float(os.environ['LOSS'])), battery_reserve_s=dict(source='assumed', value=60.0)); q.write_text(json.dumps(j))
    (folder / 'solver_config.json').write_text(json.dumps(raw)); known = SolverConfig.__dataclass_fields__
    cfg = SolverConfig(**{k: v for k, v in raw.items() if k in known})
    n = T.BUILDERS[tpl]()
    goal = RUN.goal_of(n, cfg, folder); EN.refuse(n, goal)
    taken = types.SimpleNamespace(network=n, solver_config=cfg, grid_code=inputs.grid_code(folder), network_fingerprint='net', files=inputs.files(folder), pins={k: 'x' for k in (inputs.SETTINGS, inputs.OUTAGE_INPUTS, inputs.RULES, inputs.GRID_CODE)})
    class Run:
        stop = threading.Event()
        def begin(s, x): pass
        def progress(s, *a): print('sets', a, round(time.time() - t0), flush=True)
        def stopped(s): return False
        def check(s): pass
    import services.solver.island as I, services.integrated_design.normal_operation as NO
    olds, only, seen = NO.dispatch, I.dispatch_only, {}
    def with_rows(*a, **k):
        if not k.get('island'): return olds(*a, **k)
        I.dispatch_only = lambda *b, **c: None
        n0 = a[0]; pv = 'pv_plant'; pv = pv if pv in n0.generators.index else [g for g in n0.generators.index if 'pv' in g.lower()][0]
        cap = float(os.environ['SHARE']) * (6 + int(os.environ['SET'])); rate = float(n0.generators.at[pv, 'p_nom']); print('PV', pv, rate, 'cap', cap, 'before', float(n0.generators_t.p_max_pu[pv].max() * rate), flush=True)
        n0.generators_t.p_max_pu[pv] = n0.generators_t.p_max_pu[pv].clip(upper=cap / rate)
        try: x = olds(*a, **k)
        finally: I.dispatch_only = only
        m = x.solved
        if m is not None:
            h = [39, 40, 41, 136]; print('H', m.storage_units_t.p.iloc[h].round(3).to_dict('list'), m.generators_t.p.iloc[h].round(3).to_dict('list'), m.loads_t.p_set.iloc[h].round(3).to_dict('list'), m.storage_units.p_nom.to_dict(), flush=True)
        seen.update(state=x.state, reason=x.reason, running=x.running_eur); return x
    NO.dispatch = with_rows
    t0 = time.time(); r = Run()
    site = EN.read_site(taken, folder, goal, r); judge = EN.Judge(site); judge.baseline
    P = {c.id: c.capex_eur for c in site.offered.candidates}
    if part == 0:
        json.dump(dict(goal=[(t.index, t.subject, t.limit, t.unit) for t in goal.targets], offer=[(c.id, c.max_units, c.capex_eur) for c in site.offered.candidates], left=[x.text for x in site.offered.left_out]), open(out / f'{tpl}-offer.json', 'w'), indent=1)
    if part == of:   # the search itself
        up = S.search(goal, site.offered.candidates, judge, on_progress=r.progress)
        rows = [dict(units=dict(x.units.counts), capex=sum(P[c] * k for c, k in x.units.counts.items()), fits=x.fits(), state=x.goal_state, breaks=[str(b) for b in x.breaks], chosen=k == up.chosen, idx=[[i.index, i.subject, i.value, i.low, i.high] for i in x.indices]) for k, x in enumerate(up.simulated)]
        json.dump(dict(outcome=up.outcome, rows=rows, s=time.time() - t0), open(out / f'{tpl}-search.json', 'w'), indent=1); print('search done', round(time.time() - t0)); sys.exit()
    was = G._island
    def keep(study, *a):
        d = out / ('ev7-' + os.environ['SHARE'] + os.environ['LOSS'] + '-' + os.environ['SET']); d.mkdir(exist_ok=True)
        for f in pathlib.Path(study).rglob('campus_freq*'): shutil.copy(f, d)
        return was(study, *a)
    G._island = keep
    for k, units in enumerate([C.UnitSet(dict(bess_new=int(os.environ['SET'])) | ({'diesel_new': int(os.environ['DG'])} if os.environ.get('DG') else {}))]):
        t = time.time(); row = judge.look(units, 1)
        try:
            c, _ = EN._compliance(site, judge, types.SimpleNamespace(row=row), taken, r)
            d = dict(share=os.environ['SHARE'], k=k, units=dict(units.counts), status=c.status, reason=c.reason, dispatch=dict(seen), checks=[[x.id, x.status, x.value, x.low_limit, x.high_limit, x.unit, x.detail] for x in c.checks], s=time.time() - t)
        except Exception as e: d = dict(share=os.environ['SHARE'], k=k, units=dict(units.counts), status='ERROR', reason=repr(e)[:500], checks=[], s=time.time() - t)
        with open(out / f'{tpl}-cure8-checks.jsonl', 'a') as h: h.write(json.dumps(d) + '\n')
        print(k, d['units'], d['status'], round(d['s']), flush=True)

if __name__ == '__main__': main()
