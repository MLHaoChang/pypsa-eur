import sys,pathlib,time,logging,traceback
if __name__=="__main__":
    B=pathlib.Path('/home/user/pypsa-eur/pypsa-gui/backend'); sys.path[:0]=[str(B)]
    from tests import qa_support as Q; logging.disable(logging.INFO)
    import pypsa,pandas as pd,json
    from services.reports import network_chapters as NC
    o=NC._why
    def w(e): traceback.print_exception(e); return o(e)
    NC._why=w
    n=pypsa.Network(); n.set_snapshots(pd.date_range('2030',periods=4,freq='h'))
    for c in('AC','gas'): n.add('Carrier',c)
    n.add('Bus','a',v_nom=110,carrier='AC'); n.add('Bus','b',v_nom=110,carrier='AC'); n.add('Line','L',bus0='a',bus1='b',x=.1,r=.01,s_nom=100)
    n.add('Generator','g',bus='a',p_nom=100,marginal_cost=10,carrier='gas'); n.add('Load','d',bus='b',p_set=50)
    Q.install_network(n); c=Q.client(); Q.save_project('lf'); print(c.post('/api/simulation/run').text)
    while c.get('/api/simulation/status').json()['status']=='running': time.sleep(.3)
    Q.save_project('lf'); r=c.post('/api/projects/lf/reports',json={}); d=r.json()['document']
    for s in d['sections']:
        if 'flow' in s.get('section_id',s.get('id','')): print(json.dumps(s)[:900])
