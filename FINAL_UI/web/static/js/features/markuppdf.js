/* McA.markuppdf: "Download the Engineering Markup as a PDF".
   Every control marked [data-markup-pdf] (the 2D Drawing toolbar, the Export card) and the button built by make() (Results >
   Drawing flags) share one state: enabled only when the server really has a marked PDF for the selected part (McA.markupview.pdfAction),
   otherwise disabled with the reason. A click fetches the real PDF from the server, checks it is a PDF, then saves it as
   <part>_engineering_markup.pdf. A failure is shown (toast + status line), never swallowed, and nothing is downloaded. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  var MV = null;
  var busy = false;
  var made = [];                       // buttons built by make(); pruned when detached from the page

  function ctx() {
    var s = McA.store.get(), sel = s.parts.selected, c = s.outputs && s.outputs.ctx, p = s.outputs && s.outputs.payload;
    if (!sel || !c || c.part !== sel.part || !p || !p.categories) return null;
    return { session: sel.session, part: sel.part, cat: p.categories.engineering_markup };
  }
  function action() {
    var c = ctx();
    if (!MV) return { enabled: false, reason: 'Engineering markup is not available.', filename: 'engineering_markup.pdf' };
    if (!c) return { enabled: false, reason: 'Select a part first.', filename: MV.pdfName('') };
    return MV.pdfAction(c.cat, c.part);
  }
  function url(c, key) {
    var base = McA.api.engineeringMarkupPdfURL(c.session, c.part, key);
    return base + (base.indexOf('?') === -1 ? '?' : '&') + 'download=true';
  }
  function say(text, kind) { if (McA.toast) McA.toast.show(text, kind); }

  function errorText(res) {
    return res.text().then(function (t) {
      var d = '';
      try { d = (JSON.parse(t) || {}).detail || ''; } catch (e) { /* not JSON */ }
      return (typeof d === 'string' && d) ? d : 'The server answered ' + res.status + '.';
    }, function () { return 'The server answered ' + res.status + '.'; });
  }

  function download() {
    var a = action(), c = ctx();
    if (busy || !c || !a.enabled) return Promise.resolve(false);
    busy = true; refresh();
    return fetch(url(c, a.key), { cache: 'no-store', headers: { Accept: 'application/pdf' } }).then(function (res) {
      if (!res.ok) return errorText(res).then(function (msg) { throw new Error(msg); });
      return res.blob();
    }).then(function (blob) {
      return blob.slice(0, 5).text().then(function (head) {
        if (head !== '%PDF-' || blob.size < 100) throw new Error('The server did not return a valid PDF.');
        var u = URL.createObjectURL(blob);
        McA.util.downloadURL(u, a.filename);
        setTimeout(function () { URL.revokeObjectURL(u); }, 10000);
        say('Engineering markup PDF downloaded: ' + a.filename + ' (' + Math.max(1, Math.round(blob.size / 1024)) + ' KB).', 'ok');
        return true;
      });
    }).catch(function (e) {
      say('Engineering markup PDF not downloaded: ' + (e && e.message ? e.message : 'unknown error'), 'err');
      return false;
    }).then(function (ok) { busy = false; refresh(); return ok; });
  }

  function paint(b, a) {
    var label = b.querySelector('span:not([data-icon])');
    var off = !a.enabled || busy;
    b.disabled = off;
    b.setAttribute('aria-busy', busy ? 'true' : 'false');
    var vis = b.getAttribute('data-markup-pdf-text');          // a labelled button: its accessible name must START with its visible text
    var name;
    if (vis) name = busy ? 'Preparing PDF…' : (a.enabled ? vis + ', ' + a.summary : vis + '. Unavailable: ' + a.reason);
    else name = busy ? 'Preparing the engineering markup PDF' : (a.enabled ? a.label : 'Download the engineering markup as a PDF. Unavailable: ' + a.reason);
    b.setAttribute('aria-label', name);
    b.title = busy ? 'Preparing the PDF…' : (a.enabled ? a.label : a.reason);
    if (label && b.hasAttribute('data-markup-pdf-text')) label.textContent = busy ? 'Preparing PDF…' : b.getAttribute('data-markup-pdf-text');
    var why = b.getAttribute('data-markup-pdf-why') && document.getElementById(b.getAttribute('data-markup-pdf-why'));
    if (why) why.textContent = a.enabled ? 'Downloads the marked drawing and the findings report as <part>_engineering_markup.pdf.'.replace('<part>', (ctx() || {}).part || 'part') : a.reason;
  }

  function refresh() {
    var a = action();
    document.querySelectorAll('[data-markup-pdf]').forEach(function (b) { paint(b, a); });
    made = made.filter(function (b) { return document.body.contains(b); });
    made.forEach(function (b) { paint(b, a); });
  }

  /** A labelled secondary button for dynamic panels (Results > Drawing flags). */
  function make() {
    var h = McA.dom.h;
    var b = h('button', { type: 'button', class: 'btn secondary sm', 'data-markup-pdf-text': 'Download markup as PDF', 'data-markup-pdf-btn': '1' },
      McA.icons.get('download', 14), h('span', { text: 'Download markup as PDF' }));
    b.addEventListener('click', download);
    made.push(b);
    paint(b, action());
    return b;
  }

  McA.markuppdf = { action: action, download: download, make: make, refresh: refresh };

  McA.markuppdf.init = function () {
    MV = McA.markupview || null;
    document.querySelectorAll('[data-markup-pdf]').forEach(function (b) { b.addEventListener('click', download); });
    var st = McA.store;
    st.subscribe(function (s) { return s.outputs; }, refresh);
    st.subscribe(function (s) { return s.parts.selected; }, refresh);
    refresh();
  };
})();
