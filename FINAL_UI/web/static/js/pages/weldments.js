/* Weldments page (shown as the Weldments mode of #/assembly?mode=weldments; #/weldments redirects there): import a drawing, run the independent weldment pipeline, watch members arrive, inspect the
   verified result. Everything shown comes from GET /api/weldments/* through McA.weld (own run state, never part-run state);
   presentation rules live in logic/weldview.js. No placeholder data: a viewer shows a file only when the server serves it. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  McA.pages = McA.pages || {};
  var h = function () { return McA.dom.h.apply(null, arguments); };
  var icon = function (n, s) { return McA.icons.get(n, s || 16); };
  var V = function () { return McA.weldview; };
  var W = function () { return McA.weld.state; };
  var $ = function (id) { return document.getElementById(id); };

  var LAYOUT_KEY = 'mca.ui.weld.layout', SOURCE_KEY = 'mca.weld.source';
  var TABS = [['members', 'Members'], ['joints', 'Weld Joints'], ['cutlist', 'Cut List'], ['validation', 'Validation'], ['logs', 'Logs']];
  var S = {
    inited: false, visible: false, tab: 'members', bottomOpen: true, swap: false, full: false, source: null, uploading: false, upErr: '', pages: {},
    page: 1, zoom: 1, selMember: '', cutView: 'grouped', logSev: 'all', logQ: '', need: { vals: {}, why: '', err: '' }, viewKey: '', loadedFinal: '',
    probe: null, modelErr: '', worker: 'auto', native: 'auto', exportStl: true, exportCut: true, pendingFinalNote: false, tick: null, sourcePreview: ''
  };
  var R = {};
  var viewer = null;

  /* ───────── persistence (try/catch inside McA.persist) ───────── */
  function loadLayout() {
    var v = McA.persist.get(LAYOUT_KEY, null);
    if (v && typeof v === 'object') { S.bottomOpen = v.bottomOpen !== false; S.tab = TABS.some(function (t) { return t[0] === v.tab; }) ? v.tab : 'members'; S.swapPref = !!v.swap; S.full = !!v.full; }
    var src = McA.persist.get(SOURCE_KEY, null);
    if (src && typeof src.session === 'string' && typeof src.part === 'string') S.source = src;
  }
  function saveLayout() { McA.persist.set(LAYOUT_KEY, { bottomOpen: S.bottomOpen, tab: S.tab, swap: !!S.swapPref, full: !!S.full }); }
  function saveSource() { if (S.source) McA.persist.set(SOURCE_KEY, S.source); else McA.persist.remove(SOURCE_KEY); }

  function toast(t, kind) { if (McA.toast) McA.toast.show(t, kind || 'info'); }
  function announce(t) { var n = $('status-live'); if (n) n.textContent = t; }
  function snap() { return W().snap; }
  function curKey() { var s = snap(); return s ? s.run_id + '#' + s.revision : ''; }
  function hasFinal() { var s = snap(); return !!(s && V().finalStl(s) && V().isDone(s.state)); }
  function sourceOptions() {
    var sid = McA.store.get().session.id, out = [];
    (S.wparts || []).forEach(function (p) { out.push({ session: sid, part: p.name, meta: p.n_views ? p.n_views + ' image' + (p.n_views === 1 ? '' : 's') : 'drawing' }); });
    return out;
  }
  /* Drawings imported here are tagged purpose=weldment on the server, so they live in this list and never in the 2D to 3D one. */
  function refreshWeldParts() {
    var sid = McA.store.get().session.id;
    if (!sid) return Promise.resolve();
    return McA.api.listParts(sid, 'weldment').then(function (r) { S.wparts = (r && r.parts) || []; if (S.visible) renderBar(); }, function () { /* offline: the status bar reports it */ });
  }
  function sameSource(a, b) { return a && b && a.session === b.session && a.part === b.part; }

  /* ───────── header, bar, tracker, status ───────── */
  function chip(id, ic, k) {
    return h('div', { class: 'chip', id: id }, h('span', { class: 'chip-ic' }, icon(ic, 20)), h('span', { class: 'chip-body' }, h('span', { class: 'chip-k', text: k }), h('span', { class: 'chip-v', text: '…' })));
  }
  function setChip(id, text, cls, title) {
    var c = $(id); if (!c) return;
    c.classList.remove('is-ok', 'is-warn', 'is-err');
    if (cls) c.classList.add(cls);
    c.querySelector('.chip-v').textContent = text;
    c.title = title || '';
  }
  function renderChips() {
    var cap = W().cap, s = snap();
    if (!cap) setChip('wf-chip-worker', W().capErr ? 'Unavailable' : 'Checking…', W().capErr ? 'is-err' : '', W().capErr);
    else {
      var kind = s && s.worker ? s.worker.kind : null;
      var txt = kind === 'mock' ? 'Mock worker' : kind === 'solidworks' ? 'SolidWorks' : (cap.solidworks ? 'SolidWorks ready' : 'Mock only');
      setChip('wf-chip-worker', txt, kind === 'mock' || (!kind && !cap.solidworks) ? 'is-warn' : 'is-ok',
        kind === 'mock' ? 'The mock worker produces test artifacts, not real SolidWorks output.' : '');
    }
    setChip('wf-chip-out', cap && cap.store_root ? shortPath(cap.store_root) : 'Not reported', '', cap && cap.store_root ? cap.store_root : '');
    var st = s ? V().stateInfo(s.state) : null;
    setChip('wf-chip-run', s ? (st.label + ' · rev ' + s.revision) : 'No run', s ? (st.tone === 'err' ? 'is-err' : st.tone === 'warn' ? 'is-warn' : st.tone === 'ok' ? 'is-ok' : '') : '');
  }
  function shortPath(p) { p = String(p); return p.length > 38 ? '…' + p.slice(-37) : p; }

  function renderBar() {
    var st = McA.store.get(), cap = W().cap, s = snap(), active = s && V().isActive(s.state);
    /* run selector */
    R.runSel.replaceChildren(h('option', { value: '', text: 'New run' }));
    W().runs.forEach(function (r) {
      R.runSel.append(h('option', { value: r.run_id, text: (r.source_name || r.run_id) + ' · ' + V().stateInfo(r.state).label + ' · rev ' + r.revision }));
    });
    R.runSel.value = W().sel.id && W().runs.some(function (r) { return r.run_id === W().sel.id; }) ? W().sel.id : '';
    R.runSel.disabled = !!W().busy || !!active;
    R.revSel.replaceChildren();
    var revs = (s && s.revisions) || [];
    revs.forEach(function (n) { R.revSel.append(h('option', { value: String(n), text: 'Revision ' + n + (s && n === s.latest_revision ? ' (latest)' : '') })); });
    R.revSel.hidden = revs.length < 2;
    if (s) R.revSel.value = String(s.revision);
    R.revSel.disabled = !!active;
    /* source selector */
    var opts = sourceOptions();
    R.srcSel.replaceChildren(h('option', { value: '', text: s ? 'Run source: ' + (s.source_name || s.run_id) : (opts.length ? 'Choose a drawing…' : 'No drawings yet') }));
    opts.forEach(function (o, i) { R.srcSel.append(h('option', { value: String(i), text: o.part + ' · ' + o.meta })); });
    var idx = -1; opts.forEach(function (o, i) { if (sameSource(o, S.source)) idx = i; });
    R.srcSel.value = idx >= 0 ? String(idx) : '';
    R.srcSel.disabled = !!active || S.uploading;
    R.importLbl.setAttribute('aria-disabled', active || S.uploading ? 'true' : 'false');
    R.file.disabled = !!active || S.uploading;
    /* advanced options */
    var sw = cap && cap.solidworks;
    R.workerSel.querySelector('option[value="solidworks"]').disabled = !sw;
    R.workerSel.querySelector('option[value="solidworks"]').textContent = sw ? 'SolidWorks (real CAD)' : 'SolidWorks (not available here' + (cap && cap.solidworks_reason ? ': ' + cap.solidworks_reason : '') + ')';
    R.workerSel.querySelector('option[value="mock"]').disabled = !(cap && cap.mock);
    R.workerSel.value = S.worker;
    ['workerSel', 'nativeSel', 'optStl', 'optCut'].forEach(function (k) { R[k].disabled = !!active; });
    R.resLink.href = McA.router.href('weldresults', V().selectionParams(s ? { id: s.run_id, rev: s.revision } : W().sel));
    R.resLink.setAttribute('aria-disabled', W().sel.id || s ? 'false' : 'true');
    /* run button */
    renderRunButton();
    renderSourceNote();
  }
  function runReason() {
    var s = snap(), cap = W().cap;
    if (!W().online) return 'The server is unreachable.';
    if (W().capErr || !cap) return W().capErr ? 'Weldments are not available on this server.' : 'Checking the server…';
    if (s && V().isActive(s.state)) return '';
    if (S.uploading) return 'Wait for the upload to finish.';
    if (W().busy) return 'Starting the run…';
    if (!S.source) return 'Import or choose a drawing first.';
    if (S.worker === 'solidworks' && !cap.solidworks) return 'SolidWorks is not available on this machine.';
    return '';
  }
  function renderRunButton() {
    var s = snap(), active = s && V().isActive(s.state), reason = runReason(), b = R.runBtn;
    b.replaceChildren(icon(active ? 'cancel' : 'play', 16), h('span', { class: 'run-lbl', text: active ? 'Cancel' : 'Run Pipeline' }));
    b.classList.toggle('wf-gold', !active); b.classList.toggle('secondary', !!active);
    b.setAttribute('aria-disabled', !active && reason ? 'true' : 'false');
    R.runReason.textContent = active ? 'Cancel stops after the current stage.' : reason;
    b.title = active ? 'Cancel the running weldment pipeline' : (reason || 'Run the weldment pipeline on this drawing');
  }
  function renderSourceNote() {
    var s = snap(), txt = '';
    if (S.upErr) txt = S.upErr;
    else if (S.uploading) txt = 'Uploading…';
    else if (s) txt = (s.source_name || 'Plan') + (V().drawingPages(s) ? ' · ' + V().drawingPages(s) + ' page' + (V().drawingPages(s) === 1 ? '' : 's') : ' · plan file, no drawing');
    else if (S.source) { var pg = S.pages[S.source.session + '|' + S.source.part]; txt = S.source.part + (pg && pg.pages ? ' · ' + pg.pages + ' page' + (pg.pages === 1 ? '' : 's') : '') + (pg && pg.error ? ' · ' + pg.error : ''); }
    R.srcNote.textContent = txt; R.srcNote.classList.toggle('is-err', !!S.upErr);
  }

  function renderTracker() {
    var s = snap(), stages = V().stagesOf(s), info = s ? V().stateInfo(s.state) : null;
    R.steps.replaceChildren();
    stages.forEach(function (g) {
      var ts = V().trackerState(g.status), ic = { succeeded: 'check', warning: 'warn', failed: 'x', skipped: 'dash' }[ts];
      var node = h('span', { class: 'trk-node', 'aria-hidden': 'true' }, ic ? icon(ic, 14) : null);
      R.steps.append(h('li', { class: 'trk-step', 'data-wstage': g.id, 'data-state': ts }, node, h('span', { class: 'trk-label', text: g.label }), h('span', { class: 'sr-only', text: V().stageWord(g.status) })));
    });
    var cur = V().currentStage(s), n = stages.length, done = stages.filter(function (g) { return g.status === 'passed' || g.status === 'skipped'; }).length;
    R.stageTxt.textContent = !s ? 'Not started' : (cur ? cur.label + ' (' + V().stageWord(cur.status).toLowerCase() + ')' : info.label);
    R.stageCount.textContent = s ? ('Stage ' + Math.min(done + (cur && cur.status === 'running' ? 1 : 0), n) + ' of ' + n) : '';
    var pct = W().maxPct;
    if (s && typeof pct === 'number') { R.barFill.style.width = pct + '%'; R.bar.hidden = false; R.bar.setAttribute('aria-valuenow', String(pct)); R.bar.setAttribute('aria-valuetext', pct + ' percent'); R.pctTxt.textContent = pct + '%'; }
    else { R.bar.hidden = true; R.pctTxt.textContent = s && V().isActive(s.state) ? 'Progress not reported' : ''; }
    R.bar.setAttribute('aria-label', 'Weldment run progress, ' + (s ? info.label : 'not started'));
    var c = V().costText(s && s.cost);
    var costNodes = [h('span', { class: 'wf-k', text: 'API cost ' }), h('span', { class: 'wf-v', text: c.actual })];
    if (c.estimate) costNodes.push(h('span', { class: 'wf-est', text: ' · ' + c.estimate + ' (estimated)' }));
    if (c.rateDate && s && typeof s.cost.actual_usd === 'number') costNodes.push(h('span', { class: 'wf-est', text: ' · rates as of ' + c.rateDate }));
    R.costTxt.replaceChildren.apply(R.costTxt, costNodes);
    renderClock();
    R.trk.setAttribute('data-run', s ? s.state : 'none');
  }
  function renderClock() {
    var s = snap(), el = McA.weld.elapsedNow();
    R.elapsed.textContent = 'Elapsed ' + (V().fmtClock(el) || '—');
    R.eta.textContent = 'ETA ' + (s && V().isActive(s.state) ? V().etaText(s.eta_s) : '—');
  }

  function renderStatus() {
    var cap = W().cap, s = snap();
    var online = W().online && !W().capErr;
    R.stDot.className = 'wf-dot ' + (online ? (cap && cap.solidworks ? 'ok' : 'warn') : 'err');
    var wk;
    if (!W().online) wk = 'Server unreachable';
    else if (W().capErr) wk = 'Weldments unavailable: ' + W().capErr;
    else if (!cap) wk = 'Checking worker…';
    else wk = (cap.solidworks ? 'SolidWorks connected' : 'SolidWorks not available') + (cap.mock ? ' · mock worker available' : '');
    R.stWorker.textContent = wk;
    var q = s && s.worker ? s.worker.queue : null;
    R.stQueue.textContent = 'Queue ' + (typeof q === 'number' ? q : (q && q.length !== undefined ? q.length : '—'));
    var srcTxt = s ? 'Source ready' : (S.source ? 'Source selected' : 'No source');
    R.stSource.textContent = srcTxt;
    R.stRun.textContent = s ? 'Run ' + s.run_id.slice(0, 8) + ' · rev ' + s.revision : 'No run';
    var out = !s ? 'No outputs yet' : V().isDone(s.state) ? (hasFinal() ? 'Final artifacts published' : 'Published without a final STL') : V().isActive(s.state) ? 'Outputs pending' : 'No final outputs for this revision';
    R.stOut.textContent = out;
  }

  /* ───────── banners ───────── */
  function banner(kind, text, extra) {
    return h('div', { class: 'banner is-' + kind, role: kind === 'err' ? 'alert' : 'status' }, icon(kind === 'err' || kind === 'warn' ? 'warn' : 'info', 18), h('span', { class: 'wf-banner-t', text: text }), extra || null);
  }
  function renderBanners() {
    var s = snap(), box = R.notice;
    if (s && s.state === 'needs_input' && box.contains(document.activeElement) && document.activeElement.tagName === 'INPUT') return;   // never rebuild a form while it is being typed in
    box.replaceChildren();
    if (!W().online) box.append(banner('err', 'The server could not be reached. Weldment runs are unavailable until it is back.'));
    else if (W().capErr) box.append(banner('err', 'Weldments are not available on this server: ' + W().capErr));
    if (W().snapErr) box.append(banner('err', W().snapErr));
    if (!s) return;
    if (s.worker && s.worker.kind === 'mock') box.append(banner('warn', 'Mock worker: this run produced test artifacts, not real SolidWorks output. Run with the SolidWorks worker for a real native model.'));
    if (s.state === 'failed') {
      var e = s.error || {};
      box.append(banner('err', 'Run failed' + (e.stage ? ' at ' + e.stage : '') + (e.message ? ': ' + V().stripSecrets(e.message) : '.'),
        h('button', { class: 'btn secondary sm', type: 'button', id: 'wf-retry', onclick: doRetry }, icon('refresh', 14), 'Retry as new revision')));
    } else if (s.state === 'cancelled') {
      box.append(banner('warn', 'Run cancelled. Nothing from this revision was published as final.',
        h('button', { class: 'btn secondary sm', type: 'button', id: 'wf-retry', onclick: doRetry }, icon('refresh', 14), 'Retry as new revision')));
    } else if (s.state === 'completed_with_warnings') {
      box.append(banner('warn', 'Completed with warnings: ' + V().warningsText(s.warnings)));
    } else if (s.state === 'completed' && s.warnings && s.warnings.length) {
      box.append(banner('info', V().warningsText(s.warnings)));
    }
    if (s.state === 'needs_input') box.append(needsInputForm(s));
  }
  function needsInputForm(s) {
    var items = s.needs_input || [];
    var wrap = h('div', { class: 'wf-need-wrap' }, h('h2', { id: 'wf-need-h', class: 'wf-need-h', text: 'Needs input: ' + items.length + ' specification' + (items.length === 1 ? '' : 's') + ' required' }),
      h('p', { class: 'reason', text: 'The pipeline stopped because these values are not on the drawing. Nothing is assumed: enter what the drawing or its owner states, with a reason. This creates a new revision.' }));
    wrap.append(McA.weldtables.needsForm(items, S.need, {
      id: 'wf-need', whyId: 'wf-need-why', goId: 'wf-need-go', inputPrefix: 'wf-need-', busy: function () { return W().busy; }, rerender: renderBanners,
      submit: function (patches) {
        return McA.weld.submitCorrections(patches).then(function () { toast('Specifications submitted. A new revision is running.', 'ok'); },
          function (err) { var m = err && err.status === 409 ? 'This revision is out of date (latest is ' + ((err.body && err.body.latest_revision) || 'newer') + '). Reload the run and try again.' : McA.weld.errText(err); return Promise.reject(m); });
      } }));
    wrap.append(h('div', { class: 'acts' }, h('a', { class: 'btn secondary', href: McA.router.href('weldresults', V().selectionParams({ id: s.run_id, rev: s.revision })), text: 'Open Must Need Specs' })));
    return wrap;
  }

  /* ───────── drawing viewer ───────── */
  function pageUrl() {
    var s = snap();
    if (s) return V().drawingPages(s) ? McA.weldapi.pageURL(s.run_id, S.page) : '';          // a run made from a plan file has no drawing pages
    if (S.source) return '/api/parts/' + encodeURIComponent(S.source.session) + '/' + encodeURIComponent(S.source.part) + '/preview.png';
    return '';
  }
  function pageCount() { var s = snap(); if (s) return V().drawingPages(s); if (S.source) { var pg = S.pages[S.source.session + '|' + S.source.part]; return (pg && pg.pages) || 1; } return 0; }
  function renderDrawing() {
    var url = pageUrl(), n = pageCount(), has = !!url;
    if (S.page > n && n) S.page = n;
    R.drawEmpty.hidden = has && !S.imgFailed;
    R.sheet.hidden = !has || !!S.imgFailed;
    if (has && R.img.getAttribute('data-src') !== url) { S.imgFailed = ''; R.img.setAttribute('data-src', url); R.img.src = url; R.sheet.classList.add('is-loading'); }
    if (!has) { R.img.removeAttribute('src'); R.img.removeAttribute('data-src'); }
    R.pageLbl.textContent = has ? 'Page ' + S.page + ' of ' + n : '';
    R.zoomLbl.textContent = has ? Math.round(S.zoom * 100) + '%' : '';
    R.drawBtns.forEach(function (b) { b.disabled = !has; });
    R.prevBtn.disabled = !has || S.page <= 1; R.nextBtn.disabled = !has || S.page >= n;
    R.drawFile.textContent = snap() ? (snap().source_name || '') : (S.source ? S.source.part : '');
    if (S.imgFailed) { R.drawEmpty.hidden = false; R.drawEmptyT.textContent = 'The drawing page could not be shown'; R.drawEmptyD.textContent = S.imgFailed; }
    else if (!has && snap()) { R.drawEmptyT.textContent = 'No drawing for this run'; R.drawEmptyD.textContent = 'This run was created from a plan file, not from a drawing, so there are no drawing pages or drawing evidence to show.'; }
    else if (!has) { R.drawEmptyT.textContent = 'No drawing loaded'; R.drawEmptyD.textContent = 'Import a PDF or image drawing of the weldment (multi-page PDFs are supported).'; }
  }
  function layoutImg() {
    var img = R.img, wrap = R.sheet;
    if (!img.naturalWidth) return;
    var cw = Math.max(80, wrap.clientWidth - 24), ch = Math.max(80, wrap.clientHeight - 24);
    var fit = Math.min(cw / img.naturalWidth, ch / img.naturalHeight) || 1;
    img.style.width = Math.floor(img.naturalWidth * fit * S.zoom) + 'px';
  }
  function setZoom(z) { S.zoom = Math.max(0.25, Math.min(6, Math.round(z * 100) / 100)); layoutImg(); renderDrawing(); }
  function goPage(n) { var c = pageCount(); n = Math.max(1, Math.min(c, n)); if (n !== S.page) { S.page = n; renderDrawing(); } }

  /* ───────── model viewer ───────── */
  function ensureViewer() {
    if (viewer || S.viewerFailed) return viewer;
    viewer = McA.wfviewer.create(R.canvas, { onError: function (m) { S.viewerFailed = m; renderModelState(); }, onSelect: function (id) { selectMember(id, true); } });
    if (viewer.failed) { S.viewerFailed = S.viewerFailed || 'WebGL is not available in this browser.'; viewer = null; }
    return viewer;
  }
  function syncModel() {
    var s = snap(), key = curKey();
    if (key !== S.viewKey) {                                   // another run or revision: the old mesh is never shown under the new one
      if (viewer) viewer.clear();
      S.viewKey = key; S.material = null; S.loadedFinal = ''; S.loadedPrev = ''; S.modelErr = ''; S.probe = null; S.selMember = '';
      S.swap = false; S.finalSeenLive = false;
      if (s && V().isDone(s.state) && hasFinal()) S.swap = !!S.swapPref;     // a finished run opened fresh keeps the remembered layout
      else S.swapPending = !!S.swapPref;
    }
    if (!s) { renderModelState(); return; }
    var v = ensureViewer();
    var fin = V().finalStl(s);
    if (fin && V().isDone(s.state)) {
      var url = McA.weldapi.modelURL(s.run_id, s.revision) + '&v=' + encodeURIComponent((fin.sha256 || '').slice(0, 12));
      if (v && S.loadedFinal !== url) {
        S.loadedFinal = url; S.modelErr = '';
        v.setFinal(url, function (err) { if (err) { S.modelErr = err.message; S.loadedFinal = ''; } else loadMaterial(s, fin, url); renderModelState(); });
        if (V().isDone(s.state) && S.swapPending === true) { toast('Final STL ready. Use Swap viewers to put it on the left.', 'ok'); S.swapPending = false; announce('Final STL ready'); }
      }
    } else if (v && V().previewItems(s).length) {
      var items = V().previewItems(s).map(function (it) { return { id: it.id, label: it.label, url: it.url }; });
      var sig = items.map(function (i) { return i.id + '@' + i.url; }).join(',');
      if (sig !== S.loadedPrev) { S.loadedPrev = sig; v.setMembers(items, function (err) { if (err) { S.modelErr = err.message; } renderModelState(); }); }
    } else if (s && V().isDone(s.state) && !S.probe) {
      S.probe = 'pending';
      McA.weldapi.probeModel(s.run_id, s.revision).then(function (r) { if (curKey() === key) { S.probe = r; renderModelState(); } });
    }
    renderModelState();
  }
  /* Material of the verified final STL: read the registered sidecar, paint only when it names THIS STL's hash and is verified. */
  function loadMaterial(s, fin, url) {
    S.material = null;
    var art = (s.artifacts || []).filter(function (a) { return a.id === 'material-sidecar'; })[0];
    if (!art) { S.material = { state: 'none' }; return; }
    McA.weldapi.text(McA.weldapi.artifactURL(s.run_id, art.id, s.revision)).then(function (t) {
      if (S.loadedFinal !== url) return;                               // another model is on screen now
      var d = null; try { d = JSON.parse(t); } catch (e) { d = null; }
      var ok = d && d.material && d.material.verified === true && d.stl && fin && d.stl.sha256 === fin.sha256;
      S.material = ok ? { state: 'verified', label: d.material.label || d.material.name, caption: (d.appearance || {}).caption || '' }
                      : { state: 'unverified', label: d && d.material && d.material.label || '', caption: d && d.stl && fin && d.stl.sha256 !== fin.sha256 ? 'The material record belongs to a different STL.' : 'The material is not verified on the native model.' };
      if (viewer && viewer.paintFinal) viewer.paintFinal(ok ? d.appearance : null);
      renderModelState();
    }, function () { S.material = { state: 'none' }; renderModelState(); });
  }
  function modelMode() {
    var s = snap();
    if (!s) return 'none';
    if (viewer && viewer.mode === 'final' && viewer.count()) return 'final';
    if (viewer && viewer.mode === 'preview' && viewer.count()) return 'preview';
    return 'none';
  }
  function renderModelState() {
    var s = snap(), mode = modelMode(), loaded = !!(viewer && viewer.count());
    R.modelBadge.textContent = mode === 'final' ? 'Final STL (verified)' + (S.material && S.material.state === 'verified' ? ' · ' + S.material.label : S.material && S.material.state === 'unverified' ? ' · material not verified' : '') : mode === 'preview' ? 'Preview: not final' : 'No model';
    R.modelBadge.title = mode === 'final' && S.material && S.material.caption ? S.material.caption : '';
    R.modelBadge.className = 'badge-c ' + (mode === 'final' ? 'ok' : mode === 'preview' ? 'warn' : 'steel');
    R.canvas.hidden = !(viewer && !S.viewerFailed);
    var msg = null;
    if (S.viewerFailed) msg = ['The 3D viewer is unavailable', S.viewerFailed];
    else if (S.modelErr && !loaded) msg = ['The model could not be shown', S.modelErr];
    else if (!loaded) {
      if (!s) msg = ['No model yet', 'Run the pipeline. Member previews appear as they are committed; the final STL replaces them once the native model is saved, reopened and verified.'];
      else if (V().isActive(s.state)) msg = ['Generating…', 'Only committed member previews are shown here, labelled as previews.'];
      else if (V().isDone(s.state)) msg = ['No verified final STL', S.probe && S.probe.reason ? S.probe.reason : 'This revision has no final STL.'];
      else msg = ['No model for this revision', s.state === 'needs_input' ? 'Provide the missing specifications to continue.' : 'No model was produced.'];
    }
    R.modelEmpty.hidden = !msg;
    if (msg) { R.modelEmptyT.textContent = msg[0]; R.modelEmptyD.textContent = msg[1]; }
    R.modelBtns.forEach(function (b) { b.disabled = !loaded; });
    R.viewSel.disabled = !loaded;
    R.canvas.setAttribute('aria-label', mode === 'none' ? '3D viewport. No model.' : '3D ' + (mode === 'final' ? 'final model' : 'member previews') + '. Drag to orbit, right-drag to pan, scroll to zoom.');
    var fin = hasFinal();
    R.swapBtn.disabled = !fin;
    R.swapBtn.title = fin ? 'Swap the two viewers: final STL on the left, drawing on the right' : 'Available once a verified final STL exists.';
    R.swapBtn.setAttribute('aria-pressed', String(!!(S.swap && fin)));
    R.split.setAttribute('data-swap', S.swap && fin ? 'true' : 'false');
    R.split.setAttribute('data-full', S.full ? 'model' : '');
    R.fullBtn.setAttribute('aria-pressed', String(S.full));
    if (viewer) viewer.resize();
    renderMembersLegend();
  }
  function renderMembersLegend() {
    var mode = modelMode();
    R.modelNote.hidden = mode !== 'final';
    R.modelNote.textContent = mode === 'final' ? 'The final STL is one mesh: members cannot be highlighted in 3D. The Members list still shows each member and its drawing evidence.' : '';
  }

  /* ───────── members / joints / cut list / validation / logs ───────── */
  function selectMember(id, fromScene) {
    S.selMember = S.selMember === id && !fromScene ? '' : id;
    if (viewer && modelMode() === 'preview') viewer.highlight(S.selMember || null);
    var m = ((snap() || {}).members || []).filter(function (x) { return (x.instance_id || x.id) === S.selMember; })[0];
    var pg = m ? V().evidencePage(m.evidence) : null;
    if (pg && pg !== S.page && pg <= pageCount()) { S.page = pg; renderDrawing(); }
    renderBottom();
  }
  function table() { return McA.weldtables.table.apply(null, arguments); }
  function pill() { return McA.weldtables.pill.apply(null, arguments); }
  function emptyMsg() { return McA.weldtables.empty.apply(null, arguments); }
  function showEvidence(pg) { if (pg && pg <= pageCount()) { S.page = pg; renderDrawing(); } }
  function renderMembersTab() {
    var s = snap(); if (!s || !(s.members || []).length) return emptyMsg('No members yet', s ? 'Members appear after the plan is built.' : 'Run the pipeline to extract the members.');
    var canScene = modelMode() === 'preview', rows = [], wrap = h('div');
    V().groupMembers(s.members).forEach(function (g) {
      rows.push(h('tr', { class: 'wf-grp' }, h('th', { colspan: '7', scope: 'colgroup', text: g.key + ' (' + g.members.length + ')' })));
      g.members.forEach(function (m) {
        var id = m.instance_id || m.id, on = S.selMember === id;
        var vis = h('input', { type: 'checkbox', 'aria-label': 'Show ' + id + ' in 3D', checked: !viewer || viewer.isVisible(id) ? true : null, disabled: canScene ? null : true,
          onchange: function (e) { if (viewer) viewer.setVisible(id, e.target.checked); } });
        rows.push(h('tr', { class: on ? 'is-sel' : '', 'data-member': id, 'aria-selected': on ? 'true' : null },
          h('td', null, vis),
          h('td', null, h('button', { class: 'wf-link', type: 'button', 'aria-pressed': String(on), onclick: function () { selectMember(id); }, text: id })),
          h('td', { text: m.material || 'unspecified' }),
          h('td', { class: 'num', text: V().lengthText(m.length, m.units) }),
          h('td', null, pill(V().memberTone(m.status), m.status || 'pending')),
          h('td', { class: 'wf-ev', text: V().evidenceText(m.evidence) || 'no evidence recorded' }),
          h('td', null, h('button', { class: 'btn ghost sm', type: 'button', disabled: canScene ? null : true, title: canScene ? '' : 'Isolation needs per-member preview meshes.', onclick: function () { if (viewer) viewer.isolate(viewer.isolated() === id ? null : id); renderBottom(); }, text: viewer && viewer.isolated() === id ? 'Show all' : 'Isolate' }))));
      });
    });
    wrap.append(table(['Show', 'Member', 'Material', 'Finished length', 'Status', 'Evidence', ''], rows, { label: 'Members' }));
    return wrap;
  }
  function renderJointsTab() { return McA.weldtables.joints(snap(), { onEvidence: showEvidence }); }
  function renderCutTab() { return McA.weldtables.cutlist(snap(), S.cutView, function (v) { S.cutView = v; renderBottom(); }); }
  function renderValidationTab() { return McA.weldtables.validation(snap(), { onEvidence: showEvidence }); }
  function renderLogsTab() {
    S.logState = S.logState || { sev: 'all', q: '' };
    R.logNode = McA.weldtables.logs(S.logState, function () { return W().log; }, function () {});
    return R.logNode;
  }
  function renderLogList() { if (R.logNode && R.logNode.isConnected && R.logNode.repaint) R.logNode.repaint(); }
  var RENDER = { members: renderMembersTab, joints: renderJointsTab, cutlist: renderCutTab, validation: renderValidationTab, logs: renderLogsTab };
  function renderBottom() {
    var s = snap();
    R.tabs.querySelectorAll('[role="tab"]').forEach(function (t) {
      var on = t.getAttribute('data-tab') === S.tab; t.setAttribute('aria-selected', String(on)); t.tabIndex = on ? 0 : -1;
      var c = t.querySelector('.rv-cnt'); if (!c) return;
      var k = t.getAttribute('data-tab'), n = k === 'members' ? ((s && s.members) || []).length : k === 'joints' ? ((s && s.joints) || []).length : k === 'cutlist' ? V().cutListTotal(s && s.cut_list) : k === 'validation' ? V().checkCounts(s && s.validation && s.validation.checks).fail : W().log.length;
      c.textContent = n ? String(n) : ''; c.hidden = !n;
    });
    R.bottom.setAttribute('data-open', String(S.bottomOpen));
    R.toggleBtn.setAttribute('aria-expanded', String(S.bottomOpen)); R.toggleBtn.setAttribute('aria-label', S.bottomOpen ? 'Collapse results panel' : 'Expand results panel');
    R.panel.hidden = !S.bottomOpen;
    if (!S.bottomOpen) return;
    if (S.tab === 'logs' && R.panel.contains(document.activeElement) && document.activeElement.tagName === 'INPUT') { renderLogList(); return; }
    var keepFocus = document.activeElement && R.panel.contains(document.activeElement) ? document.activeElement.id : '';
    R.panel.replaceChildren(RENDER[S.tab]());
    R.panel.setAttribute('aria-labelledby', 'wf-tab-' + S.tab);
    if (keepFocus) { var f = $(keepFocus); if (f && f.focus) f.focus(); }
  }

  /* ───────── actions ───────── */
  function doRun() {
    var s = snap();
    if (s && V().isActive(s.state)) {
      McA.weld.cancel().then(function () { toast('Cancel requested. The run stops after the current stage.', 'info'); announce('Cancel requested'); }, function (e) { toast(McA.weld.errText(e), 'err'); });
      return;
    }
    var reason = runReason(); if (reason) { toast(reason, 'warn'); return; }
    var body = { session: S.source.session, part: S.source.part, worker: S.worker, options: { export_stl: S.exportStl, export_cut_list: S.exportCut, native_mode: S.native } };
    McA.weld.createRun(body).then(function () { S.page = 1; announce('Weldment pipeline started'); }, function (e) { toast('Could not start the run: ' + McA.weld.errText(e), 'err'); renderAll(); });
  }
  function doRetry() { McA.weld.retry().then(function () { toast('Retry started as a new revision.', 'ok'); }, function (e) { toast('Retry failed: ' + McA.weld.errText(e), 'err'); }); }
  function pickSource(src) {
    S.source = src; saveSource(); S.upErr = '';
    if (W().sel.id) McA.weld.select('', null); else { renderAll(); }
  }
  function uploadFile(file) {
    if (!file) return;
    var sid = McA.store.get().session.id;
    if (!sid) { toast('No session yet. Try again in a moment.', 'warn'); return; }
    var ext = (file.name.split('.').pop() || '').toLowerCase(), pdf = ext === 'pdf', img = ['png', 'jpg', 'jpeg', 'webp', 'bmp', 'tif', 'tiff'].indexOf(ext) >= 0;
    if (!pdf && !img) { S.upErr = 'Unsupported file type ".' + ext + '". Use a PDF or an image.'; renderAll(); return; }
    var name = file.name.replace(/\.[^.]+$/, '').replace(/[^A-Za-z0-9_.-]+/g, '_').slice(0, 60) || 'weldment';
    S.uploading = true; S.upErr = ''; renderAll();
    var pre = pdf ? fetch('/api/preflight/pdf', { method: 'POST', body: (function () { var f = new FormData(); f.append('file', file, file.name); return f; })() }).then(function (r) { return r.json(); }).catch(function () { return { ok: true, pages: null }; }) : Promise.resolve({ ok: true, pages: 1 });
    pre.then(function (pf) {
      if (!pf.ok) throw new Error(pf.error || 'The PDF could not be read.');
      var fd = new FormData();
      fd.append('session', sid); fd.append('part', name); fd.append('purpose', 'weldment'); fd.append('source_format', pdf ? 'PDF' : ext.toUpperCase());
      if (pdf) fd.append('original', file, file.name); else { fd.append('crops', file, file.name); fd.append('source', file, file.name); fd.append('original', file, file.name); }
      return McA.api.savePart(fd).then(function (r) { return { r: r, pf: pf }; });
    }).then(function (o) {
      var part = o.r.part || name, src = { session: sid, part: part };
      S.pages[sid + '|' + part] = { pages: o.pf.pages || 1, error: '' };
      S.uploading = false;
      refreshWeldParts();
      pickSource(src); toast('Drawing imported: ' + part + (o.pf.pages ? ' (' + o.pf.pages + ' page' + (o.pf.pages === 1 ? '' : 's') + ')' : ''), 'ok');
    }).catch(function (e) { S.uploading = false; S.upErr = (e && (e.detail || e.message)) || 'The drawing could not be imported.'; renderAll(); });
  }

  /* ───────── build ───────── */
  function tbtn(attrs, ic, label, fn) { return h('button', Object.assign({ class: 'ibtn', type: 'button', title: label, 'aria-label': label, onclick: fn }, attrs || {}), icon(ic, 18)); }
  function fs(el) { if (document.fullscreenElement) document.exitFullscreen(); else if (el.requestFullscreen) el.requestFullscreen().catch(function () { toast('Fullscreen is not available here.', 'warn'); }); }
  function build() {
    var root = $('page-weldments'); R.root = root; root.replaceChildren();
    root.classList.add('page-wf');
    R.sub = h('span', { class: 'ws-sub', text: 'PDF drawing to structural members, joints, native model and cut list' });
    root.append(h('header', { class: 'ws-head wf-head' },
      h('div', { class: 'ws-title' }, h('div', { class: 'ws-line' }, h('h2', { id: 'wf-h1', class: 'asm-h2', tabindex: '-1', text: 'Weldments' }), h('span', { class: 'ws-dot', 'aria-hidden': 'true', text: '·' }), h('span', { class: 'ws-crumb', text: 'Workspace' })), R.sub),
      h('div', { class: 'ws-chips' }, chip('wf-chip-worker', 'settings', 'Worker'), chip('wf-chip-out', 'folder', 'Output location'), chip('wf-chip-run', 'layers', 'Run'))));
    /* bar */
    R.file = h('input', { id: 'wf-file', class: 'dz-input', type: 'file', accept: '.pdf,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff', 'aria-label': 'Import a weldment drawing', onchange: function () {
      var list = Array.prototype.slice.call(R.file.files); R.file.value = '';
      if (!list.length) return;
      if (list.length > 1) toast('One drawing per weldment run: importing the first file. Multi-page PDFs are supported; run separate weldments one at a time.', 'info');
      uploadFile(list[0]);
    } });
    R.importLbl = h('label', { class: 'btn secondary', for: 'wf-file', id: 'wf-import' }, icon('upload', 16), 'Import drawing');
    R.srcSel = h('select', { class: 'input-c', id: 'wf-source', 'aria-label': 'Drawing source', onchange: function () { var o = sourceOptions()[+R.srcSel.value]; pickSource(R.srcSel.value === '' ? null : o); } });
    R.srcNote = h('span', { class: 'reason wf-srcnote', role: 'status' });
    R.runSel = h('select', { class: 'input-c', id: 'wf-run-sel', 'aria-label': 'Weldment run', onchange: function () { McA.weld.select(R.runSel.value, null); if (!R.runSel.value) { renderAll(); } } });
    R.revSel = h('select', { class: 'input-c', id: 'wf-rev-sel', 'aria-label': 'Revision', hidden: true, onchange: function () { McA.weld.select(W().sel.id, parseInt(R.revSel.value, 10)); } });
    R.workerSel = h('select', { class: 'input-c', id: 'wf-worker', 'aria-label': 'Worker', onchange: function () { S.worker = R.workerSel.value; renderRunButton(); } },
      h('option', { value: 'auto', text: 'Auto (SolidWorks when available)' }), h('option', { value: 'mock', text: 'Mock (test artifacts, not real CAD)' }), h('option', { value: 'solidworks', text: 'SolidWorks (real CAD)' }));
    R.nativeSel = h('select', { class: 'input-c', id: 'wf-native', 'aria-label': 'Native model type', onchange: function () { S.native = R.nativeSel.value; } },
      h('option', { value: 'auto', text: 'Auto: decide from the drawing' }), h('option', { value: 'part', text: 'Multibody part (SLDPRT)' }), h('option', { value: 'assembly', text: 'Assembly (SLDASM)' }));
    R.optStl = h('input', { type: 'checkbox', id: 'wf-opt-stl', checked: true, onchange: function () { S.exportStl = R.optStl.checked; } });
    R.optCut = h('input', { type: 'checkbox', id: 'wf-opt-cut', checked: true, onchange: function () { S.exportCut = R.optCut.checked; } });
    R.runBtn = h('button', { id: 'wf-run', class: 'btn wf-gold wf-run', type: 'button', 'aria-describedby': 'wf-run-reason', onclick: function () { if (R.runBtn.getAttribute('aria-disabled') === 'true') { var r = runReason(); if (r) toast(r, 'warn'); return; } doRun(); } });
    R.runReason = h('span', { id: 'wf-run-reason', class: 'reason', 'aria-live': 'polite' });
    R.swapBtn = h('button', { id: 'wf-swap', class: 'btn secondary', type: 'button', 'aria-pressed': 'false', onclick: function () {
      if (!hasFinal()) return;
      S.swap = !S.swap; S.swapPref = S.swap; saveLayout(); renderModelState(); announce(S.swap ? 'Final STL moved to the left, drawing to the right.' : 'Drawing on the left, model on the right.');
    } }, icon('rotate', 16), 'Swap viewers');
    R.resLink = h('a', { class: 'btn secondary', id: 'wf-open-results', href: McA.router.href('weldresults') }, icon('results', 16), 'Open results');
    R.adv = h('details', { class: 'wf-adv' }, h('summary', { text: 'Run options' }),
      h('div', { class: 'wf-adv-g' }, h('div', { class: 'fld' }, h('label', { for: 'wf-worker', text: 'Worker' }), R.workerSel), h('div', { class: 'fld' }, h('label', { for: 'wf-native', text: 'Native model' }), R.nativeSel),
        h('label', { class: 'wf-chk' }, R.optStl, ' Export final STL'), h('label', { class: 'wf-chk' }, R.optCut, ' Export cut list')));
    root.append(h('section', { class: 'wf-bar', 'aria-label': 'Run setup' },
      h('div', { class: 'wf-bar-row' }, R.importLbl, R.file, h('div', { class: 'fld inline' }, h('label', { for: 'wf-source', text: 'Source' }), R.srcSel), R.srcNote,
        h('div', { class: 'fld inline' }, h('label', { for: 'wf-run-sel', text: 'Run' }), R.runSel), R.revSel, R.swapBtn, R.resLink, R.runBtn, R.runReason), R.adv));
    if (McA.weldprofiles) root.append(McA.weldprofiles.build());          // read-only Profiles and layout panel (catalog, trims, cut-list preview)
    R.notice = h('div', { class: 'wf-notice' }); root.append(R.notice);
    /* tracker */
    R.steps = h('ol', { class: 'trk-steps', role: 'list' });
    R.stageTxt = h('span', { class: 'trk-stage', role: 'status' }); R.stageCount = h('span', { class: 'trk-caption' });
    R.barFill = h('i'); R.pctTxt = h('span', { class: 'trk-caption' });
    R.bar = h('div', { class: 'wf-pbar', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', hidden: true }, R.barFill);
    R.elapsed = h('span', { class: 'wf-k' }); R.eta = h('span', { class: 'wf-k' }); R.costTxt = h('span', { class: 'wf-cost' });
    R.trk = h('section', { class: 'tracker wf-tracker', 'aria-label': 'Weldment pipeline progress' }, h('h2', { class: 'trk-title', text: 'Weldment pipeline' }), R.steps,
      h('div', { class: 'trk-meta' }, R.stageTxt, R.stageCount, R.pctTxt), h('div', { class: 'wf-clock' }, R.bar, h('div', { class: 'wf-clock-r' }, R.elapsed, R.eta, R.costTxt)));
    root.append(R.trk);
    /* drawing panel */
    R.img = h('img', { class: 'wf-img', alt: 'Weldment drawing page', draggable: 'false' });
    R.img.addEventListener('load', function () { R.sheet.classList.remove('is-loading'); S.imgFailed = ''; layoutImg(); renderDrawing(); });
    R.img.addEventListener('error', function () { R.sheet.classList.remove('is-loading'); if (R.img.getAttribute('data-src')) { S.imgFailed = 'The server did not return an image for this page.'; renderDrawing(); } });
    R.sheet = h('div', { class: 'wf-sheet', tabindex: '0', role: 'region', 'aria-label': 'Drawing (scrollable; drag to pan)', hidden: true }, R.img);
    (function () { var drag = null;
      R.sheet.addEventListener('pointerdown', function (e) { if (e.button !== 0) return; drag = { x: e.clientX, y: e.clientY, l: R.sheet.scrollLeft, t: R.sheet.scrollTop }; R.sheet.setPointerCapture(e.pointerId); R.sheet.classList.add('is-drag'); });
      R.sheet.addEventListener('pointermove', function (e) { if (!drag) return; R.sheet.scrollLeft = drag.l - (e.clientX - drag.x); R.sheet.scrollTop = drag.t - (e.clientY - drag.y); });
      ['pointerup', 'pointercancel'].forEach(function (t) { R.sheet.addEventListener(t, function () { drag = null; R.sheet.classList.remove('is-drag'); }); });
    })();
    R.drawEmptyT = h('p', { class: 'empty-t' }); R.drawEmptyD = h('p', { class: 'empty-d' });
    R.drawEmpty = h('div', { class: 'vp-empty wf-empty-v' }, h('span', { class: 'empty-ic' }, icon('file', 30)), R.drawEmptyT, R.drawEmptyD,
      h('label', { class: 'btn secondary sm', for: 'wf-file' }, 'Import drawing'));
    R.pageLbl = h('span', { class: 'rv-pagelbl', 'aria-live': 'polite' }); R.zoomLbl = h('span', { class: 'rv-zoomlbl' });
    R.prevBtn = tbtn({ id: 'wf-prev' }, 'chevron-left', 'Previous page', function () { goPage(S.page - 1); });
    R.nextBtn = tbtn({ id: 'wf-next' }, 'chevron-right', 'Next page', function () { goPage(S.page + 1); });
    R.drawBtns = [R.prevBtn, R.nextBtn, tbtn({}, 'zoom-out', 'Zoom out', function () { setZoom(S.zoom - 0.25); }), tbtn({}, 'zoom-in', 'Zoom in', function () { setZoom(S.zoom + 0.25); }),
      tbtn({}, 'fit', 'Fit page to view', function () { S.zoom = 1; layoutImg(); R.sheet.scrollLeft = R.sheet.scrollTop = 0; renderDrawing(); })];
    R.drawFile = h('span', { class: 'vp-file mono' });
    R.pDraw = h('section', { class: 'vpanel wf-panel', id: 'wf-p-draw', 'aria-labelledby': 'wf-draw-t' },
      h('header', { class: 'vp-head' }, h('span', { class: 'vp-ic' }, icon('file', 20)), h('h2', { id: 'wf-draw-t', text: 'Drawing' }), h('div', { class: 'vp-meta' }, R.drawFile),
        h('div', { class: 'vp-tools', role: 'toolbar', 'aria-label': 'Drawing tools' }, R.drawBtns[0], R.pageLbl, R.drawBtns[1], R.drawBtns[2], R.zoomLbl, R.drawBtns[3], R.drawBtns[4],
          tbtn({ id: 'wf-draw-fs' }, 'fullscreen', 'Fullscreen drawing', function () { fs(R.pDraw); }))),
      h('div', { class: 'vp-body wf-sheetbody' }, R.sheet, R.drawEmpty));
    /* model panel */
    R.canvas = h('div', { class: 'rv-canvas wf-canvas', tabindex: '0', role: 'group', 'aria-label': '3D viewport', hidden: true });
    R.modelEmptyT = h('p', { class: 'empty-t' }); R.modelEmptyD = h('p', { class: 'empty-d' });
    R.modelEmpty = h('div', { class: 'vp-empty wf-empty-v' }, h('span', { class: 'empty-ic' }, icon('cube', 30)), R.modelEmptyT, R.modelEmptyD);
    R.modelBadge = h('span', { class: 'badge-c steel', id: 'wf-model-badge', role: 'status' });
    R.viewSel = h('select', { class: 'input-c vp-sel', id: 'wf-view', 'aria-label': 'Standard view', onchange: function () { if (viewer) viewer.setView(R.viewSel.value); } },
      McA.wfviewer.VIEWS.map(function (k) { return h('option', { value: k, text: k }); }));
    R.fullBtn = tbtn({ id: 'wf-full', 'aria-pressed': 'false', 'data-always': '' }, 'maximize', 'Full-width model', function () { S.full = !S.full; saveLayout(); renderModelState(); });
    R.modelBtns = [tbtn({ 'data-act': 'pan', 'aria-pressed': 'false' }, 'pan', 'Pan with left mouse button', function (e) { var on = e.currentTarget.getAttribute('aria-pressed') !== 'true'; e.currentTarget.setAttribute('aria-pressed', String(on)); if (viewer) viewer.setPan(on); }),
      tbtn({ 'data-act': 'zoom-in' }, 'zoom-in', 'Zoom in', function () { if (viewer) viewer.zoom(0.8); }), tbtn({ 'data-act': 'zoom-out' }, 'zoom-out', 'Zoom out', function () { if (viewer) viewer.zoom(1.25); }),
      tbtn({ 'data-act': 'reset' }, 'reset', 'Reset view', function () { R.viewSel.value = 'Isometric'; if (viewer) viewer.reset(); }), tbtn({ 'data-act': 'fit' }, 'fit', 'Fit model', function () { if (viewer) viewer.fit(); }),
      tbtn({ 'data-act': 'wire', 'aria-pressed': 'false' }, 'cube', 'Wireframe', function (e) { var on = e.currentTarget.getAttribute('aria-pressed') !== 'true'; e.currentTarget.setAttribute('aria-pressed', String(on)); if (viewer) viewer.setWire(on); }),
      tbtn({ 'data-act': 'showall' }, 'layers', 'Show all members', function () { if (viewer) { viewer.showAll(); renderBottom(); } })];
    R.modelNote = h('p', { class: 'wf-modelnote reason', hidden: true });
    R.pModel = h('section', { class: 'vpanel wf-panel', id: 'wf-p-model', 'aria-labelledby': 'wf-model-t' },
      h('header', { class: 'vp-head' }, h('span', { class: 'vp-ic' }, icon('cube', 20)), h('h2', { id: 'wf-model-t', text: 'Model' }), R.modelBadge,
        h('div', { class: 'vp-tools', role: 'toolbar', 'aria-label': 'Model tools' }, R.viewSel, R.modelBtns, R.fullBtn, tbtn({ id: 'wf-model-fs', 'data-always': '' }, 'fullscreen', 'Fullscreen model', function () { fs(R.pModel); setTimeout(function () { if (viewer) viewer.resize(); }, 150); }))),
      h('div', { class: 'vp-body rv-stage' }, R.canvas, R.modelEmpty), R.modelNote);
    R.split = h('div', { class: 'wf-split', 'data-swap': 'false', 'data-full': '' }, R.pDraw, R.pModel);
    root.append(R.split);
    /* bottom */
    R.tabs = h('div', { class: 'rv-tabs', role: 'tablist', 'aria-label': 'Weldment results' }, TABS.map(function (t) {
      return h('button', { type: 'button', role: 'tab', id: 'wf-tab-' + t[0], 'data-tab': t[0], 'aria-controls': 'wf-panel', onclick: function () { S.tab = t[0]; if (!S.bottomOpen) S.bottomOpen = true; saveLayout(); renderBottom(); } }, t[1], h('span', { class: 'rv-cnt', hidden: true }));
    }));
    R.tabs.addEventListener('keydown', function (e) {
      var tabs = Array.prototype.slice.call(R.tabs.querySelectorAll('[role="tab"]')), i = tabs.indexOf(document.activeElement); if (i < 0) return;
      var n = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : -1;
      if (n < 0) return; e.preventDefault(); var t = tabs[(n + tabs.length) % tabs.length]; t.focus(); t.click();
    });
    R.toggleBtn = h('button', { class: 'ibtn', type: 'button', id: 'wf-bottom-toggle', 'aria-controls': 'wf-panel', onclick: function () { S.bottomOpen = !S.bottomOpen; saveLayout(); renderBottom(); if (viewer) setTimeout(function () { viewer.resize(); }, 50); } }, icon('chevron-down', 18));
    R.panel = h('div', { class: 'wf-panelbody', id: 'wf-panel', role: 'tabpanel', tabindex: '0' });
    R.bottom = h('section', { class: 'wf-bottom', 'aria-label': 'Weldment results panel', 'data-open': 'true' }, h('div', { class: 'wf-bottom-h' }, R.tabs, R.toggleBtn), R.panel);
    root.append(R.bottom);
    /* status bar */
    R.stDot = h('span', { class: 'wf-dot', 'aria-hidden': 'true' }); R.stWorker = h('span'); R.stQueue = h('span'); R.stSource = h('span'); R.stRun = h('span'); R.stOut = h('span');
    root.append(h('footer', { class: 'wf-status', id: 'wf-status', role: 'status', 'aria-label': 'Weldment status' }, R.stDot, R.stWorker, R.stQueue, R.stSource, R.stRun, R.stOut));
    new ResizeObserver(function () { layoutImg(); }).observe(R.sheet);
  }

  function renderAll() {
    if (!R.root) return;
    renderChips(); renderBar(); renderBanners(); renderTracker(); renderDrawing(); syncModel(); renderBottom(); renderStatus();
    R.root.setAttribute('data-state', snap() ? snap().state : 'empty');
  }

  McA.pages.weldments = {
    init: function () {
      if (S.inited) return; S.inited = true;
      loadLayout(); build();
      McA.weld.on(function (_, reason) {
        if (!S.visible) return;
        if (reason === 'log') { if (S.tab === 'logs') renderLogList(); else renderBottom(); renderStatus(); return; }
        if (reason === 'cap') { renderChips(); renderBar(); renderBanners(); renderStatus(); renderRunButton(); return; }
        renderAll();
      });
      McA.store.subscribe(function (s) { return s.session.id; }, function () { refreshWeldParts(); });
      renderAll();
    },
    enter: function (params) {
      S.visible = true;
      if (!S.tick) S.tick = setInterval(function () { if (S.visible && !document.hidden) renderClock(); }, 1000);
      McA.weld.loadCapability(); McA.weld.refreshRuns(); refreshWeldParts();
      McA.weld.initFromParams(params || {}).then(function () { renderAll(); });
      renderAll();
      if (viewer) viewer.resize();
    },
    leave: function () { S.visible = false; if (S.tick) { clearInterval(S.tick); S.tick = null; } },
    /* test and tooling hook: the live state, never writable from outside. */
    debug: function () { return { tab: S.tab, swap: S.swap, full: S.full, viewKey: S.viewKey, mode: modelMode() }; }
  };
})();
