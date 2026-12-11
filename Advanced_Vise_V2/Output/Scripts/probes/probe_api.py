import re, os, sys
from vise_common import *
app, sw, typed = sw_connect()
import pipeline.solidworks_builder as sb
typed(app,"ISldWorks")
f=sb._sw_typed_module.__file__
print(f)
src=open(f,encoding='utf-8',errors='ignore').read()
def cls(name):
    m=re.search(r"\nclass %s\(.*?(?=\nclass |\Z)"%name, src, re.S); return m.group(0) if m else ''
want=sys.argv[1:]
for spec in want:
    cn,_,keys=spec.partition(':')
    keys=[k for k in keys.split(',') if k]
    c=cls(cn)
    print('=====',cn, len(c))
    for m in re.finditer(r"\n\tdef (\w+)\((self[^)]*)\):",c):
        if not keys or any(k.lower() in m.group(1).lower() for k in keys): print(' ',m.group(1), m.group(2).replace('defaultNamedNotOptArg','_').replace('defaultUnnamedArg','_'))
    props=sorted(set(re.findall(r"\n\t\t'(\w+)': \(", c)))
    if not keys: print(' props',props)
