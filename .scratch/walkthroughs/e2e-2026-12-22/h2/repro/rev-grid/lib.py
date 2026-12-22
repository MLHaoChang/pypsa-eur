import json,time
def mk(client,tid,name=None,params=None):
    name=name or 'p_'+tid
    r=client.post(f'/api/projects/from_template/{tid}',params={'name':name},json=params)
    print('create',r.status_code,r.text[:200]); assert r.status_code==200
    return r.json().get('name',name)
def show(r,n=900):
    t=r.text
    print(r.request.method,r.request.url.path,r.status_code,t[:n],'\n')
    return r
def q(client,fn,name,timeout=1500):
    t=time.time()
    while time.time()-t<timeout:
        s=fn()
        if s: return s
        time.sleep(1)
    raise AssertionError('timeout')
