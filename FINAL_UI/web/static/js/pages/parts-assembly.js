/* Parts -> Assembly page (#/parts-assembly). Inputs on the left (parts folder, assembly drawing, BOM, level, options, run controls, per-stage list),
   interactive 3D viewer + Pipeline Results / Corrections + Export on the right. Everything shown comes from /api/parts-assembly (docs/parts-to-assembly/UI.md).
   Progress is polled (GET /jobs/{id}); the job keeps running on the server when you leave the page. One live CAD job at a time (a second one shows QUEUED).
   Pure rules (BOM, matrices, chips, exports) live in logic/pasview.js; the viewer in features/pasviewer.js. All server text is rendered with textContent. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  McA.pages = McA.pages || {};
  var API = '/api/parts-assembly', KEY = 'mca.pa.job';
  var h = function () { return McA.dom.h.apply(null, arguments); };
  var icon = function (n, s) { return McA.icons.get(n, s || 16); };
  var P = function () { return McA.pasview; };
  var $ = function (id) { return document.getElementById(id); };
  var MOCK_LABEL = 'Preview (mock) — no CAD run, never verified';

  var S = {
    inited: false, cap: null, capErr: '', benchmarks: [], bench: '', parts: [], drawing: null, bomFile: null, bomText: '', bom: null, val: null, dupes: [],
    level: 3, exploded: true, recording: false, worker: 'mock', maxCost: 5, jobs: [],
    job: null, jobErr: '', busy: false, cursor: 0, log: [], poll: null, pollSeq: 0, viewer: null, transforms: null, tfErr: '', meshNote: '', artifacts: [], mode: 'assembled',
    sel: null, pdfTok: 0, pdfUrl: '', draw: { name: '', url: '' }, resultsOpen: true
  };
  var R = {};

  function announce(t) { var n = $('status-live'); if (n) n.textContent = t; }
  function toast(m, k) { if (McA.toast) McA.toast.show(m, k || 'info'); }
  function clean(t) { return String(t == null ? '' : t).replace(/(sk-[A-Za-z0-9_\-]{8,}|Bearer\s+[A-Za-z0-9._\-]{8,})/g, '[redacted]'); }

  /* ───────── api ───────── */
  function call(method, path, body, headers) {
    var init = { method: method, headers: headers || {} };
    if (body instanceof FormData) init.body = body;
    else if (body !== undefined) { init.body = JSON.stringify(body); init.headers['Content-Type'] = 'application/json'; }
    return fetch(API + path, init).then(function (r) {
      return r.text().then(function (t) {
        var j = null; try { j = t ? JSON.parse(t) : null; } catch (e) { /* not json */ }
        if (!r.ok) {
          var d = j && j.detail;
          if (Array.isArray(d)) d = d.map(function (x) { return x && x.msg; }).join('; ');
          var err = new Error(clean(typeof d === 'string' ? d : 'HTTP ' + r.status)); err.status = r.status; throw err;
        }
        return j;
      });
    }, function () { var err = new Error('The server could not be reached.'); err.status = 0; throw err; });
  }
  function artUrl(jid, id, inline) { return API + '/jobs/' + encodeURIComponent(jid) + '/artifacts/' + id.split('/').map(encodeURIComponent).join('/') + (inline ? '?inline=1' : ''); }

  /* ───────── helpers ───────── */
  function chipEl(c) { return h('span', { class: 'pa-chip', 'data-tone': c.tone, title: c.title || '' }, c.label); }
  function kv(k, v) { return h('div', { class: 'pa-kv' }, h('span', { class: 'pa-k', text: k }), h('span', { class: 'pa-v', text: v })); }
  function empty(t) { return h('p', { class: 'reason', text: t }); }
  function table(head, rows) {
    return h('div', { class: 'tbl-wrap pa-tbl' }, h('table', { class: 'tbl' }, h('thead', {}, h('tr', {}, head.map(function (x) { return h('th', { scope: 'col', text: x }); }))),
      h('tbody', {}, rows.map(function (r) { var tr = h('tr', r.attrs || {}, r.cells.map(function (c) { return h('td', { text: c == null ? '' : String(c) }); })); return tr; }))));
  }
  function occurrences() { return S.val ? S.val.total : S.parts.length; }

  /* ───────── inputs ───────── */
  function revalidate() {
    var names = S.parts.filter(function (f) { return f.status === 'ok'; }).map(function (f) { return f.name; });
    S.val = S.bom ? P().validateBom(S.bom, names, S.level) : null;
    renderInputs(); renderRun();
  }
  function addParts(fileList) {
    var all = Array.prototype.slice.call(fileList || []);
    var d = P().dedupe(all);
    S.dupes = d.duplicates;
    var cls = P().classifyFiles(d.kept);
    S.parts = d.kept.map(function (f, i) { var c = cls[i]; c.file = f; return c; });
    S.bench = ''; R.bench.value = '';
    revalidate();
  }
  function readText(file) {
    if (file.text) return file.text();
    return new Promise(function (res, rej) { var fr = new FileReader(); fr.onload = function () { res(fr.result); }; fr.onerror = rej; fr.readAsText(file); });
  }
  function setBom(file) {
    S.bomFile = file; S.bench = ''; R.bench.value = '';
    if (!file) { S.bomText = ''; S.bom = null; revalidate(); return; }
    if (file.size > 1024 * 1024) { S.bom = { rows: [], errors: ['The BOM is larger than 1 MB.'], columns: [] }; revalidate(); return; }
    readText(file).then(function (t) { S.bomText = t; S.bom = P().parseBom(t); revalidate(); }, function () { S.bom = { rows: [], errors: ['The BOM could not be read.'], columns: [] }; revalidate(); });
  }
  function setDrawing(file) {
    S.drawing = file; S.bench = ''; R.bench.value = '';
    previewPdf(file ? URL.createObjectURL(file) : '', file ? file.name : '');
    renderRun();
  }
  function previewPdf(url, name) {
    var tok = ++S.pdfTok;
    if (S.draw.url && S.draw.url.indexOf('blob:') === 0) URL.revokeObjectURL(S.draw.url);
    S.draw = { name: name, url: url };
    R.pdfName.textContent = name || 'No drawing selected';
    var ctx = R.pdfCanvas.getContext('2d'); ctx.clearRect(0, 0, R.pdfCanvas.width, R.pdfCanvas.height);
    R.pdfBox.hidden = !url; R.pdfMsg.textContent = '';
    if (!url) return;
    if (typeof pdfjsLib === 'undefined') { R.pdfMsg.textContent = 'The PDF reader did not load; the file will still be uploaded.'; return; }
    if (pdfjsLib.GlobalWorkerOptions) pdfjsLib.GlobalWorkerOptions.workerSrc = '/pdf.worker.min.js';
    pdfjsLib.getDocument(url).promise.then(function (doc) {
      if (tok !== S.pdfTok) { doc.destroy(); return; }
      return doc.getPage(1).then(function (page) {
        var vp0 = page.getViewport({ scale: 1 }), sc = Math.min(2, 560 / vp0.width), vp = page.getViewport({ scale: sc });
        R.pdfCanvas.width = Math.floor(vp.width); R.pdfCanvas.height = Math.floor(vp.height);
        return page.render({ canvasContext: R.pdfCanvas.getContext('2d'), viewport: vp }).promise.then(function () { R.pdfMsg.textContent = 'Page 1 of ' + doc.numPages; doc.destroy(); });
      });
    }).catch(function () { if (tok === S.pdfTok) R.pdfMsg.textContent = 'The PDF could not be previewed (it may be corrupt or password protected).'; });
  }
  function setLevel(l) { S.level = l; renderLevelHint(); revalidate(); }
  function pickBenchmark(id) {
    S.bench = id || '';
    if (!id) { renderInputs(); renderRun(); return; }
    var b = S.benchmarks.filter(function (x) { return x.id === id; })[0]; if (!b) return;
    S.parts = b.parts.map(function (n) { return { name: n, size: null, ext: P().extOf(n), status: 'ok', note: 'packaged benchmark input', file: null }; });
    S.dupes = []; S.drawing = null; S.bomFile = null; S.level = b.level;
    Array.prototype.forEach.call(R.levelRadios, function (x) { x.checked = Number(x.value) === b.level; });
    R.parts.value = ''; R.drawingIn.value = ''; R.bomIn.value = '';
    previewPdf(API + '/benchmarks/' + encodeURIComponent(id) + '/drawing', b.drawing);
    fetch(API + '/benchmarks/' + encodeURIComponent(id) + '/bom').then(function (r) { return r.ok ? r.text() : Promise.reject(); }).then(function (t) {
      if (S.bench !== id) return; S.bomText = t; S.bom = P().parseBom(t); renderLevelHint(); revalidate();
    }, function () { S.bom = { rows: [], errors: ['The packaged BOM could not be loaded.'], columns: [] }; revalidate(); });
    renderLevelHint(); revalidate();
  }

  function renderLevelHint() {
    R.levelHint.textContent = (S.level === 4 ? 'Level 4: a dimensioned, assembled drawing plus the BOM.' : 'Level 3: an exploded drawing plus the BOM.') +
      ' Automatic validation here is structural (files, BOM, quantities); the engine checks the drawing content in the first stage.';
  }
  function renderInputs() {
    // parts manifest
    R.partsBody.replaceChildren.apply(R.partsBody, S.parts.map(function (f) {
      return h('tr', { 'data-status': f.status }, h('td', { text: f.name }), h('td', { class: 'num', text: f.size == null ? '' : P().fmtBytes(f.size) }), h('td', { text: f.ext }),
        h('td', {}, h('span', { class: 'badge-c ' + (f.status === 'ok' ? 'ok' : f.status === 'ignored' ? 'steel' : 'err'), text: f.status }), f.note ? h('span', { class: 'reason', text: ' ' + f.note }) : null));
    }));
    R.partsWrap.hidden = !S.parts.length;
    R.partsCount.textContent = S.parts.length ? S.parts.length + ' file' + (S.parts.length > 1 ? 's' : '') + (S.dupes.length ? '; duplicates skipped: ' + S.dupes.join(', ') : '') : 'No part files yet.';
    // bom
    var rows = (S.bom && S.bom.rows) || [];
    R.bomBody.replaceChildren.apply(R.bomBody, rows.map(function (r) { return h('tr', {}, h('td', { text: r.id }), h('td', { text: r.file }), h('td', { text: r.description }), h('td', { class: 'num', text: r.quantity == null ? '?' : r.quantity })); }));
    R.bomWrap.hidden = !rows.length;
    var v = S.val;
    R.bomSum.textContent = v ? 'Sum of quantities: ' + v.total + '  (rule: 4 to 35 occurrences, up to 25 preferred)' : 'Choose a BOM CSV with columns id, file, description, quantity.';
    R.bomSum.setAttribute('data-tone', v ? (v.rule.status === 'ok' ? 'ok' : v.rule.status === 'above_preferred' ? 'warn' : 'err') : 'muted');
    var msgs = [];
    if (v) { v.blockers.forEach(function (t) { msgs.push(['err', t]); }); v.warnings.forEach(function (t) { msgs.push(['warn', t]); }); if (v.ok && !v.warnings.length) msgs.push(['ok', 'BOM and uploaded files agree.']); }
    R.bomMsgs.replaceChildren.apply(R.bomMsgs, msgs.map(function (m) { return h('li', { 'data-tone': m[0], text: m[1] }); }));
    var est = P().estimate({ occurrences: occurrences(), worker: S.worker, recording: S.recording, maxCost: S.maxCost });
    R.estTime.textContent = est.text; R.estCost.textContent = est.costText;
  }

  /* ───────── run gating ───────── */
  function runReason() {
    if (S.busy) return 'Starting the job...';
    if (S.job && P().isActive(S.job.state)) return 'A job is already running. Cancel it or wait for it to finish.';
    if (S.worker === 'solidworks' && !(S.cap && S.cap.workers.solidworks.available)) return 'SolidWorks is not available: ' + ((S.cap && S.cap.workers.solidworks.reason) || 'unknown');
    if (!S.bench) {
      if (!S.parts.length) return 'Add the part files (folder or drag and drop).';
      if (S.parts.some(function (f) { return f.status === 'rejected'; })) return 'Remove the rejected part files first.';
      if (!S.parts.some(function (f) { return f.status === 'ok'; })) return 'None of the chosen files is a part file (.step, .stp, .sldprt).';
      if (!S.drawing) return 'Choose the assembly drawing PDF.';
      if (!S.bomFile) return 'Choose the BOM CSV.';
    }
    if (!S.bom) return 'The BOM is not loaded yet.';
    if (S.val && !S.val.ok) return 'Fix the BOM problems listed above.';
    var mc = Number(S.maxCost); if (!(mc >= 0 && mc <= 20)) return 'Maximum cost must be between 0 and 20 USD.';
    return '';
  }
  function renderRun() {
    var why = runReason(), active = S.job && P().isActive(S.job.state);
    R.run.setAttribute('aria-disabled', why ? 'true' : 'false'); R.runWhy.textContent = why;
    R.cancel.disabled = !active;
    var canRetry = S.job && ['FAILED', 'CANCELLED', 'REVIEW_REQUIRED'].indexOf(S.job.state) >= 0;
    R.retry.disabled = !canRetry;
    R.retry.title = canRetry ? '' : 'Retry is available after a failed, cancelled or review-required job.';
    R.workerNote.textContent = S.worker === 'mock' ? MOCK_LABEL + '. Nothing here is a CAD result.' : 'Native SolidWorks build; one live CAD job at a time.';
    R.reco.setAttribute('data-on', String(S.recording));
  }
  function startJob() {
    var why = runReason(); if (why) { R.runWhy.focus(); announce(why); return; }
    S.busy = true; renderRun();
    var req;
    if (S.bench) req = call('POST', '/jobs', { benchmark: S.bench, level: S.level, recording: S.recording, exploded: S.exploded, worker: S.worker, max_cost_usd: Number(S.maxCost) });
    else {
      var fd = new FormData();
      S.parts.forEach(function (f) { if (f.status === 'ok') fd.append('parts', f.file, f.name); });
      fd.append('drawing', S.drawing, S.drawing.name); fd.append('bom', S.bomFile, S.bomFile.name);
      fd.append('level', S.level); fd.append('recording', S.recording ? '1' : '0'); fd.append('exploded', S.exploded ? '1' : '0'); fd.append('worker', S.worker); fd.append('max_cost_usd', S.maxCost);
      req = call('POST', '/jobs', fd);
    }
    req.then(function (r) { S.busy = false; toast(r.idempotent ? 'An identical job is already running; showing it.' : 'Job started.', 'info'); selectJob(r.job_id); refreshJobs(); },
      function (e) { S.busy = false; S.jobErr = e.message; renderRun(); renderStatus(); toast('The job could not be started: ' + e.message, 'err'); });
  }
  function cancelJob() {
    if (!S.job) return;
    call('POST', '/jobs/' + encodeURIComponent(S.job.job_id) + '/cancel').then(function () { announce('Cancel requested'); toast('Cancel requested. The job stops at the next safe point.', 'info'); },
      function (e) { toast('Cancel failed: ' + e.message, 'err'); });
  }
  function retryJob() {
    if (!S.job) return;
    call('POST', '/jobs/' + encodeURIComponent(S.job.job_id) + '/retry').then(function (r) { selectJob(r.job_id); refreshJobs(); }, function (e) { toast('Retry failed: ' + e.message, 'err'); });
  }

  /* ───────── job polling ───────── */
  function stopPoll() { if (S.poll) { clearTimeout(S.poll); S.poll = null; } S.pollSeq++; }
  function selectJob(id) {
    stopPoll(); S.job = null; S.jobErr = ''; S.cursor = 0; S.log = []; S.transforms = null; S.tfErr = ''; S.meshNote = ''; S.artifacts = []; S.sel = null;
    if (S.viewer) S.viewer.clear();
    renderAll();
    if (!id) { McA.persist.remove(KEY); return; }
    McA.persist.set(KEY, id);
    tick(id, S.pollSeq);
  }
  function tick(id, seq) {
    call('GET', '/jobs/' + encodeURIComponent(id)).then(function (j) {
      if (seq !== S.pollSeq) return;
      var was = S.job && S.job.state; S.job = j;
      call('GET', '/jobs/' + encodeURIComponent(id) + '/events?since=' + S.cursor).then(function (e) {
        if (seq !== S.pollSeq) return;
        (e.events || []).forEach(function (ev) { S.log.push(ev); }); S.log = S.log.slice(-200); S.cursor = e.last_seq || S.cursor; renderLog();
      }, function () { /* the snapshot already has the last event */ });
      renderAll();
      if (P().isActive(j.state)) S.poll = setTimeout(function () { tick(id, seq); }, 900);
      else { if (was !== j.state || !S.artifacts.length) onTerminal(j, seq); refreshJobs(); }
    }, function (e) {
      if (seq !== S.pollSeq) return;
      if (e.status === 404) { S.job = null; S.jobErr = 'This job no longer exists.'; McA.persist.remove(KEY); renderAll(); return; }
      S.jobErr = e.message; renderStatus(); S.poll = setTimeout(function () { tick(id, seq); }, 3000);
    });
  }
  function onTerminal(j, seq) {
    announce('Job ' + j.state.toLowerCase().replace('_', ' '));
    call('GET', '/jobs/' + encodeURIComponent(j.job_id) + '/artifacts').then(function (a) {
      if (seq !== S.pollSeq) return;
      S.artifacts = a.artifacts || []; renderExports();
      var tf = S.artifacts.filter(function (x) { return x.type === 'transforms' && x.available; })[0];
      if (tf) loadTransforms(j.job_id, tf.id, seq); else { S.tfErr = ''; renderViewerState(); }
    }, function (e) { S.tfErr = 'The artifact list could not be loaded: ' + e.message; renderViewerState(); });
  }
  function refreshJobs() {
    call('GET', '/jobs').then(function (r) {
      S.jobs = r.jobs || [];
      R.history.replaceChildren.apply(R.history, [h('option', { value: '', text: S.jobs.length ? 'Select a previous job...' : 'No previous jobs' })].concat(S.jobs.slice(0, 30).map(function (x) {
        return h('option', { value: x.job_id, text: x.job_id + '  (' + (x.state || '?') + ', level ' + (x.level || '?') + ')' }); })));
      if (S.job) R.history.value = S.job.job_id;
      else if (!S.autoTried) {            // a fresh browser has no stored job id: reattach to a job that is still running on the server (never starts one)
        S.autoTried = true;
        var act = S.jobs.filter(function (x) { return P().isActive(x.state); })[0];
        if (act) selectJob(act.job_id);
      }
    }, function () { /* history is optional */ });
  }

  /* ───────── viewer ───────── */
  function ensureViewer() {
    if (S.viewer && S.viewer.ok) return S.viewer;
    if (S.viewer) { S.viewer.dispose(); S.viewer = null; }
    R.canvas.replaceChildren();
    S.viewer = McA.pasviewer.create(R.canvas, {
      onError: function (m) { R.vmsg.textContent = m; },
      onSelect: function (id) { S.sel = id; renderList(); renderInstances(); var o = occ(id); announce(id ? 'Selected ' + (o ? o.name || o.id : id) : 'Selection cleared'); },
      onHover: function (id) { R.list.querySelectorAll('li').forEach(function (li) { li.classList.toggle('is-hover', li.getAttribute('data-id') === id); }); },
      onModeSettled: function () { R.modeNote.hidden = false; }
    });
    return S.viewer;
  }
  function occ(id) { return S.transforms && S.transforms.occurrences.filter(function (o) { return o.id === id; })[0]; }
  function loadTransforms(jid, aid, seq) {
    fetch(artUrl(jid, aid)).then(function (r) { return r.ok ? r.json() : Promise.reject(new Error('HTTP ' + r.status)); }).then(function (doc) {
      if (seq !== S.pollSeq) return;
      var v = P().validateTransforms(doc);
      if (!v.ok) { S.transforms = null; S.tfErr = 'transforms.json is not valid: ' + v.errors.slice(0, 5).join('; ') + (v.errors.length > 5 ? '; ...' : ''); renderViewerState(); return; }
      S.tfErr = '';
      S.transforms = { doc: doc, occurrences: v.occurrences };
      renderViewerState(); renderList();
      var vw = ensureViewer(); if (!vw.ok) return;
      vw.setMode(S.mode, false);
      vw.load(v.occurrences, function (mesh) { return artUrl(jid, P().resolveMesh(aid, mesh)); }).then(function (res) {
        if (!res || seq !== S.pollSeq) return;
        S.meshNote = res.failed.length ? res.failed.length + ' of ' + res.total + ' meshes could not be shown: ' + res.failed.slice(0, 4).map(function (f) { return f.id; }).join(', ') : '';
        if (!res.loaded) S.meshNote = 'No meshes could be loaded for this job.';
        renderViewerState(); announce(res.loaded + ' components loaded');
      });
    }, function (e) { if (seq === S.pollSeq) { S.transforms = null; S.tfErr = 'transforms.json could not be loaded: ' + e.message; renderViewerState(); } });
  }
  function setMode(m) {
    S.mode = m;
    R.modeBtns.forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-mode') === m)); });
    R.modeNote.hidden = m !== 'exploded' && !R.modeNote.textContent;
    if (S.viewer) S.viewer.setMode(m, true);
  }
  function renderViewerState() {
    var has = !!S.transforms, banner = S.tfErr || S.meshNote;
    R.vbanner.hidden = !banner; R.vbanner.textContent = banner;
    R.vbanner.setAttribute('data-tone', S.transforms ? 'warn' : 'err');
    var msg = '';
    if (!S.job) msg = 'No job yet. Run a job or open a previous one to see the assembly here.';
    else if (P().isActive(S.job.state)) msg = 'The model appears when the job finishes.';
    else if (!has && !S.tfErr) msg = 'This job published no component meshes (no transforms.json), so there is nothing to show.';
    else if (!has) msg = 'The assembly cannot be shown.';
    R.vmsg.textContent = msg; R.vmsg.hidden = !msg;
    R.vtools.querySelectorAll('button').forEach(function (b) { b.disabled = !has; });
    R.mockTag.hidden = !(S.job && S.job.mock);
    R.vcount.textContent = has ? S.transforms.occurrences.length + ' components' : '';
  }
  function renderList() {
    var occs = S.transforms ? S.transforms.occurrences : [];
    R.list.replaceChildren.apply(R.list, occs.map(function (o) {
      var li = h('li', { 'data-id': o.id, class: S.sel === o.id ? 'is-sel' : '' });
      var b = h('button', { type: 'button', 'aria-pressed': String(S.sel === o.id), onclick: function () { if (S.viewer) S.viewer.select(S.sel === o.id ? null : o.id, true); else { S.sel = o.id; renderList(); } },
        onmouseenter: function () { if (S.viewer) S.viewer.hover(o.id); }, onmouseleave: function () { if (S.viewer) S.viewer.hover(null); }, onfocus: function () { if (S.viewer) S.viewer.hover(o.id); }, onblur: function () { if (S.viewer) S.viewer.hover(null); } },
      h('span', { class: 'pa-li-n', text: o.name || o.id }), h('span', { class: 'pa-li-id', text: o.id + (o.fixed ? ' (fixed)' : '') }));
      li.append(b); return li;
    }));
    R.listWrap.hidden = !occs.length;
  }

  /* ───────── status, stages, log ───────── */
  function renderStatus() {
    var j = S.job, c = P().chipFor(j && j.state, j && j.mock);
    R.chip.replaceChildren(chipEl(c));
    var pct = j && typeof j.progress === 'number' ? Math.round(Math.max(0, Math.min(1, j.progress)) * 100) : null;
    if (j && j.state === 'VERIFIED' && !j.mock) pct = 100;
    R.barFill.style.width = (pct == null ? 0 : pct) + '%';
    R.bar.setAttribute('aria-valuenow', pct == null ? '0' : String(pct)); R.bar.setAttribute('aria-valuetext', pct == null ? 'not started' : pct + ' percent');
    R.bar.hidden = !j;
    R.pctTxt.textContent = j ? (pct == null ? '' : pct + '%') : '';
    R.elapsed.textContent = j ? P().fmtElapsed(j.elapsed_ms) : '--:--';
    R.cost.textContent = j ? (j.mock ? 'No API cost (mock)' : P().fmtCost(j.cost_usd)) : 'not measured';
    var q = j && j.state === 'QUEUED' ? (j.queue && j.queue.waiting_for_running_job ? 'Queued: another CAD job is running. This one starts when it finishes.' : 'Queued: starting.') : '';
    var stall = j ? P().stallNote(j.state, j.stalled_s) : '';
    R.jobLine.textContent = S.jobErr || q || stall || (j && j.last_event ? clean(j.last_event.message || '') : '');
    R.jobLine.setAttribute('data-tone', S.jobErr ? 'err' : (stall ? 'warn' : ''));
    document.querySelectorAll('.sb-item[data-page="parts-assembly"] .sb-run').forEach(function (n) { n.hidden = !(j && P().isActive(j.state)); });
  }
  function renderStages() {
    var rows = (S.job && S.job.stages) || (S.cap && S.cap.stages.map(function (s) { return { id: s.id, label: s.label, status: 'pending', progress: null, message: '', blocker: '' }; })) || [];
    R.stages.replaceChildren.apply(R.stages, rows.map(function (s) {
      var tone = P().stageTone(s.status), pct = typeof s.progress === 'number' ? Math.round(s.progress * 100) : null;
      return h('li', { class: 'pa-stage', 'data-status': s.status, 'data-tone': tone, 'aria-current': s.status === 'running' ? 'step' : null },
        h('span', { class: 'pa-dot', 'aria-hidden': 'true' }), h('span', { class: 'pa-st-l', text: s.label }),
        h('span', { class: 'pa-st-s', text: s.status === 'done' ? 'done' : s.status + (s.status === 'running' && pct != null ? ' ' + pct + '%' : '') }),
        s.blocker ? h('span', { class: 'pa-blocker', role: 'note', text: 'Blocker: ' + clean(s.blocker) }) : null);
    }));
  }
  function renderLog() {
    R.log.replaceChildren.apply(R.log, S.log.slice(-40).map(function (e) { return h('li', {}, h('span', { class: 'pa-ev-s', text: '#' + e.seq + ' ' + e.stage + ' ' + e.status }), ' ' + clean(e.message || '')); }));
  }

  /* ───────── results / corrections ───────── */
  function sectionTitle(t, n) { return h('h4', { class: 'pa-h4', text: t + (n != null ? ' (' + n + ')' : '') }); }
  function flagText(x) { return typeof x === 'string' ? x : (x && (x.text || x.message || x.description || x.note)) || JSON.stringify(x); }
  function renderInstances() {
    var res = S.job && S.job.result; if (!res || !res.instances) { R.instBox.replaceChildren(); return; }
    R.instBox.replaceChildren(sectionTitle('Instances', res.instances.length), table(['Instance', 'Part', 'Status', 'Fixed'], res.instances.map(function (i) {
      return { attrs: { 'data-id': i.id, class: S.sel === i.id ? 'is-sel' : '' }, cells: [i.id, i.part_id || '', i.constrained_status || '', i.fixed ? 'yes' : 'no'] }; })));
  }
  function renderResults() {
    var j = S.job, res = j && j.result, box = R.resBody, kids = [];
    if (!j) kids.push(empty('Results appear here when a job finishes.'));
    else if (!res) kids.push(empty(P().isActive(j.state) ? 'The job is still running.' : 'This job published no result.'));
    else {
      if (j.mock || res.mock) kids.push(h('p', { class: 'pa-note', 'data-tone': 'info', text: MOCK_LABEL + '. The numbers below are synthetic.' }));
      if (res.error) kids.push(h('p', { class: 'pa-note', 'data-tone': 'err', text: 'Error: ' + clean(res.error) }));
      var fd = res.full_definition;
      kids.push(sectionTitle('Full definition'));
      kids.push(fd ? h('div', { class: 'pa-kvs' }, kv('Result', fd.pass ? 'pass' : 'not passed'), kv('Mates', String(fd.mate_count != null ? fd.mate_count : '')), kv('Fixed components', (fd.fixed_components || []).join(', ') || 'none'),
        kv('Not fully constrained', (fd.not_fully_constrained || []).join(', ') || 'none')) : empty('No full-definition evidence was reported.'));
      kids.push(h('div', { class: 'pa-kvs' }, kv('Interference count', res.interference_count == null ? 'not reported' : String(res.interference_count)), kv('Mate errors', String((res.mate_errors || []).length)),
        kv('Elapsed', P().fmtElapsed(res.elapsed_ms)), kv('Run cost', res.run_cost ? (j.mock ? 'No API cost (mock)' : P().fmtCost(res.run_cost.usd)) : 'not measured')));
      if ((res.mate_errors || []).length) kids.push(sectionTitle('Mate errors', res.mate_errors.length), h('ul', { class: 'pa-ul' }, res.mate_errors.map(function (m) { return h('li', { text: flagText(m) }); })));
      var gates = res.gates || {}, gk = Object.keys(gates);
      if (gk.length) kids.push(sectionTitle('Gates'), h('div', { class: 'pa-gates' }, gk.map(function (k) {
        var v = gates[k]; return h('span', { class: 'badge-c ' + (v === true ? 'ok' : v === false ? 'err' : 'steel'), text: k + ': ' + (v === true ? 'pass' : v === false ? 'fail' : 'n/a') }); })));
      if ((res.dimension_checks || []).length) kids.push(sectionTitle('Dimension checks', res.dimension_checks.length), table(['Id', 'Check', 'Expected', 'Measured', 'Tolerance', 'Result'],
        res.dimension_checks.map(function (d) { return { cells: [d.id, d.text, d.expected, d.measured + (d.unit ? ' ' + d.unit : ''), d.tolerance, d.pass ? 'pass' : 'FAIL'] }; })));
      kids.push(sectionTitle('Assumptions and review flags', (res.assumptions || []).length));
      kids.push((res.assumptions || []).length ? h('ul', { class: 'pa-ul' }, res.assumptions.map(function (a) {
        var rr = a && typeof a === 'object' && (a.review_required || a.flag === 'REVIEW_REQUIRED');
        return h('li', {}, rr ? h('span', { class: 'badge-c warn', text: 'REVIEW_REQUIRED' }) : null, ' ' + flagText(a)); })) : empty('None reported.'));
      kids.push(sectionTitle('Corrections', (res.corrections || []).length));
      kids.push((res.corrections || []).length ? table(['Stage', 'Class', 'Attempt', 'Before', 'After', 'Evidence', 'Cost'], res.corrections.map(function (c) {
        return { cells: [c.stage, c.failure_class, c.attempt, c.before, c.after, c.evidence, typeof c.cost_usd === 'number' ? '$' + c.cost_usd.toFixed(2) : ''] }; })) : empty('No automatic corrections were needed or reported.'));
      kids.push(sectionTitle('Warnings', (res.warnings || []).length));
      kids.push((res.warnings || []).length ? h('ul', { class: 'pa-ul' }, res.warnings.map(function (w) { return h('li', { text: clean(flagText(w)) }); })) : empty('None.'));
      if (res.scores) kids.push(sectionTitle('Scores'), h('div', { class: 'pa-kvs' }, Object.keys(res.scores).map(function (k) { var v = res.scores[k]; return kv(k, typeof v === 'object' ? JSON.stringify(v) : String(v)); })));
      if (res.exploded_view) kids.push(h('div', { class: 'pa-kvs' }, kv('Native exploded view', (res.exploded_view.name || '') + (res.exploded_view.steps != null ? ' (' + res.exploded_view.steps + ' steps)' : ''))));
      if (res.recording) kids.push(h('div', { class: 'pa-kvs' }, kv('Recording', typeof res.recording === 'object' ? JSON.stringify(res.recording) : String(res.recording))));
    }
    box.replaceChildren.apply(box, kids);
    renderInstances();
    // instances table goes first inside the body
    box.prepend(R.instBox);
    R.resHead.setAttribute('aria-expanded', String(S.resultsOpen)); R.resBody.hidden = !S.resultsOpen;
    var wn = res && res.warnings ? res.warnings.length : 0;
    R.resCount.textContent = j ? (wn ? wn + ' warning' + (wn > 1 ? 's' : '') : '') : '';
  }

  /* ───────── exports ───────── */
  function renderExports() {
    var slots = P().exportSlots(S.artifacts, S.job && S.job.mock), jid = S.job && S.job.job_id;
    R.exports.replaceChildren.apply(R.exports, slots.map(function (s) {
      var li = h('li', { class: 'pa-ex', 'data-type': s.type, 'data-enabled': String(s.enabled) });
      if (s.enabled && jid) {
        li.append(h('a', { class: 'btn secondary sm pa-ex-a', href: artUrl(jid, s.artifact.id), download: '', 'data-artifact': s.artifact.id }, icon('download', 14), h('span', { text: s.label })));
        li.append(h('span', { class: 'pa-ex-m' }, s.artifact.size != null ? P().fmtBytes(s.artifact.size) : '', s.verified ? h('span', { class: 'badge-c ok', text: 'verified' }) : h('span', { class: 'badge-c warn', title: s.warn, text: 'not verified' })));
      } else {
        var id = 'pa-why-' + s.type;
        li.append(h('button', { class: 'btn secondary sm pa-ex-a', type: 'button', 'aria-disabled': 'true', 'aria-describedby': id, title: s.why, onclick: function () { announce(s.why); } }, icon('download', 14), h('span', { text: s.label })));
        li.append(h('span', { class: 'reason', id: id, text: s.why }));
      }
      return li;
    }));
    var mp4 = S.job && S.artifacts.filter(function (a) { return a.type === 'recording_mp4' && a.available; })[0];
    R.video.hidden = !mp4;
    if (mp4) { var src = artUrl(S.job.job_id, mp4.id, true); if (R.video.getAttribute('data-src') !== src) { R.video.setAttribute('data-src', src); R.video.src = src; } }
    else { R.video.removeAttribute('src'); R.video.removeAttribute('data-src'); }
  }

  function renderAll() { renderStatus(); renderStages(); renderRun(); renderViewerState(); renderList(); renderResults(); renderExports(); renderLog(); }

  /* ───────── build ───────── */
  function seg(name, items, onPick) {
    var radios = [];
    var box = h('div', { class: 'pa-seg', role: 'radiogroup', 'aria-label': name }, items.map(function (it) {
      var id = 'pa-' + name.replace(/\W+/g, '') + '-' + it[0];
      var inp = h('input', { type: 'radio', name: 'pa-' + name.replace(/\W+/g, ''), id: id, value: it[0], checked: it[2] ? true : null, onchange: function () { onPick(it[0]); } });
      radios.push(inp);
      return h('label', { for: id }, inp, h('span', { text: it[1] }));
    }));
    return { box: box, radios: radios };
  }
  function toggle(id, label, on, note, onChange, opts) {
    opts = opts || {};
    var inp = h('input', { type: 'checkbox', id: id, checked: on ? true : null, disabled: opts.locked ? true : null, onchange: function () { if (onChange) onChange(inp.checked); } });
    return h('div', { class: 'pa-toggle' + (opts.locked ? ' is-locked' : '') }, h('label', { for: id }, inp, h('span', { class: 'pa-tl', text: label }), opts.locked ? icon('check', 14) : null), note ? h('p', { class: 'reason', id: id + '-note', text: note }) : null);
  }
  function dropzone(id, label, accept, multiple, dirs, onFiles) {
    var inp = h('input', { type: 'file', id: id, class: 'pa-dz-input', accept: accept || null, multiple: multiple ? true : null, 'aria-label': label,
      onchange: function () { onFiles(inp.files); } });
    if (dirs) { inp.setAttribute('webkitdirectory', ''); }
    var box = h('label', { class: 'pa-drop', for: id }, h('span', { class: 'pa-dz-ic' }, icon(dirs ? 'folder-up' : 'cloud-upload', 22)), h('span', { class: 'pa-dz-main', text: label }), inp);
    ['dragenter', 'dragover'].forEach(function (ev) { box.addEventListener(ev, function (e) { e.preventDefault(); box.classList.add('is-over'); }); });
    ['dragleave', 'drop'].forEach(function (ev) { box.addEventListener(ev, function (e) { e.preventDefault(); box.classList.remove('is-over'); }); });
    box.addEventListener('drop', function (e) { if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) onFiles(e.dataTransfer.files); });
    return { box: box, input: inp };
  }

  function build() {
    var root = $('page-parts-assembly');
    var partsDz = dropzone('pa-parts', 'Choose the parts folder (or drop part files)', '.step,.stp,.sldprt', true, true, addParts);
    var partsPick = h('label', { class: 'btn secondary sm', for: 'pa-parts-files' }, icon('files', 14), 'Choose files instead');
    var partsFiles = h('input', { type: 'file', id: 'pa-parts-files', class: 'pa-dz-input', multiple: true, accept: '.step,.stp,.sldprt', 'aria-label': 'Choose part files', onchange: function () { addParts(partsFiles.files); } });
    R.parts = partsDz.input; R.partsFiles = partsFiles;
    R.partsCount = h('p', { class: 'reason', id: 'pa-parts-count', 'aria-live': 'polite' });
    R.partsBody = h('tbody'); R.partsWrap = h('div', { class: 'tbl-wrap pa-tbl', hidden: true }, h('table', { class: 'tbl', 'aria-label': 'Part files' }, h('thead', {}, h('tr', {}, ['File', 'Size', 'Type', 'Status'].map(function (x) { return h('th', { scope: 'col', text: x }); }))), R.partsBody));
    var drawDz = dropzone('pa-drawing', 'Assembly drawing (PDF)', '.pdf,application/pdf', false, false, function (fl) { setDrawing(fl[0] || null); });
    R.drawingIn = drawDz.input;
    R.pdfName = h('span', { class: 'pa-pdf-n', text: 'No drawing selected' }); R.pdfMsg = h('span', { class: 'reason', 'aria-live': 'polite' });
    R.pdfCanvas = h('canvas', { class: 'pa-pdf-c', role: 'img', 'aria-label': 'First page of the assembly drawing' });
    R.pdfBox = h('div', { class: 'pa-pdf', hidden: true }, R.pdfCanvas);
    var bomDz = dropzone('pa-bom', 'BOM (CSV: id, file, description, quantity)', '.csv,text/csv', false, false, function (fl) { setBom(fl[0] || null); });
    R.bomIn = bomDz.input;
    R.bomBody = h('tbody'); R.bomWrap = h('div', { class: 'tbl-wrap pa-tbl', hidden: true }, h('table', { class: 'tbl', 'aria-label': 'Parsed BOM' }, h('thead', {}, h('tr', {}, ['id', 'file', 'description', 'qty'].map(function (x) { return h('th', { scope: 'col', text: x }); }))), R.bomBody));
    R.bomSum = h('p', { class: 'pa-sum', 'aria-live': 'polite', 'data-tone': 'muted' }); R.bomMsgs = h('ul', { class: 'pa-msgs', 'aria-live': 'polite' });
    R.bench = h('select', { class: 'input-c', id: 'pa-bench', onchange: function () { pickBenchmark(R.bench.value); } }, h('option', { value: '', text: 'None (use my own files)' }));
    R.levelHint = h('p', { class: 'reason', id: 'pa-level-hint', 'aria-live': 'polite' });
    var lv = seg('Level', [['3', 'Level 3: exploded drawing + BOM', true], ['4', 'Level 4: dimensioned assembled drawing + BOM', false]], function (v) { setLevel(Number(v)); });
    R.levelRadios = lv.radios;

    R.workerSel = h('select', { class: 'input-c', id: 'pa-worker', onchange: function () { S.worker = R.workerSel.value; renderInputs(); renderRun(); } },
      h('option', { value: 'mock', text: MOCK_LABEL }), h('option', { value: 'solidworks', text: 'SolidWorks (native build)' }));
    R.workerNote = h('p', { class: 'reason', id: 'pa-worker-note', 'aria-live': 'polite' });
    R.maxCostIn = h('input', { class: 'input-c', id: 'pa-maxcost', type: 'number', min: '0', max: '20', step: '0.5', value: '5', 'aria-describedby': 'pa-est-cost', oninput: function () { S.maxCost = R.maxCostIn.value; renderInputs(); renderRun(); } });
    R.estTime = h('p', { class: 'reason', id: 'pa-est-time' }); R.estCost = h('p', { class: 'reason', id: 'pa-est-cost' });
    R.reco = toggle('pa-recording', 'OBS recording', false, 'Optional. Requires OBS Studio with the WebSocket v5 server enabled on the machine that runs this server. If a recording is requested but OBS is unavailable, the recording gate fails; it is never faked.', function (on) { S.recording = on; renderInputs(); renderRun(); });
    var recWrap = R.reco;

    R.run = h('button', { class: 'btn pa-gold', id: 'pa-run', type: 'button', 'aria-disabled': 'true', 'aria-describedby': 'pa-run-why', onclick: startJob }, icon('play', 16), 'Run');
    R.cancel = h('button', { class: 'btn secondary', id: 'pa-cancel', type: 'button', disabled: true, onclick: cancelJob }, icon('cancel', 16), 'Cancel');
    R.retry = h('button', { class: 'btn secondary', id: 'pa-retry', type: 'button', disabled: true, onclick: retryJob }, icon('refresh', 16), 'Retry');
    R.runWhy = h('p', { class: 'reason', id: 'pa-run-why', tabindex: '-1', 'aria-live': 'polite' });
    R.history = h('select', { class: 'input-c', id: 'pa-history', 'aria-label': 'Previous jobs', onchange: function () { if (R.history.value) selectJob(R.history.value); } }, h('option', { value: '', text: 'No previous jobs' }));

    R.chip = h('span', { class: 'pa-chip-wrap', id: 'pa-state', role: 'status', 'aria-label': 'Job state' });
    R.barFill = h('i'); R.bar = h('div', { class: 'wf-pbar pa-bar', id: 'pa-bar', role: 'progressbar', 'aria-label': 'Job progress', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': '0', hidden: true }, R.barFill);
    R.pctTxt = h('span', { class: 'pa-pct' }); R.elapsed = h('span', { id: 'pa-elapsed', class: 'pa-v', text: '--:--' }); R.cost = h('span', { id: 'pa-cost', class: 'pa-v', text: 'not measured' });
    R.jobLine = h('p', { class: 'pa-jobline', id: 'pa-jobline', 'aria-live': 'polite' });
    R.stages = h('ol', { class: 'pa-stages', id: 'pa-stages', 'aria-label': 'Pipeline stages' });
    R.log = h('ol', { class: 'pa-log', id: 'pa-log', 'aria-label': 'Recent events' });

    var left = h('div', { class: 'pa-left' },
      h('section', { class: 'pa-card', 'aria-labelledby': 'pa-h-in' }, h('h2', { class: 'pa-h2', id: 'pa-h-in', text: 'Inputs' }),
        h('div', { class: 'fld' }, h('label', { for: 'pa-bench', text: 'Use packaged benchmark' }), R.bench, h('p', { class: 'reason', text: 'Original synthetic benchmark — not third-party CAD. Choosing one fills this form from the packaged inputs.' })),
        h('h3', { class: 'pa-h3', text: '1. Parts folder' }), partsDz.box, h('div', { class: 'pa-row' }, partsPick, partsFiles), R.partsCount, R.partsWrap,
        h('h3', { class: 'pa-h3', text: '2. Assembly drawing' }), drawDz.box, R.pdfName, R.pdfBox, R.pdfMsg,
        h('h3', { class: 'pa-h3', text: '3. Bill of materials' }), bomDz.box, R.bomSum, R.bomMsgs, R.bomWrap),
      h('section', { class: 'pa-card', 'aria-labelledby': 'pa-h-opt' }, h('h2', { class: 'pa-h2', id: 'pa-h-opt', text: 'Options' }),
        h('div', { class: 'fld' }, h('span', { class: 'sub-h', text: 'Level' }), lv.box, R.levelHint),
        toggle('pa-fulldef', 'Full-definition verification (mandatory)', true, 'Every component must be fixed or fully constrained. This cannot be turned off.', null, { locked: true }),
        toggle('pa-exploded', 'Automatic exploded view', true, 'Builds the native exploded view and the exploded STL.', function (on) { S.exploded = on; }),
        recWrap,
        h('div', { class: 'fld' }, h('label', { for: 'pa-worker', text: 'Worker' }), R.workerSel, R.workerNote),
        h('div', { class: 'fld' }, h('label', { for: 'pa-maxcost', text: 'Maximum API cost (USD, hard cap per job)' }), R.maxCostIn),
        h('div', { class: 'pa-est' }, h('strong', { text: 'Estimates' }), R.estTime, R.estCost)),
      h('section', { class: 'pa-card', 'aria-labelledby': 'pa-h-run' }, h('h2', { class: 'pa-h2', id: 'pa-h-run', text: 'Run' }),
        h('div', { class: 'pa-runbar' }, R.run, R.cancel, R.retry), R.runWhy,
        h('div', { class: 'fld' }, h('label', { for: 'pa-history', text: 'Previous jobs' }), R.history),
        h('div', { class: 'pa-prog' }, R.bar, h('div', { class: 'pa-meta' }, R.pctTxt, h('span', { class: 'pa-k', text: 'Elapsed' }), R.elapsed, h('span', { class: 'pa-k', text: 'API cost' }), R.cost)), R.jobLine,
        h('h3', { class: 'pa-h3', text: 'Stages' }), R.stages,
        h('details', { class: 'pa-details' }, h('summary', { text: 'Event log' }), R.log)));

    // right column
    R.canvas = h('div', { class: 'pa-canvas', id: 'pa-canvas' });
    R.vmsg = h('p', { class: 'pa-vmsg', id: 'pa-vmsg', role: 'status' }); R.vbanner = h('p', { class: 'pa-vbanner', id: 'pa-vbanner', role: 'alert', hidden: true });
    R.modeBtns = ['assembled', 'exploded'].map(function (m) { return h('button', { type: 'button', class: 'btn secondary sm', 'data-mode': m, 'aria-pressed': String(m === 'assembled'), disabled: true, onclick: function () { setMode(m); } }, m === 'assembled' ? 'Assembled' : 'Exploded'); });
    R.edgeBtn = h('button', { type: 'button', class: 'btn secondary sm', id: 'pa-edges', 'aria-pressed': 'true', disabled: true, onclick: function () { var on = R.edgeBtn.getAttribute('aria-pressed') !== 'true'; R.edgeBtn.setAttribute('aria-pressed', String(on)); R.edgeBtn.textContent = on ? 'Shaded with edges' : 'Shaded'; if (S.viewer) S.viewer.setEdges(on); } }, 'Shaded with edges');
    R.vtools = h('div', { class: 'pa-vtools', role: 'toolbar', 'aria-label': '3D view' }, h('div', { class: 'pa-grp', role: 'group', 'aria-label': 'Assembled or exploded' }, R.modeBtns), R.edgeBtn,
      h('button', { type: 'button', class: 'btn secondary sm', id: 'pa-fit', disabled: true, onclick: function () { if (S.viewer) S.viewer.fit(true); } }, icon('fit', 14), 'Fit'),
      h('button', { type: 'button', class: 'btn secondary sm', id: 'pa-iso', disabled: true, onclick: function () { if (S.viewer) S.viewer.resetIso(); } }, icon('reset', 14), 'Reset isometric'));
    R.modeNote = h('p', { class: 'reason pa-modenote', hidden: true, text: 'Assembled / exploded motion is an illustrative interpolation (not the native SolidWorks animation path).' });
    R.mockTag = h('span', { class: 'badge-c info', hidden: true, text: 'Preview (mock): never verified' });
    R.vcount = h('span', { class: 'reason', 'aria-live': 'polite' });
    R.list = h('ul', { class: 'pa-list', id: 'pa-list', 'aria-label': 'Components' }); R.listWrap = h('div', { class: 'pa-listwrap', hidden: true }, h('h3', { class: 'pa-h3', text: 'Components' }), R.list);
    var viewer = h('section', { class: 'pa-card pa-viewer', 'aria-labelledby': 'pa-h-view' },
      h('div', { class: 'pa-vhead' }, h('h2', { class: 'pa-h2', id: 'pa-h-view', text: '3D assembly' }), R.mockTag, R.vcount), R.vtools,
      R.vbanner, h('div', { class: 'pa-vbody' }, h('div', { class: 'pa-stage3d' }, R.canvas, R.vmsg), R.listWrap), R.modeNote);

    R.instBox = h('div', { class: 'pa-inst' });
    R.resCount = h('span', { class: 'pa-rc' });
    R.resHead = h('button', { type: 'button', class: 'pa-collh', id: 'pa-res-toggle', 'aria-expanded': 'true', 'aria-controls': 'pa-res-body', onclick: function () { S.resultsOpen = !S.resultsOpen; renderResults(); } },
      icon('chevron-down', 16), h('span', { text: 'Pipeline Results / Corrections' }), R.resCount);
    R.resBody = h('div', { class: 'pa-resbody', id: 'pa-res-body' });
    var results = h('section', { class: 'pa-card pa-results', 'aria-label': 'Pipeline Results and Corrections' }, h('h2', { class: 'pa-h2 pa-sr', text: 'Pipeline Results and Corrections' }), R.resHead, R.resBody);

    R.exports = h('ul', { class: 'pa-exports', id: 'pa-exports' });
    R.video = h('video', { class: 'pa-video', controls: true, preload: 'metadata', hidden: true, 'aria-label': 'Recording of the assembly build' });
    var exp = h('section', { class: 'pa-card', 'aria-labelledby': 'pa-h-ex' }, h('h2', { class: 'pa-h2', id: 'pa-h-ex', text: 'Export' }),
      h('p', { class: 'reason', text: 'Only files the job registered are listed. A file that is not verified is marked; do not treat it as a checked result.' }), R.exports, R.video);

    var head = h('header', { class: 'pg-head pa-head' }, h('h1', { tabindex: '-1', text: 'Parts → Assembly' }), R.chip);
    root.replaceChildren(head, h('div', { class: 'pa-grid' }, left, h('div', { class: 'pa-right' }, viewer, results, exp)));
    ['dragover', 'drop'].forEach(function (ev) { root.addEventListener(ev, function (e) { if (e.target === root) e.preventDefault(); }); });
  }

  function loadCapability() {
    return call('GET', '/capability').then(function (c) {
      S.cap = c; S.capErr = '';
      var sw = c.workers.solidworks;
      var opt = R.workerSel.querySelector('option[value="solidworks"]');
      opt.disabled = !sw.available; opt.textContent = 'SolidWorks (native build)' + (sw.available ? '' : ' — unavailable: ' + (sw.reason || 'not available'));
      S.worker = sw.available ? 'solidworks' : 'mock'; R.workerSel.value = S.worker;
      renderStages(); renderInputs(); renderRun();
    }, function (e) {
      S.capErr = e.message; R.runWhy.textContent = 'The Parts → Assembly service is not available: ' + e.message; R.run.setAttribute('aria-disabled', 'true'); R.run.setAttribute('data-off', 'true');
    });
  }
  function loadBenchmarks() {
    call('GET', '/benchmarks').then(function (r) {
      S.benchmarks = r.benchmarks || [];
      S.benchmarks.forEach(function (b) { R.bench.append(h('option', { value: b.id, text: 'Level ' + b.level + ' — ' + b.part_count + ' parts (original synthetic benchmark — not third-party CAD)' })); });
    }, function () { /* optional */ });
  }

  McA.pages['parts-assembly'] = {
    init: function () {
      if (S.inited || !$('page-parts-assembly')) return;
      S.inited = true; build(); renderLevelHint(); renderAll(); renderInputs();
      loadCapability().then(function () { return null; }); loadBenchmarks(); refreshJobs();
    },
    enter: function () {
      if (!S.inited) this.init();
      refreshJobs();
      var id = (S.job && S.job.job_id) || McA.persist.get(KEY, null);
      if (id && !S.job) selectJob(id);
      else if (S.job && P().isActive(S.job.state) && !S.poll) { S.pollSeq++; tick(S.job.job_id, S.pollSeq); }
      else if (S.job && S.transforms && (!S.viewer || !S.viewer.ok || !S.viewer.ids().length)) onTerminal(S.job, S.pollSeq);
    },
    leave: function () {
      stopPoll();                                           // the job keeps running on the server; enter() reconnects
      if (S.viewer) { S.viewer.dispose(); S.viewer = null; }
      if (R.canvas) R.canvas.replaceChildren();
      if (R.video) { try { R.video.pause(); } catch (e) { /* ignore */ } }
    },
    _state: S
  };
})();
