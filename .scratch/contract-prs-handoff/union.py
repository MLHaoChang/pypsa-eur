import re,sys
for p in sys.argv[1:]:
    s=open(p).read()
    def f(m):
        a,b=m[1],m[2]
        if a.rstrip().endswith('"""') and b.rstrip().endswith('"""'): a=a.rstrip()[:-3]+"\n"
        return a+b
    s=re.sub(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n",f,s,flags=re.S); open(p,"w").write(s)
