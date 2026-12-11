'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const H = require('./_helpers');
const V = H.logic('asmview.js');
const api = H.core('asmapi.js');

const solvePin = { converged: true, residual: 0, dof_total: 1, fully_constrained: false, conflicts: [], redundant: [], notes: [],
  instances: { block: { status: 'fixed', dof: 0, allowed: null }, pin: { status: 'intended_motion', dof: 1, allowed: 1 } },
  mates: { M1: { status: 'satisfied', removes_dof: 4, note: '' }, M2: { status: 'satisfied', removes_dof: 1, note: '' } } };
const ir = {
  components: [{ id: 'BLOCK', configs: ['Default'], references: [{ id: 'hole1', kind: 'axis' }, { id: 'bottom', kind: 'plane' }] }, { id: 'PIN', references: [{ id: 'axis', kind: 'axis' }, { id: 'seat', kind: 'plane' }] }],
  instances: [{ id: 'block', component: 'BLOCK', config: '', fixed: true, pose: { position: [0, 0, 0], rotation: V.ident() } }, { id: 'pin', component: 'PIN', config: '', fixed: false, pose: { position: [2, -1.5, -4], rotation: V.ident() } }],
  mates: [{ id: 'M1', type: 'concentric', a: { instance: 'block', ref: 'hole1' }, b: { instance: 'pin', ref: 'axis' }, offset_mm: null, angle_rad: null },
    { id: 'M2', type: 'coincident', a: { instance: 'block', ref: 'bottom' }, b: { instance: 'pin', ref: 'seat' }, offset_mm: -5, angle_rad: null }]
};
const clone = (o) => JSON.parse(JSON.stringify(o));

test('routes: parse, default mode, href and the legacy redirect', () => {
  assert.deepEqual(V.parseRoute('#/assembly?mode=weldments'), { page: 'assembly', mode: 'weldments', params: {}, validMode: true });
  assert.equal(V.parseRoute('#/assembly').mode, 'design');
  const bad = V.parseRoute('#/assembly?mode=nope');
  assert.equal(bad.mode, 'design'); assert.equal(bad.validMode, false);
  assert.deepEqual(V.parseRoute('#/assembly?mode=design&run=abc&rev=2').params, { run: 'abc', rev: '2' });
  assert.equal(V.assemblyHref('weldments'), '#/assembly?mode=weldments');
  assert.equal(V.assemblyHref('x', { run: 'r 1' }), '#/assembly?mode=design&run=r%201');
  assert.equal(V.legacyRedirect('#/weldments'), '#/assembly?mode=weldments');
  assert.equal(V.legacyRedirect('#/weldments?run=abc&rev=3'), '#/assembly?mode=weldments&run=abc&rev=3');
  assert.equal(V.legacyRedirect('#/weldresults?run=abc'), null);     // Weldment Pipeline Results keeps working unchanged
  assert.equal(V.legacyRedirect('#/assembly?mode=weldments'), null);
  assert.equal(V.legacyRedirect('#/home'), null);
});

test('state words, tones and active/terminal flags', () => {
  assert.equal(V.stateInfo('needs_input').tone, 'warn');
  assert.equal(V.stateInfo('completed_with_warnings').label, 'Completed with warnings');
  assert.equal(V.stateInfo('nonsense').label, 'Unknown');
  assert.ok(V.isActive('queued') && V.isActive('running') && !V.isActive('completed'));
  assert.ok(V.canRetry('failed') && V.canRetry('cancelled') && !V.canRetry('completed'));
  assert.deepEqual(V.instanceStatus('over_constrained'), { label: 'Over-constrained', tone: 'err' });
  assert.equal(V.instanceStatus('intended_motion').tone, 'steel');
  assert.equal(V.instanceStatus(undefined).label, 'Not analysed');
  assert.deepEqual(V.mateStatus('conflicting'), { label: 'Conflicting', tone: 'err' });
  assert.equal(V.mateStatus('redundant').tone, 'warn');
  assert.equal(V.nativeMateStatus('withheld').tone, 'warn');
  assert.equal(V.nativeMateStatus('whatever'), null);
});

