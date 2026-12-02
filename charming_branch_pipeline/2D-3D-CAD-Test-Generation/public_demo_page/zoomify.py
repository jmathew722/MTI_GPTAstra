"""Add a zoom viewer to the demo page and write a standalone HTML file with every image inlined.

    python -I zoomify.py                 # writes index.html (viewer added, for the artifact) and
                                         # <public-demo-data>/nist/demo_page/drawing-to-part.html
Drawings are re-rendered from their PDFs at ZOOM_PX so zooming shows real detail.
"""
from __future__ import annotations

import base64
import io
import re
import sys
from pathlib import Path

import pymupdf
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import ROOT as NIST, SITE as HERE   # noqa: E402  the page lives with the public data
PARTS = NIST / "parts"
ZOOM_PX = 4000

VIEWER = r"""
<style>
.zoomable{cursor:zoom-in}
#zv{position:fixed;inset:0;z-index:50;background:rgba(8,16,30,.94);display:flex;flex-direction:column;
  padding:env(safe-area-inset-top,0px) env(safe-area-inset-right,0px) env(safe-area-inset-bottom,0px) env(safe-area-inset-left,0px)}
#zv[hidden]{display:none!important}
#zv .bar{display:flex;gap:8px;align-items:center;justify-content:space-between;padding:10px 16px;color:#fff;
  font:500 14px/1.3 system-ui,sans-serif}
#zv .bar .t{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#zv .bar .b{display:flex;gap:6px;flex:none}
#zv button{font:600 14px system-ui,sans-serif;color:#0C2340;background:#fff;border:0;border-radius:6px;
  padding:7px 12px;cursor:pointer}
#zv button:focus-visible{outline:3px solid #D39F10;outline-offset:2px}
#zv .stage{flex:1;overflow:hidden;position:relative;cursor:grab;touch-action:none}
#zv .stage.drag{cursor:grabbing}
#zv .stage img{position:absolute;left:0;top:0;transform-origin:0 0;max-width:none;user-select:none;
  -webkit-user-drag:none;background:#fff}
#zv .hint{color:rgba(255,255,255,.7);font:13px system-ui,sans-serif;padding:0 16px 10px}
</style>
<div id="zv" hidden role="dialog" aria-modal="true" aria-label="Zoomed image">
  <div class="bar"><span class="t" id="zvt"></span>
    <span class="b"><button id="zvout" aria-label="Zoom out">&minus;</button><button id="zvin" aria-label="Zoom in">+</button>
    <button id="zvfit">Fit</button><button id="zvx">Close</button></span></div>
  <div class="stage" id="zvs"><img id="zvi" alt=""></div>
  <div class="hint">Scroll or pinch to zoom, drag to move, double-click to zoom in on a spot, Esc to close.</div>
</div>
<script>
(function(){
  var zv=document.getElementById('zv'),st=document.getElementById('zvs'),im=document.getElementById('zvi'),
      tt=document.getElementById('zvt'),s=1,x=0,y=0,fit=1,last=null,ptrs={},pd=0;
  function apply(){im.style.transform='translate('+x+'px,'+y+'px) scale('+s+')'}
  function fitIt(){var w=st.clientWidth,h=st.clientHeight,iw=im.naturalWidth,ih=im.naturalHeight;
    fit=Math.min(w/iw,h/ih);s=fit;x=(w-iw*s)/2;y=(h-ih*s)/2;apply()}
  function zoomAt(f,cx,cy){var n=Math.max(fit*0.5,Math.min(fit*40,s*f));f=n/s;x=cx-(cx-x)*f;y=cy-(cy-y)*f;s=n;apply()}
  function open(src,label){im.onload=fitIt;im.src=src;im.alt=label;tt.textContent=label;zv.hidden=false;
    document.getElementById('zvx').focus()}
  function close(){zv.hidden=true;im.removeAttribute('src')}
  document.querySelectorAll('img.zoomable').forEach(function(el){
    el.tabIndex=0;el.setAttribute('role','button');
    var go=function(){open(el.getAttribute('data-full')||el.src,el.alt)};
    el.addEventListener('click',go);
    el.addEventListener('keydown',function(e){if(e.key==='Enter'||e.key===' '){e.preventDefault();go()}})});
  document.getElementById('zvx').onclick=close;
  document.getElementById('zvfit').onclick=fitIt;
  document.getElementById('zvin').onclick=function(){zoomAt(1.5,st.clientWidth/2,st.clientHeight/2)};
  document.getElementById('zvout').onclick=function(){zoomAt(1/1.5,st.clientWidth/2,st.clientHeight/2)};
  document.addEventListener('keydown',function(e){if(zv.hidden)return;
    if(e.key==='Escape')close();else if(e.key==='+'||e.key==='=')document.getElementById('zvin').click();
    else if(e.key==='-')document.getElementById('zvout').click();else if(e.key==='0')fitIt()});
  st.addEventListener('wheel',function(e){e.preventDefault();var r=st.getBoundingClientRect();
    zoomAt(Math.exp(-e.deltaY*0.0015),e.clientX-r.left,e.clientY-r.top)},{passive:false});
  st.addEventListener('dblclick',function(e){var r=st.getBoundingClientRect();zoomAt(2.5,e.clientX-r.left,e.clientY-r.top)});
  st.addEventListener('pointerdown',function(e){st.setPointerCapture(e.pointerId);ptrs[e.pointerId]=[e.clientX,e.clientY];
    last=[e.clientX,e.clientY];st.classList.add('drag')});
  st.addEventListener('pointermove',function(e){if(!(e.pointerId in ptrs))return;ptrs[e.pointerId]=[e.clientX,e.clientY];
    var k=Object.keys(ptrs);
    if(k.length===2){var a=ptrs[k[0]],b=ptrs[k[1]],d=Math.hypot(a[0]-b[0],a[1]-b[1]),r=st.getBoundingClientRect();
      if(pd)zoomAt(d/pd,(a[0]+b[0])/2-r.left,(a[1]+b[1])/2-r.top);pd=d;return}
    if(last){x+=e.clientX-last[0];y+=e.clientY-last[1];last=[e.clientX,e.clientY];apply()}});
  function up(e){delete ptrs[e.pointerId];pd=0;last=null;st.classList.remove('drag')}
  st.addEventListener('pointerup',up);st.addEventListener('pointercancel',up);
  window.addEventListener('resize',function(){if(!zv.hidden)fitIt()});
})();
</script>
"""


