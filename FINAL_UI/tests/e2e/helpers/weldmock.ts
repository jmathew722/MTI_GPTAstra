import { Page, Route } from '@playwright/test';
import { bracketStl } from './fixtureStl';
import { drawingPng } from './fixtures';

/**
 * Deterministic stand-in for /api/weldments/* (docs/weldments/API.md) used by the UI contract tests.
 * It exists so the UI's states can be driven exactly (queued, running, needs_input, failed, 409 ...) without a CAD worker.
 * The live spec (37-weldments-live) runs the same UI against the real backend + its mock worker instead.
 * Every response here follows the documented contract; none of it is shown to a user.
 */
export type Phase = 'queued' | 'running' | 'done' | 'done_warn' | 'needs_input' | 'failed' | 'cancelled';
export interface Calls { method: string; url: string; body: any }

const STAGES = ['import', 'extract', 'ir', 'members', 'assemble', 'native_save', 'verify', 'publish'];
const LABELS: Record<string, string> = { import: 'Import', extract: 'Extract', ir: 'Plan', members: 'Members', assemble: 'Assemble', native_save: 'Native save', verify: 'Verify', publish: 'Publish' };

const IR = {
  schema_version: 1, assembly_id: 'FRAME-27x21', units: 'inch',
  members: [{ id: 'RAIL', material: 'ASTM A500 B', qty: 2, finished_length: null, raw_length: null, end_treatment: '', profile: { standard: 'ansi inch', shape: 'square tube', size: '3 x 3 x 0.25' }, evidence: { source: 'fixture' } }],
  instances: [{ instance_id: 'M1', member_id: 'RAIL', start: [0, 0, 0], end: [27, 0, 0], evidence: { source: 'fixture' } }, { instance_id: 'M2', member_id: 'RAIL', start: [0, 21, 0], end: [27, 21, 0] }],
  joints: [{ id: 'J1', a: 'M1', b: 'M3', type: 'butt', weld: { type: 'fillet', size: null, length: null, pitch: null, side: null, process: null, raw: 'F' } }, { id: 'J2', a: 'M2', b: 'M3', type: 'butt', weld: null }],
};

export class WeldMock {
  phase: Phase = 'queued';
  runId = 'wrun00000001';
  source = 'frame-drawing';
  rev = 1;
  latest = 1;
  worker: 'mock' | 'solidworks' = 'mock';
  solidworks = false;
  calls: Calls[] = [];
  created = false;
  conflict = false;           // next corrections POST answers 409
  rev2Length = 28;            // member M1 length in revision 2
  noFinal = false;

