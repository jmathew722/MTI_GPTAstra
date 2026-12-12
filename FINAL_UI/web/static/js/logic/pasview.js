/* McA.pasview: pure presentation + validation rules for the Parts -> Assembly page. No DOM, no network.
   BOM parsing and validation (4-35 occurrences, <=25 preferred, BOM files vs uploaded files), transforms.json matrix validation
   (row-major 4x4, finite, right-handed rigid), matrix interpolation, job state -> chip, artifact grouping, rough estimates. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(root);
  else (root.McA = root.McA || {}).pasview = factory(root);
})(typeof self !== 'undefined' ? self : (typeof globalThis !== 'undefined' ? globalThis : this), function () {
  'use strict';

  var MIN_OCC = 4, MAX_OCC = 35, PREF_OCC = 25;
  var BOM_COLUMNS = ['id', 'file', 'description', 'quantity'];
  var PART_EXT = ['.step', '.stp', '.sldprt'];

  /* ───────── CSV / BOM ───────── */
  function parseCsv(text) {
    var rows = [], row = [], cur = '', q = false, i = 0, s = String(text == null ? '' : text).replace(/^﻿/, '');
    for (; i < s.length; i++) {
      var c = s[i];
      if (q) {
        if (c === '"') { if (s[i + 1] === '"') { cur += '"'; i++; } else q = false; } else cur += c;
      } else if (c === '"') q = true;
      else if (c === ',') { row.push(cur); cur = ''; }
      else if (c === '\n' || c === '\r') { if (c === '\r' && s[i + 1] === '\n') i++; row.push(cur); cur = ''; if (row.some(function (x) { return x.trim() !== ''; })) rows.push(row); row = []; }
      else cur += c;
    }
    row.push(cur);
    if (row.some(function (x) { return x.trim() !== ''; })) rows.push(row);
    return rows;
  }
  /* -> {rows:[{id,file,description,quantity,line}], errors:[text], columns:[...]} ; quantity is a positive integer or null (with an error). */
  function parseBom(text) {
    var out = { rows: [], errors: [], columns: [] };
    var grid = parseCsv(text);
    if (!grid.length) { out.errors.push('The BOM is empty.'); return out; }
    var head = grid[0].map(function (x) { return x.trim().toLowerCase(); });
    out.columns = head;
    var idx = {};
    BOM_COLUMNS.forEach(function (c) { idx[c] = head.indexOf(c); });
    var missing = BOM_COLUMNS.filter(function (c) { return idx[c] < 0; });
    if (missing.length) { out.errors.push('Missing BOM column' + (missing.length > 1 ? 's' : '') + ': ' + missing.join(', ') + '. Expected: ' + BOM_COLUMNS.join(', ') + '.'); return out; }
    var seen = {};
    for (var r = 1; r < grid.length; r++) {
      var g = grid[r], line = r + 1;
      var id = (g[idx.id] || '').trim(), file = (g[idx.file] || '').trim(), qraw = (g[idx.quantity] || '').trim();
      var qty = /^\d+$/.test(qraw) ? parseInt(qraw, 10) : null;
      if (!id) out.errors.push('Line ' + line + ': empty id.');
      else if (seen[id.toLowerCase()]) out.errors.push('Line ' + line + ': duplicate id ' + id + '.');
      seen[id.toLowerCase()] = true;
      if (!file) out.errors.push('Line ' + line + ': empty file.');
      if (qty === null || qty < 1) { out.errors.push('Line ' + line + ': quantity must be a whole number of at least 1 (got "' + qraw + '").'); qty = null; }
      out.rows.push({ id: id, file: file, description: (g[idx.description] || '').trim(), quantity: qty, line: line });
    }
    if (!out.rows.length) out.errors.push('The BOM has a header but no rows.');
    return out;
  }
  function baseName(n) { return String(n || '').split(/[\\/]/).pop(); }
  function extOf(n) { var b = baseName(n), i = b.lastIndexOf('.'); return i < 0 ? '' : b.slice(i).toLowerCase(); }
  /* Occurrence rule: total quantity 4..35 (hard), <=25 preferred. Level 3/4 hints come from the drawing kind. */
  function occurrenceRule(total) {
    if (total < MIN_OCC) return { status: 'out_of_range', text: 'Total quantity ' + total + ' is below the minimum of ' + MIN_OCC + '.' };
    if (total > MAX_OCC) return { status: 'out_of_range', text: 'Total quantity ' + total + ' is above the maximum of ' + MAX_OCC + '.' };
    if (total > PREF_OCC) return { status: 'above_preferred', text: 'Total quantity ' + total + ' is allowed (4 to ' + MAX_OCC + ') but above the preferred ' + PREF_OCC + '.' };
    return { status: 'ok', text: 'Total quantity ' + total + ' is within the 4 to ' + MAX_OCC + ' range (preferred up to ' + PREF_OCC + ').' };
  }
  /* bom = parseBom result, uploaded = array of file names (or File objects with .name). */
  function validateBom(bom, uploaded, level) {
    var names = (uploaded || []).map(function (f) { return baseName(typeof f === 'string' ? f : f && f.name); });
    var lower = {}; names.forEach(function (n) { lower[n.toLowerCase()] = n; });
    var total = 0, unknownQty = 0;
    (bom.rows || []).forEach(function (r) { if (r.quantity === null) unknownQty++; else total += r.quantity; });
    var rule = occurrenceRule(total);
    var bomFiles = {}; (bom.rows || []).forEach(function (r) { if (r.file) bomFiles[baseName(r.file).toLowerCase()] = true; });
    var missing = [], extra = [];
    (bom.rows || []).forEach(function (r) { if (r.file && !lower[baseName(r.file).toLowerCase()]) missing.push(baseName(r.file)); });
    names.forEach(function (n) { if (!bomFiles[n.toLowerCase()]) extra.push(n); });
    var warnings = [], blockers = [];
    if (bom.errors && bom.errors.length) blockers = blockers.concat(bom.errors);
    if (unknownQty) blockers.push(unknownQty + ' BOM row' + (unknownQty > 1 ? 's have' : ' has') + ' no valid quantity.');
    if (rule.status === 'out_of_range' && !unknownQty && (bom.rows || []).length) blockers.push(rule.text);
    if (rule.status === 'above_preferred') warnings.push(rule.text);
    if (missing.length) blockers.push('The BOM lists file' + (missing.length > 1 ? 's' : '') + ' that were not uploaded: ' + missing.join(', ') + '.');
    if (extra.length) warnings.push('Uploaded part file' + (extra.length > 1 ? 's' : '') + ' not in the BOM (ignored by the BOM mapping): ' + extra.join(', ') + '.');
    var levelHint = level === 4 ? 'Level 4 needs a dimensioned, assembled drawing plus the BOM.' : 'Level 3 needs an exploded drawing plus the BOM.';
    return { total: total, rule: rule, missing: missing, extra: extra, warnings: warnings, blockers: blockers, levelHint: levelHint, ok: blockers.length === 0 };
  }
  function classifyFiles(files) {
    return (files || []).map(function (f) {
      var name = baseName(f.name), ext = extOf(name), st = 'ok', note = '';
      if (PART_EXT.indexOf(ext) < 0) { st = 'ignored'; note = 'Not a part file (.step, .stp, .sldprt); it will not be uploaded.'; }
      else if (!/^[A-Za-z0-9][A-Za-z0-9._ \-()+]{0,127}$/.test(name)) { st = 'rejected'; note = 'Unsupported characters in the file name.'; }
      else if (f.size === 0) { st = 'rejected'; note = 'Empty file.'; }
      else if (f.size > 200 * 1024 * 1024) { st = 'rejected'; note = 'Larger than 200 MB.'; }
      return { name: name, size: f.size, ext: ext, status: st, note: note };
    });
  }
  function dedupe(list) {
    var seen = {}, dups = [];
    var kept = (list || []).filter(function (f) { var k = baseName(f.name).toLowerCase(); if (seen[k]) { dups.push(baseName(f.name)); return false; } seen[k] = true; return true; });
    return { kept: kept, duplicates: dups };
  }
  function fmtBytes(n) {
    if (typeof n !== 'number' || !isFinite(n)) return '';
    if (n < 1024) return n + ' B';
    if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
    return (n / 1048576).toFixed(1) + ' MB';
  }

  /* ───────── transforms.json ───────── */
  /* A matrix is a row-major list of 16 finite numbers, bottom row 0 0 0 1, rotation block orthonormal with det +1 (right-handed, no mirror, no scale). */
  function validateMatrix(m, tol) {
    tol = tol || 1e-3;
    if (!Array.isArray(m) || m.length !== 16) return { ok: false, error: 'matrix must be a list of 16 numbers' };
    for (var i = 0; i < 16; i++) if (typeof m[i] !== 'number' || !isFinite(m[i])) return { ok: false, error: 'matrix has a non-finite entry at ' + i };
    if (Math.abs(m[12]) > tol || Math.abs(m[13]) > tol || Math.abs(m[14]) > tol || Math.abs(m[15] - 1) > tol) return { ok: false, error: 'bottom row must be 0 0 0 1' };
    var R = [[m[0], m[1], m[2]], [m[4], m[5], m[6]], [m[8], m[9], m[10]]];
    for (var a = 0; a < 3; a++) for (var b = a; b < 3; b++) {
      var d = R[a][0] * R[b][0] + R[a][1] * R[b][1] + R[a][2] * R[b][2];
      if (Math.abs(d - (a === b ? 1 : 0)) > tol) return { ok: false, error: 'rotation block is not orthonormal (scale or shear present)' };
    }
    var det = R[0][0] * (R[1][1] * R[2][2] - R[1][2] * R[2][1]) - R[0][1] * (R[1][0] * R[2][2] - R[1][2] * R[2][0]) + R[0][2] * (R[1][0] * R[2][1] - R[1][1] * R[2][0]);
    if (det < 0) return { ok: false, error: 'rotation is a mirror (determinant ' + det.toFixed(3) + '); the viewer is right-handed only' };
    return { ok: true, error: '' };
  }
  /* -> {ok, errors:[...], occurrences:[valid ones]} ; every problem is listed, nothing is repaired. */
  /** A mesh path in transforms.json is relative to the folder that holds transforms.json (the live engine publishes Exports/transforms.json + Exports/meshes/*.stl;
   *  the preview worker publishes transforms.json + meshes/*.stl). Returns the artifact id to request. */
  function resolveMesh(transformsId, mesh) {
    var i = String(transformsId || '').lastIndexOf('/');
    return (i >= 0 ? String(transformsId).slice(0, i + 1) : '') + mesh;
  }

  /** A running job with no new event for this long is shown as stalled (a likely cause is SolidWorks waiting on a dialog). Null below the threshold. */
  var STALL_S = 180;
  function stallNote(state, stalledS) {
    if (state !== 'RUNNING' || typeof stalledS !== 'number' || stalledS < STALL_S) return '';
    var m = Math.floor(stalledS / 60);
    return 'No progress for ' + m + ' min. SolidWorks may be waiting on a dialog or busy: check its window, or cancel this job.';
  }

  function validateTransforms(doc) {
    var errors = [];
    if (!doc || typeof doc !== 'object') return { ok: false, errors: ['transforms.json is missing or not an object'], occurrences: [] };
    if (doc.units !== 'mm') errors.push('units must be "mm" (got ' + JSON.stringify(doc.units) + ')');
    if (doc.handedness !== 'right') errors.push('handedness must be "right" (got ' + JSON.stringify(doc.handedness) + ')');
    var occ = Array.isArray(doc.occurrences) ? doc.occurrences : null;
    if (!occ) return { ok: false, errors: errors.concat('occurrences is missing'), occurrences: [] };
    var ids = {}, good = [];
    occ.forEach(function (o, i) {
      var tag = 'occurrence ' + (o && o.id ? o.id : '#' + (i + 1));
      if (!o || typeof o.id !== 'string' || !o.id) { errors.push(tag + ': missing id'); return; }
      if (ids[o.id]) { errors.push(tag + ': duplicate id'); return; }
      ids[o.id] = true;
      if (o.mesh != null && (typeof o.mesh !== 'string' || /^([A-Za-z]:|\/|\\)/.test(o.mesh) || o.mesh.split(/[\\/]/).indexOf('..') >= 0)) { errors.push(tag + ': unsafe mesh path'); return; }
      var a = validateMatrix(o.assembled), e = o.exploded == null ? { ok: true } : validateMatrix(o.exploded);
      if (!a.ok) { errors.push(tag + ' assembled: ' + a.error); return; }
      if (!e.ok) { errors.push(tag + ' exploded: ' + e.error); return; }
      good.push(o);
    });
    ['bbox_assembled_mm', 'bbox_exploded_mm'].forEach(function (k) {
      if (doc[k] != null && (!Array.isArray(doc[k]) || doc[k].length !== 6 || doc[k].some(function (x) { return typeof x !== 'number' || !isFinite(x); }))) errors.push(k + ' must be 6 finite numbers');
    });
    return { ok: errors.length === 0 && good.length > 0, errors: errors, occurrences: good };
  }
  function quatFromRows(m) {                       // row-major rotation block -> [x,y,z,w]
    var t = m[0] + m[5] + m[10], x, y, z, w, s;
    if (t > 0) { s = Math.sqrt(t + 1) * 2; w = s / 4; x = (m[9] - m[6]) / s; y = (m[2] - m[8]) / s; z = (m[4] - m[1]) / s; }
    else if (m[0] > m[5] && m[0] > m[10]) { s = Math.sqrt(1 + m[0] - m[5] - m[10]) * 2; w = (m[9] - m[6]) / s; x = s / 4; y = (m[1] + m[4]) / s; z = (m[2] + m[8]) / s; }
    else if (m[5] > m[10]) { s = Math.sqrt(1 + m[5] - m[0] - m[10]) * 2; w = (m[2] - m[8]) / s; x = (m[1] + m[4]) / s; y = s / 4; z = (m[6] + m[9]) / s; }
    else { s = Math.sqrt(1 + m[10] - m[0] - m[5]) * 2; w = (m[4] - m[1]) / s; x = (m[2] + m[8]) / s; y = (m[6] + m[9]) / s; z = s / 4; }
    return [x, y, z, w];
  }
  function matFromQuat(q, p) {
    var x = q[0], y = q[1], z = q[2], w = q[3];
    return [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), p[0],
      2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), p[1],
      2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), p[2], 0, 0, 0, 1];
  }
  /* Illustrative interpolation: translation lerp + rotation slerp. t is clamped to 0..1. */
  function interpolate(a, b, t) {
    t = Math.max(0, Math.min(1, t));
    var qa = quatFromRows(a), qb = quatFromRows(b), dot = qa[0] * qb[0] + qa[1] * qb[1] + qa[2] * qb[2] + qa[3] * qb[3];
    if (dot < 0) { qb = qb.map(function (v) { return -v; }); dot = -dot; }
    var q;
    if (dot > 0.9995) q = qa.map(function (v, i) { return v + (qb[i] - v) * t; });
    else { var th = Math.acos(dot), s = Math.sin(th), wa = Math.sin((1 - t) * th) / s, wb = Math.sin(t * th) / s; q = qa.map(function (v, i) { return v * wa + qb[i] * wb; }); }
    var n = Math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]) || 1;
    q = q.map(function (v) { return v / n; });
    return matFromQuat(q, [a[3] + (b[3] - a[3]) * t, a[7] + (b[7] - a[7]) * t, a[11] + (b[11] - a[11]) * t]);
  }

  /* ───────── job state ───────── */
  var CHIPS = {
    VERIFIED: { label: 'VERIFIED', tone: 'ok' }, REVIEW_REQUIRED: { label: 'REVIEW_REQUIRED', tone: 'warn' }, FAILED: { label: 'FAILED', tone: 'err' },
    CANCELLED: { label: 'CANCELLED', tone: 'muted' }, RUNNING: { label: 'RUNNING', tone: 'gold' }, QUEUED: { label: 'QUEUED', tone: 'info' }
  };
  /* A mock run is never verified, whatever state it reports. */
  function chipFor(state, mock) {
    var c = CHIPS[state] || { label: String(state || 'NOT STARTED'), tone: 'muted' };
    if (mock && state === 'VERIFIED') return { label: 'PREVIEW', tone: 'info', title: 'Mock worker: preview only, never verified.' };
    return { label: c.label, tone: c.tone, title: '' };
  }
  function isActive(state) { return state === 'QUEUED' || state === 'RUNNING'; }
  function isTerminal(state) { return ['REVIEW_REQUIRED', 'FAILED', 'CANCELLED', 'VERIFIED'].indexOf(state) >= 0; }
  function stageTone(status) {
    return { running: 'gold', done: 'ok', skipped: 'muted', failed: 'err', blocked: 'err', cancelled: 'muted', warning: 'warn' }[status] || 'muted';
  }
  function fmtElapsed(ms) {
    if (typeof ms !== 'number' || !isFinite(ms) || ms < 0) return '--:--';
    var s = Math.floor(ms / 1000), m = Math.floor(s / 60);
    return (m < 10 ? '0' : '') + m + ':' + (s % 60 < 10 ? '0' : '') + (s % 60);
  }
  function fmtCost(v) { return typeof v === 'number' && isFinite(v) ? '$' + v.toFixed(2) : 'not measured'; }
  /* Rough estimate only; clearly labelled by the page. Never shown as a measured number. */
  function estimate(opts) {
    var n = Math.max(0, opts.occurrences || 0), mock = opts.worker === 'mock';
    if (mock) return { minutes: null, text: 'Preview worker: a few seconds, no API cost.', costText: 'No API cost (mock worker).' };
    var lo = Math.round(3 + n * 0.8), hi = Math.round(6 + n * 2) + (opts.recording ? 3 : 0);
    return { minutes: [lo, hi], text: 'Rough estimate (not measured): ' + lo + ' to ' + hi + ' min for ' + n + ' occurrences.',
      costText: 'Rough estimate (not measured). Hard cap: $' + (typeof opts.maxCost === 'number' ? opts.maxCost.toFixed(2) : '5.00') + ' per job.' };
  }

  /* ───────── exports ───────── */
  var EXPORT_SLOTS = [
    { type: 'native_assembly', label: 'Native assembly (.SLDASM)', why: 'No native assembly was published for this job.' },
    { type: 'pack_and_go', label: 'Pack and Go ZIP', why: 'No Pack and Go bundle was published for this job.' },
    { type: 'step', label: 'STEP (assembled)', why: 'No STEP export was published for this job.' },
    { type: 'stl_assembled', label: 'Combined STL', why: 'No combined STL was published for this job.' },
    { type: 'stl_exploded', label: 'Exploded STL', why: 'No exploded STL was published for this job.' },
    { type: 'recording_mp4', label: 'Recording (MP4)', why: 'No MP4 recording. Recording is optional and needs OBS Studio with WebSocket v5 on the server machine.' },
    { type: 'recording_mkv', label: 'Recording (MKV)', why: 'No MKV recording. Recording is optional and needs OBS Studio with WebSocket v5 on the server machine.' },
    { type: 'qa_report', label: 'QA report', why: 'No QA report was published for this job.' }
  ];
  /* -> [{type,label,artifact|null,enabled,why,verified,warn}] ; an unverified artifact is flagged, never hidden. */
  function exportSlots(artifacts, mock) {
    var list = (artifacts || []).filter(function (a) { return a && a.available !== false; });
    return EXPORT_SLOTS.map(function (s) {
      var a = list.filter(function (x) { return x.type === s.type; })[0] || null;
      var verified = !!(a && a.verified) && !mock;
      return { type: s.type, label: s.label, artifact: a, enabled: !!a, why: a ? '' : s.why, verified: verified,
        warn: a && !verified ? (mock ? 'Mock preview file: not verified.' : 'Not verified: do not treat this file as a checked result.') : '' };
    });
  }

  return { MIN_OCC: MIN_OCC, MAX_OCC: MAX_OCC, PREF_OCC: PREF_OCC, BOM_COLUMNS: BOM_COLUMNS, PART_EXT: PART_EXT, parseCsv: parseCsv, parseBom: parseBom, occurrenceRule: occurrenceRule,
    validateBom: validateBom, classifyFiles: classifyFiles, dedupe: dedupe, fmtBytes: fmtBytes, baseName: baseName, extOf: extOf, validateMatrix: validateMatrix,
    stallNote: stallNote, resolveMesh: resolveMesh, validateTransforms: validateTransforms, interpolate: interpolate, chipFor: chipFor, isActive: isActive, isTerminal: isTerminal, stageTone: stageTone, fmtElapsed: fmtElapsed,
    fmtCost: fmtCost, estimate: estimate, exportSlots: exportSlots, EXPORT_SLOTS: EXPORT_SLOTS };
});