test('DOF badge: fully constrained only when the solver says so; intended motion counted', () => {
  const b = V.dofBadge(solvePin);
  assert.equal(b.fully, false);
  assert.equal(b.text, '1 degree of freedom left');
  assert.match(b.detail, /1 intended motion/);
  assert.notEqual(b.text, 'Fully constrained');
  assert.equal(V.intendedCount(solvePin), 1);
  const full = V.dofBadge({ converged: true, dof_total: 0, fully_constrained: true, conflicts: [], redundant: [], instances: {} });
  assert.deepEqual([full.text, full.tone, full.fully], ['Fully constrained', 'ok', true]);
  assert.notEqual(V.dofBadge({ converged: true, dof_total: 0, fully_constrained: false, instances: {} }).text, 'Fully constrained');
  const unintended = V.dofBadge({ converged: true, dof_total: 3, fully_constrained: false, conflicts: [], redundant: [], instances: { a: { status: 'under_constrained', dof: 3 } } });
  assert.equal(unintended.text, '3 degrees of freedom left'); assert.equal(unintended.tone, 'warn'); assert.match(unintended.detail, /none intended/);
  assert.match(V.dofBadge({ converged: true, dof_total: 0, fully_constrained: false, conflicts: ['K2'], instances: {} }).detail, /1 conflicting mate/);
  assert.equal(V.dofBadge(null).text, 'Not analysed');
  assert.equal(V.dofBadge({ converged: false, residual: 1.5 }).tone, 'err');
});

test('snapshot -> solve shape', () => {
  const snap = { analysis: { converged: true, dof_total: 1, fully_constrained: false, conflicts: [], redundant: [], residual: 0, notes: [] },
    instances: [{ id: 'pin', solver: { status: 'intended_motion', allowed: 1, dof: 1 } }], mates: [{ id: 'M1', solver: { status: 'satisfied', removes_dof: 4 } }] };
  const s = V.solveFromSnapshot(snap);
  assert.equal(s.instances.pin.status, 'intended_motion'); assert.equal(s.mates.M1.removes_dof, 4);
  assert.equal(V.dofBadge(s).text, '1 degree of freedom left');
  assert.equal(V.solveFromSnapshot({}), null);
});

test('rotation presets are proper rotations (det +1, orthonormal), exact, never a mirror', () => {
  for (const a of V.AXES) for (const d of V.PRESET_DEGS) {
    const m = V.rotationMatrix(a, d);
    assert.equal(V.det3(m), 1, `${a}${d}`);
    assert.ok(V.isProperRotation(m));
    m.forEach((r) => r.forEach((v) => assert.ok(Number.isInteger(v) && !Object.is(v, -0))));
  }
  assert.deepEqual(V.rotationMatrix('z', 90), [[0, -1, 0], [1, 0, 0], [0, 0, 1]]);
  assert.deepEqual(V.rotationMatrix('x', 90), [[1, 0, 0], [0, 0, -1], [0, 1, 0]]);
  assert.deepEqual(V.rotationMatrix('y', 90), [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]);
  assert.deepEqual(V.rotationMatrix('x', 0), V.ident());
  assert.deepEqual(V.rotationMatrix('q', 90), V.ident());
  assert.equal(V.isProperRotation([[1, 0, 0], [0, 1, 0], [0, 0, -1]]), false);
  assert.equal(V.isProperRotation([[2, 0, 0], [0, 1, 0], [0, 0, 1]]), false);
  assert.equal(V.isProperRotation([[1, 0, 0], [0, 1, 0]]), false);
  assert.deepEqual(V.presetOf(V.rotationMatrix('y', 180)), { axis: 'y', deg: 180 });
  assert.deepEqual(V.presetOf(V.ident()), { axis: 'x', deg: 0 });
  assert.equal(V.presetOf([[0.6, -0.8, 0], [0.8, 0.6, 0], [0, 0, 1]]), null);
  assert.equal(V.presetLabel({ axis: 'z', deg: 90 }), '90° about Z');
});

test('numbers and ids', () => {
  assert.equal(V.parseNum(' 12.5 '), 12.5); assert.equal(V.parseNum('-3'), -3); assert.equal(V.parseNum('1e2'), 100);
  assert.equal(V.parseNum(''), null); assert.equal(V.parseNum('abc'), null); assert.equal(V.parseNum('1,5'), null); assert.equal(V.parseNum('Infinity'), null);
  assert.equal(V.fmtNum(1.23456789, 3), '1.235'); assert.equal(V.fmtNum(5, 3), '5'); assert.equal(V.fmtNum(NaN), '');
  assert.ok(V.validId('pin_1') && V.validId('A.b-c') && !V.validId('') && !V.validId('has space') && !V.validId('-x'));
  assert.equal(V.nextId('M', ['M1', 'M2', 'M4']), 'M3');
  assert.ok(Math.abs(V.degToRad(180) - Math.PI) < 1e-12 && Math.abs(V.radToDeg(Math.PI / 2) - 90) < 1e-12);
});

