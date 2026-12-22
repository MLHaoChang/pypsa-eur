import http.cookiejar, json, urllib.request, urllib.error
S='/tmp/claude-0/s/285990941961/scratchpad'; B='http://localhost:8000'
cj=http.cookiejar.CookieJar(); op=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(cj))
def call(m,p,b=None,raw=False,h=None):
    r=urllib.request.Request(B+p,method=m,data=None if b is None else json.dumps(b).encode(),headers={'content-type':'application/json','origin':'http://localhost:5173',**(h or {})})
    try: x=op.open(r,timeout=600); d=x.read(); st=x.status
    except urllib.error.HTTPError as e: d=e.read(); st=e.code
    if raw: return st,d
    try: return st,json.loads(d)
    except Exception: return st,d[:500]
def login():
    s=call('POST','/api/auth/login',{'email':'admin@example.com','password':open(S+'/pw').read().strip()}); assert s[0]==200,s; return s
_c=call
def call(m,p,b=None,raw=False,h=None):
    t=next((c.value for c in cj if 'csrf' in c.name.lower()),'')
    return _c(m,p,b,raw,{'X-CSRF-Token':t,**(h or {})})
