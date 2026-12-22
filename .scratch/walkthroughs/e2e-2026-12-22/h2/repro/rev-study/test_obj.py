def test_it(client, tmp_projects_dir, session_state):
    from tests.test_solver_run_api import _run_and_join
    from services.pypsa_service import PyPSAService as P
    c=client; assert c.post('/api/projects/from_template/eh_h2_hub',params={'name':'pp'}).status_code==200
    _run_and_join(c,session_state); n=P.get_network()
    print('@@',n.objective,getattr(n,'objective_constant',None),c.get('/api/simulation/status').json()['objective'])
    d=c.get('/api/results/objective_decomposition').json(); print('@@',{k:v for k,v in d.items() if isinstance(v,(int,float,str))})
    print('@@',n.links.loc['fuel_cell',['p_nom','p_nom_opt','p_nom_min','capital_cost']].to_dict())
