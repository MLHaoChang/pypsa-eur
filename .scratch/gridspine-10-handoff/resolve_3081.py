import re
def conf(p,fix):
    t=open(p).read();parts=re.split(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n",t,flags=re.S)
    out=parts[0]
    for i in range(1,len(parts),3): out+=fix((i-1)//3,parts[i],parts[i+1])+parts[i+2]
    open(p,"w").write(out)
conf("gridspine/drivers/study.py",lambda i,a,b:[
"def run_study(config: StudyConfig, progress=None, stop_event=None, project_file=None, *, network_sha256=None):\n",
a+"\n"+b,"        return _run(config, bus, project_file, network_sha256)\n",
"def _run(config: StudyConfig, bus: Progress, project_file=None, network_sha256=None):\n"][i])
def ys(i,a,b):
    return '''        if network_sha256 is not None and {digest, _sha256(src)} != {network_sha256}:
            raise SourceChanged("the source project was saved while the study was reading it; try again")
'''+a
conf("gridspine/drivers/year_study.py",ys)
def gs(i,a,b):
    if i==1: return b
    keep=a[a.index("def _project_file_behind"):]
    return b.replace("stop_event=stop_event, network_sha256=judged)","stop_event=stop_event,\n                  project_file=_project_file_behind(config), network_sha256=judged)")+"\n\n"+keep
conf("pypsa-gui/backend/services/gridspine_service.py",gs)
