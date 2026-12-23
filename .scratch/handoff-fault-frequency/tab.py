import json,glob,os
S='/tmp/claude-0/s/587912388526/scratchpad/cab/'
for p in sorted(glob.glob(S+'*.new.json')):
    t=os.path.basename(p)[:-9]; a=json.load(open(S+t+'.old.json')); b=json.load(open(p)); print('##',t,'cables',b.get('cables'),'LV',b.get('lv'))
    for part in ('grid','isl','rel'):
        A,B=a.get(part,[]),b.get(part,[]); n={}
        if len(A)!=len(B): print(' ',part,'LEN',len(A),len(B))
        for x,y in zip(A,B):
            for k in x:
                if x[k]!=y.get(k) and not(str(x[k])=='nan'==str(y.get(k))):
                    d=n.setdefault(k,[0,0,None]); d[0]+=1
                    if isinstance(x[k],float) and isinstance(y.get(k),float) and x[k]:
                        r=y[k]/x[k]-1
                        if abs(r)>=abs(d[1]): d[1]=r; d[2]=(x.get('bus') or x.get('relay'),x.get('p'),x[k],y[k])
                    else: d[2]=(x.get('bus') or x.get('relay'),str(x[k])[:60],str(y.get(k))[:60])
        print(' ',part,len(B),{k:(v[0],round(100*v[1],2),v[2]) for k,v in n.items()})
        new=set(B[0])-set(A[0]) if A and B else set()
        if new: print('   new columns',{k:sorted({y[k] for y in B},key=str)[:4] for k in new})
