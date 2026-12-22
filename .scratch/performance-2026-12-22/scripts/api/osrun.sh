S=/tmp/perf/api; cd $S; P=8780
for app in main:app optsolve:app main:app optsolve:app; do P=$((P+1)); ./serve.sh $P data6 1 $app; /home/user/pypsa-eur/.pixi/envs/test/bin/python - $P $app <<'X'
import sys; sys.path.insert(0,"/tmp/perf/api")
from lib import *
c=login(int(sys.argv[1]),"data6")
for p in ("x_ast_10","x_ast_40"):
    c.post(f"/api/projects/{p}/activate").raise_for_status(); J=wait_job(c,c.post("/api/simulation/queue",json={"project_id":p}).json()["id"]); print(sys.argv[2],p,J["status"],"job",round(J["finished_at"]-J["started_at"],1),"solve",J["solve_time"],flush=True)
X
kill $(cat data6/pid); done
P=8790; EXTRA_ENV="TRACE_OUT=$S/out/samp2.jsonl" ./serve.sh $P data6b 1 sampled:app; /home/user/pypsa-eur/.pixi/envs/test/bin/python - <<'X'
import sys; sys.path.insert(0,"/tmp/perf/api")
from lib import *
c=login(8790,"data6b"); p="p_eh_microgrid_staged"
c.post(f"/api/projects/{p}/activate").raise_for_status(); J=wait_job(c,c.post("/api/simulation/queue",json={"project_id":p}).json()["id"]); print(p,J["finished_at"]-J["started_at"],J["solve_time"]); time.sleep(1)
X
kill $(cat data6b/pid)
