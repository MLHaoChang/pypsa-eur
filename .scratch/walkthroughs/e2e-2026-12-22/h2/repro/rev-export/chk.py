import pypsa,zipfile,tempfile,warnings,logging; warnings.simplefilter('ignore'); logging.disable(50)
import numpy as np
for t in ['eh_h2_hub','eh_h2_hub_staged','eh_ammonia_staged']:
    a=pypsa.Network(f'out/{t}/solved.nc'); d=tempfile.mkdtemp(); zipfile.ZipFile(f'out/{t}/csv.zip').extractall(d)
    for lab,src in [('csv',d),('xlsx',f'out/{t}/network.xlsx')]:
        try: b=pypsa.Network(); (b.import_from_csv_folder(src) if lab=='csv' else b.import_from_excel(src))
        except Exception as e: print(t,lab,'IMPORT FAIL',repr(e)[:300]); continue
        dif=[]
        for c in ['buses','generators','links','loads','storage_units','stores','carriers','snapshot_weightings','investment_period_weightings']:
            A,B=getattr(a,c),getattr(b,c)
            if A.shape!=B.shape: dif.append((c,A.shape,B.shape,sorted(set(A.columns)^set(B.columns))[:8]))
            for col in set(A.columns)&set(B.columns):
                try:
                    x,y=A[col],B[col].reindex(A.index)
                    ok=np.allclose(x.astype(float),y.astype(float),equal_nan=True,rtol=1e-6) if x.dtype.kind in 'fi' else (x.astype(str)==y.astype(str)).all()
                except Exception as e: ok=False
                if not ok: dif.append((c,col,x.iloc[0],y.iloc[0]))
        for c in ['generators_t','links_t','loads_t','buses_t','storage_units_t','stores_t']:
            for k,A in getattr(a,c).items():
                B=getattr(b,c)[k]
                if A.shape[1]!=B.shape[1] : dif.append((c,k,A.shape,B.shape))
                elif A.shape[1] and not np.allclose(A.astype(float).values,B[A.columns].astype(float).values,equal_nan=True,rtol=1e-5,atol=1e-5): dif.append((c,k,'values'))
        print(t,lab,len(a.snapshots),len(b.snapshots),b.has_investment_periods,getattr(b,'objective',None),a.objective); print('   ',dif[:12],{k:(v if len(str(v))<60 else '...') for k,v in list(b.meta.items())[:5]}, len(a.meta),len(b.meta))
