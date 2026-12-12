/* Assembly page (#/assembly?mode=design|weldments). Two modes in one frame:
   - weldments: the existing Weldments page (pages/weldments.js), mounted unchanged inside this page (its own run state, McA.weld).
   - design:    Assembly Design: a draft AssemblyIR edited in the setup panel, analysed live (POST /api/assemblies/analyze, 400 ms debounce), then run
                through the assembly pipeline (mock or SolidWorks worker) with SSE progress. Run state lives in McA.asm (features/asmrun.js).
   Both drafts live in memory while the page exists: switching mode never discards an edit and never cancels a run. Historical runs are read-only
   views of the server snapshot. Everything shown comes from the API (docs/assembly/API.md); no placeholder data. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  McA.pages = McA.pages || {};
  var h = function () { return McA.dom.h.apply(null, arguments); };
  var icon = function (n, s) { return McA.icons.get(n, s || 16); };
  var V = function () { return McA.asmview; };
  var A = function () { return McA.asm.state; };
  var $ = function (id) { return document.getElementById(id); };
  var DRAFT_KEY = 'mca.asm.draft', LAYOUT_KEY = 'mca.ui.asm.layout';
  var WTABS = [['tree', 'Component tree'], ['mates', 'Mates and conflicts'], ['interference', 'Interference'], ['bom', 'BOM']];
  var RTABS = [['validation', 'Validation'], ['artifacts', 'Artifacts'], ['needs', 'Needs input'], ['corrections', 'Corrections'], ['warnings', 'Warnings'], ['log', 'Log']];
  var S = {
    inited: false, visible: false, mode: 'design', ir: null, baseJson: '', fixtureId: '', expect: null, fixtures: [], fixturesErr: '', analysis: null, anErr: '', anBusy: false, skipped: 0,
    view: 'draft', record: false, drawing: false, wtab: 'tree', rtab: 'validation', worker: 'auto', logState: { sev: 'all' }, corr: { kind: '', id: '', vals: {}, why: '', err: null }, pane: 'setup',
    runJson: '', viewKey: '', viewerFailed: '', modelErr: '', loadedUrl: '', tick: null, anTimer: null, anSeq: 0, runErr: ''
  };
  var R = {}, editor = null, viewer = null;

  /* ───────── helpers ───────── */
  function snap() { return A().snap; }
  function announce(t) { var n = $('status-live'); if (n) n.textContent = t; }
  function toast(m, k) { if (McA.toast) McA.toast.show(m, k || 'info'); }
  function blankIr() {
    return { schema_version: 1, assembly_id: 'ASSEMBLY', revision: 1, units: 'mm', frame: { origin: 'assembly origin', handedness: 'right', axes: 'x right, y up, z toward viewer' }, components: [], instances: [], mates: [],
      subassemblies: {}, bom_policy: { subassemblies: 'expand', exclude_components: [] }, dof_policy: [], contact_policy: [], unknowns: [], warnings: [], provenance: { source: 'user', note: '', ref: '' } };
  }
  function normalize(ir) {
    var m = JSON.parse(JSON.stringify(ir || {}));
    m.components = m.components || []; m.instances = m.instances || []; m.mates = m.mates || [];
    m.components.forEach(function (c) { c.references = c.references || []; c.configs = c.configs || []; });
    m.instances.forEach(function (i) {
      i.pose = i.pose || {}; i.pose.position = Array.isArray(i.pose.position) ? i.pose.position.slice(0, 3) : [0, 0, 0]; i.pose.rotation = i.pose.rotation || V().ident();
      i.config = i.config || ''; i.fixed = !!i.fixed;
    });
    m.mates.forEach(function (x) { x.a = x.a || { instance: '', ref: '' }; x.b = x.b || { instance: '', ref: '' }; x.align = x.align || 'closest'; });
    return m;
  }
  function dirty() { return !!S.ir && JSON.stringify(S.ir) !== S.baseJson; }
  function hasContent() { return !!S.ir && (S.ir.components.length || S.ir.instances.length || S.ir.mates.length); }

  /* ───────── draft ───────── */
  function setDraft(ir, meta) {
    S.ir = normalize(ir); S.baseJson = JSON.stringify(S.ir); S.fixtureId = (meta && meta.fixture) || ''; S.expect = (meta && meta.expect) || null;
    S.analysis = null; S.anErr = ''; S.skipped = 0; S.view = 'draft'; S.runErr = '';
    editor.rebuild(); syncPlanText(); renderAll(); analyzeNow();
  }
  function confirmReplace(what) {
    if (!dirty() || !hasContent()) return Promise.resolve(true);
    return McA.dialog.open({ title: 'Replace the current draft?', body: 'You have unsaved edits in this assembly. ' + what + ' replaces them. A run that is already running is not affected.',
      actions: [{ id: 'cancel', label: 'Keep my edits' }, { id: 'ok', label: 'Replace', kind: 'danger' }], danger: true }).then(function (a) { return a === 'ok'; });
  }
  function loadFixture(id) {
    if (!id) return;
    confirmReplace('Loading the example').then(function (ok) {
      if (!ok) { R.fixSel.value = S.fixtureId; return; }
      McA.asmapi.fixture(id).then(function (r) { setDraft(r.ir, { fixture: id, expect: r.expect }); announce('Example ' + id + ' loaded'); },
        function (e) { toast('The example could not be loaded: ' + McA.asm.errText(e), 'err'); R.fixSel.value = S.fixtureId; });
    });
  }
  function startEmpty() { confirmReplace('Starting an empty assembly').then(function (ok) { if (ok) { setDraft(blankIr(), {}); R.fixSel.value = ''; $('asm-lib-toggle') && $('asm-lib-toggle').focus(); } }); }
  function syncPlanText() { if (R.planText && R.plan && R.plan.open) R.planText.value = JSON.stringify(S.ir, null, 1); }
  function persistDraft() { try { McA.persist.set(DRAFT_KEY, { ir: S.ir, base: S.baseJson, fixture: S.fixtureId }); } catch (e) { /* storage may be unavailable */ } }

  /* Edits: structural ones rebuild the editor tables (done by the editor); every edit re-runs the analysis after 400 ms and
     switches the workspace to the draft so the numbers shown always belong to what is on screen. */
  function onEdit(structural) {
    S.view = A().snap && S.view === 'run' ? 'draft' : S.view;
    if (structural) syncPlanText();
    scheduleAnalyze(); renderAll(true);
  }
  function scheduleAnalyze() { clearTimeout(S.anTimer); S.anTimer = setTimeout(analyzeNow, 400); }
  function analyzeNow() {
    clearTimeout(S.anTimer);
    if (!S.ir) return;
    if (!S.ir.instances.length) { S.analysis = null; S.anErr = ''; S.skipped = 0; renderAll(true); return; }
    var plan = V().analyzablePlan(S.ir), my = ++S.anSeq;
    S.anBusy = true; S.skipped = plan.skipped; renderStatusLine();
    McA.asmapi.analyze(plan.ir, true).then(function (r) {
      if (my !== S.anSeq) return;                                              // a newer edit replaced this analysis: stale, dropped
      S.anBusy = false; S.analysis = r; S.anErr = ''; persistDraft(); renderAll(true);
    }, function (e) {
      if (my !== S.anSeq) return;
      S.anBusy = false; S.analysis = null; S.anErr = e && e.status === 404 ? '' : (McA.asm.errText(e)); renderAll(true);
    });
  }

  /* ───────── view model ───────── */
  function runView() { return S.view === 'run' && !!snap(); }
  function vm() {
    var s = snap();
    if (runView()) {
      var art = V().artifactOf(s, 'bom_csv');
      return { source: 'run', title: s.assembly_id || s.source_name || 'Assembly', solve: V().solveFromSnapshot(s), findings: s.findings || [], bom: s.bom || [], bomCsvUrl: art && art.url ? art.url : '',
        interference: s.interference || null,
        instances: (s.instances || []).map(function (i) { return { id: i.id, component: i.component, config: i.config, fixed: !!i.fixed, status: i.solver && i.solver.status, native: i.native }; }),
        mates: (s.mates || []).map(function (m) { return { id: m.id, type: m.type, a: m.a, b: m.b, status: m.solver && m.solver.status, note: m.solver && m.solver.note, removes_dof: m.solver && m.solver.removes_dof, native: m.native }; }) };
    }
    var an = S.analysis, solve = an && an.solve ? an.solve : null, ir = S.ir || blankIr();
    return { source: 'draft', title: ir.assembly_id, solve: solve, findings: (an && an.findings) || [], bom: (an && an.bom) || [], bomCsvUrl: '',
      interference: an ? { reference: an.interference_reference, unintended: an.interference_unintended } : null,
      instances: ir.instances.map(function (i) { var st = solve && solve.instances && solve.instances[i.id]; return { id: i.id, component: i.component, config: i.config, fixed: i.fixed, status: st && st.status, native: null }; }),
      mates: ir.mates.filter(function (m) { return !V().mateIncomplete(m); }).map(function (m) {
        var st = solve && solve.mates && solve.mates[m.id]; return { id: m.id, type: m.type, a: m.a, b: V().mateFields(m).needsB ? m.b : null, status: st && st.status, note: st && st.note, removes_dof: st && st.removes_dof, native: null }; }) };
  }

  /* ───────── tabs ───────── */
  function tabs(list, cur, onPick, label, panelId) {
    var box = h('div', { class: 'rv-tabs', role: 'tablist', 'aria-label': label }, list.map(function (t) {
      return h('button', { type: 'button', role: 'tab', id: panelId + '-tab-' + t[0], 'data-tab': t[0], 'aria-selected': String(cur === t[0]), tabindex: cur === t[0] ? '0' : '-1', 'aria-controls': panelId, onclick: function () { onPick(t[0]); } }, t[1], h('span', { class: 'rv-cnt', hidden: true }));
    }));
    box.addEventListener('keydown', function (e) {
      var items = Array.prototype.slice.call(box.querySelectorAll('[role="tab"]')), i = items.indexOf(document.activeElement); if (i < 0) return;
      var n = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1 : -1;
      if (n < 0) return; e.preventDefault(); var t = items[(n + items.length) % items.length]; t.focus(); t.click();
    });
    return box;
  }
  function markTabs(box, cur, counts) {
    box.querySelectorAll('[role="tab"]').forEach(function (b) {
      var on = b.getAttribute('data-tab') === cur; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1;
      var c = b.querySelector('.rv-cnt'), n = counts && counts[b.getAttribute('data-tab')];
      if (c) { c.hidden = !n; c.textContent = n ? String(n) : ''; }
    });
  }

  /* ───────── rendering ───────── */
  function setChip(id, text, cls, title) {
    var c = $(id); if (!c) return;
    c.classList.remove('is-ok', 'is-warn', 'is-err'); if (cls) c.classList.add(cls);
    c.querySelector('.chip-v').textContent = text; c.title = title || '';
  }
  function chip(id, ic, k) { return h('div', { class: 'chip', id: id }, h('span', { class: 'chip-ic' }, icon(ic, 20)), h('span', { class: 'chip-body' }, h('span', { class: 'chip-k', text: k }), h('span', { class: 'chip-v', text: '…' }))); }
  function renderChips() {
    var cap = A().cap, s = snap(), st = s ? V().stateInfo(s.state) : null;
    if (!cap) setChip('asm-chip-worker', A().capOff ? 'Routes off' : (A().capErr ? 'Unavailable' : 'Checking…'), A().capOff || A().capErr ? 'is-err' : '', A().capErr);
    else {
      var kind = s && s.worker ? (s.worker.kind || s.worker) : null;
      setChip('asm-chip-worker', kind === 'mock' ? 'Mock worker' : kind === 'solidworks' ? 'SolidWorks' : (cap.solidworks ? 'SolidWorks ready' : 'Mock only'), kind === 'mock' || (!kind && !cap.solidworks) ? 'is-warn' : 'is-ok',
        kind === 'mock' ? 'The mock worker produces a reference preview, not a SolidWorks model.' : (cap.solidworks ? '' : cap.solidworks_reason));
    }
    setChip('asm-chip-run', s ? st.label + ' · rev ' + s.revision : 'No run', s ? (st.tone === 'err' ? 'is-err' : st.tone === 'warn' ? 'is-warn' : st.tone === 'ok' ? 'is-ok' : '') : '');
    setChip('asm-chip-cost', V().costText(s && s.cost), '', 'Assembly runs build CAD only: no model API is called.');
  }
  function renderDof() {
    var v = vm(), b = V().dofBadge(v.solve), el = R.dof;
    el.setAttribute('data-tone', b.tone); el.setAttribute('data-fully', String(b.fully));
    R.dofText.textContent = b.text; R.dofDetail.textContent = b.detail || '';
    R.dofSrc.textContent = v.source === 'run' ? 'Run ' + (snap().run_id || '').slice(0, 8) + ' · rev ' + snap().revision : (S.anBusy ? 'Analysing the draft…' : 'Draft analysis');
  }
  function renderBar() {
    var cap = A().cap, s = snap(), active = s && V().isActive(s.state);
    R.fixSel.replaceChildren(h('option', { value: '', text: S.fixtures.length ? 'Load example…' : (S.fixturesErr || 'No examples') }));
    S.fixtures.forEach(function (f) { R.fixSel.append(h('option', { value: f.id, text: f.id, title: f.description })); });
    R.fixSel.value = S.fixtureId; R.fixSel.disabled = !cap;
    R.emptyBtn.disabled = !cap;
    R.runSel.replaceChildren(h('option', { value: '', text: A().runs.length ? 'Choose a past run…' : 'No runs yet' }));
    A().runs.forEach(function (r) { R.runSel.append(h('option', { value: r.run_id, text: (r.source_name || r.run_id) + ' · ' + V().stateInfo(r.state).label + ' · rev ' + r.revision })); });
    R.runSel.value = A().sel.id && A().runs.some(function (r) { return r.run_id === A().sel.id; }) ? A().sel.id : '';
    R.runSel.disabled = !!active || !!A().busy;
    var revs = (s && s.revisions) || [];
    R.revSel.replaceChildren(); revs.forEach(function (n) { R.revSel.append(h('option', { value: String(n), text: 'Revision ' + n + (s && n === s.latest_revision ? ' (latest)' : '') })); });
    R.revSel.hidden = R.revLbl.hidden = revs.length < 2; if (s) R.revSel.value = String(s.revision); R.revSel.disabled = !!active;
    var opts = V().workerOptions(cap);
    R.workerSel.replaceChildren(); opts.forEach(function (o) { R.workerSel.append(h('option', { value: o.value, text: o.label, disabled: o.disabled ? true : null })); });
    if (opts.filter(function (o) { return o.value === S.worker && o.disabled; }).length) S.worker = 'auto';
    R.workerSel.value = S.worker; R.workerSel.disabled = !!active;
    renderRunButton();
    R.cancelBtn.hidden = !active; R.retryBtn.hidden = !(s && V().canRetry(s.state)); R.loadPlanBtn.hidden = !(s && V().artifactOf(s, 'ir'));
    R.loadPlanBtn.disabled = !!active;
  }
  function runReason() {
    var s = snap();
    var blocking = !!(S.analysis && S.analysis.blocking) || !!S.anErr;
    return V().runReason({ offline: !A().online, assemblyOff: A().capOff, cap: A().cap, active: s && V().isActive(s.state), busy: A().busy, instanceCount: S.ir ? S.ir.instances.length : 0, blocking: blocking, worker: S.worker })
      || (S.anBusy && !(s && V().isActive(s.state)) ? 'Analysing the draft…' : '');
  }
  function renderRunButton() {
    var s = snap(), active = s && V().isActive(s.state) || A().busy, why = runReason();
    R.runBtn.setAttribute('aria-disabled', why || active ? 'true' : 'false');
    R.runBtn.classList.toggle('is-running', !!active);
    R.runLbl.textContent = active ? 'Running…' : 'Run assembly';
    R.runWhy.textContent = active ? '' : why;
  }
  function renderTracker() {
    var s = snap(), stages = V().stagesOf(s), info = s ? V().stateInfo(s.state) : null;
    R.steps.replaceChildren();
    stages.forEach(function (g) {
      var ts = V().trackerState(g.status), ic = { succeeded: 'check', warning: 'warn', failed: 'x', skipped: 'dash' }[ts];
      R.steps.append(h('li', { class: 'trk-step', 'data-astage': g.id, 'data-state': ts }, h('span', { class: 'trk-node', 'aria-hidden': 'true' }, ic ? icon(ic, 14) : null),
        h('span', { class: 'trk-label', text: g.label }), h('span', { class: 'sr-only', text: V().stageWord(g.status) })));
    });
    var cur = V().currentStage(s), n = stages.length, done = stages.filter(function (g) { return g.status === 'passed' || g.status === 'skipped'; }).length;
    R.stageTxt.textContent = !s ? 'Not started' : (cur ? cur.label + ' (' + V().stageWord(cur.status).toLowerCase() + ')' : info.label);
    R.stageCount.textContent = s ? 'Stage ' + Math.min(done + (cur && cur.status === 'running' ? 1 : 0), n) + ' of ' + n : '';
    var pct = A().maxPct;
    if (s && typeof pct === 'number') { R.barFill.style.width = pct + '%'; R.bar.hidden = false; R.bar.setAttribute('aria-valuenow', String(pct)); R.bar.setAttribute('aria-valuetext', pct + ' percent'); R.pctTxt.textContent = pct + '%'; }
    else { R.bar.hidden = true; R.pctTxt.textContent = s && V().isActive(s.state) ? 'Progress not reported' : ''; }
    R.bar.setAttribute('aria-label', 'Assembly run progress, ' + (s ? info.label : 'not started'));
    R.costTxt.textContent = V().costText(s && s.cost);
    R.trk.setAttribute('data-run', s ? s.state : 'none');
    renderClock();
  }
  function renderClock() { var e = McA.asm.elapsedNow(); R.elapsed.textContent = 'Elapsed ' + (V().fmtClock(e) || '—'); }
  function banner(kind, text, extra) { return h('div', { class: 'banner is-' + kind, role: kind === 'err' ? 'alert' : 'status' }, icon(kind === 'err' || kind === 'warn' ? 'warn' : 'info', 18), h('span', { class: 'wf-banner-t', text: text }), extra || null); }
  function renderBanners() {
    var box = R.notice, s = snap(); box.replaceChildren();
    if (!A().online) box.append(banner('err', 'The server could not be reached. Assembly analysis and runs are unavailable until it is back.'));
    else if (A().capErr) box.append(banner('err', 'Assembly could not be checked: ' + A().capErr));
    if (S.anErr) box.append(banner('err', 'The draft cannot be analysed: ' + S.anErr));
    if (S.analysis && S.analysis.blocking) box.append(banner('err', 'Blocking findings: fix them before running (see the findings next to each row).'));
    if (S.skipped) box.append(banner('info', S.skipped + ' incomplete mate' + (S.skipped === 1 ? ' is' : 's are') + ' not analysed or run yet: choose both endpoints.'));
    if (S.runErr) box.append(banner('err', S.runErr));
    if (s) {
      var kind = s.worker && (s.worker.kind || s.worker);
      if (kind === 'mock') box.append(banner('warn', 'Mock worker: the preview is a reference solid computed from the plan, not a SolidWorks model, and native checks are unknown.'));
      if (s.state === 'failed') box.append(banner('err', 'Run failed: ' + V().stripSecrets(typeof s.error === 'string' ? s.error : (s.error && (s.error.message || s.error.detail)) || 'see the log'), s.state === 'failed' ? null : null));
      if (s.state === 'cancelled') box.append(banner('info', 'Run cancelled. Retry creates a new revision.'));
      if (s.state === 'needs_input') box.append(banner('warn', 'The run needs input: ' + (s.needs_input || []).length + ' missing field(s). See Needs input below.'));
      if (S.view === 'run' && S.runJson && S.runJson !== JSON.stringify(S.ir)) box.append(banner('info', 'You edited the draft after this run. The panels below show the run as it was; the edits apply to the next run.'));
    }
  }
  function renderStatusLine() {
    var an = S.anBusy ? 'Analysing…' : (S.analysis ? 'Analysed: ' + (S.analysis.findings || []).length + ' finding(s)' : 'Not analysed');
    R.stLine.textContent = an; R.stLine.setAttribute('aria-busy', String(S.anBusy));
  }

  function ensureViewer() {
    if (viewer || S.viewerFailed) return viewer;
    viewer = McA.wfviewer.create(R.canvas, { onError: function (m) { S.viewerFailed = m; renderModel(); } });
    if (viewer.failed) { S.viewerFailed = S.viewerFailed || 'WebGL is not available in this browser.'; viewer = null; }
    return viewer;
  }
  /* The 3D panel shows a model only when the selected run published one. A mock run's reference solid is labelled as such. */
  function renderModel() {
    var s = snap(), src = V().modelSource(s), key = s ? s.run_id + '#' + s.revision + '#' + src.kind : '';
    if (key !== S.viewKey) { if (viewer) viewer.clear(); S.viewKey = key; S.loadedUrl = ''; S.modelErr = ''; }
    var showing = src.kind !== 'none' && !S.modelErr && !S.viewerFailed;
    R.canvas.hidden = !showing; R.modelEmpty.hidden = showing;
    R.modelBadge.textContent = src.kind === 'none' ? 'No model' : src.label; R.modelBadge.className = 'badge-c ' + (src.kind === 'final' ? 'ok' : src.kind === 'preview' ? 'warn' : 'steel');
    if (src.kind === 'none') { R.modelEmptyT.textContent = 'No model generated yet'; R.modelEmptyD.textContent = (S.viewerFailed || S.modelErr) || src.reason; }
    else if (S.viewerFailed || S.modelErr) { R.modelEmptyT.textContent = 'The model cannot be shown'; R.modelEmptyD.textContent = S.viewerFailed || S.modelErr; }
    R.modelNote.hidden = src.kind !== 'preview'; R.modelNote.textContent = src.kind === 'preview' ? 'Preview (mock): not a SolidWorks model. It is the reference solid computed from the plan.' : '';
    if (!showing) return;
    var v = ensureViewer(); if (!v) { renderModel(); return; }
    var url = McA.asmapi.modelURL(s.run_id, s.revision, src.preview);
    if (url === S.loadedUrl) return;
    S.loadedUrl = url;
    v.setFinal(url, function (err) { if (err) { S.modelErr = 'The model file could not be loaded.'; S.loadedUrl = ''; renderModel(); } });
    setTimeout(function () { if (viewer) viewer.resize(); }, 60);
  }

  function renderWorkspace() {
    var v = vm(), P = McA.asmpanels, body = R.wbody; body.replaceChildren();
    var counts = { mates: (v.solve && ((v.solve.conflicts || []).length + (v.solve.redundant || []).length)) || 0, bom: v.bom.length };
    markTabs(R.wtabs, S.wtab, counts);
    R.wbody.setAttribute('aria-labelledby', 'asm-w-tab-' + S.wtab);
    if (S.wtab === 'tree') body.append(P.tree(v));
    else if (S.wtab === 'mates') body.append(P.conflicts(v) || h('p', { class: 'reason', text: 'Not analysed yet.' }), P.mates(v));
    else if (S.wtab === 'interference') body.append(P.interference(v));
    else body.append(P.bom(v, downloadBomCsv));
    R.viewSeg.querySelectorAll('button').forEach(function (b) { b.setAttribute('aria-pressed', String((b.getAttribute('data-view') === 'run') === runView())); });
    R.viewSeg.querySelector('[data-view="run"]').disabled = !snap();
    R.viewSeg.querySelector('[data-view="run"]').title = snap() ? '' : 'No run selected';
  }
  function downloadBomCsv() {
    var v = vm(), blob = new Blob([V().bomCsv(v.bom)], { type: 'text/csv;charset=utf-8' }), url = URL.createObjectURL(blob);
    var link = h('a', { href: url, download: (v.title || 'assembly') + '_bom.csv', hidden: true }); document.body.append(link); link.click(); link.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
  }

  function corrOptions() {
    var s = snap(), out = [];
    (s && s.instances || []).forEach(function (i) { out.push({ kind: 'position', id: i.id, label: 'instances[' + i.id + '].pose.position (mm)', cur: i.pose && i.pose.position }); });
    (s && s.mates || []).forEach(function (m) {
      if (m.offset_mm !== null && m.offset_mm !== undefined) out.push({ kind: 'offset', id: m.id, label: 'mates[' + m.id + '].offset_mm', cur: m.offset_mm });
      if (m.angle_rad !== null && m.angle_rad !== undefined) out.push({ kind: 'angle', id: m.id, label: 'mates[' + m.id + '].angle (deg)', cur: V().radToDeg(m.angle_rad) });
    });
    return out;
  }
  function renderCorrections() {
    var s = snap(), P = McA.asmpanels, c = S.corr, box = h('div', { class: 'asm-corr' });
    if (!s) return P.empty('No run selected', 'Corrections apply to a run revision; run the assembly first.');
    var active = V().isActive(s.state), opts = corrOptions();
    var sel = h('select', { class: 'input-c', id: 'asm-corr-target', 'aria-label': 'Value to correct', disabled: active ? true : null, onchange: function () { c.kind = ''; c.id = ''; var o = opts[parseInt(sel.value, 10)]; if (o) { c.kind = o.kind; c.id = o.id; c.vals = o.kind === 'position' ? { x: V().fmtNum((o.cur || [])[0], 4), y: V().fmtNum((o.cur || [])[1], 4), z: V().fmtNum((o.cur || [])[2], 4) } : { value: V().fmtNum(o.cur, 4) }; } c.err = null; paintCorr(); } },
      [h('option', { value: '', text: opts.length ? 'Choose a value…' : 'Nothing correctable in this run' })].concat(opts.map(function (o, i) { return h('option', { value: String(i), text: o.label }); })));
    sel.value = String(opts.findIndex(function (o) { return o.kind === c.kind && o.id === c.id; })).replace('-1', '');
    var fields = h('div', { class: 'asm-corr-g' });
    function inp(label, k, idn) { return h('div', { class: 'fld' }, h('label', { for: idn, text: label }), h('input', { class: 'input-c', id: idn, type: 'text', inputmode: 'decimal', autocomplete: 'off', value: c.vals[k] || '', disabled: active ? true : null, oninput: function (e) { c.vals[k] = e.target.value; } })); }
    if (c.kind === 'position') fields.append(inp('X (mm)', 'x', 'asm-corr-x'), inp('Y (mm)', 'y', 'asm-corr-y'), inp('Z (mm)', 'z', 'asm-corr-z'));
    else if (c.kind === 'offset') fields.append(inp('Offset (mm)', 'value', 'asm-corr-v'));
    else if (c.kind === 'angle') fields.append(inp('Angle (deg)', 'value', 'asm-corr-v'));
    var why = h('input', { class: 'input-c', id: 'asm-corr-why', type: 'text', autocomplete: 'off', value: c.why, disabled: active ? true : null, oninput: function (e) { c.why = e.target.value; } });
    var go = h('button', { class: 'btn', type: 'submit', id: 'asm-corr-go', disabled: active || !c.kind ? true : null, 'aria-describedby': 'asm-corr-why-note' }, 'Submit and create new revision');
    var note = h('span', { class: 'reason', id: 'asm-corr-why-note', text: active ? 'Wait for the run to finish.' : (c.kind ? 'Creates revision ' + ((s.latest_revision || s.revision) + 1) + '; earlier revisions are never overwritten.' : 'Choose what to correct.') });
    var form = h('form', { class: 'asm-corr-form', 'aria-label': 'Correction' }, h('div', { class: 'fld' }, h('label', { for: 'asm-corr-target', text: 'Value to correct' }), sel), fields,
      h('div', { class: 'fld' }, h('label', { for: 'asm-corr-why', text: 'Reason (required)' }), why), h('div', { class: 'acts' }, go, note));
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var r = V().buildCorrection({ kind: c.kind, id: c.id, x: c.vals.x, y: c.vals.y, z: c.vals.z, value: c.vals.value, rationale: c.why });
      if (r.errors.length) { c.err = { kind: 'invalid', text: r.errors.join(' ') }; paintCorr(); return; }
      go.disabled = true;
      McA.asm.corrections([r.patch]).then(function () { c.err = null; c.why = ''; c.kind = ''; c.id = ''; S.view = 'run'; toast('Correction submitted: a new revision was created.', 'ok'); announce('New revision created'); renderAll(); },
        function (e2) { c.err = V().correctionError(e2); paintCorr(); });
    });
    box.append(form);
    if (c.err) {
      box.append(h('p', { class: 'wf-form-err', id: 'asm-corr-err', role: 'alert', 'data-kind': c.err.kind, text: c.err.text }));
      if (c.err.kind === 'stale') box.append(h('button', { class: 'btn secondary sm', type: 'button', id: 'asm-corr-latest', onclick: function () { c.err = null; McA.asm.select(A().sel.id, null).then(function () { renderAll(); }); } }, 'Load latest revision'));
    }
    return box;
  }
  function paintCorr() { if (S.rtab === 'corrections') renderResults(); }

  function focusInEditor(t, path) {
    S.pane = 'setup'; applyPane();
    if (!editor.focusTarget(t)) toast('Could not find ' + path + ' in the editor.', 'warn');
    announce('Editing ' + path);
  }
  function renderResults() {
    var s = snap(), P = McA.asmpanels, body = R.rbody, tab = S.rtab;
    if (R.rbody.contains(document.activeElement) && document.activeElement.tagName === 'INPUT' && tab === 'corrections') return;      // never rebuild a form while it is typed in
    markTabs(R.rtabs, tab, { needs: s && (s.needs_input || []).length, warnings: s && ((s.warnings || []).length + (s.error ? 1 : 0)) });
    body.setAttribute('aria-labelledby', 'asm-r-tab-' + tab); body.replaceChildren();
    if (tab === 'validation') body.append(P.checks(s));
    else if (tab === 'artifacts') body.append(P.artifacts(s));
    else if (tab === 'needs') body.append(P.needs(s, focusInEditor));
    else if (tab === 'corrections') body.append(renderCorrections());
    else if (tab === 'warnings') body.append(P.warnings(s));
    else { R.logNode = P.log(function () { return A().log; }, S.logState, function () {}); body.append(R.logNode); }
  }

  function renderAll(keepEditor) {
    if (!R.root) return;
    renderChips(); renderBar(); renderBanners(); renderTracker(); renderDof(); renderWorkspace(); renderModel(); renderResults(); renderStatusLine();
    if (editor) editor.paintMessages({ findings: vm().source === 'draft' ? vm().findings : ((S.analysis && S.analysis.findings) || []), solve: S.analysis && S.analysis.solve });
    R.root.setAttribute('data-state', snap() ? snap().state : 'empty');
    R.offBox.hidden = !A().capOff; R.main.hidden = !!A().capOff;
  }
  function applyPane() {
    R.root.setAttribute('data-pane', S.pane);
    R.paneBtns.forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-pane') === S.pane)); });
    if (S.pane === 'work' && viewer) setTimeout(function () { viewer.resize(); }, 60);
  }

  /* ───────── actions ───────── */
  function doRun() {
    var why = runReason(); if (why) { toast(why, 'warn'); return; }
    var plan = V().analyzablePlan(S.ir);
    S.runErr = ''; S.runJson = JSON.stringify(S.ir);
    McA.asm.createRun({ ir: plan.ir, worker: S.worker, options: (S.worker !== 'mock') ? Object.assign(S.record ? { record: true } : {}, S.drawing ? { export_drawing: true } : {}) : {} }).then(function () { S.view = 'run'; S.rtab = 'validation'; S.wtab = 'tree'; announce('Assembly run started'); renderAll(); },
      function (e) { S.runErr = e && e.status === 409 ? 'SolidWorks is not available: ' + McA.asm.errText(e) : e && e.status === 422 ? 'The plan was rejected: ' + McA.asm.errText(e) : McA.asm.errText(e); renderAll(); });
  }
  function loadRunPlan() {
    var a = V().artifactOf(snap(), 'ir'); if (!a || !a.url) return;
    confirmReplace('Loading the run\'s plan').then(function (ok) {
      if (!ok) return;
      McA.asmapi.text(a.url).then(function (t) { var ir; try { ir = JSON.parse(t); } catch (e) { toast('The run\'s plan is not valid JSON.', 'err'); return; } setDraft(ir, {}); S.pane = 'setup'; applyPane(); announce('Run plan loaded into the editor'); },
        function (e) { toast(McA.asm.errText(e), 'err'); });
    });
  }

  /* ───────── build ───────── */
  function buildDesign(panel) {
    R.root = panel; panel.classList.add('asm-design'); panel.replaceChildren();
    R.offBox = h('div', { class: 'asm-off', id: 'asm-off', role: 'status', hidden: true }, icon('info', 20), h('div', null, h('strong', { text: 'Assembly routes are off (MCAGENT_ASSEMBLY=0)' }), h('p', { class: 'reason', text: 'The server was started without MCAGENT_ASSEMBLY=1, so Assembly Design cannot analyse or run. Weldments mode is not affected. Restart the server with MCAGENT_ASSEMBLY=1 to enable it.' })));
    panel.append(R.offBox);
    R.main = h('div', { class: 'asm-main' }); panel.append(R.main);
    R.main.append(h('header', { class: 'ws-head wf-head' }, h('div', { class: 'ws-title' }, h('div', { class: 'ws-line' }, h('h2', { id: 'asm-h2', class: 'asm-h2', text: 'Assembly Design' }), h('span', { class: 'ws-dot', 'aria-hidden': 'true', text: '·' }), h('span', { class: 'ws-crumb', text: 'Workspace' })),
      h('span', { class: 'ws-sub', text: 'Place components, mate them, check the degrees of freedom, then build a SolidWorks assembly' })),
      h('div', { class: 'ws-chips' }, chip('asm-chip-worker', 'settings', 'Worker'), chip('asm-chip-run', 'layers', 'Run'), chip('asm-chip-cost', 'info', 'API cost'))));
    /* run bar */
    R.fixSel = h('select', { class: 'input-c', id: 'asm-fixture', 'aria-label': 'Load example', onchange: function () { loadFixture(R.fixSel.value); } });
    R.emptyBtn = h('button', { class: 'btn secondary', type: 'button', id: 'asm-empty', onclick: startEmpty }, icon('plus', 16), 'Start empty');
    R.runSel = h('select', { class: 'input-c', id: 'asm-run-sel', 'aria-label': 'Assembly run', onchange: function () { S.view = R.runSel.value ? 'run' : 'draft'; McA.asm.select(R.runSel.value, null).then(function () { renderAll(); }); renderAll(); } });
    R.revSel = h('select', { class: 'input-c', id: 'asm-rev-sel', 'aria-label': 'Revision', hidden: true, onchange: function () { McA.asm.select(A().sel.id, parseInt(R.revSel.value, 10)); } });
    R.revLbl = h('span', { class: 'sr-only', text: 'Revision' });
    R.workerSel = h('select', { class: 'input-c', id: 'asm-worker', 'aria-label': 'Worker', 'aria-describedby': 'asm-run-reason', onchange: function () { S.worker = R.workerSel.value; renderRunButton(); } });
    R.recChk = h('input', { type: 'checkbox', id: 'asm-record', onchange: function () { S.record = R.recChk.checked; } });
    R.drwChk = h('input', { type: 'checkbox', id: 'asm-drawing', onchange: function () { S.drawing = R.drwChk.checked; } });
    R.drwWrap = h('label', { class: 'fld inline asm-rec', for: 'asm-drawing', title: 'Also export an overview drawing (isometric + bill of materials) and a PDF of the built assembly (SolidWorks worker only)' }, R.drwChk, h('span', { text: 'Export drawing + BOM (PDF)' }));
    R.recWrap = h('label', { class: 'fld inline asm-rec', for: 'asm-record', title: 'Record the SolidWorks window with OBS while the assembly is built (SolidWorks worker only; needs OBS Studio)' }, R.recChk, h('span', { text: 'Record SolidWorks window' }));
    R.runLbl = h('span', { class: 'run-lbl', text: 'Run assembly' });
    R.runBtn = h('button', { id: 'asm-run', class: 'btn asm-gold asm-run', type: 'button', 'aria-describedby': 'asm-run-reason', onclick: function () { if (R.runBtn.getAttribute('aria-disabled') === 'true') { var r = runReason(); if (r) toast(r, 'warn'); return; } doRun(); } }, icon('play', 16), R.runLbl);
    R.cancelBtn = h('button', { id: 'asm-cancel', class: 'btn secondary', type: 'button', hidden: true, onclick: function () { McA.asm.cancel().then(function () { toast('Cancel requested. The run stops after the current stage.', 'info'); announce('Cancel requested'); }, function (e) { toast(McA.asm.errText(e), 'err'); }); } }, icon('cancel', 16), 'Cancel run');
    R.retryBtn = h('button', { id: 'asm-retry', class: 'btn secondary', type: 'button', hidden: true, onclick: function () { McA.asm.retry().then(function () { S.view = 'run'; renderAll(); }, function (e) { toast(McA.asm.errText(e), 'err'); }); } }, icon('refresh', 16), 'Retry');
    R.loadPlanBtn = h('button', { id: 'asm-load-plan', class: 'btn secondary', type: 'button', hidden: true, title: 'Copy this run\'s plan into the editor', onclick: loadRunPlan }, icon('file-up', 16), 'Load plan into editor');
    R.runWhy = h('span', { id: 'asm-run-reason', class: 'reason', 'aria-live': 'polite' });
    R.main.append(h('section', { class: 'wf-bar asm-bar', 'aria-label': 'Run setup' }, h('div', { class: 'wf-bar-row' },
      h('div', { class: 'fld inline' }, h('label', { for: 'asm-fixture', text: 'Example' }), R.fixSel), R.emptyBtn,
      h('div', { class: 'fld inline' }, h('label', { for: 'asm-run-sel', text: 'Run' }), R.runSel), R.revLbl, R.revSel,
      h('div', { class: 'fld inline' }, h('label', { for: 'asm-worker', text: 'Worker' }), R.workerSel), R.recWrap, R.drwWrap, R.loadPlanBtn, R.retryBtn, R.cancelBtn, R.runBtn, R.runWhy)));
    R.notice = h('div', { class: 'wf-notice', id: 'asm-notice' }); R.main.append(R.notice);
    /* tracker */
    R.steps = h('ol', { class: 'trk-steps', role: 'list' }); R.stageTxt = h('span', { class: 'trk-stage', role: 'status' }); R.stageCount = h('span', { class: 'trk-caption' });
    R.barFill = h('i'); R.pctTxt = h('span', { class: 'trk-caption' }); R.bar = h('div', { class: 'wf-pbar', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', hidden: true }, R.barFill);
    R.elapsed = h('span', { class: 'wf-k' }); R.costTxt = h('span', { class: 'wf-v', id: 'asm-cost' });
    R.trk = h('section', { class: 'tracker wf-tracker', id: 'asm-tracker', 'aria-label': 'Assembly pipeline progress' }, h('h3', { class: 'trk-title', text: 'Assembly pipeline' }), R.steps,
      h('div', { class: 'trk-meta' }, R.stageTxt, R.stageCount, R.pctTxt), h('div', { class: 'wf-clock' }, R.bar, h('div', { class: 'wf-clock-r' }, R.elapsed, R.costTxt)));
    R.main.append(R.trk);
    /* panes (narrow screens switch between them) */
    R.paneBtns = [['setup', 'Setup'], ['work', 'Workspace'], ['results', 'Results']].map(function (p) {
      return h('button', { type: 'button', class: 'btn secondary sm', 'data-pane': p[0], 'aria-pressed': 'false', onclick: function () { S.pane = p[0]; applyPane(); } }, p[1]);
    });
    R.main.append(h('div', { class: 'asm-panes seg-c', role: 'group', 'aria-label': 'Show panel' }, R.paneBtns));
    /* setup */
    editor = McA.asmeditor.create({ getIr: function () { return S.ir; }, getCap: function () { return A().cap; }, onChange: onEdit });
    R.planText = h('textarea', { class: 'input-c wf-plan', id: 'asm-plan-text', rows: 10, spellcheck: 'false', 'aria-label': 'Assembly plan JSON' });
    R.planErr = h('p', { class: 'wf-form-err', id: 'asm-plan-err', role: 'alert' });
    R.plan = h('details', { class: 'asm-card asm-plan', id: 'asm-plan' }, h('summary', { text: 'Plan JSON (advanced)' }),
      h('p', { class: 'reason', text: 'The exact plan sent to the server. Edit it directly to add reference geometry, contact allowances or anything the tables do not cover.' }), R.planText, R.planErr,
      h('div', { class: 'acts wf-bar-row' }, h('button', { class: 'btn secondary sm', type: 'button', id: 'asm-plan-apply', onclick: function () {
        var o; try { o = JSON.parse(R.planText.value); } catch (e) { R.planErr.textContent = 'Not valid JSON: ' + String(e.message).slice(0, 120); return; }
        if (!o || typeof o !== 'object' || !Array.isArray(o.components) || !Array.isArray(o.instances)) { R.planErr.textContent = 'The plan needs "components" and "instances" lists.'; return; }
        R.planErr.textContent = ''; setDraft(o, {}); announce('Plan applied');
      } }, 'Apply JSON'), h('button', { class: 'btn secondary sm', type: 'button', onclick: function () { R.planText.value = JSON.stringify(S.ir, null, 1); R.planErr.textContent = ''; } }, 'Reset to the draft')));
    R.plan.addEventListener('toggle', syncPlanText);
    R.setup = h('section', { class: 'asm-setup', id: 'asm-setup', 'aria-label': 'Assembly setup' }, h('h3', { class: 'asm-sec-h', text: 'Setup' }), editor.node, R.plan);
    /* workspace */
    R.dofText = h('strong', { id: 'asm-dof-text' }); R.dofDetail = h('span', { class: 'reason', id: 'asm-dof-detail' }); R.dofSrc = h('span', { class: 'reason', id: 'asm-dof-src' });
    R.dof = h('div', { class: 'asm-dof', id: 'asm-dof', role: 'status', 'aria-live': 'polite', 'data-tone': 'steel', 'data-fully': 'false' }, icon('bolt', 18), h('div', { class: 'asm-dof-b' }, R.dofText, R.dofDetail), R.dofSrc);
    R.viewSeg = h('div', { class: 'seg-c wf-seg', role: 'group', 'aria-label': 'Workspace shows' }, [['draft', 'Draft analysis'], ['run', 'Run result']].map(function (o) {
      return h('button', { type: 'button', 'data-view': o[0], 'aria-pressed': 'false', text: o[1], onclick: function () { if (o[0] === 'run' && !snap()) return; S.view = o[0]; renderAll(); } });
    }));
    R.canvas = h('div', { class: 'rv-canvas wf-canvas', tabindex: '0', role: 'group', 'aria-label': '3D viewport', hidden: true });
    R.modelEmptyT = h('p', { class: 'empty-t' }); R.modelEmptyD = h('p', { class: 'empty-d' });
    R.modelEmpty = h('div', { class: 'vp-empty wf-empty-v' }, h('span', { class: 'empty-ic' }, icon('cube', 30)), R.modelEmptyT, R.modelEmptyD);
    R.modelBadge = h('span', { class: 'badge-c steel', id: 'asm-model-badge', role: 'status' }); R.modelNote = h('p', { class: 'wf-modelnote reason', id: 'asm-model-note', hidden: true });
    function tbtn(ic, label, fn) { return h('button', { class: 'ibtn', type: 'button', title: label, 'aria-label': label, onclick: fn }, icon(ic, 18)); }
    R.pModel = h('section', { class: 'vpanel asm-panel', id: 'asm-p-model', 'aria-labelledby': 'asm-model-t' },
      h('header', { class: 'vp-head' }, h('span', { class: 'vp-ic' }, icon('cube', 20)), h('h3', { id: 'asm-model-t', text: 'Model' }), R.modelBadge,
        h('div', { class: 'vp-tools', role: 'toolbar', 'aria-label': 'Model tools' }, tbtn('zoom-in', 'Zoom in', function () { if (viewer) viewer.zoom(0.8); }), tbtn('zoom-out', 'Zoom out', function () { if (viewer) viewer.zoom(1.25); }),
          tbtn('fit', 'Fit model', function () { if (viewer) viewer.fit(); }), tbtn('reset', 'Reset view', function () { if (viewer) viewer.reset(); }),
          tbtn('fullscreen', 'Fullscreen model', function () { if (document.fullscreenElement) document.exitFullscreen(); else if (R.pModel.requestFullscreen) R.pModel.requestFullscreen().catch(function () { toast('Fullscreen is not available here.', 'warn'); }); setTimeout(function () { if (viewer) viewer.resize(); }, 150); }))),
      h('div', { class: 'vp-body rv-stage' }, R.canvas, R.modelEmpty), R.modelNote);
    R.wtabs = tabs(WTABS, S.wtab, function (t) { S.wtab = t; saveLayout(); renderWorkspace(); }, 'Workspace views', 'asm-wpanel');
    R.wbody = h('div', { class: 'wf-panelbody', id: 'asm-wpanel', role: 'tabpanel', tabindex: '0' });
    R.work = h('section', { class: 'asm-work', id: 'asm-work', 'aria-label': 'Workspace' }, h('div', { class: 'asm-work-h' }, h('h3', { class: 'asm-sec-h', text: 'Workspace' }), R.viewSeg), R.dof, R.pModel,
      h('div', { class: 'wf-bottom' }, R.wtabs, R.wbody));
    R.grid = h('div', { class: 'asm-grid' }, R.setup, R.work); R.main.append(R.grid);
    /* results */
    R.rtabs = tabs(RTABS, S.rtab, function (t) { S.rtab = t; saveLayout(); renderResults(); }, 'Run results', 'asm-rpanel');
    R.rbody = h('div', { class: 'wf-panelbody', id: 'asm-rpanel', role: 'tabpanel', tabindex: '0' });
    R.results = h('section', { class: 'wf-bottom asm-results', id: 'asm-results', 'aria-label': 'Run results' }, R.rtabs, R.rbody); R.main.append(R.results);
    R.stLine = h('span', { id: 'asm-status-line' });
    R.main.append(h('footer', { class: 'wf-status', id: 'asm-status', role: 'status', 'aria-label': 'Assembly status' }, R.stLine, h('span', { text: 'CAD only: no API cost' })));
  }
  function saveLayout() { McA.persist.set(LAYOUT_KEY, { wtab: S.wtab, rtab: S.rtab }); }
  function loadLayout() {
    var v = McA.persist.get(LAYOUT_KEY, null);
    if (v && typeof v === 'object') { if (WTABS.some(function (t) { return t[0] === v.wtab; })) S.wtab = v.wtab; if (RTABS.some(function (t) { return t[0] === v.rtab; })) S.rtab = v.rtab; }
  }

  /* ───────── frame and modes ───────── */
  function buildFrame() {
    var root = $('page-assembly');
    R.modeLinks = {};
    var nav = $('asm-modes');
    [['design', 'Assembly Design'], ['weldments', 'Weldments']].forEach(function (m) {
      var a = h('a', { class: 'asm-mode', id: 'asm-mode-link-' + m[0], href: V().assemblyHref(m[0]), 'data-mode': m[0], text: m[1] });
      R.modeLinks[m[0]] = a; nav.append(a);
    });
    R.designPanel = $('asm-mode-design'); R.weldPanel = $('asm-mode-weldments');
    R.frame = root;
  }
  function setMode(mode) {
    S.mode = mode;
    R.designPanel.hidden = mode !== 'design'; R.weldPanel.hidden = mode !== 'weldments';
    Object.keys(R.modeLinks).forEach(function (k) { if (k === mode) R.modeLinks[k].setAttribute('aria-current', 'page'); else R.modeLinks[k].removeAttribute('aria-current'); });
    document.querySelectorAll('.sb-item[data-mode]').forEach(function (a) { if (a.getAttribute('data-mode') === mode) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
    if (McA.sidebar && McA.sidebar.syncRoute) McA.sidebar.syncRoute();          // the Weldments group opens when its mode becomes current
    document.title = (mode === 'weldments' ? 'Assembly · Weldments' : 'Assembly · Design') + ' · Solid Flow';
  }

  McA.pages.assembly = {
    init: function () {
      if (S.inited) return; S.inited = true;
      loadLayout(); buildFrame();
      var saved = McA.persist.get(DRAFT_KEY, null);
      S.ir = saved && saved.ir && Array.isArray(saved.ir.components) ? normalize(saved.ir) : blankIr();   // before buildDesign: the editor renders from S.ir at creation
      buildDesign(R.designPanel);
      S.baseJson = saved && saved.base ? saved.base : JSON.stringify(S.ir); S.fixtureId = (saved && saved.fixture) || '';
      editor.rebuild(); applyPane();
      McA.asm.on(function (_, reason) {
        if (!S.visible || S.mode !== 'design') return;
        if (reason === 'log') { if (S.rtab === 'log' && R.logNode && R.logNode.repaint) R.logNode.repaint(); renderClock(); return; }
        if (reason === 'cap') { if (A().cap && !S.fixtures.length) loadFixtures(); }
        renderAll();
      });
      renderAll();
    },
    enter: function (params) {
      params = params || {};
      var mode = V().normalizeMode(params.mode), rest = {};
      Object.keys(params).forEach(function (k) { if (k !== 'mode') rest[k] = params[k]; });
      var prev = S.mode, wasVisible = S.visible;
      S.visible = true; setMode(mode);
      if (mode === 'weldments') {
        if (S.tick) { clearInterval(S.tick); S.tick = null; }
        McA.pages.weldments.enter(rest);
      } else {
        if (wasVisible && prev === 'weldments') McA.pages.weldments.leave();
        if (!S.tick) S.tick = setInterval(function () { if (S.visible && S.mode === 'design' && !document.hidden) renderClock(); }, 1000);
        McA.asm.loadCapability().then(function (c) { if (c && !S.fixtures.length) loadFixtures(); if (c && S.ir && S.ir.instances.length && !S.analysis) analyzeNow(); });
        McA.asm.refreshRuns();
        McA.asm.initFromParams(rest).then(function (s) { if (s && rest.run) S.view = 'run'; renderAll(); });
        renderAll(); if (viewer) viewer.resize();
      }
    },
    leave: function () {
      S.visible = false;
      if (S.tick) { clearInterval(S.tick); S.tick = null; }
      if (McA.pages.weldments && McA.pages.weldments.leave) McA.pages.weldments.leave();     // rendering stops; no run is ever cancelled by navigating away
    },
    debug: function () { return { mode: S.mode, dirty: dirty(), view: S.view, analysis: !!S.analysis, instances: S.ir ? S.ir.instances.length : 0 }; }
  };
  function loadFixtures() {
    McA.asmapi.fixtures().then(function (l) { S.fixtures = Array.isArray(l) ? l : []; S.fixturesErr = ''; renderBar(); },
      function (e) { S.fixtures = []; S.fixturesErr = 'Examples unavailable: ' + McA.asm.errText(e); renderBar(); });
  }
})();
