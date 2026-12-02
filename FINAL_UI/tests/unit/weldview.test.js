'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { logic, core } = require('./_helpers');
const W = logic('weldview.js');
const api = core('weldapi.js');

test('states: active, done, retryable; unknown state is never treated as done', () => {
  assert.equal(W.isActive('queued'), true);
  assert.equal(W.isActive('running'), true);
  assert.equal(W.isActive('needs_input'), false);
  assert.equal(W.isDone('completed'), true);
  assert.equal(W.isDone('completed_with_warnings'), true);
  assert.equal(W.isDone('failed'), false);
  assert.equal(W.isDone('bogus'), false);
  assert.equal(W.canRetry('failed'), true);
  assert.equal(W.canRetry('cancelled'), true);
  assert.equal(W.canRetry('completed'), false);
  assert.equal(W.stateInfo('bogus').label, 'Unknown');
});

test('progress: monotonic within a revision, never 100% before publication, null stays unknown', () => {
  assert.equal(W.displayPercent(0.4, 'running', null), 40);
  assert.equal(W.displayPercent(0.3, 'running', 40), 40, 'never moves backward');
  assert.equal(W.displayPercent(1, 'running', 40), 99, 'a running run never shows 100');
  assert.equal(W.displayPercent(0.97, 'completed', 40), 100, 'done is 100');
  assert.equal(W.displayPercent(null, 'running', null), null, 'no backend progress -> no percentage');
  assert.equal(W.displayPercent(null, 'running', 55), 55);
  assert.equal(W.displayPercent(2, 'queued', null), 99);
});

test('cost: unknown is "unavailable", never $0; estimate is labelled', () => {
  assert.equal(W.fmtUsd(null), 'unavailable');
  assert.equal(W.fmtUsd(undefined), 'unavailable');
  assert.equal(W.fmtUsd(0), '$0.00');
  assert.equal(W.fmtUsd(0.0123), '$0.0123');
  assert.equal(W.fmtUsd(1.5), '$1.50');
  const c = W.costText({ actual_usd: null, estimated_usd: 0.4, rate_date: '2026-11-30' });
  assert.equal(c.actual, 'actual unavailable');
  assert.match(c.estimate, /estimate/);
  assert.doesNotMatch(c.line, /rates 2026/, 'a rate date is shown only beside a real actual cost');
  assert.match(W.costText({ actual_usd: 0.5, rate_date: '2026-11-30' }).line, /rates 2026-11-30/);
  assert.equal(W.etaText(null), 'unknown');
  assert.equal(W.etaText(75), 'about 1:15 left');
  assert.equal(W.fmtClock(3725), '1:02:05');
  assert.equal(W.fmtClock(-1), null);
});

test('weld text shows only stated fields and never defaults a size', () => {
  assert.equal(W.weldText(null), 'No weld specified');
  assert.equal(W.weldText({ type: 'fillet', size: null, length: null, pitch: null, side: null, process: null, raw: 'F' }), 'fillet (symbol: F)');
  assert.equal(W.weldText({ type: 'fillet', size: 6, side: 'both' }), 'fillet, size 6, both side');
  assert.deepEqual(W.weldMissing({ type: 'fillet', size: 6 }), ['length', 'side']);
  assert.deepEqual(W.weldMissing(null), ['type', 'size', 'length', 'side']);
  assert.equal(W.weldText({ raw: 'X' }), 'Symbol: X');
});

test('cut list groups only identical fabrication requirements, summing quantity', () => {
  const rows = [
    { id: 'c1', members: ['M1'], profile: 'SQ', size: '3x3x.25', material: 'A500', quantity: 1, finished_length: 27, raw_length: null, units: 'in', angles: [0, 0] },
    { id: 'c2', members: ['M2'], profile: 'SQ', size: '3x3x.25', material: 'A500', quantity: 1, finished_length: 27, raw_length: null, units: 'in', angles: [0, 0] },
    { id: 'c3', members: ['M3'], profile: 'SQ', size: '3x3x.25', material: 'A500', quantity: 2, finished_length: 21, raw_length: null, units: 'in', angles: [0, 0] },
    { id: 'c4', members: ['M4'], profile: 'SQ', size: '3x3x.25', material: 'A500', quantity: 1, finished_length: 27, raw_length: null, units: 'in', angles: [45, 45] }
  ];
  const g = W.groupCutList(rows);
  assert.equal(g.length, 3, 'same profile but different length or angles stay separate');
  assert.equal(g[0].quantity, 2);
  assert.deepEqual(g[0].members, ['M1', 'M2']);
  assert.equal(W.cutListTotal(rows), 5);
  assert.deepEqual(W.unresolvedFields({ material: '', finished_length: null, raw_length: null }), ['finished length', 'raw stock length', 'material']);
});