test('mate fields: offset shows for distance or when set; angle for angle; fixed needs no B', () => {
  assert.deepEqual(V.mateFields({ type: 'distance' }), { offset: true, angle: false, needsB: true });
  assert.deepEqual(V.mateFields({ type: 'angle' }), { offset: false, angle: true, needsB: true });
  assert.deepEqual(V.mateFields({ type: 'concentric', offset_mm: null }), { offset: false, angle: false, needsB: true });
  assert.equal(V.mateFields({ type: 'coincident', offset_mm: -5 }).offset, true);
  assert.equal(V.mateFields({ type: 'fixed' }).needsB, false);
});

test('mate form validation', () => {
  assert.deepEqual(V.validateMate(ir.mates[0], ir, ['concentric', 'coincident']), []);
  const m = clone(ir.mates[0]);
  m.b.ref = 'nope'; assert.match(V.validateMate(m, ir).join(' '), /not a reference of component PIN/);
  m.b = { instance: '', ref: '' }; assert.match(V.validateMate(m, ir).join(' '), /Endpoint B: choose an instance/);
  const same = clone(ir.mates[0]); same.b = { instance: 'block', ref: 'bottom' }; assert.match(V.validateMate(same, ir).join(' '), /same instance/);
  const dist = clone(ir.mates[1]); dist.type = 'distance'; dist.offset_mm = null; assert.match(V.validateMate(dist, ir).join(' '), /distance mate needs an offset/);
  const ang = clone(ir.mates[1]); ang.type = 'angle'; ang.offset_mm = null; ang.angle_rad = null; assert.match(V.validateMate(ang, ir).join(' '), /angle mate needs an angle/);
  assert.match(V.validateMate(Object.assign(clone(ir.mates[0]), { type: 'weld' }), ir, ['concentric']).join(' '), /not offered by this server/);
  assert.match(V.validateMate(Object.assign(clone(ir.mates[0]), { id: 'bad id' }), ir).join(' '), /Mate id/);
  const dup = clone(ir); dup.mates.push(clone(ir.mates[0])); assert.match(V.validateMate(dup.mates[0], dup).join(' '), /more than once/);
  assert.equal(V.validateMate({ id: 'F', type: 'fixed', a: { instance: 'block', ref: 'bottom' }, b: null }, ir).length, 0);
});

test('instance validation and removal rules', () => {
  assert.deepEqual(V.validateInstance(ir.instances[1], ir), []);
  const i = clone(ir.instances[1]); i.pose.rotation = [[1, 0, 0], [0, 1, 0], [0, 0, -1]];
  assert.match(V.validateInstance(i, ir).join(' '), /proper rotation/);
  const j = clone(ir.instances[1]); j.pose.position = [1, 'x', 3]; assert.match(V.validateInstance(j, ir).join(' '), /three numbers/);
  const k = clone(ir.instances[0]); k.config = 'Huge'; assert.match(V.validateInstance(k, ir).join(' '), /not offered/);
  assert.equal(V.canRemoveComponent(ir, 'PIN').ok, false);
  assert.match(V.canRemoveComponent(ir, 'PIN').reason, /1 instance uses this component/);
  assert.equal(V.canRemoveComponent(Object.assign(clone(ir), { instances: [] }), 'PIN').ok, true);
  assert.deepEqual(V.matesUsing(ir, 'pin'), ['M1', 'M2']);
  assert.deepEqual(V.instanceCounts([{ component: 'B' }, { component: 'B' }, { component: 'W' }]), { B: 2, W: 1 });
});