def hi_res(src: str) -> Image.Image:
    """The sharpest source for a page image (img/<CASE>_<kind>.png)."""
    m = re.match(r"img/(.+)_(drawing|nist|ours)\.png$", src)
    if m:
        case, kind = m.groups()
        hr = HERE / "hires" / f"{case}_{kind}.png"     # vtk_render.py: same view for NIST's model and ours
        if kind != "drawing" and hr.exists():
            return Image.open(hr).convert("RGB")
        if kind == "drawing":
            pdf = PARTS / case / "source" / f"{case}.pdf"
            if pdf.exists():
                with pymupdf.open(pdf) as doc:
                    pg = doc[0]
                    z = ZOOM_PX / max(pg.rect.width, pg.rect.height)
                    pix = pg.get_pixmap(matrix=pymupdf.Matrix(z, z))
                    return Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    return Image.open(HERE / src).convert("RGBA" if src.endswith("logo-white.png") or "logo" in src else "RGB")


def data_uri(im: Image.Image, drawing: bool) -> str:
    buf = io.BytesIO()
    if drawing:   # line art: a small palette keeps a 4000 px sheet near 1 MB
        im.quantize(colors=32).save(buf, "PNG", optimize=True)
        mime = "image/png"
    elif im.mode == "RGBA":
        im.save(buf, "PNG", optimize=True)
        mime = "image/png"
    else:
        im.save(buf, "JPEG", quality=90)
        mime = "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode()


def add_viewer(html: str) -> str:
    html = re.sub(r'<a href="(img/[^"]+)" target="_blank" rel="noopener">(<img [^>]*>)</a>', r"\2", html)
    html = re.sub(r'<img src="(img/[^"]+_(?:drawing|nist|ours)\.png)"', r'<img class="zoomable" src="\1"', html)
    return html.replace("</body>", VIEWER + "</body>") if "</body>" in html else html + VIEWER


def main() -> int:
    html = (HERE / "index.html").read_text(encoding="utf-8")
    for hr in sorted((HERE / "hires").glob("*.png")):   # the hosted page shows the same renders, smaller
        im = Image.open(hr).convert("RGB")
        im.thumbnail((1600, 1600))
        im.save(HERE / "img" / hr.name, optimize=True)
    if 'id="zv"' not in html:
        html = add_viewer(html)
        (HERE / "index.html").write_text(html, encoding="utf-8")
    cache: dict[str, str] = {}

    def inline(m: re.Match) -> str:
        src = m.group(1)
        if src not in cache:
            cache[src] = data_uri(hi_res(src), src.endswith("_drawing.png"))
        return f'src="{cache[src]}"'

    standalone = re.sub(r'src="(img/[^"]+)"', inline, html)
    # the hosted page gets its document skeleton at publish time; a local file needs its own
    head = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
            '<style>body{margin:0}img{max-width:100%}[hidden]{display:none!important}</style></head><body>')
    standalone = head + standalone + "</body></html>"
    out = NIST / "demo_page" / "drawing-to-part.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(standalone, encoding="utf-8")
    print(f"index.html viewer added; standalone {out} {out.stat().st_size / 1e6:.1f} MB, {len(cache)} images")
    return 0


if __name__ == "__main__":
    sys.exit(main())
