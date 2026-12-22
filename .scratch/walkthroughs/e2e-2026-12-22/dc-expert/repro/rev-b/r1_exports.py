"""Bundles written by a real eh_datacenter_staged run, against that run's own tables."""
import csv,json,glob
R="/tmp/claude-0/s/557824004393/scratchpad/rev-b/out2/staged/campus_electrical/run"; C="DATA_CENTER_p2035_h13"
B=f"{R}/psse/{C}"
gen=[l.split(",") for l in open(f"{B}/{C}.raw").read().split("BEGIN GENERATOR DATA")[1].split("0 / END OF GENERATOR")[0].strip().splitlines()]
seq=[l.split(",") for l in open(f"{B}/psse_v35/{C}.seq").read().split("BEGIN GENERATOR DATA")[1].split("0 / END OF GENERATOR")[0].strip().splitlines()]
g=gen[0]; mb,zx=float(g[8]),float(g[10])
print("campus Sk max/min 250/250 MVA; RAW grid machine: MBASE",mb,"ZX",zx,"-> Sk =",round(mb/zx,1),"MVA; .seq X1 =",seq[0][3],"-> Sk =",round(mb/float(seq[0][3]),1))
rd=open(f"{B}/README.md").read()+open(f"{B}/psse_v35/README.md").read()
print("README mentions ZSORCE/source impedance/Sk:",any(k in rd for k in("ZSORCE","source impedance","ZX")))
on={r["unit_id"]:r["online"] for r in csv.DictReader(open(f"{R}/island_unit_hourly.csv")) if (r["period"],r["hour"])==("2035","13")}
print("island study online:",{k:v for k,v in on.items() if k.startswith("GENSET")}); print("RAW genset STAT/PG:",[(l[1],l[14],l[2].strip()) for l in gen[1:5]])
ev=[r for r in csv.DictReader(open(f"{R}/campus_freq_events.csv")) if (r["period"],r["hour"])==("2035","13")]
print("study events:",[(e["scenario"],e["event"],e["t_block_s"],e["dp_mw"]) for e in ev][:3])
print("README says standby/not running/spinning:",[k for k in("standby","not running","spinning","offline","STAT") if k in rd])
n=open(f"{R}/powerfactory/{C}/{C}.dgs").read(); m=json.load(open(f"{R}/powerfactory/{C}/manifest.json"))
print("DGS ElmSym present:","$$ElmSym" in n,"| gensets as ElmGenstat:",[l.split(";")[1] for l in n.split("$$ElmGenstat")[1].split("$$")[0].splitlines() if ";GENSET" in l],"| 0.15 in file:","0.15" in n,"| not_written:",m["not_written"],"| pending:",m["pending_verification"])