test('new rows, library components, incomplete mates and the analyzable plan', () => {
  const inst = V.newInstance(ir, 'PIN'); assert.equal(inst.id, 'pin_1'); assert.ok(V.isProperRotation(inst.pose.rotation)); assert.deepEqual(inst.pose.position, [0, 0, 0]);
  const mate = V.newMate(ir); assert.equal(mate.id, 'M3'); assert.equal(V.mateIncomplete(mate), true);
  const c = V.componentFromLibrary(ir, { name: 'Bracket v2.SLDPRT', path: 'C:\\lib\\Bracket v2.SLDPRT', kind: 'part' });
  assert.equal(c.id, 'Bracket_v2'); assert.equal(c.source_kind, 'part'); assert.deepEqual(c.references, []);
  assert.equal(V.componentFromLibrary(ir, { name: 'S.SLDASM', path: 'p', kind: 'assembly' }).source_kind, 'assembly');
  const withDup = clone(ir); withDup.components.push({ id: 'Bracket_v2' });
  assert.equal(V.componentFromLibrary(withDup, { name: 'Bracket v2.SLDPRT', path: 'p', kind: 'part' }).id, 'Bracket_v2_1');
  const draft = clone(ir); draft.mates.push(mate, { id: 'F1', type: 'fixed', a: { instance: 'block', ref: 'bottom' }, b: { instance: '', ref: '' } });
  const plan = V.analyzablePlan(draft);
  assert.equal(plan.skipped, 1); assert.equal(plan.ir.mates.length, 3); assert.equal(plan.ir.mates[2].b, null);
  assert.equal(draft.mates.length, 4);
});

test('findings grouping and tones', () => {
  const g = V.groupFindings([{ entity: 'a', code: 'X' }, { entity: 'a', code: 'Y' }, { entity: '', code: 'Z' }, { code: 'W' }]);
  assert.equal(g.byEntity.a.length, 2); assert.equal(g.general.length, 2);
  assert.equal(V.findingTone('error'), 'err'); assert.equal(V.findingTone('warning'), 'warn'); assert.equal(V.findingTone('info'), 'steel');
});

test('interference rows: unintended vs documented, native text', () => {
  const ref = [{ a: 'a', b: 'b', volume_mm3: 6000, status: 'interference' }, { a: 'c', b: 'd', volume_mm3: 12, status: 'press_fit' }, { a: 'e', b: 'f', volume_mm3: 0, status: 'contact' }];
  const rows = V.interferenceRows(ref, [{ a: 'b', b: 'a', volume_mm3: 6000 }]);
  assert.deepEqual(rows.map((r) => r.label), ['Unintended overlap', 'Documented press fit', 'Contact only']);
  assert.deepEqual(rows.map((r) => r.tone), ['err', 'warn', 'steel']);
  assert.equal(rows[0].unintended, true);
  assert.equal(V.interferenceRows(null, null), null);
  assert.deepEqual(V.interferenceRows([], []), []);
  assert.match(V.nativeInterferenceText(null), /Not run/);
  assert.match(V.nativeInterferenceText({ count: 2, pairs: [], method: 'GetInterferences' }), /2 interfering pairs/);
  assert.match(V.nativeInterferenceText({ count: 0, pairs: [] }), /No interference found/);
});

test('BOM rows: unknown mass stays unknown, CSV quoting', () => {
  const rows = V.bomRows([{ item: 1, component: 'BOLT', name: 'M8, hex', config: 'Default', quantity: 4, kind: 'part', mass_kg: null, total_mass_kg: null }, { item: 2, component: 'P', quantity: 1, mass_kg: 0.5, total_mass_kg: 0.5 }]);
  assert.equal(rows[0].mass, 'unknown'); assert.equal(rows[0].total, 'unknown'); assert.equal(rows[1].mass, '0.5 kg');
  const csv = V.bomCsv([{ item: 1, component: 'BOLT', name: 'M8, "hex"', config: '', kind: 'generated', quantity: 4, mass_kg: null }]);
  assert.equal(csv.split('\r\n')[0], 'item,component,name,config,kind,quantity,material,part_number,mass_kg,total_mass_kg');
  assert.equal(csv.split('\r\n')[1], '1,BOLT,"M8, ""hex""",,generated,4,,,,');
  assert.equal(V.massText(undefined), 'unknown'); assert.equal(V.massText(NaN), 'unknown');
});

test('checks: sorting and counts never count unknown as pass', () => {
  const checks = [{ id: 'a', status: 'pass', severity: 'low' }, { id: 'b', status: 'unknown', severity: 'high' }, { id: 'c', status: 'fail', severity: 'low' }, { id: 'd', status: 'weird' }];
  assert.deepEqual(V.sortChecks(checks).map((c) => c.id), ['c', 'b', 'd', 'a']);
  assert.deepEqual(V.checkCounts(checks), { pass: 1, fail: 1, unknown: 2, not_applicable: 0 });
  assert.equal(V.checkTone('unknown'), 'warn'); assert.equal(V.checkWord('not_applicable'), 'Not applicable');
});