test('validation: unknown never counts as a pass; score is provisional when not definitive', () => {
  const checks = [
    { id: 'a', status: 'pass', severity: 'critical' }, { id: 'b', status: 'unknown', severity: 'critical' },
    { id: 'c', status: 'fail', severity: 'minor' }, { id: 'd', status: 'not_applicable', severity: 'critical' }
  ];
  const c = W.checkCounts(checks);
  assert.deepEqual([c.pass, c.fail, c.unknown, c.not_applicable, c.critical_open, c.total], [1, 1, 1, 1, 1, 4]);
  assert.deepEqual(W.sortChecks(checks).map((k) => k.id), ['c', 'b', 'a', 'd'], 'failures first, then unknown');
  assert.equal(W.scoreText({ score: 88.5, provisional: false, coverage: 1 }).label, '88.5 / 100');
  const p = W.scoreText({ score: 70, provisional: true, coverage: 0.6 });
  assert.equal(p.provisional, true);
  assert.match(p.label, /provisional/);
  assert.match(p.note, /60%/);
  const n = W.scoreText({ score: null, critical_failed: true, coverage: 0.5 });
  assert.equal(n.value, null);
  assert.match(n.note, /critical/);
});

test('events: de-duplicated by seq, ordered, severity from status, secrets stripped', () => {
  let log = [];
  log = W.addEvent(log, { seq: 2, ts: '2026-12-01T10:00:02Z', stage: 'members', status: 'running', message: 'member M2', member_id: 'M2', progress: { done: 2, total: 4 } });
  log = W.addEvent(log, { seq: 1, ts: '2026-12-01T10:00:01Z', stage: 'import', status: 'passed', message: 'imported' });
  log = W.addEvent(log, { seq: 2, message: 'replayed duplicate' });
  assert.deepEqual(log.map((e) => e.seq), [1, 2]);
  assert.match(log[1].text, /\(M2\).*2\/4/);
  assert.equal(W.logSeverity({ status: 'failed' }), 'error');
  assert.equal(W.logSeverity({ status: 'blocked' }), 'warn');
  assert.equal(W.logSeverity({ state: 'needs_input' }), 'warn');
  assert.equal(W.logSeverity({ status: 'running', message: 'Warning: x' }), 'warn');
  assert.equal(W.filterLogs(log, 'error', '').length, 0);
  assert.equal(W.filterLogs(log, 'all', 'M2').length, 1);
  assert.equal(W.stripSecrets('key sk-abcdefghijkl1234 here'), 'key [redacted] here');
  assert.equal(W.stripSecrets('API_KEY=abc123 and more'), '[redacted] and more');
});

test('corrections: a patch needs a field, a value and a reason; values parse as numbers when numeric', () => {
  assert.equal(W.parseValue(' 27.5 '), 27.5);
  assert.equal(W.parseValue('A500'), 'A500');
  assert.equal(W.parseValue(''), undefined);
  assert.deepEqual(W.validatePatch({ path: '', new: 1, rationale: 'x' }), ['Choose the field to change.']);
  assert.equal(W.validatePatch({ path: 'members.M1.length', new: 27, rationale: '' }).length, 1);
  assert.equal(W.validatePatch({ path: 'members.M1.length', new: 27, rationale: 'drawing note 3' }).length, 0);
  const p = W.buildPatch({ path: ' members.M1.length ', old: 26, new: 27, unit: 'in', rationale: ' why ', evidence: '' });
  assert.deepEqual(p, { path: 'members.M1.length', old: 26, 'new': 27, unit: 'in', rationale: 'why', evidence: null });
  const items = [{ field_path: 'members[M1].material', question: 'Material?', evidence: { page: 2, text: 'A500' } }, { field_path: 'members[M2].material' }];
  const r = W.needsInputPatches(items, { 'members[M1].material': ' A500 B ' }, 'per RFQ');
  assert.equal(r.patches.length, 1, 'only fields the user filled are sent');
  assert.deepEqual(r.errors, []);
  assert.equal(r.patches[0].new, 'A500 B');
  assert.match(r.patches[0].evidence, /page 2/);
  const snap = { members: [{ instance_id: 'M1', profile: 'SQ', size: '3', material: null, length: 27, units: 'in' }], needs_input: [{ field_path: 'joints.J1.weld.size' }] };
  const f = W.correctionFields(snap);
  assert.ok(f.some((x) => x.path === 'members.M1.length' && x.unit === 'in' && x.current === 27));
  assert.ok(f.some((x) => x.path === 'joints.J1.weld.size' && x.current === null));
});

