import re
H=re.compile(r"<<<<<<< HEAD\n(.*?)=======\n(.*?)>>>>>>> [0-9a-f]+\n",re.S)
def fix(p,choices):
    s=open(p).read(); it=iter(choices); found=H.findall(s); assert len(found)==len(choices),(p,len(found),len(choices))
    s=H.sub(lambda m:(c:=next(it)) and (c(m[1],m[2]) if callable(c) else c),s); open(p,'w').write(s)
both=lambda a,b:a+b
fix('gridspine/static/island_hours.py',['                "fault_rule", "running_rule")\n',both])
sig=lambda a,b:a.replace('sensitivity=None) ->','sensitivity=None, as_built=None) ->').replace('largest_x','')
fix('gridspine/static/island_sc.py',[sig,
 lambda a,b:a.replace("""requirements' ``i_max_sensitivity_pu``). A screening, not a protection
    study.""","""requirements' ``i_max_sensitivity_pu``). ``as_built``: the campus of the
    grid-connected figures, where ``campus`` holds only running units. A
    screening, not a protection study."""),
 lambda a,b:a.replace('campus_fault_levels(campus,','campus_fault_levels(as_built or campus,')])
fix('gridspine/static/island_sc_seq.py',[lambda a,b:b,lambda a,b:b])
def pins(a,b):
    ia=a.index('    ])\n'); ib=b.index('    ])\n')
    return a[:ia]+b[:ib]+a[ia:]+'\n\n'+b[ib+len('    ])\n\n\n'):]
fix('pypsa-gui/backend/services/campus_electrical_service.py',[pins])
