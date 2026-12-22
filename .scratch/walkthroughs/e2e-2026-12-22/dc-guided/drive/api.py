# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import json,sys,urllib.request,http.cookiejar,os
S=os.environ['E2E_SCRATCH'];B='http://127.0.0.1:8000'
cj=http.cookiejar.MozillaCookieJar(S+'/cj.txt')
try: cj.load(ignore_discard=True,ignore_expires=True)
except Exception: pass
if os.path.exists(S+'/ck.json'):
    cj.clear()
    for c in json.load(open(S+'/ck.json')): cj.set_cookie(http.cookiejar.Cookie(0,c['name'],c['value'],None,False,'127.0.0.1',False,False,c['path'],True,False,None,True,None,None,{}))
op=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(cj))
def call(m,p,b=None,raw=False,t=600):
    r=urllib.request.Request(B+p,method=m,data=None if b is None else json.dumps(b).encode(),headers={'content-type':'application/json','Origin':'http://127.0.0.1:5173'})
    for c in cj:
        if 'csrf' in c.name.lower(): r.add_header('X-CSRF-Token',c.value)
    try: x=op.open(r,timeout=t); st=x.status
    except urllib.error.HTTPError as e: x=e; st=e.code
    d=x.read(); cj.save(ignore_discard=True,ignore_expires=True)
    if raw: return st,d,dict(x.headers)
    try: return st,json.loads(d)
    except Exception: return st,d[:500]
if __name__=='__main__':
    if sys.argv[1]=='login': print(call('POST','/api/auth/login',{'email':'admin@example.com','password':open(S+'/appdata/dev-admin-password').read().strip()}))
    else:
        st,d=call(sys.argv[1],sys.argv[2],json.loads(sys.argv[3]) if len(sys.argv)>3 else None); n=int(os.environ.get('N','1500')); print(st,json.dumps(d)[:n])