test('needs_input paths are the backend IR paths: compound ones get one control per patchable leaf; nothing is completed for the user', () => {
  assert.deepEqual(W.fieldControls({ field_path: 'instances[A-1].start/end' }).map((c) => [c.path, c.kind]), [['instances[A-1].start', 'vector'], ['instances[A-1].end', 'vector']]);
  assert.deepEqual(W.fieldControls({ field_path: 'members[A].profile' }).map((c) => c.kind), ['profile']);
  assert.deepEqual(W.fieldControls({ field_path: 'units' }).map((c) => c.kind), ['units']);
  assert.deepEqual(W.fieldControls({ field_path: 'joints[J1].weld.size', question: 'Size?' }).map((c) => c.kind), ['text']);
  const items = [{ field_path: 'members[A].profile' }, { field_path: 'instances[A-1].start/end' }, { field_path: 'units' }];
  const ok = W.needsInputPatches(items, { 'members[A].profile': { standard: 'ansi inch', shape: 'square tube', size: '3 x 3 x 0.25' },
    'instances[A-1].start': '0, 0, 0', 'instances[A-1].end': '[27 0 0]', units: 'inch' }, 'sheet 1');
  assert.deepEqual(ok.patches.map((p) => p.path), ['members[A].profile', 'instances[A-1].start', 'instances[A-1].end', 'units']);
  assert.deepEqual(ok.patches[0].new, { standard: 'ansi inch', shape: 'square tube', size: '3 x 3 x 0.25' });
  assert.deepEqual(ok.patches[1].new, [0, 0, 0]);
  assert.deepEqual(ok.patches[2].new, [27, 0, 0]);
  assert.ok(ok.patches.every((p) => p.old === null));
  const bad = W.needsInputPatches(items, { 'members[A].profile': { standard: 'ansi inch' }, 'instances[A-1].start': '1, 2' }, 'x');
  assert.equal(bad.patches.length, 0);
  assert.equal(bad.errors.length, 2);
  assert.match(bad.errors[0], /standard, shape and size together/);
  assert.match(bad.errors[1], /exactly three numbers/);
  assert.equal(W.parseVector('1,2'), null);
  assert.deepEqual(W.parseVector(' [1; 2.5 , -3] '), [1, 2.5, -3]);
  assert.deepEqual(W.parseValue('{"a":1}'), { a: 1 });
});

test('plan fields for the Corrections form come from the IR, with the backend path syntax and the exact current value', () => {
  const ir = { units: 'inch', members: [{ id: 'RAIL', material: 'A500', qty: 2, finished_length: null, raw_length: null, end_treatment: '', profile: { standard: 'ansi inch', shape: 'square tube', size: '3 x 3 x 0.25' } }],
    instances: [{ instance_id: 'Rail-1', start: [0, 0, 0], end: [27, 0, 0] }], joints: [{ id: 'J1', weld: { type: 'fillet', size: null, length: null, pitch: null, side: null, process: null } }, { id: 'J2', weld: null }] };
  const f = W.irFields(ir), by = (p) => f.find((x) => x.path === p);
  assert.equal(by('members[RAIL].material').current, 'A500');
  assert.equal(by('members[RAIL].finished_length').current, null);
  assert.equal(by('members[RAIL].finished_length').unit, 'inch');
  assert.equal(by('members[RAIL].profile.size').current, '3 x 3 x 0.25');
  assert.equal(by('instances[Rail-1].end[0]').current, 27);
  assert.equal(by('instances[Rail-1].end[0]').unit, 'inch');
  assert.equal(by('joints[J1].weld.size').current, null);
  assert.equal(by('joints[J1].weld.size').unit, 'inch');
  assert.equal(by('joints[J2].weld.size'), undefined, 'a joint with no weld record offers no weld fields');
  assert.deepEqual(W.irFields(null), []);
});

