/* McA.materialview: PURE presentation rules for the material features (no DOM, no network, no prices of its own).
   The server (GET /api/parts/{s}/{p}/material, /api/materials/*) is the single source of truth. This module only turns it into
   words, an icon name and a tone, so every status has a label AND an icon (never colour alone) and UNKNOWN is never shown as ZERO. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else (root.McA = root.McA || {}).materialview = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';
  var APPEARANCE_CAPTION = 'Appearance only (swatch colour), not a finish specification';
  var UNAVAILABLE = 'unavailable';
  var NOT_EVALUATED = 'Not evaluated yet';
  var NOT_EVALUATED_DETAIL = 'The material is read from the drawing on the next run. Nothing is shown here until then.';

  /* status -> label, icon (McA.icons name), tone (a band: green amber orange red blue none), kind (badge-c class) */
  var STATUS = {
    assigned_verified: { label: 'Verified on part', icon: 'check', tone: 'green', kind: 'ok' },
    matched: { label: 'Matched from drawing', icon: 'check', tone: 'blue', kind: 'steel' },
    not_specified: { label: 'No material specified on drawing', icon: 'dash', tone: 'blue', kind: 'steel' },
    unmatched: { label: 'Not in catalog', icon: 'warn', tone: 'amber', kind: 'warn' },
    ambiguous: { label: 'Needs review', icon: 'warn', tone: 'orange', kind: 'orange' },
    override_pending: { label: 'Manual override — differs from the drawing', icon: 'warn', tone: 'amber', kind: 'warn' },
    existing_native: { label: 'Kept: already on the part', icon: 'check', tone: 'blue', kind: 'steel' },
    not_in_library: { label: 'Existing material not in library (kept)', icon: 'warn', tone: 'amber', kind: 'warn' },
    conflict: { label: 'Conflict: part vs drawing', icon: 'warn', tone: 'orange', kind: 'orange' },
    assignment_failed: { label: 'Assignment failed', icon: 'x', tone: 'red', kind: 'err' }
  };
  var UNKNOWN = { label: 'Status unknown', icon: 'info', tone: 'none', kind: '' };

  function isNum(v) { return typeof v === 'number' && isFinite(v); }

  /** Status of a composed part-material payload (GET .../material). Not evaluated is its own state, never a guess. */
  function statusInfo(m) {
    if (!m || !m.evaluated || !m.resolution) return { id: 'not_evaluated', label: NOT_EVALUATED, icon: 'dash', tone: 'none', kind: '' };
    var res = m.resolution, st = res.status, base = STATUS[st] || UNKNOWN, out = { id: st || 'unknown', label: base.label, icon: base.icon, tone: base.tone, kind: base.kind };
    if (res.selection_source === 'manual_override' && st !== 'assignment_failed') {
      var b = STATUS.override_pending;
      out.label = st === 'assigned_verified' ? 'Manual override — verified on part' : b.label; out.icon = b.icon; out.tone = st === 'assigned_verified' ? 'amber' : b.tone; out.kind = b.kind;
    }
    if (m.from_saved_extraction && (st === 'matched')) out.label = 'Matched from saved extraction';
    return out;
  }

  /** The one-line title for a part: what the material is, or why there is none. */
  function titleOf(m) {
    if (!m || !m.evaluated || !m.resolution) return NOT_EVALUATED;
    var res = m.resolution, ch = res.chosen;
    if (ch && ch.label) return ch.label;
    return res.label || statusInfo(m).label;
  }

  function fmtNum(n, digits) { return isNum(n) ? Number(n).toLocaleString('en-US', { maximumFractionDigits: digits === undefined ? 4 : digits }) : ''; }
  function density(n) { return isNum(n) ? fmtNum(n, 1) + ' kg/m³' : 'density not stated'; }
  /** Mass line of a native read-back ({mass: {mass_kg}}); unknown is "unavailable", never 0. */
  function mass(nv) {
    var m = nv && nv.mass && nv.mass.mass_kg;
    return isNum(m) && m > 0 ? fmtNum(m, 4) + ' kg' : UNAVAILABLE;
  }

  /** Compact one-line summary used in the Workspace and tables: {title, status, mass}. */
  function summary(m) {
    var s = statusInfo(m);
    return { title: titleOf(m), status: s, massText: m && m.evaluated ? mass(m.native) : '' };
  }

  /** Per-part record from /api/materials/batch -> {status, title}. */
  function compactInfo(c) {
    if (!c || !c.evaluated) return { evaluated: false, label: NOT_EVALUATED, icon: 'dash', tone: 'none', kind: '', title: NOT_EVALUATED };
    var base = STATUS[c.status] || UNKNOWN, label = base.label, icon = base.icon, tone = base.tone, kind = base.kind;
    if (c.selection_source === 'manual_override') { var b = STATUS.override_pending; label = c.status === 'assigned_verified' ? 'Manual override — verified on part' : b.label; icon = b.icon; tone = b.tone; kind = b.kind; }
    return { evaluated: true, label: label, icon: icon, tone: tone, kind: kind, title: c.material_label || c.label || label, fromSaved: !!c.from_saved_extraction,
             massText: isNum(c.mass_kg) ? fmtNum(c.mass_kg, 4) + ' kg' : UNAVAILABLE };
  }

  /** Batch line: how many parts have a material result. No prices anywhere. */
  function batchText(b) {
    if (!b || typeof b.total_parts !== 'number') return '';
    var n = b.total_parts, ev = b.evaluated_parts || 0;
    return n ? 'Materials evaluated for ' + ev + ' of ' + n + ' part' + (n === 1 ? '' : 's') + '.' : '';
  }

  /** Library control line: which catalog is used and how many records it holds. */
  function libraryLine(lib) {
    if (!lib || !lib.active) return lib && lib.error ? 'Company library not usable: ' + lib.error : 'No company library. Using the generic demo catalog.';
    var s = lib.name + ' · ' + lib.entries + ' material' + (lib.entries === 1 ? '' : 's') + (lib.classes ? ' · ' + lib.classes + ' classes' : '');
    return lib.rejected ? s + ' · ' + lib.rejected + ' rejected' : s;
  }
  /** Which catalog a run will use, for the Run All dialog. */
  function runCatalogLine(settings) {
    var lib = settings && settings.library;
    if (lib && lib.active) return 'Material library: ' + lib.name + ' (' + lib.entries + ' materials)';
    return 'Material library: generic demo catalog (not a company grade list).';
  }

  /** Is a native flag shown as Yes / No / "At build"? */
  function nativeWord(rec, source) {
    if (rec && rec.native) return 'Yes';
    return source === 'demo' ? 'At build' : 'No';
  }

  /** Decide what the 3D viewer does with the appearance sidecar response (server already compared the STL hash). */
  function appearanceDecision(a) {
    if (a && a.viewer_apply === true && /^#[0-9a-fA-F]{6}$/.test(String(a.color || '')) && isNum(a.metalness) && isNum(a.roughness)) {
      return { apply: true, color: a.color, metalness: Math.min(1, Math.max(0, a.metalness)), roughness: Math.min(1, Math.max(0, a.roughness)),
               label: a.material_label || 'Material', status: 'Verified on part', caption: APPEARANCE_CAPTION };
    }
    var why = !a ? 'No appearance data for this model.' : a.stl_matches === false ? 'The appearance data belongs to a different model file.' : a.verified !== true ? 'The material is not verified on the native part.' : 'Appearance data is incomplete.';
    return { apply: false, label: 'Preview: material not verified', status: 'Not verified', caption: why };
  }

  /** Section tone for Pipeline Results nav: {tone, word}. */
  function sectionTone(m) {
    if (!m || !m.evaluated) return { tone: 'none', word: NOT_EVALUATED.toLowerCase() };
    var s = statusInfo(m), w = { assigned_verified: 'verified', matched: 'matched', not_specified: 'not specified', unmatched: 'review', ambiguous: 'review', override_pending: 'override', assignment_failed: 'failed', existing_native: 'kept', not_in_library: 'kept', conflict: 'conflict' }[m.resolution.status] || 'present';
    if (m.stale && s.tone === 'green') return { tone: 'amber', word: 'out of date' };
    return { tone: s.tone, word: w };
  }

  /** Validation of the override form: returns '' when valid, else the reason the Apply button is disabled. */
  function overrideBlock(materialId, reason) {
    if (!materialId) return 'Choose a catalog material.';
    if (!String(reason || '').trim()) return 'Enter a reason for the override.';
    if (String(reason).length > 500) return 'The reason is limited to 500 characters.';
    return '';
  }

  /** Who/when line of an override. */
  function overrideLine(o) {
    if (!o) return '';
    var who = o.user || 'unknown', at = o.at ? String(o.at).replace('T', ' ').replace(/\+00:00$|Z$/, ' UTC') : 'time not recorded';
    return 'Set by ' + who + ' on ' + at;
  }

  return { APPEARANCE_CAPTION: APPEARANCE_CAPTION, UNAVAILABLE: UNAVAILABLE, NOT_EVALUATED: NOT_EVALUATED, NOT_EVALUATED_DETAIL: NOT_EVALUATED_DETAIL,
           STATUS: STATUS, statusInfo: statusInfo, titleOf: titleOf, density: density, mass: mass, summary: summary,
           compactInfo: compactInfo, batchText: batchText, libraryLine: libraryLine, runCatalogLine: runCatalogLine, nativeWord: nativeWord,
           appearanceDecision: appearanceDecision, sectionTone: sectionTone, overrideBlock: overrideBlock, overrideLine: overrideLine };
});
