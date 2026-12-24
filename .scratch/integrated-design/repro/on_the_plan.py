# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway (issue 38): hours short of the designs that start from the app's own least-cost plan (solved through its routes with each project's settings, 24 December).
# argv: dc | mg | ms and the engines per type, e.g. "4,2". Good: 5 % x 48 h, mean joint shares, library's normal lines. Bad: 12.31 % x 478 h, 95 % ends, bad ends.
import sys, os, io, contextlib; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); what, kinds = sys.argv[1], [int(x) for x in sys.argv[2].split(',')]; sys.argv = ['x', 'none']
with contextlib.redirect_stdout(io.StringIO()): import engine_chain as ch
e = ch.e; T = e.T
if what == 'dc':
    d, s = T.BUILDERS['eh_datacenter'](), T.BUILDERS['eh_datacenter_staged'](); E = s.links_t['eh_energization_mw']['grid_import']
    for name, net, cap, y in [('one year', d, 39.8, None)] + [(y, s, float(E.loc[y].min()), y) for y in (2027, 2030, 2035)]:
        for two in (0, 1):
            ch.Q, ch.REP = .05, 48.0; g = ch.case(net, cap, y, kinds, two, e.MEAN, ch.GOOD); ch.Q, ch.REP = .1231, 478.0; b = ch.case(net, cap, y, kinds, two)
            print('dc', name, kinds, 'two transformers' if two else 'one transformer', f'good {g:.2f} bad {b:.2f}, without gas supply and without 0.03 for the circuits', flush=True)
else:
    n = T.BUILDERS['eh_microgrid' if what == 'mg' else 'eh_microgrid_staged']()
    base = 0
    for y, pv, P in ([(None, 12.0, 13.519)] if what == 'mg' else [(2027, 22.0, 12.39), (2030, 32.0, 18.78), (2035, 42.0, 21.43)]):
        L, G = n.loads_t.p_set, n.generators_t.p_max_pu
        if y: L, G = L.loc[y], G.loc[y]
        e.hosp = L['hospital_load'].to_numpy(float) / .98; e.load = L['residential'].to_numpy(float) + e.hosp; e.sun = G['pv_plant'].to_numpy(float) * pv; e.wind = G['wind_turbines'].to_numpy(float) * 6
        st = tuple((i,) for i in range(len(kinds))); e.C = .103; g = e.total(kinds, .05, 48.0, e.MEAN, P=P, E=4 * P, stores=st)[0][3]; e.C = 87 / 650 + 5.2 / 1000; b = e.total(kinds, .1231, 478.0, e.HIGH, P=P, E=4 * P, stores=st)[0][3]
        print(what, y or 'one year', kinds, f'peak {e.load.max():.1f}', f'good {g:.2f} bad {b:.2f}, all load, new battery and solar never fail', flush=True)