test('worker options and run reasons', () => {
  const off = V.workerOptions({ solidworks: false, solidworks_reason: 'SolidWorks is not running', mock: true });
  assert.equal(off.find((o) => o.value === 'solidworks').disabled, true);
  assert.match(off.find((o) => o.value === 'solidworks').label, /SolidWorks is not running/);
  assert.equal(off.find((o) => o.value === 'mock').disabled, false);
  assert.equal(V.workerOptions({ solidworks: true, mock: true }).find((o) => o.value === 'solidworks').disabled, false);
  const ok = { cap: { solidworks: false, mock: true }, instanceCount: 2, worker: 'mock' };
  assert.equal(V.runReason(ok), '');
  assert.match(V.runReason(Object.assign({}, ok, { assemblyOff: true })), /MCAGENT_ASSEMBLY=0/);
  assert.match(V.runReason(Object.assign({}, ok, { cap: null })), /Checking/);
  assert.match(V.runReason(Object.assign({}, ok, { instanceCount: 0 })), /Add at least one instance/);
  assert.match(V.runReason(Object.assign({}, ok, { blocking: true })), /blocking findings/);
  assert.match(V.runReason(Object.assign({}, ok, { worker: 'solidworks' })), /SolidWorks is not available/);
  assert.match(V.runReason(Object.assign({}, ok, { offline: true })), /unreachable/);
  assert.equal(V.runReason(Object.assign({}, ok, { active: true, instanceCount: 0 })), '');
});

test('cost: CAD-only run is never shown as $0', () => {
  assert.equal(V.costText(null), 'No API cost (CAD only)');
  assert.equal(V.costText({ actual_usd: 0 }), 'No API cost (CAD only)');
  assert.equal(V.costText({}), 'No API cost (CAD only)');
  assert.equal(V.costText({ actual_usd: 0.42 }), '$0.42 actual');
});

test('progress is monotonic, 99 until done, only from backend progress', () => {
  assert.equal(V.displayPercent(undefined, 'running', null), null);
  assert.equal(V.displayPercent(0.4, 'running', null), 40);
  assert.equal(V.displayPercent(0.3, 'running', 40), 40);
  assert.equal(V.displayPercent(1, 'running', 40), 99);
  assert.equal(V.displayPercent(1, 'completed', 99), 100);
  assert.equal(V.displayPercent(undefined, 'completed', null), 100);
});

test('events: stale seq rejected, secrets stripped, severities', () => {
  let log = [];
  log = V.addEvent(log, { seq: 2, stage: 'build', message: 'ok', status: 'running' });
  log = V.addEvent(log, { seq: 1, stage: 'import', message: 'start' });
  const same = V.addEvent(log, { seq: 2, message: 'dup' });
  assert.equal(same, log); assert.deepEqual(log.map((e) => e.seq), [1, 2]);
  log = V.addEvent(log, { seq: 3, message: 'key sk-abcdefghijkl1234', status: 'failed' });
  assert.equal(log[2].sev, 'error'); assert.ok(!log[2].text.includes('sk-abcdefghijkl1234')); assert.match(log[2].text, /\[redacted\]/);
  assert.equal(V.addEvent(log, { message: 'no seq' }), log);
  assert.equal(V.stripSecrets('Bearer abcdefghijklmnopqrstu'), '[redacted]');
});

test('model source: final only when the server marked it final; a mock preview is labelled', () => {
  assert.equal(V.modelSource(null).kind, 'none');
  const fin = V.modelSource({ state: 'completed', artifacts: [{ kind: 'stl', final: true }] });
  assert.deepEqual([fin.kind, fin.preview, fin.label], ['final', false, 'Final STL (verified)']);
  const pv = V.modelSource({ state: 'completed', artifacts: [{ kind: 'preview_model', preview: true }] });
  assert.equal(pv.kind, 'preview'); assert.equal(pv.label, 'Preview (mock): not a SolidWorks model'); assert.equal(pv.preview, true);
  assert.equal(V.modelSource({ state: 'completed', artifacts: [{ kind: 'stl', final: false }] }).kind, 'none');
  assert.equal(V.modelSource({ state: 'running', artifacts: [] }).kind, 'none');
});

test('artifact rows keep a reason for each missing kind', () => {
  const rows = V.artifactRows({ state: 'completed', artifacts: [{ kind: 'bom_csv', url: '/x/bom' }] });
  const bom = rows.find((r) => r.kind === 'bom_csv'), nat = rows.find((r) => r.kind === 'native');
  assert.equal(bom.url, '/x/bom'); assert.equal(bom.reason, '');
  assert.equal(nat.url, null); assert.match(nat.reason, /reopened/);
});

