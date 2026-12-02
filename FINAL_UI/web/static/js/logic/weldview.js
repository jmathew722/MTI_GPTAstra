/* McA.weldview: presentation rules for the Weldments pages. Pure functions over the snapshot of GET /api/weldments/runs/{id}
   (docs/weldments/API.md). No DOM, no network. Nothing here invents a value: a missing number is "unavailable", a missing weld
   field is "not specified", and an unknown check never counts as a pass. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(root);
  else (root.McA = root.McA || {}).weldview = factory(root);
})(typeof self !== 'undefined' ? self : (typeof globalThis !== 'undefined' ? globalThis : this), function () {
  'use strict';

  var STATES = {
    queued: { label: 'Queued', tone: 'steel', icon: 'recent', active: true },
    running: { label: 'Running', tone: 'gold', icon: 'spinner', active: true },
    needs_input: { label: 'Needs input', tone: 'warn', icon: 'warn', active: false },
    failed: { label: 'Failed', tone: 'err', icon: 'x', active: false, end: true },
    cancelled: { label: 'Cancelled', tone: 'steel', icon: 'dash', active: false, end: true },
    completed: { label: 'Completed', tone: 'ok', icon: 'check', active: false, end: true, done: true },
    completed_with_warnings: { label: 'Completed with warnings', tone: 'warn', icon: 'warn', active: false, end: true, done: true }
  };
  var UNKNOWN_STATE = { label: 'Unknown', tone: 'steel', icon: 'info', active: false };
  function stateInfo(s) { return STATES[s] || UNKNOWN_STATE; }
  function isActive(s) { return !!(STATES[s] && STATES[s].active); }
  function isDone(s) { return !!(STATES[s] && STATES[s].done); }
  function canRetry(s) { return s === 'failed' || s === 'cancelled'; }

  var STAGE_WORD = { pending: 'Pending', running: 'Running', passed: 'Done', failed: 'Failed', skipped: 'Skipped', blocked: 'Blocked' };
  function stageWord(s) { return STAGE_WORD[s] || 'Pending'; }
  /* The existing tracker CSS speaks succeeded / running / failed / pending / skipped / warning. */
  function trackerState(s) { return s === 'passed' ? 'succeeded' : s === 'blocked' ? 'warning' : (s || 'pending'); }

  var DEFAULT_STAGES = [['import', 'Import'], ['extract', 'Extract'], ['ir', 'Plan'], ['members', 'Members'], ['assemble', 'Assemble'],
    ['native_save', 'Native save'], ['verify', 'Verify'], ['publish', 'Publish']];
  function stagesOf(snap) {
    if (snap && Array.isArray(snap.stages) && snap.stages.length) return snap.stages;
    return DEFAULT_STAGES.map(function (d) { return { id: d[0], label: d[1], status: 'pending', weight: 1 }; });
  }
  function currentStage(snap) {
    var st = stagesOf(snap), i;
    for (i = 0; i < st.length; i++) if (st[i].status === 'running') return st[i];
    for (i = 0; i < st.length; i++) if (st[i].status === 'failed' || st[i].status === 'blocked') return st[i];
    return null;
  }

  /* Progress: a percentage only from the backend's own work units; monotonic within a revision (prev = highest shown so
     far); 100 only once the run reached a done state. Returns null when the server reports no progress. */
  function displayPercent(progress, state, prev) {
    if (typeof progress !== 'number' || !isFinite(progress)) return isDone(state) ? 100 : (typeof prev === 'number' ? prev : null);
    var pct = Math.max(0, Math.min(1, progress)) * 100;
    pct = Math.floor(pct);
    if (!isDone(state) && pct >= 100) pct = 99;
    if (isDone(state)) pct = 100;
    if (typeof prev === 'number' && pct < prev && !isDone(state)) pct = prev;
    return pct;
  }

  function fmtUsd(v) {
    if (typeof v !== 'number' || !isFinite(v)) return 'unavailable';
    return '$' + (v > 0 && v < 0.1 ? v.toFixed(4) : v.toFixed(2));
  }
  function costText(cost) {
    cost = cost || {};
    var actual = typeof cost.actual_usd === 'number' ? fmtUsd(cost.actual_usd) + ' actual' : 'actual unavailable';
    var est = typeof cost.estimated_usd === 'number' ? fmtUsd(cost.estimated_usd) + ' estimate' : null;
    return { actual: actual, estimate: est, rateDate: cost.rate_date || null,
      line: actual + (est ? ' · ' + est + ' (estimated)' : '') + (cost.rate_date && typeof cost.actual_usd === 'number' ? ' · rates ' + cost.rate_date : '') };
  }
  function fmtClock(s) {
    if (typeof s !== 'number' || !isFinite(s) || s < 0) return null;
    s = Math.round(s);
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
    return (h ? h + ':' + (m < 10 ? '0' : '') + m : m) + ':' + (x < 10 ? '0' : '') + x;
  }
  function etaText(s) { var c = fmtClock(s); return c ? 'about ' + c + ' left' : 'unknown'; }

  function fmtNum(v, digits) {
    if (typeof v !== 'number' || !isFinite(v)) return null;
    var d = typeof digits === 'number' ? digits : 3;
    return String(parseFloat(v.toFixed(d)));
  }
  function lengthText(v, units) { var n = fmtNum(v); return n === null ? 'unavailable' : n + (units ? ' ' + units : ''); }

  function evidenceText(e) {
    if (e === null || e === undefined || e === '') return '';
    if (typeof e === 'string') return e;
    if (Array.isArray(e)) return e.map(evidenceText).filter(Boolean).join('; ');
    if (typeof e === 'object') {
      var bits = [];
      if (e.page !== undefined && e.page !== null) bits.push('page ' + e.page);
      if (e.bbox) bits.push('region ' + (Array.isArray(e.bbox) ? e.bbox.map(function (x) { return typeof x === 'number' ? Math.round(x * 100) / 100 : x; }).join(', ') : e.bbox));
      var raw = e.text || e.raw || e.raw_text;
      if (raw) bits.push('"' + raw + '"');
      if (e.source && typeof e.source === 'string') bits.unshift(e.source);
      return bits.length ? bits.join(' · ') : JSON.stringify(e);
    }
    return String(e);
  }
  function evidencePage(e) {
    if (e && typeof e === 'object' && !Array.isArray(e) && typeof e.page === 'number') return e.page;
    if (Array.isArray(e)) { for (var i = 0; i < e.length; i++) { var p = evidencePage(e[i]); if (p) return p; } }
    return null;
  }

  /* A weld is shown only from stated fields; nothing is defaulted. */
  function weldText(w) {
    if (!w) return 'No weld specified';
    var bits = [];
    if (w.type) bits.push(w.type);
    if (w.size !== null && w.size !== undefined && w.size !== '') bits.push('size ' + w.size);
    if (w.length !== null && w.length !== undefined && w.length !== '') bits.push('length ' + w.length);
    if (w.pitch !== null && w.pitch !== undefined && w.pitch !== '') bits.push('pitch ' + w.pitch);
    if (w.side) bits.push(w.side + ' side');
    if (w.process) bits.push(w.process);
    if (!bits.length) return w.raw ? 'Symbol: ' + w.raw : 'Weld symbol present, no values stated';
    return bits.join(', ') + (w.raw ? ' (symbol: ' + w.raw + ')' : '');
  }
  function weldMissing(w) {
    if (!w) return ['type', 'size', 'length', 'side'];
    return ['type', 'size', 'length', 'side'].filter(function (k) { return w[k] === null || w[k] === undefined || w[k] === ''; });
  }

  /* Cut list: group only identical fabrication requirements, never merely identical profiles. */
  function fabKey(r) {
    return JSON.stringify([r.description || '', r.profile || '', r.size || '', r.material || '', r.finished_length === undefined ? null : r.finished_length,
      r.raw_length === undefined ? null : r.raw_length, r.angles === undefined ? null : r.angles, r.units || '']);
  }
  function groupCutList(rows) {
    var map = {}, order = [];
    (rows || []).forEach(function (r) {
      var k = fabKey(r);
      if (!map[k]) { map[k] = { key: k, row: r, quantity: 0, members: [], ids: [], status: r.status }; order.push(k); }
      var g = map[k];
      g.quantity += (typeof r.quantity === 'number' ? r.quantity : 1);
      (r.members || []).forEach(function (m) { if (g.members.indexOf(m) < 0) g.members.push(m); });
      g.ids.push(r.id);
      if (g.status !== r.status) g.status = g.status === 'fail' || r.status === 'fail' ? 'fail' : 'unknown';
    });
    return order.map(function (k) { return map[k]; });
  }
  function cutListTotal(rows) { return (rows || []).reduce(function (a, r) { return a + (typeof r.quantity === 'number' ? r.quantity : 1); }, 0); }
  function unresolvedFields(r) {
    var out = [], why = (r && r.reason && typeof r.reason === 'object') ? r.reason : {};
    function f(name, key) { out.push(name + (why[key] ? ' (' + why[key] + ')' : '')); }
    if (r.finished_length === null || r.finished_length === undefined) f('finished length', 'finished_length');
    if (r.raw_length === null || r.raw_length === undefined) f('raw stock length', 'raw_length');
    if (!r.material) f('material', 'material');
    return out;
  }

  /* Validation: an unknown check never counts as a pass. */
  var CHECK_WORD = { pass: 'Pass', fail: 'Fail', unknown: 'Unknown', not_applicable: 'Not applicable' };
  function checkWord(s) { return CHECK_WORD[s] || 'Unknown'; }
  function checkTone(s) { return s === 'pass' ? 'ok' : s === 'fail' ? 'err' : s === 'unknown' ? 'warn' : 'steel'; }
  var SEV_RANK = { critical: 0, major: 1, minor: 2, info: 3 };
  function sortChecks(checks) {
    return (checks || []).slice().sort(function (a, b) {
      var fa = a.status === 'fail' ? 0 : a.status === 'unknown' ? 1 : 2, fb = b.status === 'fail' ? 0 : b.status === 'unknown' ? 1 : 2;
      if (fa !== fb) return fa - fb;
      var sa = SEV_RANK[a.severity] === undefined ? 9 : SEV_RANK[a.severity], sb = SEV_RANK[b.severity] === undefined ? 9 : SEV_RANK[b.severity];
      return sa - sb;
    });
  }
  function checkCounts(checks) {
    var c = { pass: 0, fail: 0, unknown: 0, not_applicable: 0, critical_open: 0, total: 0 };
    (checks || []).forEach(function (k) {
      c.total++; c[k.status] = (c[k.status] || 0) + 1;
      if (k.severity === 'critical' && k.status !== 'pass' && k.status !== 'not_applicable') c.critical_open++;
    });
    return c;
  }
  function nonEmpty(x) { return Array.isArray(x) ? x.length > 0 : !!x; }
  function scoreText(v) {
    v = v || {};
    var cov = typeof v.coverage === 'number' ? Math.round(v.coverage * 100) + '% of criteria evaluated' : 'coverage unavailable';
    var critFail = nonEmpty(v.critical_failed), critUnknown = nonEmpty(v.critical_unknown);
    if (typeof v.score === 'number' && !v.provisional && !critFail) return { value: fmtNum(v.score, 1), label: fmtNum(v.score, 1) + ' / 100', provisional: false, coverage: cov, note: '' };
    var val = typeof v.score === 'number' ? v.score : (typeof v.provisional_score === 'number' ? v.provisional_score : null);
    if (critFail) return { value: null, label: 'Not scored', provisional: false, coverage: cov, note: 'A critical check failed, so no total is published.' };
    if (val !== null) return { value: fmtNum(val, 1), label: fmtNum(val, 1) + ' (provisional)', provisional: true, coverage: cov,
      note: 'Provisional: ' + cov + (critUnknown ? ', and a critical check is unknown' : '') + '. A definitive total needs every critical check evaluated.' };
    return { value: null, label: 'Not scored', provisional: !!v.provisional, coverage: cov, note: 'No score can be published yet.' };
  }
  /* Rubric categories arrive as {id,label,weight,pass,fail,unknown,not_applicable,earned,coverage}. */
  function categoryRows(v) {
    var cats = v && v.categories;
    var list = Array.isArray(cats) ? cats : (cats && typeof cats === 'object' ? Object.keys(cats).map(function (k) { var c = cats[k]; return typeof c === 'object' && c ? Object.assign({ id: k }, c) : { id: k, earned: c }; }) : []);
    return list.map(function (c) {
      var evaluated = (c.pass || 0) + (c.fail || 0), total = evaluated + (c.unknown || 0);
      return { name: c.label || c.name || c.id || '', weight: c.weight === undefined ? null : c.weight, earned: c.earned !== undefined ? c.earned : (c.score !== undefined ? c.score : null),
        evaluated: (c.pass !== undefined || c.fail !== undefined) ? evaluated + ' of ' + total : (c.evaluated !== undefined ? c.evaluated + (c.total !== undefined ? ' of ' + c.total : '') : null),
        coverage: typeof c.coverage === 'number' ? Math.round(c.coverage * 100) + '%' : null, unknown: c.unknown === undefined ? null : c.unknown };
    });
  }

  /* Events -> log lines. */
  function logSeverity(ev) {
    if (!ev) return 'info';
    if (ev.status === 'failed' || ev.state === 'failed') return 'error';
    if (ev.status === 'blocked' || ev.state === 'needs_input' || /warn/i.test(ev.message || '')) return 'warn';
    return 'info';
  }
  function eventLine(ev) {
    var bits = [];
    if (ev.stage) bits.push('[' + ev.stage + ']');
    if (ev.member_id) bits.push('(' + ev.member_id + ')');
    bits.push(ev.message || (ev.status ? ev.status : ''));
    if (ev.progress && typeof ev.progress.done === 'number' && typeof ev.progress.total === 'number') bits.push(ev.progress.done + '/' + ev.progress.total);
    return bits.filter(Boolean).join(' ');
  }
  function filterLogs(entries, sev, query) {
    var q = String(query || '').trim().toLowerCase();
    return (entries || []).filter(function (e) {
      if (sev && sev !== 'all' && e.sev !== sev) return false;
      return !q || String(e.text).toLowerCase().indexOf(q) >= 0;
    });
  }
  /* Events already seen (by seq) are rejected so a replay never duplicates a line. */
  function addEvent(entries, ev) {
    if (!ev || typeof ev.seq !== 'number') return entries;
    for (var i = entries.length - 1; i >= 0; i--) { if (entries[i].seq === ev.seq) return entries; if (entries[i].seq < ev.seq) break; }
    var out = entries.slice();
    out.push({ seq: ev.seq, ts: ev.ts || '', sev: logSeverity(ev), text: eventLine(ev) });
    out.sort(function (a, b) { return a.seq - b.seq; });
    return out;
  }
  function stripSecrets(s) {
    return String(s === null || s === undefined ? '' : s).replace(/(sk-[A-Za-z0-9_-]{8,}|api[_-]?key\s*[=:]\s*\S+|bearer\s+[A-Za-z0-9._-]{12,})/gi, '[redacted]');
  }

  /* Corrections: structured patch requests. */
  function parseValue(text) {
    var t = String(text === null || text === undefined ? '' : text).trim();
    if (t === '') return undefined;
    if (/^-?\d+(\.\d+)?$/.test(t)) return parseFloat(t);
    if (/^[\[{]/.test(t)) { try { return JSON.parse(t); } catch (e) { return t; } }
    return t;
  }
  /* "1, 2, 3" -> [1,2,3]; anything that is not exactly three numbers is rejected (a coordinate is never completed for the user). */
  function parseVector(text) {
    var parts = String(text || '').trim().replace(/^\[|\]$/g, '').split(/[\s,;]+/).filter(Boolean);
    if (parts.length !== 3 || !parts.every(function (x) { return /^-?\d+(\.\d+)?$/.test(x); })) return null;
    return parts.map(parseFloat);
  }
  function validatePatch(p) {
    var errs = [];
    if (!p || !String(p.path || '').trim()) errs.push('Choose the field to change.');
    if (!p || p.new === undefined || p.new === null || p.new === '') errs.push('Enter the new value.');
    if (!p || !String(p.rationale || '').trim()) errs.push('Give a reason for the change.');
    return errs;
  }
  function buildPatch(o) {
    var p = { path: String(o.path || '').trim(), old: o.old === undefined ? null : o.old, 'new': o.new, unit: o.unit ? String(o.unit).trim() : null,
      rationale: String(o.rationale || '').trim(), evidence: o.evidence ? String(o.evidence).trim() : null };
    return p;
  }
  /* Editable fields for the correction form, taken from the real snapshot (members: profile, size, material, length, orientation fields). */
  var MEMBER_FIELDS = [['length', 'Finished length'], ['profile', 'Profile'], ['size', 'Size'], ['material', 'Material']];
  function correctionFields(snap) {
    var out = [];
    ((snap && snap.members) || []).forEach(function (m) {
      MEMBER_FIELDS.forEach(function (f) {
        var key = f[0], cur = m[key];
        out.push({ path: 'members.' + (m.instance_id || m.id) + '.' + key, label: (m.instance_id || m.id) + ' · ' + f[1], current: cur === undefined ? null : cur,
          unit: key === 'length' ? (m.units || '') : '' });
      });
    });
    ((snap && snap.needs_input) || []).forEach(function (n) {
      if (!out.some(function (o) { return o.path === n.field_path; })) out.push({ path: n.field_path, label: n.field_path + ' (missing)', current: null, unit: '' });
    });
    return out;
  }
  /* A needs_input field_path is the backend's own IR path. Compound paths get one control per patchable leaf:
       "instances[A-1].start/end" -> .start and .end (each x, y, z);  "members[A].profile" -> standard, shape, size;  "units" -> inch | mm. */
  function fieldControls(item) {
    var path = String(item.field_path || ''), m;
    if (path === 'units') return [{ key: path, path: path, label: 'Units', kind: 'units' }];
    if ((m = /^(.*)\.(start|end)\/(start|end)$/.exec(path))) return [m[2], m[3]].map(function (k) { return { key: m[1] + '.' + k, path: m[1] + '.' + k, label: k === 'start' ? 'Start point x, y, z' : 'End point x, y, z', kind: 'vector' }; });
    if (/\.(start|end)$/.test(path)) return [{ key: path, path: path, label: path.slice(path.lastIndexOf('.') + 1) + ' point x, y, z', kind: 'vector' }];
    if (/\.profile$/.test(path)) return [{ key: path, path: path, label: 'Profile', kind: 'profile' }];
    return [{ key: path, path: path, label: item.question || path, kind: 'text' }];
  }
  /* values: {key: string} or, for a profile, {key: {standard, shape, size}}. Returns {patches, errors}. */
  function needsInputPatches(items, values, rationale) {
    var patches = [], errors = [];
    (items || []).forEach(function (n) {
      var ev = evidenceText(n.evidence) || null;
      fieldControls(n).forEach(function (c) {
        var raw = values && values[c.key], val;
        if (c.kind === 'profile') {
          var p = raw && typeof raw === 'object' ? raw : {};
          var any = ['standard', 'shape', 'size'].some(function (k) { return String(p[k] || '').trim(); });
          if (!any) return;
          if (!['standard', 'shape', 'size'].every(function (k) { return String(p[k] || '').trim(); })) { errors.push(c.path + ': give the standard, shape and size together.'); return; }
          val = { standard: p.standard.trim(), shape: p.shape.trim(), size: p.size.trim() };
        } else if (c.kind === 'vector') {
          if (!String(raw || '').trim()) return;
          val = parseVector(raw);
          if (!val) { errors.push(c.path + ': enter exactly three numbers, x, y, z.'); return; }
        } else {
          val = parseValue(raw);
          if (val === undefined) return;
        }
        patches.push(buildPatch({ path: c.path, old: null, new: val, rationale: rationale, evidence: ev }));
      });
    });
    return { patches: patches, errors: errors };
  }
  /* Editable leaves of the plan (IR JSON) for the Corrections form: path syntax is the backend's (name[key].field, [index]). */
  function irFields(ir) {
    var out = [], units = ir && ir.units ? ir.units : '';
    if (!ir) return out;
    function add(path, label, cur, unit) { out.push({ path: path, label: label, current: cur === undefined ? null : cur, unit: unit || '' }); }
    (ir.members || []).forEach(function (m) {
      var b = 'members[' + m.id + ']';
      add(b + '.material', m.id + ' · material', m.material);
      add(b + '.qty', m.id + ' · quantity', m.qty);
      add(b + '.finished_length', m.id + ' · finished length', m.finished_length, units);
      add(b + '.raw_length', m.id + ' · raw stock length', m.raw_length, units);
      add(b + '.end_treatment', m.id + ' · end treatment', m.end_treatment);
      if (m.profile) ['standard', 'shape', 'size'].forEach(function (k) { add(b + '.profile.' + k, m.id + ' · profile ' + k, m.profile[k]); });
    });
    (ir.instances || []).forEach(function (i) {
      var b = 'instances[' + i.instance_id + ']';
      ['start', 'end'].forEach(function (k) { if (Array.isArray(i[k])) i[k].forEach(function (v, n) { add(b + '.' + k + '[' + n + ']', i.instance_id + ' · ' + k + ' ' + 'xyz'[n], v, units); }); });
    });
    (ir.joints || []).forEach(function (j) {
      var b = 'joints[' + j.id + ']';
      if (j.weld) ['type', 'size', 'length', 'pitch', 'side', 'process'].forEach(function (k) { add(b + '.weld.' + k, j.id + ' · weld ' + k, j.weld[k], k === 'size' || k === 'length' || k === 'pitch' ? units : ''); });
    });
    return out;
  }

  /* Revision comparison: what changed between two snapshots of one run. */
  function diffRevisions(a, b) {
    var out = [], am = {}, bm = {};
    ((a && a.members) || []).forEach(function (m) { am[m.instance_id || m.id] = m; });
    ((b && b.members) || []).forEach(function (m) { bm[m.instance_id || m.id] = m; });
    Object.keys(bm).forEach(function (id) {
      var x = am[id], y = bm[id];
      if (!x) { out.push({ entity: id, field: 'member', from: 'absent', to: 'added' }); return; }
      MEMBER_FIELDS.concat([['status', 'Status']]).forEach(function (f) {
        if (JSON.stringify(x[f[0]]) !== JSON.stringify(y[f[0]])) out.push({ entity: id, field: f[1], from: x[f[0]] === undefined || x[f[0]] === null ? 'unavailable' : String(x[f[0]]), to: y[f[0]] === undefined || y[f[0]] === null ? 'unavailable' : String(y[f[0]]) });
      });
    });
    Object.keys(am).forEach(function (id) { if (!bm[id]) out.push({ entity: id, field: 'member', from: 'present', to: 'removed' }); });
    var sa = a && a.validation ? a.validation.score : null, sb = b && b.validation ? b.validation.score : null;
    if (sa !== sb) out.push({ entity: 'score', field: 'Score', from: sa === null || sa === undefined ? 'not scored' : fmtNum(sa, 1), to: sb === null || sb === undefined ? 'not scored' : fmtNum(sb, 1) });
    var ca = cutListTotal(a && a.cut_list), cb = cutListTotal(b && b.cut_list);
    if (ca !== cb) out.push({ entity: 'cut list', field: 'Total quantity', from: String(ca), to: String(cb) });
    return out;
  }

  /* Selection: URL params win, then the remembered selection. Revision is an integer >= 1 or null (= latest). */
  function parseSelection(params, remembered) {
    params = params || {};
    var id = params.run || (remembered && remembered.id) || '';
    var rv = params.run ? params.rev : (remembered && remembered.rev);
    var n = parseInt(rv, 10);
    return { id: String(id || ''), rev: isFinite(n) && n >= 1 ? n : null };
  }
  function selectionParams(sel) {
    var p = {};
    if (sel && sel.id) { p.run = sel.id; if (sel.rev) p.rev = String(sel.rev); }
    return p;
  }

  /* Exports: every artifact kind with a reason when none is registered. */
  var EXPORT_KINDS = [
    ['native', 'Native model (SLDPRT / SLDASM)', 'The native file is produced only by the SolidWorks worker after a save and reopen.'],
    ['native_package', 'Assembly package (with dependencies)', 'Only produced for assembly-mode runs.'],
    ['stl', 'Final STL', 'The final STL exists only after the native model is verified.'],
    ['cut_list_csv', 'Cut list (CSV)', 'The cut list is written when verification runs.'],
    ['cut_list_json', 'Cut list (JSON)', 'The cut list is written when verification runs.'],
    ['validation_report', 'Validation report (JSON)', 'The report is written when verification runs.'],
    ['ir', 'Plan / IR and evidence', 'The plan is written after extraction.'],
    ['extraction', 'Extraction (raw and normalised)', 'Extraction has not finished.'],
    ['step', 'STEP', 'STEP export is not supported by this worker.'],
    ['log', 'Run log', 'No log was registered yet.']
  ];
  function exportRows(snap) {
    var arts = (snap && snap.artifacts) || [];
    return EXPORT_KINDS.map(function (k) {
      var found = arts.filter(function (a) { return a.kind === k[0] && !a.preview; });
      if (k[0] === 'stl') found = found.filter(function (a) { return a.final; });
      return { kind: k[0], label: k[1], reason: k[2], items: found };
    });
  }
  function finalStl(snap) {
    var arts = (snap && snap.artifacts) || [];
    for (var i = 0; i < arts.length; i++) if (arts[i].kind === 'stl' && arts[i].final) return arts[i];
    return null;
  }
  /* Meshes the viewer may show while a run has no verified final STL: one per member (members[].preview_url, else a registered
     member_preview artifact named after the instance), else the single whole-assembly preview mesh. All are previews, never final. */
  function previewItems(snap) {
    var out = [], arts = (snap && snap.artifacts) || [];
    ((snap && snap.members) || []).forEach(function (m) {
      var iid = m.instance_id || m.id, url = m.preview_url || null;
      if (!url) {
        var a = arts.filter(function (x) { return x.kind === 'member_preview' && (String(x.id).indexOf(iid) >= 0 || String(x.name).indexOf(iid) >= 0); })[0];
        if (a) url = a.url || null;
      }
      if (url) out.push({ id: iid, label: iid, url: url });
    });
    if (out.length) return out;
    var pv = arts.filter(function (a) { return a.kind === 'stl' && !a.final && a.url; })[0];
    return pv ? [{ id: 'preview_model', label: 'Preview model (unverified)', url: pv.url }] : [];
  }
  /* Pages of drawing a run really has: a run created from a plan file (source is a .json) has none, whatever `pages` says. */
  function drawingPages(snap) {
    if (!snap) return 0;
    var src = ((snap.artifacts || []).filter(function (a) { return a.kind === 'source'; })[0] || {}).name || snap.source_name || '';
    if (/\.json$/i.test(src)) return 0;
    return typeof snap.pages === 'number' && snap.pages > 0 ? snap.pages : 0;
  }
  function warningsText(list) {
    var w = (list || []).map(stripSecrets);
    if (!w.length) return 'see Validation.';
    return w.slice(0, 2).join(' · ') + (w.length > 2 ? ' · and ' + (w.length - 2) + ' more (see Validation)' : '');
  }
  function memberPreviews(snap) {
    return ((snap && snap.artifacts) || []).filter(function (a) { return a.kind === 'member_preview'; });
  }

  function groupMembers(members) {
    var groups = {}, order = [];
    (members || []).forEach(function (m) {
      var k = [m.profile || 'Profile unspecified', m.size || 'size unspecified'].join(' · ');
      if (!groups[k]) { groups[k] = []; order.push(k); }
      groups[k].push(m);
    });
    return order.map(function (k) { return { key: k, members: groups[k] }; });
  }
  function memberTone(status) { return status === 'built' || status === 'pass' || status === 'passed' ? 'ok' : status === 'failed' || status === 'fail' ? 'err' : status === 'preview' || status === 'running' ? 'gold' : status === 'blocked' ? 'warn' : 'steel'; }

  return {
    STATES: STATES, stateInfo: stateInfo, isActive: isActive, isDone: isDone, canRetry: canRetry, stageWord: stageWord, trackerState: trackerState,
    stagesOf: stagesOf, currentStage: currentStage, displayPercent: displayPercent, fmtUsd: fmtUsd, costText: costText, fmtClock: fmtClock, etaText: etaText,
    fmtNum: fmtNum, lengthText: lengthText, evidenceText: evidenceText, evidencePage: evidencePage, weldText: weldText, weldMissing: weldMissing,
    groupCutList: groupCutList, cutListTotal: cutListTotal, unresolvedFields: unresolvedFields, checkWord: checkWord, checkTone: checkTone,
    sortChecks: sortChecks, checkCounts: checkCounts, scoreText: scoreText, categoryRows: categoryRows, fieldControls: fieldControls, irFields: irFields, parseVector: parseVector, logSeverity: logSeverity, eventLine: eventLine, filterLogs: filterLogs,
    addEvent: addEvent, stripSecrets: stripSecrets, parseValue: parseValue, validatePatch: validatePatch, buildPatch: buildPatch,
    correctionFields: correctionFields, needsInputPatches: needsInputPatches, diffRevisions: diffRevisions, parseSelection: parseSelection,
    selectionParams: selectionParams, exportRows: exportRows, finalStl: finalStl, memberPreviews: memberPreviews, previewItems: previewItems, warningsText: warningsText, drawingPages: drawingPages, groupMembers: groupMembers,
    memberTone: memberTone
  };
});
