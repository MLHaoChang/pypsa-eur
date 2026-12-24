import sys
def sub(p,ps):
    s=open(p).read()
    for a,b in ps:
        assert s.count(a)==1,(p,a,s.count(a)); s=s.replace(a,b)
    open(p,"w").write(s)
