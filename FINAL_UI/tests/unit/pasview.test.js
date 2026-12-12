'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const H = require('./_helpers');
const V = H.logic('pasview.js');

const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
const csv = (n, extra) => 'id,file,description,quantity\n' + Array.from({ length: n }, (_, i) => `P${i + 1},P${i + 1}.step,Part ${i + 1},1`).join('\n') + (extra || '');

test('parseBom: columns, quoted commas, BOM marker, CRLF', () => {
  const b = V.parseBom('\uFEFFid,file,description,quantity\r\nP1,P1.step,"Bolt, M6",4\r\nP2,P2.step,Nut,2\r\n');
  assert.deepEqual(b.errors, []);
  assert.equal(b.rows.length, 2);
  assert.equal(b.rows[0].description, 'Bolt, M6');
  assert.equal(b.rows[0].quantity, 4);
});
test('parseBom: missing columns, bad quantity, duplicate id, empty file', () => {
  assert.match(V.parseBom('id,file\nP1,a.step').errors[0], /Missing BOM column.*description, quantity/);
  const b = V.parseBom('id,file,description,quantity\nP1,a.step,x,0\nP1,b.step,y,abc\n');
  assert.ok(b.errors.some((e) => /quantity must be a whole number/.test(e)));
  assert.ok(b.errors.some((e) => /duplicate id/.test(e)));
  assert.equal(b.rows[0].quantity, null);
  assert.match(V.parseBom('').errors[0], /empty/);
});
test('occurrence rule: 4..35 hard, <=25 preferred', () => {
  assert.equal(V.occurrenceRule(3).status, 'out_of_range');
  assert.equal(V.occurrenceRule(4).status, 'ok');
  assert.equal(V.occurrenceRule(25).status, 'ok');
  assert.equal(V.occurrenceRule(26).status, 'above_preferred');
  assert.equal(V.occurrenceRule(35).status, 'above_preferred');
  assert.equal(V.occurrenceRule(36).status, 'out_of_range');
});
test('validateBom: sum of quantities, not rows; blockers vs warnings', () => {
  const files = Array.from({ length: 3 }, (_, i) => `P${i + 1}.step`);
  const bom = V.parseBom('id,file,description,quantity\nP1,P1.step,a,10\nP2,P2.step,b,10\nP3,P3.step,c,10\n');
  const v = V.validateBom(bom, files, 3);
  assert.equal(v.total, 30);
  assert.equal(v.rule.status, 'above_preferred');
  assert.equal(v.ok, true);
  assert.equal(v.warnings.length, 1);
  const few = V.validateBom(V.parseBom(csv(3)), ['P1.step', 'P2.step', 'P3.step'], 3);
  assert.equal(few.ok, false);
  assert.ok(few.blockers.some((b) => /below the minimum of 4/.test(b)));
  const many = V.validateBom(V.parseBom(csv(36)), Array.from({ length: 36 }, (_, i) => `P${i + 1}.step`), 4);
  assert.equal(many.ok, false);
  assert.match(many.levelHint, /Level 4/);
});
test('validateBom: BOM files vs uploaded files mismatches (case-insensitive, folder prefixes ignored)', () => {
  const bom = V.parseBom(csv(4));
  const ok = V.validateBom(bom, ['p1.STEP', 'folder/P2.step', 'P3.step', 'P4.step'], 3);
  assert.equal(ok.ok, true);
  assert.deepEqual(ok.extra, []);
  const bad = V.validateBom(bom, ['P1.step', 'P2.step', 'P3.step', 'Spare.step'], 3);
  assert.deepEqual(bad.missing, ['P4.step']);
  assert.deepEqual(bad.extra, ['Spare.step']);
  assert.equal(bad.ok, false);
  assert.ok(bad.warnings.some((w) => /not in the BOM/.test(w)));
});
test('validateBom: a BOM with unparseable quantities is blocked', () => {
  const v = V.validateBom(V.parseBom('id,file,description,quantity\nP1,P1.step,a,x\n'), ['P1.step'], 3);
  assert.equal(v.ok, false);
});
test('classifyFiles / dedupe: extension, unsafe names, empty, duplicates', () => {
  const c = V.classifyFiles([{ name: 'a.step', size: 10 }, { name: 'b.txt', size: 5 }, { name: 'c.SLDPRT', size: 1 }, { name: '..bad.step', size: 1 }, { name: 'e.step', size: 0 }]);
  assert.deepEqual(c.map((x) => x.status), ['ok', 'ignored', 'ok', 'rejected', 'rejected']);
  const d = V.dedupe([{ name: 'A.step' }, { name: 'a.step' }, { name: 'b.step' }]);
  assert.equal(d.kept.length, 2);
  assert.deepEqual(d.duplicates, ['a.step']);
});
test('validateMatrix: accepts rigid right-handed, rejects length, NaN, bottom row, scale, mirror', () => {
  assert.equal(V.validateMatrix(I).ok, true);
  assert.equal(V.validateMatrix([0, -1, 0, 5, 1, 0, 0, 6, 0, 0, 1, 7, 0, 0, 0, 1]).ok, true);       // 90 degrees about z + translation
  assert.match(V.validateMatrix(I.slice(0, 15)).error, /16/);
  assert.match(V.validateMatrix(I.map((v, i) => (i === 3 ? NaN : v))).error, /non-finite/);
  assert.match(V.validateMatrix(I.map((v, i) => (i === 15 ? 2 : v))).error, /bottom row/);
  assert.match(V.validateMatrix(I.map((v, i) => (i === 0 ? 2 : v))).error, /orthonormal/);
  assert.match(V.validateMatrix([-1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]).error, /mirror/);
  assert.equal(V.validateMatrix('x').ok, false);
});
test('validateTransforms: units, handedness, duplicate ids, unsafe mesh, bad matrices', () => {
  const doc = (occ, extra) => Object.assign({ units: 'mm', handedness: 'right', occurrences: occ, bbox_assembled_mm: [0, 0, 0, 1, 1, 1] }, extra || {});
  const o = (id, extra) => Object.assign({ id, mesh: `meshes/${id}.stl`, assembled: I, exploded: I }, extra || {});
  assert.equal(V.validateTransforms(doc([o('A'), o('B')])).ok, true);
  assert.equal(V.validateTransforms(doc([o('A')], { units: 'inch' })).ok, false);
  assert.equal(V.validateTransforms(doc([o('A')], { handedness: 'left' })).ok, false);
  const dup = V.validateTransforms(doc([o('A'), o('A')]));
  assert.equal(dup.occurrences.length, 1); assert.ok(dup.errors.some((e) => /duplicate/.test(e)));
  assert.ok(V.validateTransforms(doc([o('A', { mesh: '../x.stl' })])).errors.some((e) => /unsafe mesh/.test(e)));
  assert.ok(V.validateTransforms(doc([o('A', { mesh: 'C:/x.stl' })])).errors.some((e) => /unsafe mesh/.test(e)));
  assert.ok(V.validateTransforms(doc([o('A', { assembled: I.slice(1) })])).errors.some((e) => /assembled/.test(e)));
  assert.ok(V.validateTransforms(doc([o('A'), o('B', { exploded: [1] })])).errors.some((e) => /exploded/.test(e)));
  assert.equal(V.validateTransforms(doc([])).ok, false);
  assert.equal(V.validateTransforms(null).ok, false);
});
test('interpolate: endpoints, midpoint translation, rotation stays rigid', () => {
  const rz = [0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];           // +90 deg about z
  const b = rz.slice(); b[3] = 10; b[7] = 20; b[11] = 30;
  const near = (a, c) => a.forEach((v, i) => assert.ok(Math.abs(v - c[i]) < 1e-9, `${i}: ${v} vs ${c[i]}`));
  near(V.interpolate(I, b, 0), I);
  near(V.interpolate(I, b, 1), b);
  const m = V.interpolate(I, b, 0.5);
  assert.deepEqual([m[3], m[7], m[11]].map((x) => Math.round(x * 1e6) / 1e6), [5, 10, 15]);
  assert.equal(V.validateMatrix(m).ok, true);                                // 45 degrees, still rigid and right-handed
  near(V.interpolate(I, b, 5), b);                                           // clamped
});
test('chipFor: every state, mock is never VERIFIED', () => {
  assert.deepEqual(['VERIFIED', 'REVIEW_REQUIRED', 'FAILED', 'CANCELLED', 'RUNNING', 'QUEUED'].map((s) => V.chipFor(s).tone), ['ok', 'warn', 'err', 'muted', 'gold', 'info']);
  assert.equal(V.chipFor('RUNNING').label, 'RUNNING');
  assert.equal(V.chipFor('VERIFIED', true).label, 'PREVIEW');
  assert.equal(V.chipFor('FAILED', true).label, 'FAILED');
  assert.equal(V.chipFor(undefined).label, 'NOT STARTED');
  assert.ok(V.isActive('QUEUED') && V.isActive('RUNNING') && !V.isActive('FAILED'));
  assert.ok(V.isTerminal('VERIFIED') && !V.isTerminal('RUNNING'));
});
test('stageTone, fmtElapsed, fmtCost never invent numbers', () => {
  assert.equal(V.stageTone('running'), 'gold'); assert.equal(V.stageTone('done'), 'ok'); assert.equal(V.stageTone('failed'), 'err'); assert.equal(V.stageTone('weird'), 'muted');
  assert.equal(V.fmtElapsed(65000), '01:05'); assert.equal(V.fmtElapsed(undefined), '--:--'); assert.equal(V.fmtElapsed(-1), '--:--');
  assert.equal(V.fmtCost(0.5), '$0.50'); assert.equal(V.fmtCost(null), 'not measured');
});
test('estimate is labelled and the mock has no cost', () => {
  assert.match(V.estimate({ occurrences: 12, worker: 'solidworks', maxCost: 5 }).text, /Rough estimate \(not measured\)/);
  assert.match(V.estimate({ occurrences: 12, worker: 'solidworks', maxCost: 5 }).costText, /\$5\.00/);
  assert.match(V.estimate({ occurrences: 12, worker: 'mock' }).costText, /No API cost/);
});
test('exportSlots: disabled with a reason when absent, unverified flagged, mock never verified', () => {
  const arts = [{ type: 'step', id: 'assembly.step', available: true, verified: true, size: 3 }, { type: 'stl_assembled', id: 'a.stl', available: true, verified: false }, { type: 'recording_mp4', id: 'r.mp4', available: false, verified: true }];
  const s = V.exportSlots(arts, false), by = (t) => s.find((x) => x.type === t);
  assert.equal(s.length, 8);
  assert.ok(by('step').enabled && by('step').verified && by('step').warn === '');
  assert.ok(by('stl_assembled').enabled && !by('stl_assembled').verified && /Not verified/.test(by('stl_assembled').warn));
  assert.ok(!by('recording_mp4').enabled && /OBS Studio/.test(by('recording_mp4').why));
  assert.ok(!by('native_assembly').enabled && by('native_assembly').why);
  assert.equal(V.exportSlots(arts, true).find((x) => x.type === 'step').verified, false);
});

test('resolveMesh: relative to the folder of transforms.json (live Exports/ layout and preview root layout)', () => {
  assert.equal(V.resolveMesh('Exports/transforms.json', 'meshes/P001.stl'), 'Exports/meshes/P001.stl');
  assert.equal(V.resolveMesh('transforms.json', 'meshes/P001.stl'), 'meshes/P001.stl');
});

test('stallNote: only a RUNNING job idle for 3+ minutes is flagged', () => {
  assert.equal(V.stallNote('RUNNING', 10), '');
  assert.equal(V.stallNote('RUNNING', 179), '');
  assert.match(V.stallNote('RUNNING', 600), /No progress for 10 min.*SolidWorks/);
  assert.equal(V.stallNote('VERIFIED', 9999), '');
  assert.equal(V.stallNote('RUNNING', null), '');
});
