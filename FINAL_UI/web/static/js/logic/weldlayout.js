/* McA.weldlayout: presentation rules for the Weldments "Profiles and layout" panel (GET /api/weldments/profiles, POST /api/weldments/analyze;
   docs/assembly/API.md). Pure functions, no DOM. Nothing is invented: a missing density means mass is "unknown", a profile that is
   not buildable is shown as not buildable with the server's note, and every length comes from the server (units named). */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(root);
  else (root.McA = root.McA || {}).weldlayout = factory(root);
})(typeof self !== 'undefined' ? self : (typeof globalThis !== 'undefined' ? globalThis : this), function () {
  'use strict';

  function num(v, d) {
    if (typeof v !== 'number' || !isFinite(v)) return null;
    return parseFloat(v.toFixed(d === undefined ? 4 : d));
  }
  function len(v, units) { var n = num(v); return n === null ? 'unknown' : n + (units ? ' ' + units : ''); }

  /* Plan text (pasted or loaded) -> {ir} | {error}. Accepts the IR itself or a wrapper {ir: {...}}. */
  function parsePlan(text) {
    var t = String(text === null || text === undefined ? '' : text).trim();
    if (!t) return { error: 'Paste or load a weldment plan (JSON) first.' };
    var obj;
    try { obj = JSON.parse(t); } catch (e) { return { error: 'The plan is not valid JSON: ' + String(e && e.message ? e.message : e).slice(0, 140) }; }
    if (obj && typeof obj === 'object' && obj.ir && typeof obj.ir === 'object' && !obj.members) obj = obj.ir;
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return { error: 'The plan must be a JSON object.' };
    if (!Array.isArray(obj.members) || !Array.isArray(obj.instances)) return { error: 'This is not a weldment plan: it needs "members" and "instances" lists.' };
    return { ir: obj };
  }
  function planUnits(ir) { return ir && ir.units === 'mm' ? 'mm' : 'inch'; }
  /* Density input (kg/m3): optional. Empty = none (mass stays unknown). */
  function parseDensity(text) {
    var t = String(text === null || text === undefined ? '' : text).trim();
    if (t === '') return { value: null, error: '' };
    if (!/^[+]?(\d+\.?\d*|\.\d+)$/.test(t)) return { value: null, error: 'Density must be a positive number in kg/m3.' };
    var n = Number(t);
    return n > 0 && isFinite(n) ? { value: n, error: '' } : { value: null, error: 'Density must be greater than zero.' };
  }
  function massText(v) { var n = num(v, 4); return n === null ? 'unknown' : n + ' kg'; }

  /* ----- profile catalog ----- */
  function profileRows(profiles) {
    return (profiles || []).map(function (p) {
      var dims = [p.w, p.h, p.t].map(function (x) { return num(x, 4); });
      var section = dims.filter(function (x) { return x !== null; }).length ? dims.map(function (x) { return x === null ? '—' : String(x); }).join(' x ') + (p.units ? ' ' + p.units : '') : 'unknown';
      return { id: p.id, standard: p.standard || '', shape: p.shape || '', size: p.size || '', buildable: !!p.buildable, buildableText: p.buildable ? 'Yes' : 'No',
        note: p.note || '', section: section, area: p.area === null || p.area === undefined ? 'unknown' : len(p.area, (p.units || '') + '²'),
        verified: !!p.verified, verifiedText: p.verified ? 'Verified' : 'Not verified', verifiedTone: p.verified ? 'ok' : 'steel' };
    });
  }

  /* ----- analyze ----- */
  function sevTone(s) { return s === 'error' ? 'err' : s === 'warning' || s === 'warn' ? 'warn' : 'steel'; }
  function findingRows(a) {
    return ((a && a.paths && a.paths.findings) || []).map(function (f) { return { code: f.code || '', severity: f.severity || 'info', message: f.message || '', entity: f.entity || '', tone: sevTone(f.severity) }; });
  }
  /* needs_input entries may be strings or {field_path, question, ...}. */
  function needsInputRows(a) {
    var n = (a && a.needs_input) || [];
    return (Array.isArray(n) ? n : []).map(function (x) {
      if (typeof x === 'string') return { field: '', text: x };
      return { field: x.field_path || x.field || '', text: x.question || x.message || x.reason || x.field_path || 'Missing information' };
    });
  }
  function jointRows(a) {
    var p = (a && a.paths) || {};
    return (p.joints || []).map(function (j) {
      return { id: j.id, kind: j.kind || 'unspecified', a: j.a, b: j.b, angle: j.angle_deg === null || j.angle_deg === undefined ? 'unknown' : num(j.angle_deg, 2) + '°', collinear: !!j.collinear };
    });
  }
  function groupsText(a) {
    var g = (a && a.paths && a.paths.groups) || [];
    return g.map(function (grp) { return grp.join(', '); });
  }
  function freeEndText(a) {
    return ((a && a.paths && a.paths.free_ends) || []).map(function (e) { return e[0] + ' (' + e[1] + ')'; });
  }
  function treatmentText(e, units) {
    if (!e) return '';
    var t = e.treatment || 'unspecified';
    var bits = [t];
    if (typeof e.trim === 'number' && e.trim !== 0) bits.push('trim ' + len(e.trim, units));
    if (typeof e.angle_deg === 'number' && e.angle_deg !== 0) bits.push('cut angle ' + num(e.angle_deg, 2) + '°');
    return bits.join(', ');
  }
  /* One row per member: lengths plus its two ends (treatment, trim distance, cut angle, joint it trims against). */
  function trimRows(a) {
    var units = (a && a.paths && a.paths.units) || '', trim = (a && a.trim) || {};
    return Object.keys(trim).map(function (k) {
      var t = trim[k];
      return {
        instance: t.instance_id || k, member: t.member_id || '', units: units,
        centerline: len(t.centerline_length, units), finished: len(t.finished_length, units), overall: len(t.overall_length, units),
        ends: (t.ends || []).map(function (e) {
          return { end: e.end, treatment: e.treatment || 'unspecified', trim: len(e.trim, units), angle: typeof e.angle_deg === 'number' ? num(e.angle_deg, 2) + '°' : 'unknown',
            joint: e.joint || '', against: e.against || '', note: e.note || '', text: treatmentText(e, units) };
        }),
        notes: t.notes || []
      };
    });
  }
  function cutListRows(a) {
    var units = (a && a.paths && a.paths.units) || '';
    return ((a && a.cut_list) || []).map(function (r) {
      var u = r.units || units;
      return { item: r.id, description: r.description || '', profile: r.profile || '', size: r.size || '', material: r.material || 'unspecified', quantity: r.quantity,
        centerline: len(r.centerline_length, u), finished: len(r.finished_length, u), overall: len(r.overall_length, u),
        endA: treatmentText(r.end_a, u) || 'unspecified', endB: treatmentText(r.end_b, u) || 'unspecified',
        mass: massText(r.mass_total_kg), massNote: r.mass_note || '', members: (r.members || []).join(', ') };
    });
  }
  /* Summary line under the panel: counts, never a verdict the server did not give. */
  function summaryText(a) {
    if (!a) return '';
    var n = Object.keys(a.trim || {}).length, nj = ((a.paths && a.paths.joints) || []).length, nf = findingRows(a).length;
    return n + ' member' + (n === 1 ? '' : 's') + ' · ' + nj + ' joint' + (nj === 1 ? '' : 's') + ' · ' + nf + ' finding' + (nf === 1 ? '' : 's');
  }
  function csvFilename(ir) {
    var id = String((ir && ir.assembly_id) || 'weldment').replace(/[^A-Za-z0-9_.\-]/g, '_').slice(0, 40);
    return id + '_cut_list_preview.csv';
  }
  /* Unbuildable or unresolved profile: the member's profile string must match a catalog row that is buildable. */
  function profileProblems(ir, profiles) {
    var out = [];
    ((ir && ir.members) || []).forEach(function (m) {
      var p = m && m.profile;
      if (!p) { out.push({ member: m && m.id, text: 'No profile given.' }); return; }
      var std = String(p.standard || '').toLowerCase(), shape = String(p.shape || '').toLowerCase(), size = String(p.size || '').toLowerCase();
      var hit = (profiles || []).filter(function (r) { return String(r.standard).toLowerCase() === std && String(r.shape).toLowerCase() === shape && String(r.size).toLowerCase() === size; })[0];
      if (!hit) out.push({ member: m.id, text: 'Profile ' + [p.standard, p.shape, p.size].filter(Boolean).join(' / ') + ' is not in the catalog.' });
      else if (!hit.buildable) out.push({ member: m.id, text: 'Profile ' + hit.size + ' is not buildable: ' + (hit.note || 'no reason given') + '.' });
    });
    return out;
  }

  return { parsePlan: parsePlan, planUnits: planUnits, parseDensity: parseDensity, massText: massText, profileRows: profileRows, findingRows: findingRows, needsInputRows: needsInputRows,
    jointRows: jointRows, groupsText: groupsText, freeEndText: freeEndText, treatmentText: treatmentText, trimRows: trimRows, cutListRows: cutListRows, summaryText: summaryText,
    csvFilename: csvFilename, profileProblems: profileProblems };
});