test('selection and focus targets', () => {
  assert.deepEqual(V.selectionParams({ id: 'r1', rev: 2 }), { run: 'r1', rev: '2' });
  assert.deepEqual(V.selectionParams({ id: '', rev: null }), {});
  assert.deepEqual(V.parseSelection({ run: 'r1', rev: '3' }, null), { id: 'r1', rev: 3 });
  assert.deepEqual(V.parseSelection({}, { id: 'old', rev: 2 }), { id: 'old', rev: 2 });
  assert.deepEqual(V.parseSelection({ run: 'r1', rev: 'x' }, { id: 'old', rev: 2 }), { id: 'r1', rev: null });
  assert.deepEqual(V.focusTarget('instances[pin].pose.position'), { kind: 'instance', id: 'pin', field: 'pose.position' });
  assert.deepEqual(V.focusTarget('mates[M2].offset_mm'), { kind: 'mate', id: 'M2', field: 'offset_mm' });
  assert.deepEqual(V.focusTarget('components[BLOCK]'), { kind: 'component', id: 'BLOCK', field: '' });
  assert.equal(V.focusTarget('unknowns'), null);
});

test('corrections: patch paths, units, required reason, 409 and 422 text', () => {
  const pos = V.buildCorrection({ kind: 'position', id: 'pin', x: '1', y: '2.5', z: '-3', rationale: 'measured' });
  assert.deepEqual(pos.patch, { path: 'instances[pin].pose.position', new: [1, 2.5, -3], rationale: 'measured' });
  const off = V.buildCorrection({ kind: 'offset', id: 'M2', value: '-5', rationale: 'drawing' });
  assert.deepEqual(off.patch, { path: 'mates[M2].offset_mm', new: -5, rationale: 'drawing' });
  const ang = V.buildCorrection({ kind: 'angle', id: 'A1', value: '90', rationale: 'r' });
  assert.equal(ang.patch.path, 'mates[A1].angle_rad'); assert.ok(Math.abs(ang.patch.new - Math.PI / 2) < 1e-12);
  assert.match(V.buildCorrection({ kind: 'position', id: 'pin', x: '1', y: '', z: '3', rationale: 'r' }).errors.join(' '), /three numbers/);
  assert.match(V.buildCorrection({ kind: 'offset', id: 'M2', value: '5', rationale: '  ' }).errors.join(' '), /reason/);
  assert.equal(V.buildCorrection({ kind: 'offset', id: 'M2', value: 'abc', rationale: 'r' }).patch, null);
  assert.match(V.buildCorrection({ kind: '', id: '', rationale: 'r' }).errors.join(' '), /Choose what to correct/);
  const stale = V.correctionError({ status: 409, body: { detail: { detail: 'stale', latest_revision: 4 } } });
  assert.equal(stale.kind, 'stale'); assert.equal(stale.latest, 4); assert.match(stale.text, /revision 4/);
  assert.equal(V.correctionError({ status: 409, body: { detail: 'stale' } }).latest, null);
  const inv = V.correctionError({ status: 422, detail: 'path instances[zz] not found' });
  assert.equal(inv.kind, 'invalid'); assert.match(inv.text, /not found/);
  assert.equal(V.correctionError({ status: 500, detail: 'boom' }).kind, 'error');
});

test('asmapi: URL builders, error detail shapes', () => {
  assert.equal(api.eventsURL('r 1', 5), '/api/assemblies/runs/r%201/events?since=5');
  assert.equal(api.modelURL('r1', 2, false), '/api/assemblies/runs/r1/model.stl?revision=2');
  assert.equal(api.modelURL('r1', 2, true), '/api/assemblies/runs/r1/model.stl?revision=2&preview=1');
  assert.equal(api.artifactURL('r1', 'bom_csv', 1), '/api/assemblies/runs/r1/artifacts/bom_csv?revision=1');
  assert.equal(api.detailOf({ detail: 'plain' }, 'x'), 'plain');
  assert.equal(api.detailOf({ detail: [{ loc: ['body', 'ir', 'x'], msg: 'bad' }] }, 'x'), 'ir.x: bad');
  assert.equal(api.detailOf({ detail: { detail: 'stale', latest_revision: 3 } }, 'x'), 'stale');
  assert.equal(api.detailOf(null, 'fallback'), 'fallback');
});
