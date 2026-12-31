# ruff: noqa
import time, sys, threading, collections, traceback
t0=time.time(); f=open("/tmp/measure/pilot.log","w")
def pytest_collection_finish(session):
    from services.adequacy import site_shortfall as s, front
    d=s.draw
    def w(frozen,goal,**k):
        t=time.time(); 
        try: r=d(frozen,goal,**k); return r
        finally:
            c=[x.name for x in traceback.extract_stack()[-9:-1]]
            print(f"{t-t0:7.0f} +{time.time()-t:6.0f}s goal={goal} lim={k.get('limit')} miss={k.get('miss_limit')} n={r.get('n_samples') if 'r' in dir() else None} lole={r.get('lole_hours') if 'r' in dir() else None} verdict={(r.get('goal') or {}).get('verdict') if 'r' in dir() else None} {c[-3:]}",file=f,flush=True)
    s.draw=w
    c=collections.Counter()
    def samp():
        while True:
            time.sleep(.5)
            for i,fr in sys._current_frames().items():
                st=[x for x in traceback.extract_stack(fr) if "/services/" in x.filename]
                for nm in {x.name for x in st}: c[nm]+=1
            open(f.name+".prof","w").write("\n".join(f"{v} {k}" for k,v in c.most_common(70)))
    threading.Thread(target=samp,daemon=True).start()
