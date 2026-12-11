'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const H = require('./_helpers');
const L = H.logic('weldlayout.js');

const TJ = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'e2e', 'helpers', 'weld_tjunction_ir.json'), 'utf8'));
// A trimmed copy of a real POST /api/weldments/analyze response for the T-junction plan (3 x 3 x 0.25 tube, stem 12 in against a through member).
const AN = {
  needs_input: [],
  paths: { findings: [{ code: 'FREE_END', severity: 'info', message: 'free end', entity: 'Stem' }], joints: [{ id: 'J01', kind: 't', a: 'Stem', b: 'Through', angle_deg: 90, collinear: false }], groups: [['Stem', 'Through']], free_ends: [['Through', 'start'], ['Through', 'end'], ['Stem', 'end']], tolerance: 0.002, units: 'inch' },
  trim: {
    Through: { instance_id: 'Through', member_id: 'THRU', centerline_length: 36, finished_length: 36, overall_length: 36, ends: [{ end: 'start', joint: null, treatment: 'square', trim: 0, angle_deg: 0, against: null, note: '' }, { end: 'end', joint: null, treatment: 'square', trim: 0, angle_deg: 0, against: null, note: '' }] },
    Stem: { instance_id: 'Stem', member_id: 'STEM', centerline_length: 12, finished_length: 10.5, overall_length: 10.5, ends: [{ end: 'start', joint: 'J1', treatment: 'butt', trim: 1.5, angle_deg: 0, against: 'Through', note: 'trimmed to the surface of Through' }, { end: 'end', joint: null, treatment: 'square', trim: 0, angle_deg: 0, against: null, note: '' }] }
  },
  cut_list: [{ id: 'C2', members: ['Stem'], description: 'square tube 3 x 3 x 0.25', profile: 'ansi inch / square tube', size: '3 x 3 x 0.25', material: 'A500 steel', quantity: 1, centerline_length: 12, finished_length: 10.5, overall_length: 10.5, units: 'inch', end_a: { treatment: 'butt', angle_deg: 0 }, end_b: { treatment: 'square', angle_deg: 0 }, mass_total_kg: null, mass_note: '' }],
  convention: 'centerline-to-centerline layout; joint.a is trimmed to joint.b\'s surface', cut_list_csv: 'item,x\nC2,1\n'
};

test('plan parsing: object, wrapper, errors', () => {
  assert.ok(L.parsePlan(JSON.stringify(TJ)).ir.members.length === 2);
  assert.ok(L.parsePlan(JSON.stringify({ ir: TJ })).ir.instances.length === 2);
  assert.match(L.parsePlan('').error, /Paste or load/);
  assert.match(L.parsePlan('{oops').error, /not valid JSON/);
  assert.match(L.parsePlan('[1]').error, /JSON object|not a weldment plan/);
  assert.match(L.parsePlan('{"members": []}').error, /not a weldment plan/);
  assert.equal(L.planUnits(TJ), 'inch'); assert.equal(L.planUnits({ units: 'mm' }), 'mm');
});

test('density is optional; mass is unknown without it', () => {
  assert.deepEqual(L.parseDensity(''), { value: null, error: '' });
  assert.deepEqual(L.parseDensity(' 7850 '), { value: 7850, error: '' });
  assert.match(L.parseDensity('abc').error, /positive number/);
  assert.match(L.parseDensity('0').error, /greater than zero/);
  assert.match(L.parseDensity('-5').error, /positive number/);
  assert.equal(L.massText(null), 'unknown'); assert.equal(L.massText(undefined), 'unknown'); assert.equal(L.massText(3.497), '3.497 kg');
  assert.equal(L.cutListRows(AN)[0].mass, 'unknown');
});