test('real-backend shapes: provisional_score, array critical lists, category rows, preview meshes, long warning lists', () => {
  const v = { score: null, provisional: true, provisional_score: 100, coverage: 0.705, critical_failed: [], critical_unknown: [] };
  const t = W.scoreText(v);
  assert.equal(t.label, '100 (provisional)');
  assert.equal(t.provisional, true);
  assert.match(t.coverage, /71% of criteria|70% of criteria/);
  assert.equal(W.scoreText({ score: 90, provisional: false, coverage: 1, critical_failed: ['X'] }).label, 'Not scored', 'a critical failure is never reported as a score');
  assert.match(W.scoreText({ score: null, provisional: true, provisional_score: 80, coverage: 0.5, critical_unknown: ['Y'] }).note, /critical check is unknown/);
  const rows = W.categoryRows({ categories: [{ id: 'joints', label: 'Joints and trim', weight: 15, pass: 8, fail: 0, unknown: 4, not_applicable: 4, earned: 10, coverage: 0.667 }] });
  assert.deepEqual(rows, [{ name: 'Joints and trim', weight: 15, earned: 10, evaluated: '8 of 12', coverage: '67%', unknown: 4 }]);
  const snap = { members: [{ instance_id: 'Rail-1', preview_url: '/m/Rail-1.stl' }, { instance_id: 'End-1' }], artifacts: [{ kind: 'member_preview', id: 'member-End-1', name: 'End-1.stl', url: '/a/End-1' }, { kind: 'stl', final: false, url: '/a/preview', name: 'preview_model.stl' }] };
  assert.deepEqual(W.previewItems(snap).map((i) => [i.id, i.url]), [['Rail-1', '/m/Rail-1.stl'], ['End-1', '/a/End-1']]);
  assert.deepEqual(W.previewItems({ members: [], artifacts: snap.artifacts }).map((i) => i.id), ['preview_model']);
  assert.deepEqual(W.previewItems({ members: [], artifacts: [] }), []);
  assert.equal(W.warningsText(['a', 'b', 'c', 'd']), 'a · b · and 2 more (see Validation)');
  assert.equal(W.warningsText([]), 'see Validation.');
  assert.deepEqual(W.unresolvedFields({ finished_length: 27, raw_length: null, material: 'A', reason: { raw_length: 'not stated on the drawing' } }), ['raw stock length (not stated on the drawing)']);
  assert.equal(W.evidenceText({ source: 'fixture', page: null, bbox: null, raw_text: 'hand-authored fixture' }), 'fixture · "hand-authored fixture"');
});

test('revision diff lists only real changes', () => {
  const a = { members: [{ instance_id: 'M1', length: 26, status: 'built' }, { instance_id: 'M2', length: 21, status: 'built' }], validation: { score: 70 }, cut_list: [{ quantity: 2 }] };
  const b = { members: [{ instance_id: 'M1', length: 27, status: 'built' }, { instance_id: 'M2', length: 21, status: 'built' }, { instance_id: 'M3', length: 5 }], validation: { score: 82 }, cut_list: [{ quantity: 3 }] };
  const d = W.diffRevisions(a, b);
  assert.ok(d.some((x) => x.entity === 'M1' && x.field === 'Finished length' && x.from === '26' && x.to === '27'));
  assert.ok(d.some((x) => x.entity === 'M3' && x.to === 'added'));
  assert.ok(d.some((x) => x.entity === 'score' && x.from === '70' && x.to === '82'));
  assert.ok(d.some((x) => x.entity === 'cut list' && x.to === '3'));
  assert.equal(W.diffRevisions(a, a).length, 0);
});

test('selection: URL wins over the remembered run; revision must be a positive integer', () => {
  assert.deepEqual(W.parseSelection({ run: 'r1', rev: '2' }, { id: 'old', rev: 5 }), { id: 'r1', rev: 2 });
  assert.deepEqual(W.parseSelection({}, { id: 'old', rev: 5 }), { id: 'old', rev: 5 });
  assert.deepEqual(W.parseSelection({ run: 'r1' }, { id: 'old', rev: 5 }), { id: 'r1', rev: null }, 'a URL run never inherits the remembered revision');
  assert.deepEqual(W.parseSelection({ run: 'r1', rev: '0' }, null), { id: 'r1', rev: null });
  assert.deepEqual(W.parseSelection({}, null), { id: '', rev: null });
  assert.deepEqual(W.selectionParams({ id: 'r1', rev: 3 }), { run: 'r1', rev: '3' });
  assert.deepEqual(W.selectionParams({ id: '', rev: null }), {});
});

