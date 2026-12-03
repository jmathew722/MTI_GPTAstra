import { test, expect, Page, APIRequestContext } from '@playwright/test';
import * as crypto from 'crypto';
import * as fs from 'fs';
import * as path from 'path';
import { boot, watchConsole } from '../helpers/app';
import { pngFile } from '../helpers/fixtures';

/**
 * The same UI against the REAL weldments backend and its mock worker. Runs are created from the backend's hand-authored fixture IR
 * (`ir` in POST /runs), so there is NO extraction and NO paid API call. Skipped when the server has no /api/weldments.
 * What this proves: the UI shows exactly what the backend published (hashes match, no stale or invented artifacts).
 * It does not prove real CAD output: that needs the SolidWorks worker (see docs/weldments/UI.md).
 *
 * A drawing-driven run (UI Run Pipeline on an imported image) calls the extractor, which is paid: it only runs with WELD_LIVE_EXTRACT=1.
 */
const FIX = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../helpers/weld_frame_ir.json'), 'utf8'));
const SHOTS = process.env.WELD_SHOTS ? path.resolve(process.env.WELD_SHOTS) : '';
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, name + '.png') });
}
const sha = (b: Buffer) => crypto.createHash('sha256').update(b).digest('hex');
const TERMINAL = /Completed|Failed|Cancelled|Needs input/;

async function createFixtureRun(request: APIRequestContext, ir: any, worker = 'mock') {
  const r = await request.post('/api/weldments/runs', { data: { ir, worker, options: { export_stl: true, export_cut_list: true, native_mode: 'auto' } } });
  expect(r.ok(), await r.text()).toBe(true);
  return (await r.json()).run_id as string;
}
async function settle(request: APIRequestContext, runId: string, seconds = 120) {
  for (let i = 0; i < seconds; i++) {
    const s = await (await request.get(`/api/weldments/runs/${runId}`)).json();
    if (!['queued', 'running'].includes(s.state)) return s;
    await new Promise((res) => setTimeout(res, 1000));
  }
  throw new Error('run did not finish');
}

