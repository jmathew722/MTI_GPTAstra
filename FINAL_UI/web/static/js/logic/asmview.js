/* McA.asmview: presentation rules for the Assembly page (Assembly Design mode). Pure functions over the payloads of
   docs/assembly/API.md. No DOM, no network. Nothing here invents a value: unknown mass is "unknown", a DOF badge says "Fully
   constrained" only when the solver said so, a mock run is never a final model and the cost of a CAD-only run is never "$0". */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(root);
  else (root.McA = root.McA || {}).asmview = factory(root);
})(typeof self !== 'undefined' ? self : (typeof globalThis !== 'undefined' ? globalThis : this), function () {
  'use strict';

  /* ───────── routes ───────── */
  var MODES = ['design', 'weldments'];
  function normalizeMode(m) { return MODES.indexOf(m) >= 0 ? m : 'design'; }
  function splitHash(hash) {
    var h = String(hash || '').replace(/^#\/?/, ''), qi = h.indexOf('?'), params = {};
    var name = (qi < 0 ? h : h.slice(0, qi)).replace(/\/+$/, '');
    if (qi >= 0) h.slice(qi + 1).split('&').forEach(function (kv) {
      if (!kv) return;
      var i = kv.indexOf('='), k = i < 0 ? kv : kv.slice(0, i), v = i < 0 ? '' : kv.slice(i + 1);
      try { params[decodeURIComponent(k)] = decodeURIComponent(v.replace(/\+/g, ' ')); } catch (e) { /* ignore a malformed pair */ }
    });
    return { name: name, params: params };
  }
  function qs(params) {
    var parts = [];
    Object.keys(params || {}).forEach(function (k) {
      if (params[k] !== undefined && params[k] !== null && params[k] !== '') parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(params[k]));
    });
    return parts.length ? '?' + parts.join('&') : '';
  }
  /* '#/assembly?mode=weldments' -> {page:'assembly', mode:'weldments', params:{...without mode}} */
  function parseRoute(hash) {
    var r = splitHash(hash), mode = normalizeMode(r.params.mode), rest = {};
    Object.keys(r.params).forEach(function (k) { if (k !== 'mode') rest[k] = r.params[k]; });
    return { page: r.name, mode: mode, params: rest, validMode: r.params.mode === undefined || MODES.indexOf(r.params.mode) >= 0 };
  }
  function assemblyHref(mode, extra) {
    var p = { mode: normalizeMode(mode) };
    Object.keys(extra || {}).forEach(function (k) { if (k !== 'mode') p[k] = extra[k]; });
    return '#/assembly' + qs(p);
  }
  /* The old standalone route moves into the Assembly page; weldresults is untouched. Returns the new hash or null. */
  function legacyRedirect(hash) {
    var r = splitHash(hash);
    if (r.name !== 'weldments') return null;
    var p = { mode: 'weldments' };
    Object.keys(r.params).forEach(function (k) { if (k !== 'mode') p[k] = r.params[k]; });
    return '#/assembly' + qs(p);
  }

  /* ───────── run states ───────── */
  var STATES = {
    queued: { label: 'Queued', tone: 'steel', active: true },
    running: { label: 'Running', tone: 'gold', active: true },
    needs_input: { label: 'Needs input', tone: 'warn', active: false },
    failed: { label: 'Failed', tone: 'err', active: false, end: true },
    cancelled: { label: 'Cancelled', tone: 'steel', active: false, end: true },
    completed: { label: 'Completed', tone: 'ok', active: false, end: true, done: true },
    completed_with_warnings: { label: 'Completed with warnings', tone: 'warn', active: false, end: true, done: true }
  };
  function stateInfo(s) { return STATES[s] || { label: 'Unknown', tone: 'steel', active: false }; }
  function isActive(s) { return !!(STATES[s] && STATES[s].active); }
  function isDone(s) { return !!(STATES[s] && STATES[s].done); }
  function canRetry(s) { return s === 'failed' || s === 'cancelled'; }
  var STAGE_WORD = { pending: 'Pending', running: 'Running', passed: 'Done', failed: 'Failed', skipped: 'Skipped', blocked: 'Blocked' };
  function stageWord(s) { return STAGE_WORD[s] || 'Pending'; }
  function trackerState(s) { return s === 'passed' ? 'succeeded' : s === 'blocked' ? 'warning' : (s || 'pending'); }
  var DEFAULT_STAGES = [['import', 'Import'], ['ir', 'Plan'], ['validate', 'Validate'], ['analyze', 'Analyze'], ['components', 'Components'], ['build', 'Build'], ['verify', 'Verify'], ['publish', 'Publish']];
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
  /* Percent only from backend progress; monotonic within a revision; 99 until a done state. */
  function displayPercent(progress, state, prev) {
    if (typeof progress !== 'number' || !isFinite(progress)) return isDone(state) ? 100 : (typeof prev === 'number' ? prev : null);
    var pct = Math.floor(Math.max(0, Math.min(1, progress)) * 100);
    if (!isDone(state) && pct >= 100) pct = 99;
    if (isDone(state)) pct = 100;
    if (typeof prev === 'number' && pct < prev && !isDone(state)) pct = prev;
    return pct;
  }
  function costText(cost) {
    if (cost && typeof cost.actual_usd === 'number' && isFinite(cost.actual_usd) && cost.actual_usd > 0) return '$' + cost.actual_usd.toFixed(cost.actual_usd < 0.1 ? 4 : 2) + ' actual';
    return 'No API cost (CAD only)';
  }
  function fmtClock(s) {
    if (typeof s !== 'number' || !isFinite(s) || s < 0) return '';
    var m = Math.floor(s / 60), sec = Math.floor(s % 60);
    return m + ':' + (sec < 10 ? '0' : '') + sec;
  }
  function stripSecrets(s) {
    return String(s === null || s === undefined ? '' : s).replace(/(sk-[A-Za-z0-9_-]{8,}|api[_-]?key\s*[=:]\s*\S+|bearer\s+[A-Za-z0-9._-]{12,})/gi, '[redacted]');
  }
  function eventSeverity(ev) {
    if (!ev) return 'info';
    if (ev.status === 'failed' || ev.state === 'failed') return 'error';
    if (ev.status === 'blocked' || ev.state === 'needs_input' || /warn/i.test(ev.message || '')) return 'warn';
    return 'info';
  }
  function eventLine(ev) {
    var bits = [];
    if (ev.stage) bits.push('[' + ev.stage + ']');
    bits.push(ev.message || ev.status || '');
    if (ev.progress && typeof ev.progress.done === 'number' && typeof ev.progress.total === 'number') bits.push(ev.progress.done + '/' + ev.progress.total);
    return stripSecrets(bits.filter(Boolean).join(' '));
  }
  /* A seq already seen is rejected (replay never duplicates a line). */
  function addEvent(entries, ev) {
    if (!ev || typeof ev.seq !== 'number') return entries;
    for (var i = entries.length - 1; i >= 0; i--) { if (entries[i].seq === ev.seq) return entries; if (entries[i].seq < ev.seq) break; }
    var out = entries.slice();
    out.push({ seq: ev.seq, ts: ev.ts || '', sev: eventSeverity(ev), text: eventLine(ev) });
    out.sort(function (a, b) { return a.seq - b.seq; });
    return out;
  }

  /* ───────── solver status words ───────── */
  var INST_STATUS = {
    fixed: ['Grounded', 'ok'], fully_constrained: ['Fully constrained', 'ok'], under_constrained: ['Under-constrained', 'warn'],
    intended_motion: ['Intended motion', 'steel'], over_constrained: ['Over-constrained', 'err']
  };
  function instanceStatus(s) { var m = INST_STATUS[s]; return m ? { label: m[0], tone: m[1] } : { label: s ? String(s) : 'Not analysed', tone: 'steel' }; }
  var MATE_STATUS = { satisfied: ['Satisfied', 'ok'], redundant: ['Redundant', 'warn'], conflicting: ['Conflicting', 'err'] };
  function mateStatus(s) { var m = MATE_STATUS[s]; return m ? { label: m[0], tone: m[1] } : { label: s ? String(s) : 'Not analysed', tone: 'steel' }; }
  var NATIVE_MATE = { added: ['Added in SolidWorks', 'ok'], withheld: ['Withheld', 'warn'], failed: ['Failed in SolidWorks', 'err'], skipped: ['Skipped', 'steel'], mismatch: ['Mismatch after solve', 'err'] };
  function nativeMateStatus(s) { var m = NATIVE_MATE[s]; return m ? { label: m[0], tone: m[1] } : null; }

  /* The analyze response has solve.{instances,mates}; a run snapshot has instances[].solver and mates[].solver. Normalise to the former. */
  function solveFromSnapshot(snap) {
    if (!snap || !snap.analysis) return null;
    var a = snap.analysis, out = {
      converged: a.converged !== false, residual: a.residual, dof_total: a.dof_total, fully_constrained: !!a.fully_constrained,
      conflicts: a.conflicts || [], redundant: a.redundant || [], notes: a.notes || [], instances: {}, mates: {}
    };
    (snap.instances || []).forEach(function (i) { if (i.solver) out.instances[i.id] = i.solver; });
    (snap.mates || []).forEach(function (m) { if (m.solver) out.mates[m.id] = m.solver; });
    return out;
  }
  function intendedCount(solve) {
    var n = 0, inst = (solve && solve.instances) || {};
    Object.keys(inst).forEach(function (k) {
      if (inst[k] && inst[k].status === 'intended_motion') n += typeof inst[k].allowed === 'number' ? inst[k].allowed : (inst[k].dof || 0);
    });
    return n;
  }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
  /* The DOF badge. "Fully constrained" only when the solver said fully_constrained. */
  function dofBadge(solve) {
    if (!solve) return { tone: 'steel', text: 'Not analysed', detail: 'Add instances and mates to analyse the degrees of freedom.', fully: false, intended: 0, left: null };
    if (solve.converged === false) return { tone: 'err', text: 'Solver did not converge', detail: 'Residual ' + (typeof solve.residual === 'number' ? solve.residual.toPrecision(3) : 'unknown') + '. Check the mates.', fully: false, intended: 0, left: null };
    var left = typeof solve.dof_total === 'number' ? solve.dof_total : null, intended = intendedCount(solve);
    var conflicts = (solve.conflicts || []).length, redundant = (solve.redundant || []).length;
    var extra = conflicts ? plural(conflicts, 'conflicting mate', 'conflicting mates') : (redundant ? plural(redundant, 'redundant mate', 'redundant mates') : '');
    if (solve.fully_constrained) return { tone: conflicts ? 'err' : 'ok', text: 'Fully constrained', detail: extra, fully: true, intended: intended, left: 0 };
    if (left === null) return { tone: 'steel', text: 'Degrees of freedom unknown', detail: extra, fully: false, intended: intended, left: null };
    var unintended = Math.max(0, left - intended);
    var detail = (intended ? plural(intended, 'intended motion', 'intended motions') : 'none intended') + (unintended ? ' · ' + unintended + ' unintended' : '') + (extra ? ' · ' + extra : '');
    return { tone: conflicts ? 'err' : (unintended ? 'warn' : 'steel'), text: plural(left, 'degree of freedom left', 'degrees of freedom left'), detail: detail, fully: false, intended: intended, left: left };
  }

  /* ───────── rotations (exact for multiples of 90 degrees; never a mirror) ───────── */
  var AXES = ['x', 'y', 'z'], PRESET_DEGS = [0, 90, 180, 270];
  var COS = { 0: 1, 90: 0, 180: -1, 270: 0 }, SIN = { 0: 0, 90: 1, 180: 0, 270: -1 };
  function ident() { return [[1, 0, 0], [0, 1, 0], [0, 0, 1]]; }
  function rotationMatrix(axis, deg) {
    var d = ((Math.round(deg) % 360) + 360) % 360;
    if (PRESET_DEGS.indexOf(d) < 0 || AXES.indexOf(axis) < 0) return ident();
    var c = COS[d], s = SIN[d];
    var m = axis === 'x' ? [[1, 0, 0], [0, c, -s], [0, s, c]] : axis === 'y' ? [[c, 0, s], [0, 1, 0], [-s, 0, c]] : [[c, -s, 0], [s, c, 0], [0, 0, 1]];
    return m.map(function (r) { return r.map(function (v) { return v === 0 ? 0 : v; }); });     // normalise -0
  }
  function det3(m) {
    return m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
  }
  function isProperRotation(m) {
    if (!Array.isArray(m) || m.length !== 3) return false;
    for (var i = 0; i < 3; i++) { if (!Array.isArray(m[i]) || m[i].length !== 3) return false; for (var j = 0; j < 3; j++) if (typeof m[i][j] !== 'number' || !isFinite(m[i][j])) return false; }
    if (Math.abs(det3(m) - 1) > 1e-6) return false;
    for (i = 0; i < 3; i++) for (j = 0; j < 3; j++) {
      var dot = m[i][0] * m[j][0] + m[i][1] * m[j][1] + m[i][2] * m[j][2];
      if (Math.abs(dot - (i === j ? 1 : 0)) > 1e-6) return false;
    }
    return true;
  }
  function sameMatrix(a, b) { for (var i = 0; i < 3; i++) for (var j = 0; j < 3; j++) if (Math.abs(a[i][j] - b[i][j]) > 1e-6) return false; return true; }
  /* The preset a matrix equals, or null ("custom"). Identity is {axis:'x', deg:0}. */
  function presetOf(m) {
    if (!Array.isArray(m)) return null;
    if (sameMatrix(m, ident())) return { axis: 'x', deg: 0 };
    for (var a = 0; a < 3; a++) for (var k = 1; k < PRESET_DEGS.length; k++) if (sameMatrix(m, rotationMatrix(AXES[a], PRESET_DEGS[k]))) return { axis: AXES[a], deg: PRESET_DEGS[k] };
    return null;
  }
  function presetLabel(p) { return p && p.deg ? p.deg + '° about ' + p.axis.toUpperCase() : (p ? 'None' : 'Custom'); }

  /* ───────── numbers and ids ───────── */
  function parseNum(text) {
    var t = String(text === null || text === undefined ? '' : text).trim();
    if (t === '' || !/^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i.test(t)) return null;
    var n = Number(t); return isFinite(n) ? n : null;
  }
  function fmtNum(v, digits) {
    if (typeof v !== 'number' || !isFinite(v)) return '';
    var d = digits === undefined ? 3 : digits;
    return String(parseFloat(v.toFixed(d)));
  }
  var ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.\-]{0,47}$/;
  function validId(s) { return ID_RE.test(String(s || '')); }
  function nextId(prefix, existing) {
    var used = {}; (existing || []).forEach(function (x) { used[x] = true; });
    for (var i = 1; i < 10000; i++) if (!used[prefix + i]) return prefix + i;
    return prefix + Date.now();
  }
  function degToRad(d) { return d * Math.PI / 180; }
  function radToDeg(r) { return r * 180 / Math.PI; }

  /* ───────── editing ───────── */
  function componentById(ir, id) { return ((ir && ir.components) || []).filter(function (c) { return c.id === id; })[0] || null; }
  function instanceCounts(instances) {
    var out = {}; (instances || []).forEach(function (i) { out[i.component] = (out[i.component] || 0) + 1; }); return out;
  }
  function newInstance(ir, componentId) {
    var ids = (ir.instances || []).map(function (i) { return i.id; });
    var comp = componentById(ir, componentId);
    var base = String(componentId || 'inst').toLowerCase().replace(/[^a-z0-9_.\-]/g, '_').slice(0, 20) || 'inst';
    var id = ids.indexOf(base) < 0 ? base : nextId(base + '_', ids);
    return { id: id, component: componentId, pose: { position: [0, 0, 0], rotation: ident() }, fixed: false, config: comp && comp.config && (comp.configs || []).length > 1 ? '' : '', note: '' };
  }
  function newMate(ir) {
    var ids = (ir.mates || []).map(function (m) { return m.id; });
    return { id: nextId('M', ids), type: 'coincident', a: { instance: '', ref: '' }, b: { instance: '', ref: '' }, align: 'closest', offset_mm: null, angle_rad: null, priority: 0, for_positioning_only: false, evidence: { source: 'user', note: '', ref: '' } };
  }
  /* A library file becomes a component. Its references and configurations are unknown to the UI (no probe route yet). */
  function componentFromLibrary(ir, file) {
    var ids = (ir.components || []).map(function (c) { return c.id; });
    var stem = String(file.name || 'COMPONENT').replace(/\.[^.]+$/, '').replace(/[^A-Za-z0-9_.\-]/g, '_').slice(0, 40) || 'COMPONENT';
    if (!/^[A-Za-z0-9]/.test(stem)) stem = 'C' + stem;
    var id = ids.indexOf(stem) < 0 ? stem : nextId(stem + '_', ids);
    return { id: id, name: file.name || id, source_kind: file.kind === 'assembly' ? 'assembly' : 'part', path: file.path || '', sha256: '', config: '', configs: [], material: '', mass_kg: null, description: '', part_number: '', units: 'mm', subassembly: '', references: [] };
  }
  /* Offset appears for distance mates and for any mate that already carries one (a coincident with an offset stays editable). */
  function mateFields(mate) {
    return { offset: !!mate && (mate.type === 'distance' || (mate.offset_mm !== null && mate.offset_mm !== undefined)),
      angle: !!mate && (mate.type === 'angle' || (mate.angle_rad !== null && mate.angle_rad !== undefined)), needsB: !!mate && mate.type !== 'fixed' };
  }
  function referencesOf(ir, instanceId) {
    var inst = ((ir && ir.instances) || []).filter(function (i) { return i.id === instanceId; })[0];
    var comp = inst ? componentById(ir, inst.component) : null;
    return comp ? (comp.references || []) : [];
  }
  /* Structural checks the editor can make before the server does; the server's findings stay authoritative. */
  function validateMate(mate, ir, allowedTypes) {
    var errs = [], ids = {};
    if (!validId(mate.id)) errs.push('Mate id must use letters, digits, _ . - (up to 48 characters).');
    if (allowedTypes && allowedTypes.length && allowedTypes.indexOf(mate.type) < 0) errs.push('Mate type "' + mate.type + '" is not offered by this server.');
    var f = mateFields(mate);
    function endpoint(ep, label) {
      if (!ep || !ep.instance) { errs.push('Endpoint ' + label + ': choose an instance.'); return; }
      var inst = ((ir && ir.instances) || []).filter(function (i) { return i.id === ep.instance; })[0];
      if (!inst) { errs.push('Endpoint ' + label + ': instance "' + ep.instance + '" does not exist.'); return; }
      if (!ep.ref) { errs.push('Endpoint ' + label + ': choose a reference.'); return; }
      if (!referencesOf(ir, ep.instance).some(function (r) { return r.id === ep.ref; })) errs.push('Endpoint ' + label + ': "' + ep.ref + '" is not a reference of component ' + inst.component + '.');
    }
    endpoint(mate.a, 'A');
    if (f.needsB) endpoint(mate.b, 'B');
    if (f.needsB && mate.a && mate.b && mate.a.instance && mate.a.instance === mate.b.instance) errs.push('Both endpoints are on the same instance.');
    if (mate.type === 'distance' && (typeof mate.offset_mm !== 'number' || !isFinite(mate.offset_mm))) errs.push('A distance mate needs an offset in mm.');
    if (mate.type === 'angle' && (typeof mate.angle_rad !== 'number' || !isFinite(mate.angle_rad))) errs.push('An angle mate needs an angle in degrees.');
    ((ir && ir.mates) || []).forEach(function (m) { ids[m.id] = (ids[m.id] || 0) + 1; });
    if (ids[mate.id] > 1) errs.push('Mate id "' + mate.id + '" is used more than once.');
    return errs;
  }
  /* A mate whose endpoints are not chosen yet is a draft in progress: it is kept in the editor but not sent to the analysis. */
  function mateIncomplete(mate) {
    var f = mateFields(mate);
    function open(ep) { return !ep || !ep.instance || !ep.ref; }
    return open(mate.a) || (f.needsB && open(mate.b));
  }
  /* The plan the analysis and a run receive: incomplete mates are left out (the editor says so). */
  function analyzablePlan(ir) {
    var copy = JSON.parse(JSON.stringify(ir || {}));
    var all = copy.mates || [];
    copy.mates = all.filter(function (m) { return !mateIncomplete(m); });
    copy.mates.forEach(function (m) { if (!mateFields(m).needsB) m.b = null; });
    return { ir: copy, skipped: all.length - copy.mates.length };
  }
  function validateInstance(inst, ir) {
    var errs = [];
    if (!validId(inst.id)) errs.push('Instance id must use letters, digits, _ . - (up to 48 characters).');
    if (!componentById(ir, inst.component)) errs.push('Component "' + inst.component + '" is not in the component list.');
    var count = ((ir && ir.instances) || []).filter(function (i) { return i.id === inst.id; }).length;
    if (count > 1) errs.push('Instance id "' + inst.id + '" is used more than once.');
    var comp = componentById(ir, inst.component);
    if (inst.config && comp && (comp.configs || []).length && comp.configs.indexOf(inst.config) < 0) errs.push('Configuration "' + inst.config + '" is not offered by ' + comp.id + '.');
    var p = inst.pose && inst.pose.position;
    if (!Array.isArray(p) || p.length !== 3 || p.some(function (v) { return typeof v !== 'number' || !isFinite(v); })) errs.push('Position must be three numbers (mm).');
    if (!isProperRotation(inst.pose && inst.pose.rotation)) errs.push('Rotation must be a proper rotation (determinant +1).');
    return errs;
  }
  /* Removing a component also removes nothing silently: it is refused while instances use it. */
  function canRemoveComponent(ir, id) {
    var n = ((ir && ir.instances) || []).filter(function (i) { return i.component === id; }).length;
    return n ? { ok: false, reason: n + ' instance' + (n === 1 ? '' : 's') + ' use' + (n === 1 ? 's' : '') + ' this component; remove them first.' } : { ok: true, reason: '' };
  }
  function matesUsing(ir, instanceId) {
    return ((ir && ir.mates) || []).filter(function (m) { return (m.a && m.a.instance === instanceId) || (m.b && m.b.instance === instanceId); }).map(function (m) { return m.id; });
  }
  /* Findings keyed by the entity they name; the rest are general. */
  function groupFindings(findings) {
    var by = {}, general = [];
    (findings || []).forEach(function (f) {
      var e = f && f.entity;
      if (e) (by[e] = by[e] || []).push(f); else general.push(f);
    });
    return { byEntity: by, general: general };
  }
  function findingTone(sev) { return sev === 'error' ? 'err' : sev === 'warning' || sev === 'warn' ? 'warn' : 'steel'; }

  /* ───────── interference ───────── */
  function pairKey(a, b) { return [a, b].sort().join('|'); }
  /* Rows from analyze (interference_reference / interference_unintended) or a snapshot (interference.reference / .unintended). */
  function interferenceRows(ref, unintended) {
    if (!Array.isArray(ref)) return null;
    var bad = {}; (unintended || []).forEach(function (r) { bad[pairKey(r.a, r.b)] = true; });
    return ref.map(function (r) {
      var overlap = typeof r.volume_mm3 === 'number' && r.volume_mm3 > 0, unint = !!bad[pairKey(r.a, r.b)];
      var label = unint ? 'Unintended overlap' : overlap ? (r.status === 'press_fit' ? 'Documented press fit' : 'Documented overlap') : 'Contact only';
      return { a: r.a, b: r.b, volume_mm3: typeof r.volume_mm3 === 'number' ? r.volume_mm3 : null, status: r.status || '', note: r.note || '', unintended: unint, label: label, tone: unint ? 'err' : overlap ? 'warn' : 'steel' };
    });
  }
  function nativeInterferenceText(native) {
    if (!native) return 'Not run: no native result for this revision.';
    var n = typeof native.count === 'number' ? native.count : (native.pairs || []).length;
    return n ? plural(n, 'interfering pair', 'interfering pairs') + ' found in SolidWorks' + (native.method ? ' (' + native.method + ')' : '') : 'No interference found in SolidWorks' + (native.method ? ' (' + native.method + ')' : '');
  }

  /* ───────── BOM ───────── */
  function massText(v) { return typeof v === 'number' && isFinite(v) ? fmtNum(v, 4) + ' kg' : 'unknown'; }
  function bomRows(bom) {
    return (bom || []).map(function (b) {
      return { item: b.item, component: b.component, name: b.name || '', config: b.config || '', kind: b.kind || b.source || '', level: b.level || 0,
        quantity: b.quantity, mass: massText(b.mass_kg), total: massText(b.total_mass_kg), partNumber: b.part_number || '', material: b.material || '' };
    });
  }
  function csvCell(v) { var s = String(v === null || v === undefined ? '' : v); return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; }
  /* Client-side BOM CSV, used only before a run has produced the server's bom_csv artifact. */
  function bomCsv(bom) {
    var head = ['item', 'component', 'name', 'config', 'kind', 'quantity', 'material', 'part_number', 'mass_kg', 'total_mass_kg'];
    var lines = [head.join(',')];
    (bom || []).forEach(function (b) {
      lines.push([b.item, b.component, b.name, b.config, b.kind || b.source, b.quantity, b.material, b.part_number,
        typeof b.mass_kg === 'number' ? b.mass_kg : '', typeof b.total_mass_kg === 'number' ? b.total_mass_kg : ''].map(csvCell).join(','));
    });
    return lines.join('\r\n') + '\r\n';
  }

  /* ───────── checks ───────── */
  var CHECK_WORD = { pass: 'Pass', fail: 'Fail', unknown: 'Unknown', not_applicable: 'Not applicable' };
  function checkWord(s) { return CHECK_WORD[s] || 'Unknown'; }
  function checkTone(s) { return s === 'pass' ? 'ok' : s === 'fail' ? 'err' : s === 'unknown' ? 'warn' : 'steel'; }
  var SEV_RANK = { critical: 0, high: 1, major: 1, medium: 2, minor: 3, low: 3, info: 4 };
  function sortChecks(checks) {
    var rank = { fail: 0, unknown: 1, pass: 2, not_applicable: 3 };
    return (checks || []).slice().sort(function (a, b) {
      var d = (rank[a.status] === undefined ? 1 : rank[a.status]) - (rank[b.status] === undefined ? 1 : rank[b.status]);
      if (d) return d;
      return (SEV_RANK[a.severity] === undefined ? 5 : SEV_RANK[a.severity]) - (SEV_RANK[b.severity] === undefined ? 5 : SEV_RANK[b.severity]);
    });
  }
  function checkCounts(checks) {
    var c = { pass: 0, fail: 0, unknown: 0, not_applicable: 0 };
    (checks || []).forEach(function (k) { if (c[k.status] === undefined) c.unknown++; else c[k.status]++; });
    return c;
  }

  /* ───────── run bar ───────── */
  function workerOptions(cap) {
    var sw = !!(cap && cap.solidworks), reason = cap && cap.solidworks_reason ? cap.solidworks_reason : 'SolidWorks is not available on this machine.';
    return [
      { value: 'auto', label: 'Auto (SolidWorks when available)', disabled: false, reason: '' },
      { value: 'mock', label: 'Mock (reference preview, not a SolidWorks model)', disabled: !(cap && cap.mock), reason: cap && cap.mock ? '' : 'The mock worker is not offered by this server.' },
      { value: 'solidworks', label: sw ? 'SolidWorks (real CAD)' : 'SolidWorks (unavailable: ' + reason + ')', disabled: !sw, reason: sw ? '' : reason }
    ];
  }
  /* Why Run is disabled, or ''. */
  function runReason(o) {
    o = o || {};
    if (o.offline) return 'The server is unreachable.';
    if (o.assemblyOff) return 'Assembly routes are off (MCAGENT_ASSEMBLY=0).';
    if (!o.cap) return 'Checking the server…';
    if (o.active) return '';
    if (o.busy) return 'Starting the run…';
    if (!o.instanceCount) return 'Add at least one instance first.';
    if (o.blocking) return 'Fix the blocking findings first.';
    if (o.worker === 'solidworks' && !o.cap.solidworks) return o.cap.solidworks_reason || 'SolidWorks is not available on this machine.';
    return '';
  }

  /* ───────── snapshot ───────── */
  function artifactOf(snap, kind) { return ((snap && snap.artifacts) || []).filter(function (a) { return a.kind === kind; })[0] || null; }
  function finalStl(snap) { return ((snap && snap.artifacts) || []).filter(function (a) { return a.kind === 'stl' && a.final; })[0] || null; }
  /* What the 3D panel may show. A final STL only when the server marked one final; a preview is never presented as final. */
  function modelSource(snap) {
    if (!snap) return { kind: 'none', reason: 'No run yet. Run the assembly to get a model.' };
    var fin = finalStl(snap);
    if (fin) return { kind: 'final', label: 'Final STL (verified)', preview: false };
    var pv = artifactOf(snap, 'preview_model');
    if (pv) return { kind: 'preview', label: 'Preview (mock): not a SolidWorks model', preview: true };
    if (isActive(snap.state)) return { kind: 'none', reason: 'The model appears when the run publishes it.' };
    return { kind: 'none', reason: 'This revision published no model.' };
  }
  var ARTIFACT_ROWS = [
    ['native', 'SolidWorks assembly (SLDASM)', 'Published only when the SLDASM reopened.'],
    ['native_package', 'Package (SLDASM + components + BOM + report)', 'Published with the native assembly.'],
    ['bom_csv', 'BOM (CSV)', 'Published when the run completes.'],
    ['bom_json', 'BOM (JSON)', 'Published when the run completes.'],
    ['validation_report', 'Validation report', 'Published when verification ran.'],
    ['analysis', 'Analysis (JSON)', 'Published after the analyze stage.'],
    ['recording', 'SolidWorks recording (MP4)', 'Recorded only when "Record SolidWorks window" was on for a SolidWorks run.'],
    ['drawing_pdf', 'Assembly drawing (PDF)', 'Published when an assembly drawing was exported (optional).'],
    ['drawing', 'Assembly drawing (SLDDRW)', 'Published when an assembly drawing was exported (optional).'],
    ['ir', 'Assembly plan (JSON)', 'Published at import.'],
    ['log', 'Run log', 'Published when the run ends.']
  ];
  function artifactRows(snap) {
    return ARTIFACT_ROWS.map(function (r) {
      var a = artifactOf(snap, r[0]);
      return { kind: r[0], label: r[1], artifact: a, url: a && a.url ? a.url : null, reason: a ? '' : (snap && isActive(snap.state) ? 'Not published yet.' : 'Not available for this revision. ' + r[2]) };
    });
  }
  function selectionParams(sel) {
    var p = {};
    if (sel && sel.id) { p.run = sel.id; if (sel.rev) p.rev = String(sel.rev); }
    return p;
  }
  function parseSelection(params, remembered) {
    params = params || {};
    var id = params.run || (remembered && remembered.id) || '', rev = params.run ? parseInt(params.rev, 10) : (remembered && remembered.rev);
    return { id: String(id || ''), rev: isFinite(rev) && rev >= 1 ? rev : null };
  }
  /* 'instances[pin].pose.position' -> {kind:'instance', id:'pin', field:'pose.position'} */
  function focusTarget(path) {
    var m = /^(instances|mates|components)\[([^\]]+)\](?:\.(.+))?$/.exec(String(path || ''));
    if (!m) return null;
    return { kind: m[1] === 'instances' ? 'instance' : m[1] === 'mates' ? 'mate' : 'component', id: m[2], field: m[3] || '' };
  }

  /* ───────── corrections ───────── */
  function positionPatch(instanceId, xyz, rationale) { return { path: 'instances[' + instanceId + '].pose.position', new: xyz, rationale: String(rationale || '').trim() }; }
  function matePatch(mateId, field, value, rationale) {
    var path = 'mates[' + mateId + '].' + (field === 'angle_deg' ? 'angle_rad' : field);
    return { path: path, new: field === 'angle_deg' ? degToRad(value) : value, rationale: String(rationale || '').trim() };
  }
  /* A small form: {kind:'position', id, x, y, z} | {kind:'offset', id, value} | {kind:'angle', id, value (deg)} + rationale. */
  function buildCorrection(f) {
    var errors = [], patch = null, why = String((f && f.rationale) || '').trim();
    if (!f || !f.id) errors.push('Choose what to correct.');
    if (!why) errors.push('Give a reason for the correction.');
    if (f && f.kind === 'position') {
      var xyz = [parseNum(f.x), parseNum(f.y), parseNum(f.z)];
      if (xyz.some(function (v) { return v === null; })) errors.push('Position needs three numbers (mm).');
      else patch = positionPatch(f.id, xyz, why);
    } else if (f && (f.kind === 'offset' || f.kind === 'angle')) {
      var v = parseNum(f.value);
      if (v === null) errors.push(f.kind === 'offset' ? 'Offset needs a number (mm).' : 'Angle needs a number (degrees).');
      else patch = matePatch(f.id, f.kind === 'offset' ? 'offset_mm' : 'angle_deg', v, why);
    } else if (f && f.id) errors.push('Unknown correction type.');
    return { patch: errors.length ? null : patch, errors: errors };
  }
  /* 409 carries latest_revision; 422 carries a detail. */
  function correctionError(e) {
    if (e && e.status === 409) {
      var latest = e.body && e.body.detail && typeof e.body.detail === 'object' ? e.body.detail.latest_revision : (e.body && e.body.latest_revision);
      return { kind: 'stale', latest: typeof latest === 'number' ? latest : null, text: 'This revision is stale: a newer revision exists' + (typeof latest === 'number' ? ' (revision ' + latest + ')' : '') + '. Load the latest revision and apply the correction there.' };
    }
    if (e && e.status === 422) return { kind: 'invalid', latest: null, text: 'The correction was rejected as invalid: ' + stripSecrets(e.detail || 'see the server message') };
    return { kind: 'error', latest: null, text: stripSecrets((e && (e.detail || e.message)) || 'The correction could not be submitted.') };
  }

  return {
    MODES: MODES, AXES: AXES, PRESET_DEGS: PRESET_DEGS,
    normalizeMode: normalizeMode, parseRoute: parseRoute, assemblyHref: assemblyHref, legacyRedirect: legacyRedirect,
    STATES: STATES, stateInfo: stateInfo, isActive: isActive, isDone: isDone, canRetry: canRetry, stageWord: stageWord, trackerState: trackerState,
    stagesOf: stagesOf, currentStage: currentStage, displayPercent: displayPercent, costText: costText, fmtClock: fmtClock, stripSecrets: stripSecrets, addEvent: addEvent,
    instanceStatus: instanceStatus, mateStatus: mateStatus, nativeMateStatus: nativeMateStatus, solveFromSnapshot: solveFromSnapshot, intendedCount: intendedCount, dofBadge: dofBadge,
    rotationMatrix: rotationMatrix, det3: det3, isProperRotation: isProperRotation, presetOf: presetOf, presetLabel: presetLabel, ident: ident,
    parseNum: parseNum, fmtNum: fmtNum, validId: validId, nextId: nextId, degToRad: degToRad, radToDeg: radToDeg,
    componentById: componentById, instanceCounts: instanceCounts, newInstance: newInstance, newMate: newMate, componentFromLibrary: componentFromLibrary,
    mateFields: mateFields, mateIncomplete: mateIncomplete, analyzablePlan: analyzablePlan, referencesOf: referencesOf, validateMate: validateMate, validateInstance: validateInstance, canRemoveComponent: canRemoveComponent, matesUsing: matesUsing,
    groupFindings: groupFindings, findingTone: findingTone, interferenceRows: interferenceRows, nativeInterferenceText: nativeInterferenceText,
    massText: massText, bomRows: bomRows, bomCsv: bomCsv, csvCell: csvCell, checkWord: checkWord, checkTone: checkTone, sortChecks: sortChecks, checkCounts: checkCounts,
    workerOptions: workerOptions, runReason: runReason, artifactOf: artifactOf, finalStl: finalStl, modelSource: modelSource, artifactRows: artifactRows,
    selectionParams: selectionParams, parseSelection: parseSelection, focusTarget: focusTarget,
    positionPatch: positionPatch, matePatch: matePatch, buildCorrection: buildCorrection, correctionError: correctionError
  };
});