  stages(done: number, running: number | null, failed: number | null = null) {
    return STAGES.map((id, i) => ({ id, label: LABELS[id], weight: 1, status: failed === i ? 'failed' : i < done ? 'passed' : running === i ? 'running' : 'pending' }));
  }
  members(rev: number, builtCount: number) {
    const ids = ['M1', 'M2', 'M3', 'M4'];
    return ids.map((id, i) => ({
      id, instance_id: id, profile: 'Square tube', size: '3 x 3 x 0.25', material: i === 3 ? null : 'ASTM A500 B',
      length: id === 'M1' && rev >= 2 ? this.rev2Length : (i < 2 ? 27 : 21), units: 'inch',
      status: i < builtCount ? 'built' : 'pending', preview_url: i < builtCount ? `/api/weldments/runs/${this.runId}/members/${id}.stl?revision=${rev}` : null, evidence: { page: i < 2 ? 1 : 2, bbox: [0.1, 0.2, 0.3, 0.4], text: 'TS 3x3x1/4 L=' + (i < 2 ? 27 : 21) },
    }));
  }
  artifacts(phase: Phase, rev: number) {
    const base = `/api/weldments/runs/${this.runId}/artifacts`;
    const a = (id: string, kind: string, name: string, extra: any = {}) => ({ id, kind, name, size: 2048, sha256: id.padEnd(64, 'a'), url: `${base}/${id}?revision=${rev}`, final: false, preview: false, ...extra });
    const arts: any[] = [a('src', 'source', 'frame-drawing.pdf'), a('ext', 'extraction', 'extraction.json'), a('ir1', 'ir', 'ir.json')];
    if (phase === 'running') { arts.push(a('mp1', 'member_preview', 'M1.stl', { preview: true }), a('mp2', 'member_preview', 'M2.stl', { preview: true })); }
    if (phase === 'done' || phase === 'done_warn') {
      arts.push(a('nat', 'native', 'frame.SLDPRT', { final: true }), a('cutc', 'cut_list_csv', 'cut_list.csv'), a('cutj', 'cut_list_json', 'cut_list.json'),
        a('val', 'validation_report', 'validation.json'), a('log1', 'log', 'run.log'));
      if (!this.noFinal) arts.push(a('stl1', 'stl', 'frame.stl', { final: true }));
    }
    return arts;
  }
  snapshot(revision?: number) {
    const rev = revision || this.latest;
    const p = this.phase;
    const base: any = {
      run_id: this.runId, revision: rev, latest_revision: this.latest, revisions: Array.from({ length: this.latest }, (_, i) => i + 1), source_name: this.source,
      source_sha256: 'ab'.repeat(32), pages: 2, progress: null, elapsed_s: 12, eta_s: null, cost: { actual_usd: null, estimated_usd: 0.12, rate_date: null },
      members: [], joints: [], cut_list: [], validation: null, needs_input: [], artifacts: this.artifacts(p, rev), warnings: [], error: null, sequence: 5,
      worker: { kind: this.worker, connected: true, queue: 0 }, native: null, state: p === 'done_warn' ? 'completed_with_warnings' : p === 'done' ? 'completed' : p,
    };
    if (p === 'queued') base.stages = this.stages(0, null);
    if (p === 'running') Object.assign(base, { stages: this.stages(3, 3), progress: 0.45, eta_s: null, members: this.members(rev, 2), cost: { actual_usd: null, estimated_usd: 0.12, rate_date: null } });
    if (p === 'needs_input') Object.assign(base, { stages: this.stages(3, null, 3).map((s) => (s.status === 'failed' ? { ...s, status: 'blocked' } : s)), members: this.members(rev, 0),
      needs_input: [{ field_path: 'members[M4].material', question: 'Material for member M4?', evidence: { page: 2, text: 'M4 material not stated' } }, { field_path: 'joints[J1].weld.size', question: 'Weld size at joint J1?', evidence: null },
        { field_path: 'members[M5].profile', question: 'Profile (standard / shape / size) of member M5 is not specified.', evidence: { source: 'drawing', page: null, raw_text: '' } },
        { field_path: 'instances[M5-1].start/end', question: 'Start and end points of M5-1 are not given.', evidence: null }] });
    if (p === 'failed') Object.assign(base, { stages: this.stages(5, null, 5), error: { stage: 'native_save', message: 'Worker lost the SolidWorks session key sk-abcdefghijkl1234' }, members: this.members(rev, 4) });
    if (p === 'cancelled') Object.assign(base, { stages: this.stages(3, null), members: this.members(rev, 2) });
    if (p === 'done' || p === 'done_warn') {
      const checks = [
        { id: 'chk-count', entity: 'assembly', expected: 4, observed: 4, units: 'members', tol: 0, status: 'pass', severity: 'critical', evidence: { page: 1 } },
        { id: 'chk-m1-len', entity: 'M1', expected: rev >= 2 ? this.rev2Length : 27, observed: rev >= 2 ? this.rev2Length : 27, units: 'inch', tol: 0.01, status: 'pass', severity: 'critical', evidence: { page: 1, text: 'L=27' } },
        { id: 'chk-m2-len', entity: 'M2', expected: 27, observed: p === 'done_warn' ? 26.9 : 27, units: 'inch', tol: 0.01, status: p === 'done_warn' ? 'fail' : 'pass', severity: 'minor', evidence: null },
        { id: 'chk-weld', entity: 'J1', expected: 'fillet size stated', observed: null, units: '', tol: null, status: 'unknown', severity: 'major', evidence: null },
      ];
      Object.assign(base, {
        stages: this.stages(8, null), progress: 1, elapsed_s: 94, cost: { actual_usd: 0.0731, estimated_usd: 0.12, rate_date: '2026-11-30' }, members: this.members(rev, 4),
        joints: [{ id: 'J1', a: 'M1', b: 'M3', type: 'butt', weld: { type: 'fillet', size: null, length: null, pitch: null, side: null, process: null, raw: 'F' }, status: 'built', evidence: { page: 2, text: 'fillet symbol' } },
          { id: 'J2', a: 'M2', b: 'M3', type: 'butt', weld: null, status: 'built', evidence: null }],
        cut_list: [
          { id: 'c1', members: ['M1'], description: 'Rail', profile: 'Square tube', size: '3 x 3 x 0.25', material: 'ASTM A500 B', quantity: 1, raw_length: null, finished_length: rev >= 2 ? this.rev2Length : 27, units: 'inch', angles: [0, 0], status: 'pass' },
          { id: 'c2', members: ['M2'], description: 'Rail', profile: 'Square tube', size: '3 x 3 x 0.25', material: 'ASTM A500 B', quantity: 1, raw_length: null, finished_length: 27, units: 'inch', angles: [0, 0], status: 'pass' },
          { id: 'c3', members: ['M3', 'M4'], description: 'Cross bar', profile: 'Square tube', size: '3 x 3 x 0.25', material: null, quantity: 2, raw_length: null, finished_length: 21, units: 'inch', angles: [0, 0], status: 'unknown' },
        ],
        validation: { checks, coverage: p === 'done_warn' ? 0.75 : 1, score: p === 'done_warn' ? 71.5 : 88, provisional: p === 'done_warn', critical_failed: false, rubric_version: 'weld-v1',
          categories: [{ name: 'Extraction', weight: 15, score: 15, evaluated: 4, total: 4 }, { name: 'Member geometry', weight: 25, score: 22, evaluated: 4, total: 4 }, { name: 'Joint and trim conformance', weight: 15, score: null, evaluated: 0, total: 2 }] },
        native: { type: 'SLDPRT', reopened: true, bodies: 4, sha256: 'cd'.repeat(32) },
        warnings: p === 'done_warn' ? ['Weld size not stated at J1 and J2; no bead was modelled.'] : [],
      });
    }
    return base;
  }
  last(method: string, match: RegExp) { return [...this.calls].reverse().find((c) => c.method === method && match.test(c.url)); }
}

