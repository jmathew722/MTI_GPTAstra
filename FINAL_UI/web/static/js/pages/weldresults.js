/* Weldment Pipeline Results (#/weldresults): one weldment run and revision, in the order Extraction, Members, Assembly & Welds,
   Cut List, Model Check, Must Need Specs, Scoring, Corrections, Exports, Logs. Data is the backend snapshot (McA.weld), never a
   part-run result. Corrections create revisions; nothing here edits a past revision. Downloads are registered artifact urls only. */
(function () {
  'use strict';
  var McA = (window.McA = window.McA || {});
  McA.pages = McA.pages || {};
  var h = function () { return McA.dom.h.apply(null, arguments); };
  var icon = function (n, s) { return McA.icons.get(n, s || 16); };
  var V = function () { return McA.weldview; };
  var W = function () { return McA.weld.state; };
  var T = function () { return McA.weldtables; };
  var $ = function (id) { return document.getElementById(id); };

  var TABS = [['extraction', 'Extraction'], ['members', 'Members'], ['assembly', 'Assembly & Welds'], ['cutlist', 'Cut List'], ['model', 'Model Check'],
    ['specs', 'Must Need Specs'], ['scoring', 'Scoring'], ['corrections', 'Corrections'], ['exports', 'Exports'], ['logs', 'Logs']];
  var TAB_KEY = 'mca.ui.weldresults.tab';
  var S = { inited: false, visible: false, tab: 'extraction', cutView: 'grouped', evPage: null, evText: '', logState: { sev: 'all', q: '' }, extText: null, extKey: '',
    draft: [], form: { path: '', value: '', unit: '', why: '', ev: '' }, formErr: '', corrMsg: null, cmpA: '', cmpB: '', cmpSnaps: null, cmpErr: '', need: { vals: {}, why: '', err: '' }, busy: false, ir: null, irKey: '', irErr: '' };
  var R = {};

  function snap() { return W().snap; }
  function toast(t, k) { if (McA.toast) McA.toast.show(t, k || 'info'); }
  function sel() { var s = snap(); return s ? { id: s.run_id, rev: s.revision } : W().sel; }
  function goRun(id, rev) { McA.router.go('weldresults', V().selectionParams({ id: id, rev: rev })); }

  /* ───────── head, run selector, summary ───────── */
  function renderHead() {
    var s = snap(), runs = W().runs;
    R.runSel.replaceChildren(h('option', { value: '', text: runs.length ? 'Choose a run…' : 'No weldment runs yet' }));
    runs.forEach(function (r) {
      var when = (r.created_at || '').slice(0, 16).replace('T', ' ');
      R.runSel.append(h('option', { value: r.run_id, text: (r.source_name || r.run_id) + ' · ' + when + ' · ' + V().stateInfo(r.state).label + ' · rev ' + r.revision }));
    });
    R.runSel.value = s && runs.some(function (r) { return r.run_id === s.run_id; }) ? s.run_id : '';
    R.revSel.replaceChildren();
    var revs = (s && s.revisions) || [];
    revs.forEach(function (n) { R.revSel.append(h('option', { value: String(n), text: 'Revision ' + n + (s && n === s.latest_revision ? ' (latest)' : '') })); });
    R.revSel.hidden = !s || revs.length < 1;
    if (s) R.revSel.value = String(s.revision);
    R.back.href = McA.router.href('weldments', V().selectionParams(sel()));
    R.back.setAttribute('aria-disabled', sel().id ? 'false' : 'true');
    R.runSel.disabled = false;
  }
  function stat(k, v, extra) { return h('div', { class: 'chip wfr-stat' }, h('span', { class: 'chip-body' }, h('span', { class: 'chip-k', text: k }), h('span', { class: 'chip-v', text: v }), extra || null)); }
  function renderSummary() {
    var s = snap(); R.sum.replaceChildren();
    if (!s) return;
    var st = V().stateInfo(s.state), built = (s.members || []).filter(function (m) { return m.status === 'built' || m.status === 'pass' || m.status === 'passed'; }).length;
    var cnt = V().checkCounts(s.validation && s.validation.checks), sc = V().scoreText(s.validation), c = V().costText(s.cost);
    R.sum.append(
      h('div', { class: 'chip wfr-stat' }, h('span', { class: 'chip-body' }, h('span', { class: 'chip-k', text: 'Status' }), h('span', { class: 'chip-v' }, h('span', { class: 'badge-c ' + (st.tone === 'gold' ? 'warn' : st.tone), text: st.label })))),
      stat('Members', (s.members || []).length + ' planned · ' + built + ' generated'),
      stat('Validation', s.validation ? cnt.pass + ' pass · ' + cnt.fail + ' fail · ' + cnt.unknown + ' unknown' : 'not verified'),
      stat('Score', sc.label),
      stat('Time', V().fmtClock(s.elapsed_s) || 'unavailable'),
      stat('API cost', c.actual + (c.estimate ? ' · ' + c.estimate + ' (estimated)' : '')),
      stat('Revision', s.revision + (s.revision === s.latest_revision ? ' (latest)' : ' of ' + s.latest_revision)));
    if (s.worker && s.worker.kind === 'mock') R.sum.append(h('div', { class: 'wf-mockflag', role: 'note' }, icon('warn', 14), 'Mock worker: test artifacts, not real SolidWorks output.'));
  }

  /* ───────── evidence side panel ───────── */
  function showEvidence(page, text) { S.evPage = page; S.evText = text || ''; renderEvidence(); }
  function renderEvidence() {
    var s = snap(), box = R.evidence; if (!box) return;
    box.replaceChildren();
    if (!s || !S.evPage) { box.hidden = true; return; }
    box.hidden = false;
    var url = McA.weldapi.pageURL(s.run_id, S.evPage);
    box.append(h('div', { class: 'wfr-ev-h' }, h('strong', { text: 'Drawing evidence · page ' + S.evPage }), h('button', { class: 'ibtn', type: 'button', 'aria-label': 'Close evidence', onclick: function () { S.evPage = null; renderEvidence(); } }, icon('x', 14))),
      S.evText ? h('p', { class: 'reason', text: S.evText }) : null,
      h('a', { href: url, target: '_blank', rel: 'noopener', 'aria-label': 'Open drawing page ' + S.evPage + ' in a new tab' }, h('img', { class: 'wfr-ev-img', src: url, alt: 'Drawing page ' + S.evPage + ' (source evidence)' })));
  }

  /* ───────── tabs ───────── */
  function needSnap(fn) { var s = snap(); if (!s) return emptyRun(); return fn(s); }
  function emptyRun() {
    var runs = W().runs;
    if (!runs.length) return h('div', { class: 'wf-empty' }, h('p', { class: 'empty-t', text: 'No weldment runs yet' }), h('p', { class: 'reason', text: 'Run the pipeline from Weldments to create one.' }),
      h('a', { class: 'btn', href: McA.router.href('weldments'), text: 'Open Weldments' }));
    return h('div', { class: 'wf-empty' }, h('p', { class: 'empty-t', text: W().snapErr || 'Choose a weldment run' }), h('p', { class: 'reason', text: 'Pick a run above, or open one of the recent runs:' }),
      h('ul', { class: 'wfr-runs' }, runs.slice(0, 8).map(function (r) {
        return h('li', null, h('button', { class: 'btn secondary sm', type: 'button', onclick: function () { goRun(r.run_id, null); } }, (r.source_name || r.run_id) + ' · ' + V().stateInfo(r.state).label + ' · rev ' + r.revision));
      })));
  }
  function artifactLink(a, rev) {
    return h('a', { class: 'btn secondary sm', href: a.url || McA.weldapi.artifactURL(snap().run_id, a.id, rev), download: a.name || '', 'aria-label': 'Download ' + a.name }, icon('download', 14), 'Download');
  }

  function tabExtraction() {
    return needSnap(function (s) {
      var wrap = h('div', { class: 'wfr-sec' });
      var pages = V().drawingPages(s), strip = h('div', { class: 'wfr-pages', role: 'group', 'aria-label': 'Drawing pages' });
      for (var i = 1; i <= pages; i++) (function (n) {
        strip.append(h('button', { class: 'wfr-page', type: 'button', 'aria-pressed': String(S.evPage === n), onclick: function () { showEvidence(n, ''); }, 'aria-label': 'Show drawing page ' + n },
          h('img', { src: McA.weldapi.pageURL(s.run_id, n), alt: '', loading: 'lazy' }), h('span', { text: 'Page ' + n })));
      })(i);
      wrap.append(h('p', { class: 'reason', text: 'Source ' + (s.source_name || '') + (s.source_sha256 ? ' · sha256 ' + s.source_sha256.slice(0, 12) + '…' : '') + ' · ' + (pages ? pages + ' page' + (pages === 1 ? '' : 's') : 'plan file, no drawing pages') }), strip);
      var ex = (s.artifacts || []).filter(function (a) { return a.kind === 'extraction' || a.kind === 'ir'; });
      if (ex.length) {
        wrap.append(h('h3', { class: 'sub-h', text: 'Extraction and plan files' }),
          T().table(['File', 'Kind', 'Size', 'SHA-256', ''], ex.map(function (a) {
            return h('tr', null, h('td', { class: 'mono', text: a.name }), h('td', { text: a.kind }), h('td', { class: 'num', text: McA.util.fmtBytes(a.size) }), h('td', { class: 'mono', text: (a.sha256 || '').slice(0, 12) }),
              h('td', null, h('div', { class: 'acts' }, /json|txt|csv/i.test(a.name) ? h('button', { class: 'btn secondary sm', type: 'button', onclick: function () { loadExtraction(a); }, text: S.extKey === a.id ? 'Reload view' : 'View' }) : null, artifactLink(a, s.revision))));
          }), { label: 'Extraction files' }));
      } else wrap.append(T().empty('No extraction files registered yet', 'Extraction output is registered when that stage finishes.'));
      if (S.extText !== null) wrap.append(h('pre', { class: 'code wfr-json mono', tabindex: '0', 'aria-label': 'File contents', text: S.extText }));
      wrap.append(h('h3', { class: 'sub-h', text: 'Extracted items and their evidence' }));
      var rows = [];
      (s.members || []).forEach(function (m) { rows.push(['member', m.instance_id || m.id, [m.profile, m.size].filter(Boolean).join(' ') || 'profile unspecified', m.evidence]); });
      (s.joints || []).forEach(function (j) { rows.push(['joint', j.id, j.a + ' ↔ ' + j.b + ' · ' + V().weldText(j.weld), j.evidence]); });
      wrap.append(rows.length ? T().table(['Kind', 'ID', 'Extracted', 'Evidence'], rows.map(function (r) {
        var ev = V().evidenceText(r[3]), pg = V().evidencePage(r[3]);
        return h('tr', null, h('td', { text: r[0] }), h('td', { class: 'mono', text: r[1] }), h('td', { text: r[2] }),
          h('td', { class: 'wf-ev' }, ev ? (pg ? h('button', { class: 'wf-link', type: 'button', onclick: function () { showEvidence(pg, ev); }, text: ev }) : ev) : 'no evidence recorded'));
      }), { label: 'Extracted items' }) : T().empty('Nothing extracted yet', ''));
      return wrap;
    });
  }
  function loadExtraction(a) {
    S.extKey = a.id; S.extText = 'Loading…'; render();
    McA.weldapi.text(a.url || McA.weldapi.artifactURL(snap().run_id, a.id, snap().revision)).then(function (t) {
      var txt = t; try { txt = JSON.stringify(JSON.parse(t), null, 2); } catch (e) { /* plain text */ }
      S.extText = V().stripSecrets(txt.length > 200000 ? txt.slice(0, 200000) + '\n… (truncated: download the file for the rest)' : txt); render();
    }, function (e) { S.extText = 'Could not load the file: ' + McA.weld.errText(e); render(); });
  }

  function tabMembers() {
    return needSnap(function (s) {
      if (!(s.members || []).length) return T().empty('No members yet', 'Members appear after the plan is built.');
      var checks = (s.validation && s.validation.checks) || [];
      var rows = [];
      V().groupMembers(s.members).forEach(function (g) {
        rows.push(h('tr', { class: 'wf-grp' }, h('th', { colspan: '6', scope: 'colgroup', text: g.key + ' (' + g.members.length + ')' })));
        g.members.forEach(function (m) {
          var id = m.instance_id || m.id, mine = checks.filter(function (c) { return c.entity === id || c.entity === m.id; });
          var cnt = V().checkCounts(mine), ev = V().evidenceText(m.evidence), pg = V().evidencePage(m.evidence);
          rows.push(h('tr', { 'data-member': id }, h('td', { class: 'mono', text: id }), h('td', { text: m.material || 'unspecified' }), h('td', { class: 'num', text: V().lengthText(m.length, m.units) }),
            h('td', null, T().pill(V().memberTone(m.status), m.status || 'pending')),
            h('td', null, mine.length ? h('span', { text: cnt.pass + ' pass · ' + cnt.fail + ' fail · ' + cnt.unknown + ' unknown' }) : h('span', { class: 'reason', text: 'no checks recorded' })),
            h('td', { class: 'wf-ev' }, ev ? (pg ? h('button', { class: 'wf-link', type: 'button', onclick: function () { showEvidence(pg, ev); }, text: ev }) : ev) : 'no evidence recorded')));
          mine.filter(function (c) { return c.status !== 'pass'; }).forEach(function (c) {
            rows.push(h('tr', { class: 'wfr-sub' }, h('td', { colspan: '6' }, T().pill(V().checkTone(c.status), V().checkWord(c.status)), ' ' + (c.id) + ': expected ' + (c.expected === null || c.expected === undefined ? 'n/a' : c.expected) + ', observed ' + (c.observed === null || c.observed === undefined ? 'unavailable' : c.observed) + (c.units ? ' ' + c.units : ''))));
          });
        });
      });
      return T().table(['Member', 'Material', 'Finished length', 'Status', 'Checks', 'Evidence'], rows, { label: 'Members' });
    });
  }
  function tabAssembly() {
    return needSnap(function (s) {
      var n = s.native, wrap = h('div', { class: 'wfr-sec' });
      wrap.append(h('div', { class: 'wf-vsum' },
        h('div', { class: 'rv-card wf-card' }, h('span', { class: 'chip-k', text: 'Native model' }), h('strong', { text: n ? n.type + (n.reopened ? ' · reopened and verified' : ' · not reopened') : 'Not saved yet' }),
          h('span', { class: 'reason', text: n ? n.bodies + ' bod' + (n.bodies === 1 ? 'y' : 'ies') + (n.sha256 ? ' · sha256 ' + n.sha256.slice(0, 12) + '…' : '') : 'The native model is saved and reopened by the CAD worker.' })),
        h('div', { class: 'rv-card wf-card' }, h('span', { class: 'chip-k', text: 'Worker' }), h('strong', { text: s.worker ? s.worker.kind : 'unknown' }), h('span', { class: 'reason', text: s.worker && s.worker.kind === 'mock' ? 'Mock worker: not real CAD.' : (s.worker && s.worker.connected ? 'Connected' : 'Not connected') }))));
      wrap.append(h('h3', { class: 'sub-h', text: 'Joints and weld requirements' }), T().joints(s, { onEvidence: showEvidence }));
      return wrap;
    });
  }
  function tabCutList() {
    return needSnap(function (s) { return T().cutlist(s, S.cutView, function (v) { S.cutView = v; render(); }); });
  }
  function tabModel() {
    return needSnap(function (s) {
      var wrap = h('div', { class: 'wfr-sec' }), fin = V().finalStl(s), n = s.native;
      var same = n && fin && n.sha256 ? 'Native revision hash ' + n.sha256.slice(0, 12) + '…' : 'Native hash unavailable';
      wrap.append(h('div', { class: 'wf-vsum' },
        h('div', { class: 'rv-card wf-card' }, h('span', { class: 'chip-k', text: 'Native file' }), h('strong', { text: n ? n.type + ' · ' + (n.reopened ? 'saved and reopened' : 'not reopened') : 'none' }), h('span', { class: 'reason', text: same })),
        h('div', { class: 'rv-card wf-card' }, h('span', { class: 'chip-k', text: 'Final STL' }), h('strong', { text: fin ? 'Verified, ' + McA.util.fmtBytes(fin.size) : 'No verified final STL' }),
          h('span', { class: 'reason', text: fin ? 'sha256 ' + (fin.sha256 || '').slice(0, 12) + '… · produced from the same native revision' : 'A final STL is published only after the native model is verified.' }))));
      var pv = (s.artifacts || []).filter(function (a) { return a.kind === 'stl' && !a.final; })[0];
      if (pv) wrap.append(h('div', { class: 'wf-mockflag', role: 'note' }, icon('warn', 14), 'Preview mesh only (' + ((pv.meta && pv.meta.note) || 'not the final STL') + '). It is not an export and not verified against a native model.'));
      wrap.append(T().validation(s, { onEvidence: showEvidence }));
      return wrap;
    });
  }
  function tabSpecs() {
    return needSnap(function (s) {
      var items = s.needs_input || [], wrap = h('div', { class: 'wfr-sec' });
      if (!items.length) wrap.append(h('div', { class: 'banner is-info', role: 'status' }, icon('check', 18), h('span', { text: 'No mandatory specification is missing for this revision.' })));
      else {
        wrap.append(h('div', { class: 'banner is-warn', role: 'status' }, icon('warn', 18), h('span', { text: items.length + ' mandatory specification' + (items.length === 1 ? ' is' : 's are') + ' missing. The run cannot continue until they are provided; nothing is assumed.' })));
        wrap.append(McA.weldtables.needsForm(items, S.need, { id: 'wfr-need', whyId: 'wfr-need-why', goId: 'wfr-need-go', inputPrefix: 'wfr-need-', busy: function () { return S.busy; }, rerender: render,
          submit: function (patches) { return submitP(patches); } }));
      }
      var weldGaps = (s.joints || []).filter(function (j) { return !j.weld || V().weldMissing(j.weld).length; });
      if (weldGaps.length) wrap.append(h('h3', { class: 'sub-h', text: 'Weld details the drawing does not state' }),
        h('p', { class: 'reason', text: 'These are informational: weld size, length and side are recorded only when stated, never defaulted.' }),
        T().table(['Joint', 'Members', 'Not stated'], weldGaps.map(function (j) { return h('tr', null, h('td', { class: 'mono', text: j.id }), h('td', { text: j.a + ' ↔ ' + j.b }), h('td', { text: V().weldMissing(j.weld).join(', ') })); }), { label: 'Joints with unstated weld details' }));
      return wrap;
    });
  }
  function tabScoring() {
    return needSnap(function (s) {
      var v = s.validation; if (!v) return T().empty('No scoring yet', 'Scoring runs with verification.');
      var sc = V().scoreText(v), wrap = h('div', { class: 'wfr-sec' });
      wrap.append(h('div', { class: 'wf-vsum' },
        h('div', { class: 'rv-card wf-card' }, h('span', { class: 'chip-k', text: 'Weldment score' + (v.rubric_version ? ' · rubric ' + v.rubric_version : '') }), h('strong', { id: 'wfr-score', text: sc.label }), h('span', { class: 'reason', text: sc.coverage })),
        h('div', { class: 'rv-card wf-card' }, h('span', { class: 'chip-k', text: 'Critical gate' }), h('strong', { text: (Array.isArray(v.critical_failed) ? v.critical_failed.length : v.critical_failed) ? 'A critical check failed' : ((Array.isArray(v.critical_unknown) ? v.critical_unknown.length : v.critical_unknown) ? 'A critical check is unknown' : 'No critical failure') }), h('span', { class: 'reason', text: sc.note || 'Critical failures override the numerical score.' }))));
      var rows0 = V().categoryRows(v);
      function n(x) { return x === null || x === undefined ? 'unavailable' : (typeof x === 'number' ? V().fmtNum(x, 2) : String(x)); }
      if (rows0.length) wrap.append(h('h3', { class: 'sub-h', text: 'Rubric categories' }), T().table(['Category', 'Weight', 'Earned', 'Criteria evaluated', 'Coverage', 'Unknown'], rows0.map(function (c) {
        return h('tr', null, h('td', { text: c.name }), h('td', { class: 'num', text: n(c.weight) }), h('td', { class: 'num', text: n(c.earned) }), h('td', { class: 'num', text: n(c.evaluated) }), h('td', { class: 'num', text: n(c.coverage) }), h('td', { class: 'num', text: n(c.unknown) }));
      }), { label: 'Rubric categories' }));
      else wrap.append(T().empty('No category breakdown', 'The backend did not return rubric categories for this revision.'));
      wrap.append(h('h3', { class: 'sub-h', text: 'Per-member and joint status' }));
      var checks = v.checks || [], rows = [];
      (s.members || []).forEach(function (m) { var id = m.instance_id || m.id, c = V().checkCounts(checks.filter(function (k) { return k.entity === id || k.entity === m.id; })); rows.push(h('tr', null, h('td', { text: 'member' }), h('td', { class: 'mono', text: id }), h('td', { text: c.total ? c.pass + ' of ' + c.total + ' checks pass' : 'no checks recorded' }))); });
      (s.joints || []).forEach(function (j) { rows.push(h('tr', null, h('td', { text: 'joint' }), h('td', { class: 'mono', text: j.id }), h('td', { text: j.status || 'pending' }))); });
      wrap.append(rows.length ? T().table(['Kind', 'ID', 'Result'], rows, { label: 'Per-member and joint status' }) : T().empty('No members or joints', ''));
      return wrap;
    });
  }

  /* Corrections */
  var EFFECT = { members: ['Members', 'Assembly & welds', 'Native save', 'Verify', 'Publish'], joints: ['Assembly & welds', 'Native save', 'Verify', 'Publish'] };
  function effectOf(path) {
    var k = String(path).split('.')[0];
    return EFFECT[k] || null;
  }
  /* Resolves after the new revision is created and shown; rejects with a message (409 -> latest revision, 422 -> the backend's reason). */
  function submitP(patches) {
    S.busy = true; render();
    return McA.weld.submitCorrections(patches).then(function (r) {
      S.busy = false;
      S.corrMsg = { kind: 'ok', text: 'Revision ' + r.revision + ' created' + (r.full_rebuild ? ' (full rebuild)' : ' (invalidated: ' + ((r.invalidated || []).join(', ') || 'none') + ')') + '. The previous revision is kept.' };
      toast('Revision ' + r.revision + ' created.', 'ok'); goRun(W().sel.id, null);
    }, function (e) {
      S.busy = false;
      var msg = e && e.status === 409 ? 'This revision is out of date: the latest is revision ' + ((e.body && e.body.latest_revision) || 'newer') + '. Load the latest revision and re-enter the change.' : (e && e.status === 422 ? 'The change is not valid: ' + McA.weld.errText(e) : McA.weld.errText(e));
      S.corrMsg = { kind: 'err', text: msg, latest: e && e.status === 409 ? ((e.body && e.body.latest_revision) || null) : null }; render();
      return Promise.reject(msg);
    });
  }
  function submit(patches, ok) { return submitP(patches).then(function () { if (ok) ok(); }, function () { /* the message is shown in the banner */ }); }
  /* Corrections edit the PLAN (IR) of this revision; its fields and current values come from the registered ir artifact. */
  function loadIr() {
    var s = snap(); if (!s) return;
    var key = s.run_id + '#' + s.revision;
    if (S.irKey === key) return;
    S.irKey = key; S.ir = null; S.irErr = '';
    var art = (s.artifacts || []).filter(function (a) { return a.kind === 'ir'; })[0];
    if (!art) { S.irErr = 'This revision has no plan file yet, so there is nothing to correct.'; return; }
    McA.weldapi.text(art.url || McA.weldapi.artifactURL(s.run_id, art.id, s.revision)).then(function (t) {
      if (S.irKey !== key) return;
      try { S.ir = JSON.parse(t); } catch (e) { S.irErr = 'The plan file could not be read.'; }
      render();
    }, function (e) { if (S.irKey === key) { S.irErr = 'The plan could not be loaded: ' + McA.weld.errText(e); render(); } });
  }
  function tabCorrections() {
    return needSnap(function (s) {
      loadIr();
      var wrap = h('div', { class: 'wfr-sec' }), fields = S.ir ? V().irFields(S.ir) : [], active = V().isActive(s.state);
      if (S.corrMsg) wrap.append(h('div', { class: 'banner is-' + (S.corrMsg.kind === 'ok' ? 'info' : 'err'), role: S.corrMsg.kind === 'ok' ? 'status' : 'alert', id: 'wfr-corr-msg' }, icon(S.corrMsg.kind === 'ok' ? 'check' : 'warn', 18), h('span', { class: 'wf-banner-t', text: S.corrMsg.text }),
        S.corrMsg.latest ? h('button', { class: 'btn secondary sm', type: 'button', id: 'wfr-load-latest', onclick: function () { S.corrMsg = null; S.draft = []; goRun(s.run_id, null); } }, 'Load latest') : null));
      wrap.append(h('p', { class: 'reason', text: 'Corrections never edit this revision. They create a new revision from revision ' + s.revision + ', recording who changed what and why; the old revision stays available.' }));
      if (active) wrap.append(h('div', { class: 'banner is-warn', role: 'status' }, icon('warn', 18), h('span', { text: 'The run is still active. Corrections can be submitted when it finishes.' })));
      var form = h('form', { class: 'wfr-corr', id: 'wfr-corr', 'aria-label': 'Add a correction' });
      var pathSel = h('select', { class: 'input-c', id: 'wfr-c-path', 'aria-label': 'Field to correct', onchange: function (e) { S.form.path = e.target.value; var f = fields.filter(function (x) { return x.path === S.form.path; })[0]; if (f && !S.form.unit) S.form.unit = f.unit || ''; render(); } },
        h('option', { value: '', text: fields.length ? 'Choose a field…' : (S.irErr || (S.ir ? 'No editable fields in this plan' : 'Loading the plan…')) }), fields.map(function (f) { return h('option', { value: f.path, text: f.label }); }));
      pathSel.value = S.form.path;
      var cur = fields.filter(function (x) { return x.path === S.form.path; })[0];
      form.append(h('div', { class: 'wfr-corr-g' },
        h('div', { class: 'fld' }, h('label', { for: 'wfr-c-path', text: 'Field' }), pathSel),
        h('div', { class: 'fld' }, h('label', { for: 'wfr-c-old', text: 'Current value' }), h('input', { class: 'input-c', id: 'wfr-c-old', type: 'text', readonly: true, value: cur ? (cur.current === null ? 'not set' : String(cur.current)) : '' })),
        h('div', { class: 'fld' }, h('label', { for: 'wfr-c-new', text: 'New value' }), h('input', { class: 'input-c', id: 'wfr-c-new', type: 'text', autocomplete: 'off', value: S.form.value, oninput: function (e) { S.form.value = e.target.value; } })),
        h('div', { class: 'fld' }, h('label', { for: 'wfr-c-unit', text: 'Unit' }), h('input', { class: 'input-c', id: 'wfr-c-unit', type: 'text', autocomplete: 'off', value: S.form.unit, oninput: function (e) { S.form.unit = e.target.value; } })),
        h('div', { class: 'fld wfr-wide' }, h('label', { for: 'wfr-c-why', text: 'Reason (required)' }), h('input', { class: 'input-c', id: 'wfr-c-why', type: 'text', autocomplete: 'off', value: S.form.why, oninput: function (e) { S.form.why = e.target.value; } })),
        h('div', { class: 'fld wfr-wide' }, h('label', { for: 'wfr-c-ev', text: 'Source evidence (optional)' }), h('input', { class: 'input-c', id: 'wfr-c-ev', type: 'text', autocomplete: 'off', value: S.form.ev, oninput: function (e) { S.form.ev = e.target.value; } }))));
      if (S.formErr) form.append(h('p', { class: 'wf-form-err', role: 'alert', text: S.formErr }));
      form.append(h('div', { class: 'acts' }, h('button', { class: 'btn secondary', type: 'submit', id: 'wfr-add', text: 'Add to correction batch' })));
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        var p = V().buildPatch({ path: S.form.path, old: cur ? cur.current : null, new: V().parseValue(S.form.value), unit: S.form.unit, rationale: S.form.why, evidence: S.form.ev });
        if (cur && typeof cur.current === 'number' && p.new !== undefined && typeof p.new !== 'number') { S.formErr = 'This field is a number.'; render(); return; }
        var errs = V().validatePatch(p);
        if (errs.length) { S.formErr = errs.join(' '); render(); return; }
        S.formErr = ''; S.draft.push(p); S.form = { path: '', value: '', unit: '', why: S.form.why, ev: '' }; render();
      });
      wrap.append(form);
      if (S.draft.length) {
        var eff = {};
        S.draft.forEach(function (p) { (effectOf(p.path) || ['the server decides']).forEach(function (x) { eff[x] = 1; }); });
        wrap.append(h('h3', { class: 'sub-h', text: 'Correction batch (' + S.draft.length + ')' }),
          T().table(['Field', 'From', 'To', 'Unit', 'Reason', ''], S.draft.map(function (p, i) {
            return h('tr', null, h('td', { class: 'mono', text: p.path }), h('td', { text: p.old === null ? 'not set' : String(p.old) }), h('td', { text: String(p.new) }), h('td', { text: p.unit || '' }), h('td', { text: p.rationale }),
              h('td', null, h('button', { class: 'btn ghost sm', type: 'button', 'aria-label': 'Remove correction ' + (i + 1), onclick: function () { S.draft.splice(i, 1); render(); }, text: 'Remove' })));
          }), { label: 'Correction batch' }),
          h('p', { class: 'reason', id: 'wfr-effect', text: 'Expected effect (the server confirms after submit): re-runs ' + Object.keys(eff).join(', ') + ', then the cut list, final STL and score are rebuilt. If reuse cannot be proven, a full rebuild runs.' }),
          h('div', { class: 'acts' }, h('button', { class: 'btn', type: 'button', id: 'wfr-submit', disabled: active || S.busy ? true : null, onclick: function () { submit(S.draft.slice(), function () { S.draft = []; S.form = { path: '', value: '', unit: '', why: '', ev: '' }; }); }, text: 'Submit as new revision' })));
      }
      wrap.append(h('h3', { class: 'sub-h', text: 'Revisions' }), revisionsPanel(s));
      return wrap;
    });
  }
  function revisionsPanel(s) {
    var revs = s.revisions || [s.revision], box = h('div', { class: 'wfr-rev' });
    var a = h('select', { class: 'input-c vp-sel', id: 'wfr-cmp-a', 'aria-label': 'Compare revision', onchange: function (e) { S.cmpA = e.target.value; } }, revs.map(function (n) { return h('option', { value: String(n), text: 'Revision ' + n }); }));
    var b = h('select', { class: 'input-c vp-sel', id: 'wfr-cmp-b', 'aria-label': 'with revision', onchange: function (e) { S.cmpB = e.target.value; } }, revs.map(function (n) { return h('option', { value: String(n), text: 'Revision ' + n }); }));
    a.value = S.cmpA && revs.indexOf(+S.cmpA) >= 0 ? S.cmpA : String(revs[0]); b.value = S.cmpB && revs.indexOf(+S.cmpB) >= 0 ? S.cmpB : String(revs[revs.length - 1]);
    S.cmpA = a.value; S.cmpB = b.value;
    box.append(h('p', { class: 'reason', text: 'Revisions of this run: ' + revs.join(', ') + '. Open any of them from the revision selector at the top; none is overwritten.' }),
      h('div', { class: 'wf-bar2' }, a, h('span', { class: 'reason', text: 'compared with' }), b,
        h('button', { class: 'btn secondary sm', type: 'button', id: 'wfr-cmp-go', onclick: function () {
          S.cmpErr = ''; S.cmpSnaps = null;
          Promise.all([McA.weldapi.getRun(s.run_id, +S.cmpA), McA.weldapi.getRun(s.run_id, +S.cmpB)]).then(function (r) { S.cmpSnaps = r; render(); }, function (e) { S.cmpErr = McA.weld.errText(e); render(); });
        }, text: 'Compare' })));
    if (S.cmpErr) box.append(h('p', { class: 'wf-form-err', role: 'alert', text: S.cmpErr }));
    if (S.cmpSnaps) {
      var d = V().diffRevisions(S.cmpSnaps[0], S.cmpSnaps[1]);
      box.append(d.length ? T().table(['Entity', 'Field', 'Revision ' + S.cmpSnaps[0].revision, 'Revision ' + S.cmpSnaps[1].revision], d.map(function (x) { return h('tr', null, h('td', { class: 'mono', text: x.entity }), h('td', { text: x.field }), h('td', { text: x.from }), h('td', { text: x.to })); }), { label: 'Revision differences' })
        : h('p', { class: 'reason', id: 'wfr-cmp-none', text: 'No differences found between revision ' + S.cmpSnaps[0].revision + ' and revision ' + S.cmpSnaps[1].revision + '.' }));
    }
    return box;
  }

  function tabExports() {
    return needSnap(function (s) {
      var rows = V().exportRows(s).map(function (r) {
        var it = r.items;
        var cell = it.length ? h('div', { class: 'acts' }, it.map(function (a) { return h('span', { class: 'wfr-art' }, h('span', { class: 'mono', text: a.name }), ' ', h('span', { class: 'reason', text: McA.util.fmtBytes(a.size) + (a.sha256 ? ' · ' + a.sha256.slice(0, 8) : '') }), ' ', artifactLink(a, s.revision)); }))
          : h('span', null, h('button', { class: 'btn secondary sm', type: 'button', disabled: true, 'aria-disabled': 'true', title: r.reason, text: 'Unavailable' }), h('span', { class: 'reason', text: ' ' + r.reason }));
        return h('tr', { 'data-kind': r.kind }, h('td', { text: r.label }), h('td', null, cell));
      });
      return h('div', { class: 'wfr-sec' }, h('p', { class: 'reason', text: 'Run ' + s.run_id.slice(0, 8) + ' · revision ' + s.revision + ' · lengths in the units shown per file. STL is unitless; the native model carries the units.' }),
        T().table(['Export', 'Files'], rows, { label: 'Exports' }));
    });
  }
  function tabLogs() {
    return needSnap(function () {
      var node = McA.weldtables.logs(S.logState, function () { return W().log; }, function () {});
      R.logNode = node;
      var s = snap(), la = (s.artifacts || []).filter(function (a) { return a.kind === 'log'; });
      return h('div', null, la.length ? h('div', { class: 'wf-bar2' }, la.map(function (a) { return artifactLink(a, s.revision); }), h('span', { class: 'reason', text: 'Full sanitized stage and cost ledger' })) : null, node);
    });
  }
  var RENDER = { extraction: tabExtraction, members: tabMembers, assembly: tabAssembly, cutlist: tabCutList, model: tabModel, specs: tabSpecs, scoring: tabScoring, corrections: tabCorrections, exports: tabExports, logs: tabLogs };

  function renderTabs() {
    var s = snap();
    R.tabs.querySelectorAll('[role="tab"]').forEach(function (t) {
      var k = t.getAttribute('data-tab'), on = k === S.tab; t.setAttribute('aria-selected', String(on)); t.tabIndex = on ? 0 : -1;
      var c = t.querySelector('.rv-cnt'), n = 0;
      if (s) { if (k === 'specs') n = (s.needs_input || []).length; else if (k === 'members') n = (s.members || []).length; else if (k === 'cutlist') n = V().cutListTotal(s.cut_list); else if (k === 'model') n = V().checkCounts(s.validation && s.validation.checks).fail; }
      c.textContent = n ? String(n) : ''; c.hidden = !n;
      c.setAttribute('aria-label', n ? n + (k === 'specs' ? ' missing' : k === 'model' ? ' failing' : '') : '');
    });
  }
  function render() {
    if (!R.root) return;
    renderHead(); renderSummary(); renderTabs();
    var keepFocus = document.activeElement && R.body.contains(document.activeElement) ? document.activeElement.id : '', pos = null;
    if (keepFocus && document.activeElement.selectionStart !== undefined) pos = document.activeElement.selectionStart;
    R.body.replaceChildren(RENDER[S.tab]()); R.body.setAttribute('aria-labelledby', 'wfr-tab-' + S.tab);
    if (keepFocus) { var f = $(keepFocus); if (f && f.focus) { f.focus(); if (pos !== null && f.setSelectionRange) { try { f.setSelectionRange(pos, pos); } catch (e) { /* not a text field */ } } } }
    renderEvidence();
    var banner = R.banner; banner.replaceChildren();
    if (W().snapErr && !snap()) banner.append(h('div', { class: 'banner is-err', role: 'alert' }, icon('warn', 18), h('span', { text: W().snapErr })));
    if (snap() && V().isActive(snap().state)) banner.append(h('div', { class: 'banner is-info', role: 'status' }, icon('info', 18), h('span', { text: 'This run is still ' + V().stateInfo(snap().state).label.toLowerCase() + '. The page updates as results arrive.' }), h('a', { class: 'btn secondary sm', href: McA.router.href('weldments', V().selectionParams(sel())), text: 'Watch in Weldments' })));
  }

  function build() {
    var root = $('page-weldresults'); R.root = root; root.replaceChildren(); root.classList.add('page-wfr');
    R.runSel = h('select', { class: 'input-c', id: 'wfr-run', 'aria-label': 'Weldment run', onchange: function () { if (R.runSel.value) goRun(R.runSel.value, null); } });
    R.revSel = h('select', { class: 'input-c', id: 'wfr-rev', 'aria-label': 'Revision', hidden: true, onchange: function () { goRun(sel().id, parseInt(R.revSel.value, 10)); } });
    R.back = h('a', { class: 'btn secondary', id: 'wfr-back', href: McA.router.href('weldments') }, icon('chevron-left', 16), 'Back to Weldments');
    root.append(h('header', { class: 'ws-head wfr-head' },
      h('div', { class: 'ws-title' }, h('div', { class: 'ws-line' }, h('h1', { id: 'wfr-h1', tabindex: '-1', text: 'Weldment Pipeline Results' }), h('span', { class: 'ws-dot', 'aria-hidden': 'true', text: '·' }), h('span', { class: 'ws-crumb', text: 'Results' })),
        h('span', { class: 'ws-sub', text: 'Evidence, checks, corrections and exports for one weldment run' })),
      h('div', { class: 'wfr-pick' }, h('div', { class: 'fld inline' }, h('label', { for: 'wfr-run', text: 'Run' }), R.runSel), R.revSel, R.back)));
    R.banner = h('div', { class: 'wf-notice' }); root.append(R.banner);
    R.sum = h('div', { class: 'wfr-sum', role: 'group', 'aria-label': 'Run summary' }); root.append(R.sum);
    R.tabs = h('div', { class: 'rv-tabs', role: 'tablist', 'aria-label': 'Weldment result sections' }, TABS.map(function (t) {
      return h('button', { type: 'button', role: 'tab', id: 'wfr-tab-' + t[0], 'data-tab': t[0], 'aria-controls': 'wfr-body', onclick: function () { S.tab = t[0]; McA.persist.set(TAB_KEY, S.tab); render(); } }, t[1], h('span', { class: 'rv-cnt', hidden: true }));
    }));
    R.tabs.addEventListener('keydown', function (e) {
      var tabs = Array.prototype.slice.call(R.tabs.querySelectorAll('[role="tab"]')), i = tabs.indexOf(document.activeElement); if (i < 0) return;
      var n = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : -1;
      if (n < 0) return; e.preventDefault(); var t = tabs[(n + tabs.length) % tabs.length]; t.focus(); t.click();
    });
    R.evidence = h('aside', { class: 'wfr-evidence', 'aria-label': 'Drawing evidence', hidden: true });
    R.body = h('div', { class: 'wfr-body', id: 'wfr-body', role: 'tabpanel', tabindex: '0' });
    root.append(h('div', { class: 'wfr-main' }, h('div', { class: 'wfr-tabwrap' }, R.tabs, R.body), R.evidence));
  }

  McA.pages.weldresults = {
    init: function () {
      if (S.inited) return; S.inited = true; build();
      var t = McA.persist.get(TAB_KEY, null); if (TABS.some(function (x) { return x[0] === t; })) S.tab = t;
      McA.weld.on(function (_, reason) {
        if (!S.visible) return;
        if (reason === 'log') { if (S.tab === 'logs' && R.logNode && R.logNode.repaint) R.logNode.repaint(); return; }
        if (reason === 'cap') return;
        render();
      });
      render();
    },
    enter: function (params) {
      S.visible = true; S.corrMsg = null; S.evPage = null; S.cmpSnaps = null;
      McA.weld.refreshRuns();
      McA.weld.initFromParams(params || {}).then(function () { render(); });
      render();
    },
    leave: function () { S.visible = false; }
  };
})();