test('exports: every kind is listed; a missing one carries its reason; a non-final STL is not an export', () => {
  const snap = { artifacts: [
    { id: 'a1', kind: 'stl', final: false, name: 'preview.stl' }, { id: 'a2', kind: 'cut_list_csv', name: 'cut.csv' }, { id: 'a3', kind: 'member_preview', preview: true, name: 'm1.stl' }
  ] };
  const rows = W.exportRows(snap);
  assert.equal(rows.find((r) => r.kind === 'stl').items.length, 0);
  assert.equal(rows.find((r) => r.kind === 'cut_list_csv').items.length, 1);
  assert.match(rows.find((r) => r.kind === 'native').reason, /SolidWorks worker/);
  assert.equal(W.finalStl(snap), null);
  assert.equal(W.finalStl({ artifacts: [{ kind: 'stl', final: true, id: 's' }] }).id, 's');
  assert.equal(W.memberPreviews(snap).length, 1);
});

test('evidence text and page', () => {
  assert.equal(W.evidenceText(null), '');
  assert.equal(W.evidenceText('note 3'), 'note 3');
  assert.equal(W.evidenceText({ page: 2, bbox: [0.1234, 0.5, 0.2, 0.3], text: 'TS3' }), 'page 2 · region 0.12, 0.5, 0.2, 0.3 · "TS3"');
  assert.equal(W.evidencePage({ page: 3 }), 3);
  assert.equal(W.evidencePage([{ text: 'x' }, { page: 4 }]), 4);
  assert.equal(W.evidencePage('x'), null);
});

test('api url builders encode ids and never touch the part api', () => {
  assert.equal(api.modelURL('r 1', 2), '/api/weldments/runs/r%201/model.stl?revision=2');
  assert.equal(api.modelURL('r1'), '/api/weldments/runs/r1/model.stl');
  assert.equal(api.memberURL('r1', 'M/1', 3), '/api/weldments/runs/r1/members/M%2F1.stl?revision=3');
  assert.equal(api.pageURL('r1', 2), '/api/weldments/runs/r1/source/page/2.png');
  assert.equal(api.artifactURL('r1', 'a b', 1), '/api/weldments/runs/r1/artifacts/a%20b?revision=1');
  assert.equal(api.eventsURL('r1', 7), '/api/weldments/runs/r1/events?since=7');
});

test('api: 409 keeps the body so the UI can offer the latest revision; network failure is status 0', async () => {
  const realFetch = global.fetch;
  global.fetch = async () => ({ ok: false, status: 409, statusText: 'Conflict', text: async () => JSON.stringify({ detail: 'stale', latest_revision: 4 }) });
  await assert.rejects(api.corrections('r1', 2, []), (e) => e.status === 409 && e.detail === 'stale' && e.body.latest_revision === 4);
  global.fetch = async () => { throw new Error('boom'); };
  await assert.rejects(api.listRuns(), (e) => e.status === 0 && /Network error/.test(e.detail));
  global.fetch = async (url, init) => ({ ok: true, status: 200, json: async () => ({ url, body: init && init.body }) });
  const r = await api.corrections('r1', 2, [{ path: 'p' }]);
  assert.equal(r.url, '/api/weldments/runs/r1/corrections');
  assert.deepEqual(JSON.parse(r.body), { base_revision: 2, patches: [{ path: 'p' }] });
  global.fetch = realFetch;
});

test('a run made from a plan file has no drawing pages, whatever the backend page count says', () => {
  assert.equal(W.drawingPages({ pages: 1, source_name: 'FRAME-27x21.json', artifacts: [{ kind: 'source', name: 'FRAME-27x21.json' }] }), 0);
  assert.equal(W.drawingPages({ pages: 3, source_name: 'frame.pdf', artifacts: [{ kind: 'source', name: 'frame.pdf' }] }), 3);
  assert.equal(W.drawingPages({ pages: 0, source_name: 'x.pdf', artifacts: [] }), 0);
  assert.equal(W.drawingPages(null), 0);
});