test('profile catalog rows: buildable yes/no with the note, section, verified badge', () => {
  const rows = L.profileRows([
    { id: 'a', standard: 'ansi inch', shape: 'square tube', size: '3 x 3 x 0.25', buildable: true, verified: true, note: 'measured', w: 3, h: 3, t: 0.25, area: 2.589049, units: 'inch' },
    { id: 'b', standard: 'ansi inch', shape: 'angle', size: '2 x 2 x 0.25', buildable: false, verified: false, note: 'not modelled', w: 2, h: 2, t: 0.25, area: null, units: 'inch' }
  ]);
  assert.deepEqual([rows[0].buildableText, rows[0].verifiedText, rows[0].verifiedTone], ['Yes', 'Verified', 'ok']);
  assert.equal(rows[0].section, '3 x 3 x 0.25 inch'); assert.equal(rows[0].area, '2.589 inch²');
  assert.deepEqual([rows[1].buildableText, rows[1].note, rows[1].verifiedText], ['No', 'not modelled', 'Not verified']);
  assert.equal(rows[1].area, 'unknown');
});

test('analysis rows: findings, joints, groups, free ends, needs_input', () => {
  assert.equal(L.findingRows(AN)[0].code, 'FREE_END');
  assert.equal(L.jointRows(AN)[0].angle, '90°');
  assert.deepEqual(L.groupsText(AN), ['Stem, Through']);
  assert.deepEqual(L.freeEndText(AN), ['Through (start)', 'Through (end)', 'Stem (end)']);
  assert.deepEqual(L.needsInputRows({ needs_input: [{ field_path: 'units', question: 'Which units?' }, 'plain text'] }), [{ field: 'units', text: 'Which units?' }, { field: '', text: 'plain text' }]);
  assert.deepEqual(L.needsInputRows({}), []);
  assert.equal(L.summaryText(AN), '2 members · 1 joint · 1 finding');
});

test('T-junction trim: the stem is 12 in on the centerline and 10.5 in finished', () => {
  const rows = L.trimRows(AN), stem = rows.find((r) => r.instance === 'Stem'), thr = rows.find((r) => r.instance === 'Through');
  assert.equal(stem.centerline, '12 inch'); assert.equal(stem.finished, '10.5 inch'); assert.equal(stem.overall, '10.5 inch');
  assert.equal(stem.ends[0].treatment, 'butt'); assert.equal(stem.ends[0].trim, '1.5 inch'); assert.equal(stem.ends[0].angle, '0°'); assert.equal(stem.ends[0].against, 'Through');
  assert.equal(stem.ends[0].text, 'butt, trim 1.5 inch');
  assert.equal(thr.finished, '36 inch'); assert.equal(thr.ends[0].text, 'square');
  assert.equal(L.treatmentText({ treatment: 'miter', trim: 0.75, angle_deg: 45 }, 'inch'), 'miter, trim 0.75 inch, cut angle 45°');
  assert.equal(L.trimRows({}).length, 0);
});

test('cut list preview rows and CSV file name', () => {
  const r = L.cutListRows(AN)[0];
  assert.equal(r.finished, '10.5 inch'); assert.equal(r.endA, 'butt'); assert.equal(r.members, 'Stem'); assert.equal(r.material, 'A500 steel');
  assert.equal(L.csvFilename(TJ), 'T-JUNCTION_cut_list_preview.csv');
  assert.equal(L.csvFilename({ assembly_id: 'a/b c' }), 'a_b_c_cut_list_preview.csv');
  assert.equal(L.csvFilename(null), 'weldment_cut_list_preview.csv');
});

test('profile problems: missing from the catalog, not buildable, no profile', () => {
  const cat = [{ standard: 'ansi inch', shape: 'square tube', size: '3 x 3 x 0.25', buildable: true }, { standard: 'ansi inch', shape: 'angle', size: '2 x 2 x 0.25', buildable: false, note: 'not modelled' }];
  const ir = { members: [{ id: 'A', profile: { standard: 'ansi inch', shape: 'square tube', size: '3 x 3 x 0.25' } }, { id: 'B', profile: { standard: 'ansi inch', shape: 'angle', size: '2 x 2 x 0.25' } },
    { id: 'C', profile: { standard: 'ansi inch', shape: 'round tube', size: '1' } }, { id: 'D' }] };
  const p = L.profileProblems(ir, cat);
  assert.equal(p.length, 3);
  assert.match(p.find((x) => x.member === 'B').text, /not buildable: not modelled/);
  assert.match(p.find((x) => x.member === 'C').text, /not in the catalog/);
  assert.match(p.find((x) => x.member === 'D').text, /No profile/);
  assert.deepEqual(L.profileProblems(TJ, cat), []);
});
