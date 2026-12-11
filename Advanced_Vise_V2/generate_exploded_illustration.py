from pathlib import Path
import json, tempfile
p=Path(__file__).parent
with tempfile.TemporaryDirectory() as td:
    temp=Path(td)
    (temp/'Input_Parts').mkdir()
    s=(p/'generate_parts.py').read_text(); prefix=s.split("assembly=cq.Assembly")[0]; ns={'__file__':str(temp/'generate_parts.py')}; exec(prefix,ns)
    cq=ns['cq']; parts=ns['parts']; shifts={1:(0,0,0),2:(-55,0,0),3:(55,0,0),4:(-110,-55,0),5:(-110,55,0),6:(-18,0,50),7:(18,0,50),8:(-18,0,88),9:(18,0,88),10:(105,0,0),11:(-80,0,0),12:(80,0,0),13:(145,0,0),14:(145,110,0),15:(145,-85,0),16:(145,180,0),17:(-18,0,125),18:(-18,0,125),19:(18,0,125),20:(18,0,125),21:(-55,0,80),22:(-55,0,80),23:(55,0,80),24:(55,0,80)}
    a=cq.Assembly(name='Vise_Exploded_Illustration'); moved=[]
    for n,body in parts:
     d=shifts[int(n[:2])]; b=body.translate(d); a.add(b,name=n); moved.append((n,b))
    a.save(str(p/'Reference'/'Vise_Exploded_Illustration.step'))
    import itertools
    clashes=[]
    for (n,b),(m,c) in itertools.combinations(moved,2):
     v=b.val().intersect(c.val()).Volume()
     if v>1e-5: clashes.append([n,m,v])
    (p/'Reference'/'exploded_illustration.json').write_text(json.dumps({'purpose':'Illustrative geometric holdout only; not a native exploded view or construction input; not swept-path verified','offsets_mm':shifts,'endpoint_interferences':clashes},indent=2))