test.describe('Weldments live (real backend, mock worker, fixture IR)', () => {
  test.beforeEach(async ({ request }) => {
    const r = await request.get('/api/weldments/capability');
    test.skip(!r.ok(), 'the server has no /api/weldments backend: live weldment checks are pending');
  });

  // The mock worker always runs. The SolidWorks worker drives the real application on this machine (no API cost, fixture plan):
  // it runs only with WELD_LIVE_SW=1, because it opens and saves documents in the SolidWorks session that is running.
  const WORKERS = ['mock', ...(process.env.WELD_LIVE_SW === '1' ? ['solidworks'] : [])];
  for (const worker of WORKERS) test(`37a [${worker}] fixture run: the UI equals the backend, final STL is byte-identical to the registered artifact, every artifact matches its hash`, async ({ page, request }) => {
    test.setTimeout(worker === 'solidworks' ? 900_000 : 240_000);
    const bad = watchConsole(page);
    const runId = await createFixtureRun(request, FIX.frame, worker);
    const snap = await settle(request, runId, worker === 'solidworks' ? 840 : 120);
    expect(['completed', 'completed_with_warnings'], JSON.stringify(snap.error || snap.warnings)).toContain(snap.state);
    expect(snap.worker.kind).toBe(worker);
    await boot(page, `#/weldments?run=${runId}`);
    const label: Record<string, string> = { completed: 'Completed', completed_with_warnings: 'Completed with warnings' };
    await expect(page.locator('#wf-chip-run .chip-v')).toContainText(label[snap.state], { timeout: 20_000 });
    if (worker === 'mock') await expect(page.locator('#page-weldments .wf-notice')).toContainText('Mock worker');          // our banner: never passed off as real CAD
    await expect(page.locator('#wf-panel tr[data-member]')).toHaveCount(snap.members.length);
    // fixture expectations, computed from the fixture's own dimensions (27 x 21 frame, one cross bar): 5 pieces
    expect(snap.members.length).toBe(5);
    const stlArt = snap.artifacts.find((a: any) => a.kind === 'stl' && a.final);
    if (worker === 'solidworks') expect(stlArt, 'the SolidWorks worker publishes a verified final STL').toBeTruthy();
    if (stlArt) {
      // a worker that really saved + reopened a native model: the displayed STL is the registered final one
      await expect(page.locator('#wf-model-badge')).toHaveText(/^Final STL \(verified\)( · material not verified)?$/, { timeout: 30_000 });   // the fixture IR names no material, so the badge honestly adds that the material is not verified
      const body = await (await request.get(`/api/weldments/runs/${runId}/model.stl?revision=${snap.revision}`)).body();
      expect(sha(body)).toBe(stlArt.sha256);
      await expect(page.locator('#wf-swap')).toBeEnabled();
      await shot(page, 'live-' + worker + '-workspace-final');
      await page.click('#wf-swap');
      await expect(page.locator('.wf-split')).toHaveAttribute('data-swap', 'true');
      const a = (await page.locator('#wf-p-model').boundingBox())!, b = (await page.locator('#wf-p-draw').boundingBox())!;
      expect(a.x).toBeLessThan(b.x);
      await shot(page, 'live-' + worker + '-final-stl-swapped');
      await page.click('#wf-swap');
    } else {
      // the mock worker never makes native CAD, so it never publishes a final STL: the UI must say preview, keep Swap off, offer no STL export
      const missing = await request.get(`/api/weldments/runs/${runId}/model.stl?revision=${snap.revision}`);
      expect(missing.status()).toBe(404);
      await expect(page.locator('#wf-model-badge')).toHaveText('Preview: not final', { timeout: 30_000 });
      await expect(page.locator('#wf-swap')).toBeDisabled();
      await expect(page.locator('#wf-panel tr[data-member="Rail-1"] input[type="checkbox"]')).toBeEnabled();     // per-member preview meshes: highlight and isolate work
      await page.click('#wf-panel tr[data-member="Rail-1"] .wf-link');
      await expect(page.locator('#wf-panel tr[data-member="Rail-1"]')).toHaveAttribute('aria-selected', 'true');
      await page.click('#wf-panel tr[data-member="Rail-1"] button:has-text("Isolate")');
      await expect(page.locator('#wf-panel tr[data-member="Rail-1"] button:has-text("Show all")')).toBeVisible();
      await shot(page, 'live-' + worker + '-workspace-preview');
      await page.click('#wf-panel tr[data-member="Rail-1"] button:has-text("Show all")');
    }
    if (worker === 'mock') await expect(page.locator('#page-weldments .wf-notice')).toContainText('MOCK worker');            // the backend's own honesty warning is shown
    for (const t of ['members', 'joints', 'cutlist', 'validation', 'logs']) { await page.click('#wf-tab-' + t); await expect(page.locator('#wf-panel')).toBeVisible(); }
    await page.click('#wf-tab-cutlist');
    await expect(page.locator('#wf-cut-total')).toContainText('Total quantity ' + snap.cut_list.reduce((n: number, r: any) => n + r.quantity, 0));
    await page.click('#wf-tab-validation');
    await shot(page, 'live-workspace-validation');
    // results page for the same run; every registered artifact downloads with the hash and size its manifest states
    await page.click('#wf-open-results');
    await expect(page.locator('#wfr-run')).toHaveValue(runId);
    for (const art of snap.artifacts) {
      const res = await request.get(art.url);
      expect(res.ok(), art.name).toBe(true);
      const buf = await res.body();
      expect(sha(buf), 'sha256 of ' + art.name).toBe(art.sha256);
      expect(buf.length, 'size of ' + art.name).toBe(art.size);
    }
    for (const t of ['extraction', 'members', 'assembly', 'cutlist', 'model', 'specs', 'scoring', 'corrections', 'exports', 'logs']) {
      await page.click('#wfr-tab-' + t);
      await expect(page.locator('#wfr-body')).not.toBeEmpty();
    }
    await page.click('#wfr-tab-scoring'); await shot(page, 'live-results-scoring');
    await page.click('#wfr-tab-model'); await shot(page, 'live-results-model-check');
    await page.click('#wfr-tab-exports'); await shot(page, 'live-results-exports');
    if (stlArt) await expect(page.locator('#wfr-body tr[data-kind="stl"] a[download]')).toHaveAttribute('href', new RegExp(stlArt.id));
    else { await expect(page.locator('#wfr-body tr[data-kind="stl"] a')).toHaveCount(0); await expect(page.locator('#wfr-body tr[data-kind="stl"] button')).toBeDisabled(); }
    expect(bad.filter((m) => !/409|404/.test(m))).toEqual([]);
  });

  test('37b the incomplete fixture can never pass: the UI shows needs_input / failed, never a final model or a success state', async ({ page, request }) => {
    test.setTimeout(120_000);
    const runId = await createFixtureRun(request, FIX.incomplete);
    const snap = await settle(request, runId);
    expect(['needs_input', 'failed']).toContain(snap.state);
    await boot(page, `#/weldments?run=${runId}`);
    await expect(page.locator('#wf-chip-run .chip-v')).toContainText(snap.state === 'failed' ? 'Failed' : 'Needs input', { timeout: 20_000 });
    await expect(page.locator('#wf-model-badge')).not.toHaveText('Final STL (verified)');
    await expect(page.locator('#wf-swap')).toBeDisabled();
    if (snap.state === 'needs_input') { await expect(page.locator('#wf-need')).toBeVisible(); await shot(page, 'live-needs-input'); }
    await page.goto(`/#/weldresults?run=${runId}`);
    await page.reload();
    await page.click('#wfr-tab-exports');
    await expect(page.locator('#wfr-body tr[data-kind="stl"] a')).toHaveCount(0);
    await expect(page.locator('#wfr-body tr[data-kind="native"] a')).toHaveCount(0);
  });

  test('37c a correction creates revision 2 on the real backend and revision 1 stays intact', async ({ page, request }) => {
    test.setTimeout(240_000);
    const runId = await createFixtureRun(request, FIX.frame);
    const s1 = await settle(request, runId);
    await boot(page, `#/weldresults?run=${runId}&rev=1`);
    await page.click('#wfr-tab-corrections');
    await expect(page.locator('#wfr-c-path option[value="instances[Rail-1].end[0]"]')).toHaveCount(1, { timeout: 20_000 });   // fields come from the plan's own ir artifact
    await page.selectOption('#wfr-c-path', 'instances[Rail-1].end[0]');
    const cur = Number(await page.inputValue('#wfr-c-old'));
    expect(cur).toBeGreaterThan(0);
    await page.fill('#wfr-c-new', String(cur + 1));
    await page.fill('#wfr-c-why', 'live test: lengthen rail by 1 inch');
    await page.click('#wfr-add');
    await page.click('#wfr-submit');
    await expect(page.locator('#wfr-rev')).toHaveValue('2', { timeout: 60_000 });
    const s2 = await settle(request, runId);
    expect(s2.revision).toBe(2);
    expect(s2.members.find((x: any) => x.instance_id === 'Rail-1').length).toBeCloseTo(s1.members.find((x: any) => x.instance_id === 'Rail-1').length + 1, 3);
    const r1 = await (await request.get(`/api/weldments/runs/${runId}?revision=1`)).json();
    expect(r1.revision).toBe(1);
    expect(r1.members.find((x: any) => x.instance_id === 'Rail-1').length).toBe(s1.members.find((x: any) => x.instance_id === 'Rail-1').length);   // revision 1 was not overwritten
    expect(r1.artifacts.find((a: any) => a.kind === 'stl')?.sha256).toBe(s1.artifacts.find((a: any) => a.kind === 'stl')?.sha256);
    await shot(page, 'live-results-corrections');
  });

  test('37d part pages never show weldment runs, and the weldment results page never shows part runs', async ({ page, request }) => {
    const runs = await (await request.get('/api/weldments/runs')).json();
    await boot(page, '#/results');
    for (const r of runs) await expect(page.locator('#page-results')).not.toContainText(r.run_id);
    await page.goto('/#/weldresults');
    await expect(page.locator('#page-weldresults')).toBeVisible();
    const hist = await (await request.get('/api/run-history')).json();
    for (const r of (hist.runs || []).slice(0, 5)) await expect(page.locator('#page-weldresults')).not.toContainText(String(r.part));
  });

  test('37e UI Run Pipeline on an imported drawing (extraction is paid: opt-in with WELD_LIVE_EXTRACT=1)', async ({ page }) => {
    test.skip(process.env.WELD_LIVE_EXTRACT !== '1', 'drawing-driven runs call the extractor (paid API); pending authorization');
    test.setTimeout(300_000);
    await boot(page, '#/weldments');
    await page.setInputFiles('#wf-file', pngFile('live-frame.png', 11));
    await expect(page.locator('#wf-run')).toHaveAttribute('aria-disabled', 'false');
    await page.click('.wf-adv summary');
    await page.selectOption('#wf-worker', 'mock');
    await page.click('#wf-run');
    await expect(page.locator('#wf-chip-run .chip-v')).toContainText(TERMINAL, { timeout: 240_000 });
  });
});
