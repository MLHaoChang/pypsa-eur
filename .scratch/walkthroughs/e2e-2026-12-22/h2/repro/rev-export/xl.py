import pypsa,pandas as pd,warnings,logging; warnings.simplefilter('ignore'); logging.disable(50)
for t in ['eh_h2_hub','eh_h2_hub_staged','eh_ammonia_staged']:
    a=pypsa.Network(f'out/{t}/solved.nc'); s=pd.read_excel(f'out/{t}/network.xlsx',sheet_name=None,engine='openpyxl'); print(t,len(s),list(s)[:60])
    for c in ('generators','links','stores','storage_units','buses','loads'): print('  ',c,len(getattr(a,c)),len(s[c]), sorted(set(s[c].columns)^set(getattr(a,c).columns))[:12])
    for k in s:
        if s[k].map(lambda x:isinstance(x,str) and x in('nan','None')).any().any(): print('   txt',k)
    if 'investment_periods' in s: print(s['investment_periods'])
    print(s['links'][['name','p_nom_opt']].to_string())
