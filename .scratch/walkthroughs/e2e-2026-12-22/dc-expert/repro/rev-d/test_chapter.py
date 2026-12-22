"""Report chapters 'capacity' and 'dispatch' built from a solved DC project."""
import json,pytest
from test_e2e import make,_solve
from tests.test_project_flow import site
@pytest.mark.parametrize("tid",["eh_datacenter","eh_datacenter_staged"])
def test_ch(client,site,tid,bound_ctx,session_ctx):
    from services.reports import network_chapters as NC
    from services.results.dispatch_digest import dispatch_digest
    make(client,tid,"c_"+tid); _solve(client)
    with bound_ctx(client): src=NC.read_sources(None)
    p=NC.payloads(src); dg=dispatch_digest(session_ctx(client).network)
    print('\n@@',tid,'digest storage by_carrier',json.dumps((dg.get('storage_dispatch') or {}).get('by_carrier'),default=str), dg.get('reason'))
    print('@@ chapter storage',json.dumps((p['dispatch'][0] or {}).get('storage_by_carrier')),'| dispatch note:',p['dispatch'][1],'| capacity:',p['capacity'][1] or f"{len(p['capacity'][0]['rows'])} rows")
    s=client.get('/api/results/statistics').json(); print('@@ /results/statistics rows',len(s),[(r['level_1'],r.get('Optimal Capacity | 2030',r.get('Optimal Capacity'))) for r in s][:3])
