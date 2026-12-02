'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { logic } = require('./_helpers');
const M = logic('materialview.js');

const part = (status, extra) => Object.assign({ evaluated: true, resolution: { status, label: 'Lbl', chosen: { label: 'Generic carbon steel' }, selection_source: 'drawing' } }, extra || {});

test('every status has a label, an icon and a tone (never colour alone)', () => {
  for (const s of Object.keys(M.STATUS)) {
    const i = M.statusInfo(part(s));
    assert.ok(i.label && i.icon && i.tone, s);
  }
  assert.equal(M.statusInfo(part('not_specified')).label, 'No material specified on drawing');
  assert.equal(M.statusInfo(part('assigned_verified')).tone, 'green');
  assert.equal(M.statusInfo(part('assignment_failed')).tone, 'red');
  assert.equal(M.statusInfo(part('mystery')).label, 'Status unknown');
});

test('not evaluated is its own state', () => {
  for (const m of [null, {}, { evaluated: false }, { evaluated: true, resolution: null }]) {
    const i = M.statusInfo(m);
    assert.equal(i.id, 'not_evaluated'); assert.equal(i.label, 'Not evaluated yet'); assert.equal(M.titleOf(m), 'Not evaluated yet');
  }
  assert.equal(M.sectionTone({ evaluated: false }).tone, 'none');
});

test('a manual override is always labelled as differing from the drawing', () => {
  const m = part('override_pending', { resolution: { status: 'override_pending', selection_source: 'manual_override', chosen: { label: 'Copper' } } });
  assert.match(M.statusInfo(m).label, /Manual override/); assert.match(M.statusInfo(m).label, /differs from the drawing/);
  const v = part('assigned_verified', { resolution: { status: 'assigned_verified', selection_source: 'manual_override', chosen: { label: 'Copper' } } });
  assert.match(M.statusInfo(v).label, /Manual override/); assert.equal(M.statusInfo(v).tone, 'amber');
});

test('saved-extraction results are labelled as such', () => {
  assert.equal(M.statusInfo(part('matched', { from_saved_extraction: true })).label, 'Matched from saved extraction');
});

test('mass: unknown is unavailable, never zero; no cost or price API remains', () => {
  assert.equal(M.mass(null), 'unavailable');
  assert.equal(M.mass({ mass: { mass_kg: 0 } }), 'unavailable');
  assert.equal(M.mass({ mass: { mass_kg: 0.785 } }), '0.785 kg');
  for (const k of ['costInfo', 'price', 'ILLUSTRATIVE', 'CAVEAT']) assert.equal(M[k], undefined, k + ' was removed with material pricing');
});

test('density never invents a value', () => {
  assert.equal(M.density(7850), '7,850 kg/m³'); assert.equal(M.density(null), 'density not stated');
});

test('batch text names how many parts were evaluated and never mentions money', () => {
  const t = (o) => M.batchText(o);
  assert.equal(t({ total_parts: 3, evaluated_parts: 1 }), 'Materials evaluated for 1 of 3 parts.');
  assert.equal(t({ total_parts: 1, evaluated_parts: 0 }), 'Materials evaluated for 0 of 1 part.');
  assert.equal(t(null), ''); assert.equal(t({ total_parts: 0, evaluated_parts: 0 }), '');
  assert.ok(!/cost|price|USD/i.test(t({ total_parts: 3, evaluated_parts: 1, totals: { USD: { value: 2 } }, priced_parts: 1 })));
});

test('compact record for tables', () => {
  assert.equal(M.compactInfo({ evaluated: false }).evaluated, false);
  const c = M.compactInfo({ evaluated: true, status: 'assigned_verified', material_label: 'Steel', mass_kg: 1.25, cost: { available: true, display: '1.50 USD' } });
  assert.equal(c.title, 'Steel'); assert.equal(c.icon, 'check'); assert.equal(c.massText, '1.25 kg');
  assert.equal(c.costText, undefined); assert.equal(c.illustrative, undefined);          // a stale server payload cannot bring prices back
  assert.equal(M.compactInfo({ evaluated: true, status: 'unmatched' }).massText, 'unavailable');
  assert.match(M.compactInfo({ evaluated: true, status: 'conflict' }).label, /Conflict/);
});

test('library and run-catalog lines', () => {
  assert.equal(M.libraryLine({ active: false }), 'No company library. Using the generic demo catalog.');
  assert.equal(M.libraryLine({ active: true, name: 'Acme', entries: 12, rejected: 1 }), 'Acme · 12 materials · 1 rejected');
  assert.equal(M.libraryLine({ active: true, name: 'A', entries: 1, rejected: 0 }), 'A · 1 material');
  assert.match(M.libraryLine({ active: false, error: 'boom' }), /not usable: boom/);
  assert.match(M.runCatalogLine({ library: { active: false } }), /demo catalog/);
  assert.equal(M.runCatalogLine({ library: { active: true, name: 'Acme', entries: 4 } }), 'Material library: Acme (4 materials)');
  assert.equal(M.nativeWord({ native: true }), 'Yes'); assert.equal(M.nativeWord({ native: false }, 'demo'), 'At build'); assert.equal(M.nativeWord({}, 'company'), 'No');
});

test('viewer appearance: applied only when the server says it matches and is verified', () => {
  const ok = { viewer_apply: true, color: '#A5ABB4', metalness: 0.8, roughness: 0.35, material_label: 'Steel' };
  const d = M.appearanceDecision(ok);
  assert.equal(d.apply, true); assert.equal(d.caption, 'Appearance only (swatch colour), not a finish specification');
  const no = Object.assign({}, ok, { viewer_apply: false, stl_matches: false });
  assert.equal(M.appearanceDecision(no).apply, false);
  assert.match(M.appearanceDecision(no).caption, /different model/);
  assert.equal(M.appearanceDecision(Object.assign({}, ok, { viewer_apply: false, stl_matches: true, verified: false })).label, 'Preview: material not verified');
  assert.equal(M.appearanceDecision(null).apply, false);
  assert.equal(M.appearanceDecision(Object.assign({}, ok, { color: 'url(javascript:1)' })).apply, false);
  assert.equal(M.appearanceDecision(Object.assign({}, ok, { metalness: 5 })).metalness, 1);
});

test('section tone: stale verified is amber, not green', () => {
  assert.deepEqual(M.sectionTone(part('assigned_verified')), { tone: 'green', word: 'verified' });
  assert.deepEqual(M.sectionTone(part('assigned_verified', { stale: true })), { tone: 'amber', word: 'out of date' });
  assert.equal(M.sectionTone(part('ambiguous')).tone, 'orange');
});

test('override form rules and who/when line', () => {
  assert.equal(M.overrideBlock('', 'x'), 'Choose a catalog material.');
  assert.equal(M.overrideBlock('demo-steel', '   '), 'Enter a reason for the override.');
  assert.equal(M.overrideBlock('demo-steel', 'x'.repeat(501)), 'The reason is limited to 500 characters.');
  assert.equal(M.overrideBlock('demo-steel', 'ok'), '');
  assert.equal(M.overrideLine({ user: 'Joe', at: '2026-11-25T10:00:00+00:00' }), 'Set by Joe on 2026-11-25 10:00:00 UTC');
  assert.equal(M.overrideLine(null), '');
});
