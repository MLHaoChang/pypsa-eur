import re
p='gridspine/static/island_sc.py'; s=open(p).read()
s=re.sub(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n",lambda m:m[2]+m[1],s,flags=re.S); open(p,'w').write(s)
p='pypsa-gui/backend/services/campus_electrical_service.py'; s=open(p).read()
s,n=re.subn(r"<<<<<<< [^\n]*\n.*?=======\n.*?>>>>>>> [^\n]*\n","    CON_MARK = read_contingency_list = hfe = DGS_FILTER_PENDING = SWITCH_BLOCKS = FAULT_RULE = None\n",s,flags=re.S); assert n==1; open(p,'w').write(s)
