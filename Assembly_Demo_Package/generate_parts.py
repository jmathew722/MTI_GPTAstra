import cadquery as cq
from pathlib import Path
import json
root=Path(__file__).resolve().parent
parts=root/'Input_Parts'; out=root/'Reference'; parts.mkdir(exist_ok=True); out.mkdir(exist_ok=True)
def cyl(r,h): return cq.Workplane('XY').circle(r).extrude(h)
def ring(ro,ri,h): return cq.Workplane('XY').circle(ro).circle(ri).extrude(h)
housing=cq.Workplane('XY').rect(76,58).extrude(8).edges('|Z').fillet(5).union(cyl(24,40)).cut(cyl(15,40)).faces('<Z').workplane().pushPoints([(-28,-20),(-28,20),(28,-20),(28,20)]).hole(7)
bush=ring(19,10.05,3).union(ring(14.95,10.05,12).translate((0,0,3)))
upper=ring(14.95,10.05,12).union(ring(19,10.05,3).translate((0,0,12)))
shaft=cyl(10,70).edges('%Circle').chamfer(.5)
collar=ring(16,10.10,8).edges('%Circle').chamfer(.4)
washer=ring(16,10.15,2)
items=[('01_Housing',housing,0,'steel'),('02_Lower_Bushing',bush,-3,'bronze'),('03_Upper_Bushing',upper,28,'bronze'),('04_Shaft',shaft,-15,'steel'),('05_Lower_Washer',washer,-5,'steel'),('06_Upper_Washer',washer,43,'steel'),('07_Lower_Collar',collar,-13,'steel'),('08_Upper_Collar',collar,45,'steel')]
a=cq.Assembly(name='Flanged_Shaft_Support'); manifest=[]; placed=[]
for name,obj,z,mat in items:
 assert len(obj.solids().vals())==1 and obj.val().isValid(),name
 path=parts/(name+'.step'); cq.exporters.export(obj,str(path)); imported=cq.importers.importStep(str(path)); assert len(imported.solids().vals())==1 and imported.val().isValid()
 a.add(obj,name=name,loc=cq.Location(cq.Vector(0,0,z)),color=cq.Color(*( (0.72,0.45,0.20) if mat=='bronze' else (0.65,0.69,0.74))))
 placed.append((name,obj.val().translate(cq.Vector(0,0,z))))
 manifest.append(dict(file=path.name,z_mm=z,material=mat,volume_mm3=obj.val().Volume()))
checks=[]
for i,(n,s) in enumerate(placed):
 for m,t in placed[i+1:]:
  v=s.intersect(t).Volume(); checks.append(dict(a=n,b=m,intersection_mm3=v)); assert v<1e-5,(n,m,v)
a.export(str(out/'Reference_Assembly.step'))
(out/'verification.json').write_text(json.dumps({'parts':manifest,'pairwise_intersections':checks,'status':'PASS','note':'Geometric reference only; no native SolidWorks mates. Collars are simplified slip-fit rings, not load-rated locking devices.'},indent=2))
print('Created',len(items),'parts; checked',len(checks),'pairs')
