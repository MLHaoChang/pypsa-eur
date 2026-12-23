exec(open('/tmp/claude-0/s/587912388526/scratchpad/resolve.py').read().split("both=")[0])
fix('pypsa-gui/backend/services/campus_island_report.py',[lambda a,b:b.replace('"models")','"models", "fault_rule")')])
fix('tests/gridspine/test_island_hours.py',[lambda a,b:b.replace('"running_rule")','"fault_rule", "running_rule")')])
p='pypsa-gui/backend/tests/test_campus_electrical_service.py'; s=open(p).read()
hs=list(H.finditer(s)); assert len(hs)==2
mid=s[hs[0].end():hs[1].start()]
i=s.index('\n\n',hs[1].end()); tail=s[hs[1].end():i]
other=lambda t,k,v:t.replace("%s\"}', False","%s\", \""+k+"\": \"\"}', False")
mine=hs[0][1]+mid+hs[1][1]+tail; theirs=hs[0][2]+mid+hs[1][2]+tail
s=s[:hs[0].start()]+mine+'\n\n\n'+theirs+s[i:]; open(p,'w').write(s)
