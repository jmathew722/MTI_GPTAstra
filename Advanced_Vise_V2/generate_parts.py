import cadquery as cq
from pathlib import Path
import json,itertools
root=Path(__file__).parent
parts=[]
def box(x,y,z,c): return cq.Workplane('XY').box(x,y,z).translate(c)
def cyl(r,l,x,y,z): return cq.Workplane('YZ').circle(r).extrude(l).translate((x,y,z))
def vcyl(r,l,x,y,z): return cq.Workplane('XY').circle(r).extrude(l).translate((x,y,z))
def add(n,s): parts.append((n,s)); cq.exporters.export(s.translate(tuple(-v for v in s.val().Center().toTuple())),str(root/'Input_Parts'/f'{n}.step'))
base=box(180,84,12,(0,0,6))
for x in [-75,75]:
 for y in [-30,30]: base=base.cut(vcyl(4,12,x,y,0))
add('01_Base',base)
for i,x in enumerate([-76,76],2):
 s=box(16,76,40,(x,0,32))
 for y in [-24,24]: s=s.cut(cyl(6,16,x-8,y,32))
 s=s.cut(cyl(7,16,x-8,0,32))
 for y in [-34,34]: s=s.cut(vcyl(3,40,x,y,12))
 add(f'{i:02}_End_support',s)
for i,y in enumerate([-24,24],4): add(f'{i:02}_Guide_rod',cyl(6,168,-84,y,32))
for i,x in enumerate([-36,36],6):
 s=box(26,72,40,(x,0,32))
 for y in [-24,24]: s=s.cut(cyl(6,26,x-13,y,32))
 s=s.cut(cyl(7,26,x-13,0,32))
 # two vertical threaded-hole proxies for top jaw plates
 for y in [-18,18]: s=s.cut(vcyl(2.5,8,x,y,44))
 add(f'{i:02}_Sliding_jaw',s)
for i,x in enumerate([-36,36],8):
 s=box(26,72,10,(x,0,57))
 for y in [-18,18]: s=s.cut(vcyl(2.5,10,x,y,52))
 add(f'{i:02}_Jaw_plate',s)
add('10_Lead_screw_simplified',cyl(7,196,-98,0,32))
for i,x in enumerate([-92,84],11): add(f'{i:02}_Thrust_collar',cyl(12,8,x,0,32).cut(cyl(7,8,x,0,32)))
# hub bore along X, crossbar bore along Y, offset outside shaft end
hub=cyl(15,18,92,0,32).cut(cyl(7,6,92,0,32))
bar=cq.Workplane('XZ').circle(4).extrude(70).translate((104,35,32))
hub=hub.cut(bar)
add('13_Handle_hub',hub); add('14_Crossbar',bar)
for i,y in enumerate([-35,35],15):
 # knob axis along Y, outward from bar tips
 s=cq.Workplane('XZ').circle(8).extrude(10).translate((104,y+(10 if y>0 else 0),32))
 add(f'{i:02}_Handle_knob',s)
for i,(x,y) in enumerate(itertools.product([-36,36],[-18,18]),17):
 s=vcyl(2.5,18,x,y,44).union(vcyl(4.5,4,x,y,62)); add(f'{i:02}_Jaw_fastener',s)
for i,(x,y) in enumerate(itertools.product([-76,76],[-34,34]),21):
 s=vcyl(3,40,x,y,12).union(vcyl(5,4,x,y,52)); add(f'{i:02}_Support_fastener',s)
assembly=cq.Assembly(name='Precision_Vise'); inventory=[]
for n,s in parts:
 p=cq.importers.importStep(str(root/'Input_Parts'/f'{n}.step')); assert len(p.solids().vals())==1 and p.val().isValid(),n
 assembly.add(s,name=n); inventory.append(dict(name=n,reference_center_mm=s.val().Center().toTuple(),volume_mm3=s.val().Volume()))
assembly.save(str(root/'Reference'/'Vise.step'))
clashes=[]
for (n,a),(m,b) in itertools.combinations(parts,2):
 v=a.val().intersect(b.val()).Volume()
 if v>1e-5: clashes.append([n,m,v])
report=dict(parts=len(parts),pairs=len(parts)*(len(parts)-1)//2,interferences=clashes,inventory=inventory,notes='Native mates and DOF not verified; reference is geometric only.')
(root/'Reference'/'verification.json').write_text(json.dumps(report,indent=2)); print('parts',len(parts),'clashes',clashes)
