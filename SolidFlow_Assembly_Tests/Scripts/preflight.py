import csv,sys,json,hashlib
from pathlib import Path
p=Path(sys.argv[1]).resolve(); errors=[]
parts=p/'Input_Parts'; drawings=p/'Assembly_Drawing'; bom=p/'BOM'/'components.csv'
files={x.name:x for x in parts.iterdir() if x.is_file() and x.suffix.lower() in ('.step','.stp','.sldprt')} if parts.is_dir() else {}
rows=list(csv.DictReader(bom.open(newline='',encoding='utf-8-sig'))) if bom.is_file() else []
count=0; seen=set()
for row in rows:
    f=row.get('file',''); ident=row.get('id','')
    if f not in files:errors.append('Missing part: '+f)
    if not ident or ident in seen:errors.append('Missing/duplicate BOM ID: '+ident)
    seen.add(ident)
    try:
        q=int(row['quantity']); assert q>0; count+=q
    except (ValueError,KeyError,AssertionError):errors.append('Invalid quantity: '+ident)
if not 4<=count<=35:errors.append(f'Occurrence count {count} outside 4–35')
if set(files)-{r.get('file') for r in rows}:errors.append('Unmapped CAD files')
if not drawings.is_dir() or not any(drawings.glob('*.pdf')):errors.append('No PDF drawing')
for f in files.values():
    if f.is_symlink() or f.stat().st_size==0:errors.append('Unsafe or empty file: '+f.name)
report={'status':'PASS_STRUCTURE_ONLY' if not errors else 'FAIL','occurrences':count,'files':len(files),'errors':errors,'sha256':{n:hashlib.sha256(f.read_bytes()).hexdigest() for n,f in files.items()},'note':'Requires downstream geometry, drawing and native CAD validation.'}
print(json.dumps(report,indent=2));sys.exit(bool(errors))