export async function installWeldMock(page: Page, m = new WeldMock()): Promise<WeldMock> {
  const stl = bracketStl();
  const png = drawingPng(800, 560, 3);
  await page.route(/\/api\/weldments\//, async (route: Route) => {
    const req = route.request();
    const url = new URL(req.url());
    const p = url.pathname.replace('/api/weldments', '');
    const method = req.method();
    let body: any = null;
    try { body = req.postData() ? JSON.parse(req.postData()!) : null; } catch { body = req.postData(); }
    m.calls.push({ method, url: url.pathname + url.search, body });
    const json = (o: any, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(o) });
    if (p === '/capability') return json({ solidworks: m.solidworks, mock: true, profile_library: true, flag: true, store_root: 'C:\\SolidFlow\\data\\weldments' });
    if (p === '/runs' && method === 'POST') { m.created = true; m.phase = 'queued'; m.rev = m.latest = 1; return json({ run_id: m.runId, revision: 1, state: 'queued' }); }
    if (p === '/runs' && method === 'GET') {
      if (!m.created) return json([]);
      const s = m.snapshot();
      return json([{ run_id: m.runId, revision: m.latest, source_name: m.source, state: s.state, created_at: '2026-12-01T10:00:00Z', member_count: 4, score: s.validation ? s.validation.score : null, cost_usd: null, worker: m.worker }]);
    }
    let mm = /^\/runs\/([^/]+)$/.exec(p);
    if (mm && method === 'GET') {
      if (mm[1] !== m.runId || !m.created) return json({ detail: 'unknown run' }, 404);
      const rv = url.searchParams.get('revision');
      return json(m.snapshot(rv ? parseInt(rv, 10) : undefined));
    }
    mm = /^\/runs\/([^/]+)\/events$/.exec(p);
    if (mm) {
      const since = parseInt(url.searchParams.get('since') || '0', 10);
      const ev = { run_id: m.runId, revision: m.latest, seq: since + 1, ts: '2026-12-01T10:00:0' + ((since + 1) % 10) + 'Z', stage: 'members', status: 'running', state: m.snapshot().state, member_id: 'M' + (((since) % 4) + 1), progress: { done: 2, total: 4 }, message: 'event ' + (since + 1), artifact_ids: [], cost: { actual_usd: null } };
      return route.fulfill({ status: 200, headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' }, body: `id: ${ev.seq}\ndata: ${JSON.stringify(ev)}\n\n` });
    }
    mm = /^\/runs\/([^/]+)\/cancel$/.exec(p);
    if (mm && method === 'POST') { m.phase = 'cancelled'; return json({ state: 'cancelled' }); }
    mm = /^\/runs\/([^/]+)\/retry$/.exec(p);
    if (mm && method === 'POST') { m.latest += 1; m.phase = 'queued'; return json({ run_id: m.runId, revision: m.latest, state: 'queued' }); }
    mm = /^\/runs\/([^/]+)\/corrections$/.exec(p);
    if (mm && method === 'POST') {
      if (m.conflict) { m.conflict = false; return json({ detail: 'base_revision 1 is stale', latest_revision: m.latest + 1 }, 409); }
      if (!body || !Array.isArray(body.patches) || !body.patches.length) return json({ detail: 'no patches' }, 422);
      m.latest += 1; m.phase = 'queued';
      return json({ run_id: m.runId, revision: m.latest, state: 'queued', invalidated: ['members', 'assemble', 'native_save', 'verify', 'publish'], full_rebuild: false });
    }
    if (/\/model\.stl$/.test(p)) {
      if (m.phase !== 'done' && m.phase !== 'done_warn' || m.noFinal) return json({ reason: 'No verified final STL for this revision.' }, 404);
      return route.fulfill({ status: 200, contentType: 'model/stl', body: stl });
    }
    if (/\/members\/[^/]+\.stl$/.test(p)) return route.fulfill({ status: 200, contentType: 'model/stl', body: stl });
    if (/\/source\/page\/\d+\.png$/.test(p)) return route.fulfill({ status: 200, contentType: 'image/png', body: png });
    mm = /^\/runs\/([^/]+)\/artifacts\/([^/]+)$/.exec(p);
    if (mm && mm[2] === 'ir1') return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(IR) });
    if (mm) return route.fulfill({ status: 200, contentType: 'application/json', headers: { 'content-disposition': 'attachment; filename="' + mm[2] + '.json"' }, body: JSON.stringify({ artifact: mm[2], members: ['M1', 'M2'], note: 'sk-abcdefghijkl1234' }) });
    return json({ detail: 'not found' }, 404);
  });
  return m;
}
