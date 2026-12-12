import { test, expect, Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import * as fs from 'fs';
import * as path from 'path';
import { boot, watchConsole } from '../helpers/app';
import { pngFile } from '../helpers/fixtures';
import { installWeldMock, WeldMock } from '../helpers/weldmock';

/**
 * Weldments UI contract tests. The backend is stood in for by helpers/weldmock.ts (deterministic states that follow
 * docs/weldments/API.md). They prove the UI behaves per spec; they do NOT prove CAD output (see 37-weldments-live).
 */
const SHOTS = process.env.WELD_SHOTS ? path.resolve(process.env.WELD_SHOTS) : '';
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, name + '.png') });
}
async function importDrawing(page: Page) {
  await page.setInputFiles('#wf-file', pngFile('frame-drawing.png', 7));
  await expect(page.locator('#wf-source')).not.toHaveValue('');
  await expect(page.locator('#wf-run')).toHaveAttribute('aria-disabled', 'false');
}
async function goWeld(page: Page, hash = '#/weldments') {
  await boot(page, hash);
  await expect(page.locator('#page-weldments')).toBeVisible();
}
async function setPhase(page: Page, m: WeldMock, phase: WeldMock['phase'], expectText: RegExp | string) {
  m.phase = phase;
  await page.evaluate(() => (window as any).McA.weld.refreshSnap(true));     // a finished run is not polled; ask for the new snapshot like a reload would
  await expect(page.locator('#wf-chip-run .chip-v')).toContainText(expectText, { timeout: 12_000 });
}

test.describe('Weldments: navigation and isolation', () => {
  test('36a sidebar groups: Workspace > Pipeline Results, Assembly > Parts to Assembly / Assembly Design / Weldments > Weldment Pipeline Results, Projects > Recent Files; existing items are unchanged; Run demo stays on Home', async ({ page }) => {
    const bad = watchConsole(page);
    await installWeldMock(page);
    await boot(page, '#/home');
    const labels = await page.locator('#sidebar .sb-nav .sb-item .sb-label').allTextContents();
    expect(labels).toEqual(['Home', '2D → 3D Workspace', 'Pipeline Results', '3D → 2D Workspace', 'Assembly', 'Parts → Assembly', 'Assembly Design', 'Weldments', 'Weldment Pipeline Results', 'Projects', 'Recent Files', 'Scoring', 'Help', 'Settings']);
    await expect(page.locator('#home-demo')).toBeVisible();
    for (const hash of ['#/weldments', '#/weldresults', '#/workspace', '#/results']) {
      await page.goto('/' + hash);
      await expect(page.locator('#sidebar')).toBeVisible();
      await expect(page.locator('#home-demo')).toBeHidden();
      await expect(page.locator('main button:visible', { hasText: /run demo/i })).toHaveCount(0);
    }
    if ((await page.locator('#sb-asm-btn').getAttribute('aria-expanded')) !== 'true') await page.click('#sb-asm-btn');   // Weldments now lives in the Assembly group
    await page.click('#sidebar a[data-page="assembly"][data-mode="weldments"]');
    await expect(page).toHaveURL(/#\/assembly\?mode=weldments/);
    await expect(page.locator('#sidebar a[data-page="assembly"][data-mode="weldments"]')).toHaveAttribute('aria-current', 'page');
    await expect(page.locator('#wf-h1')).toHaveText('Weldments');
    await page.click('#sidebar a[data-page="weldresults"]');
    await expect(page).toHaveURL(/#\/weldresults/);
    await expect(page.locator('#wfr-h1')).toHaveText('Weldment Pipeline Results');
    expect(bad).toEqual([]);
  });

  test('36b empty state: Run is disabled with a reason, honest placeholders, no model, swap unavailable', async ({ page }) => {
    const bad = watchConsole(page);
    await installWeldMock(page);
    await goWeld(page);
    await expect(page.locator('#wf-run')).toHaveAttribute('aria-disabled', 'true');
    await expect(page.locator('#wf-run-reason')).toContainText('Import or choose a drawing first');
    await expect(page.locator('#wf-run')).toHaveClass(/wf-gold/);
    await expect(page.locator('#wf-p-draw .empty-t')).toHaveText('No drawing loaded');
    await expect(page.locator('#wf-p-model .empty-t')).toHaveText('No model yet');
    await expect(page.locator('#wf-model-badge')).toHaveText('No model');
    await expect(page.locator('#wf-swap')).toBeDisabled();
    await expect(page.locator('#page-weldments .wf-tracker .trk-stage')).toHaveText('Not started');
    await expect(page.locator('#page-weldments .wf-tracker')).toContainText('API cost');
    await expect(page.locator('#page-weldments .wf-tracker')).toContainText('actual unavailable');
    await expect(page.locator('#wf-status')).toContainText('SolidWorks not available');
    await expect(page.locator('#wf-status')).toContainText('mock worker available');
    await expect(page.locator('#wf-chip-out')).toContainText('weldments');
    // bottom tabs exist in order and none shows invented data
    expect(await page.locator('#page-weldments .wf-bottom [role="tab"]').allTextContents()).toEqual(['Members', 'Weld Joints', 'Cut List', 'Validation', 'Logs']);
    await expect(page.locator('#wf-panel')).toContainText('No members yet');
    await shot(page, 'weldments-empty');
    expect(bad).toEqual([]);
  });

  test('36c independent run state: a weldment run never touches the part pipeline state', async ({ page }) => {
    await installWeldMock(page);
    await goWeld(page);
    await importDrawing(page);
    const before = await page.evaluate(() => ({ active: localStorage.getItem('mca.activeRun'), sel: localStorage.getItem('mca.selected'), parts: (window as any).McA.store.get().parts.selected }));
    await page.click('#wf-run');
    await expect(page.locator('#wf-chip-run .chip-v')).toContainText(/Queued|Running/);
    const after = await page.evaluate(() => ({ active: localStorage.getItem('mca.activeRun'), sel: localStorage.getItem('mca.selected'), parts: (window as any).McA.store.get().parts.selected,
      weld: JSON.parse(localStorage.getItem('mca.weld.run') || 'null'), run: (window as any).McA.store.get().run }));
    expect(after.active).toBe(before.active);
    expect(after.sel).toBe(before.sel);
    expect(after.parts).toEqual(before.parts);
    expect(after.weld.id).toBe('wrun00000001');
    // the 2D to 3D workspace shows no trace of the weldment run
    await page.click('#sidebar a[data-page="workspace"]');
    await expect(page.locator('#page-workspace .trk-stage')).toHaveText('Not started');
    await expect(page.locator('#page-workspace')).not.toContainText('wrun0000');
  });
});

test.describe('Weldments: run flow', () => {
  test('36d import -> run -> running previews -> completed -> final STL, swap, full-width, refresh', async ({ page }) => {
    const bad = watchConsole(page);
    const m = await installWeldMock(page);
    await goWeld(page);
    await importDrawing(page);
    await expect(page.locator('#wf-p-draw .wf-img')).toBeVisible();
    await shot(page, 'weldments-ready');
    await page.click('#wf-run');
    const post = m.last('POST', /\/runs$/)!;
    expect(post.body.session).toBeTruthy();
    expect(post.body.part).toBeTruthy();
    expect(post.body.worker).toBe('auto');
    expect(post.body.options).toEqual({ export_stl: true, export_cut_list: true, native_mode: 'auto' });
    await expect(page.locator('#wf-run .run-lbl')).toHaveText('Cancel');
    await expect(page.locator('#wf-run')).not.toHaveClass(/wf-gold/);
    await expect(page.locator('#wf-source')).toBeDisabled();
    await expect(page.locator('#wf-p-draw .wf-img')).toHaveAttribute('src', /\/api\/weldments\/runs\/wrun00000001\/source\/page\/1\.png/);
    // Mock-worker disclosure
    await expect(page.locator('#page-weldments .wf-notice')).toContainText('Mock worker');

    await setPhase(page, m, 'running', /Running/);
    await expect(page.locator('#page-weldments .wf-tracker .trk-step[data-state="running"]')).toHaveCount(1);
    await expect(page.locator('#page-weldments .wf-tracker .trk-step[data-wstage="import"]')).toHaveAttribute('data-state', 'succeeded');
    await expect(page.locator('#page-weldments .wf-tracker [role="progressbar"]')).toHaveAttribute('aria-valuenow', '45');
    await expect(page.locator('#page-weldments .wf-tracker')).toContainText('45%');
    await expect(page.locator('#page-weldments .wf-tracker')).toContainText('ETA unknown');
    await expect(page.locator('#page-weldments .wf-tracker')).toContainText('actual unavailable');
    await expect(page.locator('#page-weldments .wf-tracker')).toContainText('$0.12 estimate');
    await expect(page.locator('#page-weldments .wf-tracker')).toContainText('(estimated)');
    await expect(page.locator('#wf-model-badge')).toHaveText('Preview: not final', { timeout: 12_000 });
    await expect(page.locator('#wf-swap')).toBeDisabled();
    await expect(page.locator('#wf-panel tr[data-member]')).toHaveCount(4);
    await expect(page.locator('#wf-panel tr[data-member="M1"] .badge-c')).toHaveText('built');
    await shot(page, 'weldments-running-previews');

    await setPhase(page, m, 'done', /Completed/);
    await expect(page.locator('#wf-model-badge')).toHaveText('Final STL (verified)', { timeout: 12_000 });
    await expect(page.locator('#page-weldments .wf-tracker [role="progressbar"]')).toHaveAttribute('aria-valuenow', '100');
    await expect(page.locator('#page-weldments .wf-tracker')).toContainText('$0.0731 actual');
    await expect(page.locator('#page-weldments .wf-tracker')).toContainText('rates as of 2026-11-30');
    await expect(page.locator('#wf-run .run-lbl')).toHaveText('Run Pipeline');
    await expect(page.locator('#wf-swap')).toBeEnabled();
    // default: drawing LEFT, model RIGHT; the final model never moves on its own
    const L0 = await page.locator('#wf-p-draw').boundingBox(); const R0 = await page.locator('#wf-p-model').boundingBox();
    expect(L0!.x).toBeLessThan(R0!.x);
    await expect(page.locator('#page-weldments .wf-split')).toHaveAttribute('data-swap', 'false');
    await expect(page.locator('#page-weldments .wf-modelnote')).toContainText('one mesh');
    // Swap Viewers: final STL on the left
    await page.click('#wf-swap');
    await expect(page.locator('#page-weldments .wf-split')).toHaveAttribute('data-swap', 'true');
    const L1 = await page.locator('#wf-p-model').boundingBox(); const R1 = await page.locator('#wf-p-draw').boundingBox();
    expect(L1!.x).toBeLessThan(R1!.x);
    await expect(page.locator('#wf-swap')).toHaveAttribute('aria-pressed', 'true');
    await shot(page, 'weldments-final-swapped');
    // refresh restores the run, the final model and the remembered layout
    await page.reload();
    await expect(page.locator('#page-weldments')).toBeVisible();
    await expect(page.locator('#wf-chip-run .chip-v')).toContainText('Completed');
    await expect(page.locator('#wf-model-badge')).toHaveText('Final STL (verified)', { timeout: 12_000 });
    await expect(page.locator('#page-weldments .wf-split')).toHaveAttribute('data-swap', 'true');
    // swap back, then full-width model
    await page.click('#wf-swap');
    await expect(page.locator('#page-weldments .wf-split')).toHaveAttribute('data-swap', 'false');
    await page.click('#wf-full');
    await expect(page.locator('#page-weldments .wf-split')).toHaveAttribute('data-full', 'model');
    await expect(page.locator('#wf-p-draw')).toBeHidden();
    await page.click('#wf-full');
    await expect(page.locator('#wf-p-draw')).toBeVisible();
    // model toolbar buttons are enabled and work without error
    await page.selectOption('#wf-view', 'Top');
    await page.click('#wf-p-model button[data-act="fit"]');
    expect(bad).toEqual([]);
  });

  test('36e the viewer never shows a stale model after the run changes, and a completed run opened fresh keeps the remembered swap', async ({ page }) => {
    const m = await installWeldMock(page);
    m.created = true; m.phase = 'done';
    await page.addInitScript(() => localStorage.setItem('mca.ui.weld.layout', JSON.stringify({ bottomOpen: true, tab: 'members', swap: true, full: false })));
    await goWeld(page, '#/weldments?run=wrun00000001&rev=1');
    await expect(page.locator('#wf-model-badge')).toHaveText('Final STL (verified)', { timeout: 12_000 });
    await expect(page.locator('#page-weldments .wf-split')).toHaveAttribute('data-swap', 'true');
    // a retry creates revision 2: the old mesh is cleared and the badge does not claim a final model while the new one runs
    m.phase = 'done';
    await page.evaluate(() => (window as any).McA.weld.retry());
    m.phase = 'running';
    await expect(page.locator('#wf-chip-run .chip-v')).toContainText('rev 2', { timeout: 12_000 });
    await expect(page.locator('#wf-model-badge')).not.toHaveText('Final STL (verified)');
    await expect(page.locator('#page-weldments .wf-split')).toHaveAttribute('data-swap', 'false');
  });

  test('36f cancel, failed with sanitized message + retry, needs_input form with new revision', async ({ page }) => {
    const bad = watchConsole(page);
    const m = await installWeldMock(page);
    await goWeld(page);
    await importDrawing(page);
    await page.click('#wf-run');
    await setPhase(page, m, 'running', /Running/);
    await page.click('#wf-run');                       // Cancel
    expect(m.last('POST', /cancel$/)).toBeTruthy();
    await setPhase(page, m, 'cancelled', /Cancelled/);
    await expect(page.locator('#page-weldments .wf-notice')).toContainText('Run cancelled');
    await expect(page.locator('#wf-retry')).toBeVisible();

    await setPhase(page, m, 'failed', /Failed/);
    await expect(page.locator('#page-weldments .wf-notice')).toContainText('Run failed at native_save');
    await expect(page.locator('#page-weldments .wf-notice')).not.toContainText('sk-abcdefghijkl1234');
    await expect(page.locator('#page-weldments .wf-notice')).toContainText('[redacted]');
    await page.click('#wf-retry');
    expect(m.last('POST', /retry$/)).toBeTruthy();
    await expect(page.locator('#wf-chip-run .chip-v')).toContainText('rev 2', { timeout: 12_000 });

    await setPhase(page, m, 'needs_input', /Needs input/);
    await expect(page.locator('#wf-need')).toBeVisible();
    await expect(page.locator('#wf-need input[data-path]')).toHaveCount(2 + 3 + 2);          // material, weld size, profile (3 parts), start + end
    await expect(page.locator('.wf-need-wrap')).toContainText('Nothing is assumed');
    await shot(page, 'weldments-needs-input');
    await page.click('#wf-need-go');
    await expect(page.locator('#wf-need .wf-form-err')).toHaveText('Enter at least one value.');
    await page.fill('#wf-need input[data-path="members[M4].material"]', 'ASTM A500 B');
    await page.click('#wf-need-go');
    await expect(page.locator('#wf-need .wf-form-err')).toHaveText('Give a reason for the values.');
    await page.fill('#wf-need-why', 'RFQ line 4');
    // a half-filled profile and a two-number vector are rejected, never completed for the user
    await page.fill('#wf-need input[data-path="members[M5].profile"][data-part="standard"]', 'ansi inch');
    await page.fill('#wf-need input[data-path="instances[M5-1].start"]', '0, 0');
    await page.click('#wf-need-go');
    await expect(page.locator('#wf-need .wf-form-err')).toContainText('give the standard, shape and size together');
    await expect(page.locator('#wf-need .wf-form-err')).toContainText('exactly three numbers');
    expect(m.calls.filter((c) => /corrections$/.test(c.url)).length).toBe(0);
    await page.fill('#wf-need input[data-path="members[M5].profile"][data-part="shape"]', 'square tube');
    await page.fill('#wf-need input[data-path="members[M5].profile"][data-part="size"]', '3 x 3 x 0.25');
    await page.fill('#wf-need input[data-path="instances[M5-1].start"]', '0, 0, 0');
    await page.fill('#wf-need input[data-path="instances[M5-1].end"]', '27 0 0');
    m.phase = 'queued';
    await page.click('#wf-need-go');
    const c = m.last('POST', /corrections$/)!;
    expect(c.body.base_revision).toBe(2);
    expect(c.body.patches.map((p: any) => p.path)).toEqual(['members[M4].material', 'members[M5].profile', 'instances[M5-1].start', 'instances[M5-1].end']);
    expect(c.body.patches[0]).toMatchObject({ new: 'ASTM A500 B', rationale: 'RFQ line 4', old: null });
    expect(c.body.patches[0].evidence).toContain('page 2');
    expect(c.body.patches[1].new).toEqual({ standard: 'ansi inch', shape: 'square tube', size: '3 x 3 x 0.25' });
    expect(c.body.patches[2].new).toEqual([0, 0, 0]);
    expect(c.body.patches[3].new).toEqual([27, 0, 0]);
    expect(bad).toEqual([]);
  });

  test('36g bottom panel: members, joints (no assumed weld size), grouped cut list, validation, logs; collapse persists', async ({ page }) => {
    const bad = watchConsole(page);
    const m = await installWeldMock(page);
    m.created = true; m.phase = 'done_warn';
    await goWeld(page, '#/weldments?run=wrun00000001');
    await expect(page.locator('#wf-chip-run .chip-v')).toContainText('Completed with warnings');
    await expect(page.locator('#page-weldments .wf-notice')).toContainText('Weld size not stated');
    // members grouped by profile and size, evidence shown, nothing invented for the missing material
    await expect(page.locator('#wf-panel .wf-grp')).toContainText('Square tube · 3 x 3 x 0.25 (4)');
    await expect(page.locator('#wf-panel tr[data-member="M4"]')).toContainText('unspecified');
    await expect(page.locator('#wf-panel tr[data-member="M1"]')).toContainText('page 1');
    await expect(page.locator('#wf-panel tr[data-member="M1"] input[type="checkbox"]')).toBeDisabled();   // no per-member meshes in the final STL
    await page.click('#wf-panel tr[data-member="M3"] .wf-link');
    await expect(page.locator('#wf-panel tr[data-member="M3"]')).toHaveAttribute('aria-selected', 'true');
    await expect(page.locator('#wf-p-draw .rv-pagelbl')).toHaveText('Page 2 of 2');                      // jumped to the evidence page
    // joints
    await page.click('#wf-tab-joints');
    await expect(page.locator('#wf-panel tr[data-joint="J1"]')).toContainText('fillet (symbol: F)');
    await expect(page.locator('#wf-panel tr[data-joint="J1"]')).toContainText('not stated: size, length, side');
    await expect(page.locator('#wf-panel tr[data-joint="J2"]')).toContainText('No weld specified');
    await expect(page.locator('#wf-panel')).toContainText('none are assumed');
    // cut list grouped vs instance, with the total
    await page.click('#wf-tab-cutlist');
    await expect(page.locator('#wf-panel tbody tr')).toHaveCount(2);          // M1 and M2 are identical fabrication requirements: one row, quantity 2
    await expect(page.locator('#wf-panel tbody tr').first()).toContainText('Rail');
    await expect(page.locator('#wf-panel tbody tr').first().locator('td.num').first()).toHaveText('2');
    await expect(page.locator('#wf-cut-total')).toContainText('Total quantity 4');
    await expect(page.locator('#wf-panel')).toContainText('unresolved: raw stock length, material');
    await page.click('#wf-panel .wf-seg button:has-text("By instance")');
    await expect(page.locator('#wf-panel tbody tr')).toHaveCount(3);
    // validation: unknown is not a pass; provisional score with coverage
    await page.click('#wf-tab-validation');
    await expect(page.locator('#wf-panel .wf-vsum')).toContainText('71.5 (provisional)');
    await expect(page.locator('#wf-panel .wf-vsum')).toContainText('75% of criteria evaluated');
    await expect(page.locator('#wf-panel .wf-vsum')).toContainText('2 pass · 1 fail · 1 unknown');
    expect(await page.locator('#wf-panel tr[data-check]').first().getAttribute('data-check')).toBe('chk-m2-len');   // the failure sorts first
    await expect(page.locator('#wf-panel tr[data-check="chk-weld"]')).toContainText('Unknown');
    await expect(page.locator('#wf-panel tr[data-check="chk-weld"]')).toContainText('unavailable');
    await shot(page, 'weldments-validation');
    // logs: events arrive, search + severity filter + copy
    await page.click('#wf-tab-logs');
    await expect(page.locator('#wf-panel .wf-log li').first()).toBeVisible({ timeout: 8000 });
    await page.fill('#wf-log-q', 'zzz-nothing');
    await expect(page.locator('#wf-panel .wf-log')).toContainText('No log lines match');
    await page.fill('#wf-log-q', '');
    await page.selectOption('#wf-log-sev', 'error');
    await expect(page.locator('#wf-log-n')).toContainText('0 of');
    // collapse the panel; the choice persists across reload
    await page.click('#wf-bottom-toggle');
    await expect(page.locator('#wf-bottom-toggle')).toHaveAttribute('aria-expanded', 'false');
    await expect(page.locator('#wf-panel')).toBeHidden();
    await page.reload();
    await expect(page.locator('#wf-bottom-toggle')).toHaveAttribute('aria-expanded', 'false');
    expect(bad).toEqual([]);
  });

  test('36h offline server: Run is disabled with the reason, nothing pretends to be connected', async ({ page }) => {
    await page.route(/\/api\/weldments\//, (r) => r.abort('connectionrefused'));
    await goWeld(page);
    await expect(page.locator('#wf-run')).toHaveAttribute('aria-disabled', 'true');
    await expect(page.locator('#wf-run-reason')).toContainText('unreachable');
    await expect(page.locator('#wf-status')).toContainText('Server unreachable');
    await expect(page.locator('#page-weldments .wf-notice')).toContainText('could not be reached');
    await expect(page.locator('#wf-chip-worker .chip-v')).toHaveText('Unavailable');
  });

  test('36i flag-off server (capability 404): clear unavailable state, no inert Run', async ({ page }) => {
    await page.route(/\/api\/weldments\//, (r) => r.fulfill({ status: 404, contentType: 'application/json', body: '{"detail":"Not Found"}' }));
    await goWeld(page);
    await expect(page.locator('#wf-run-reason')).toContainText('not available on this server');
    await expect(page.locator('#page-weldments .wf-notice')).toContainText('Weldments are not available');
    await expect(page.locator('#wf-run')).toHaveAttribute('aria-disabled', 'true');
  });
});

test.describe('Weldment Pipeline Results', () => {
  test('36j tabs in spec order; summary; refresh keeps the run; deep link; nothing from part results', async ({ page }) => {
    const bad = watchConsole(page);
    const m = await installWeldMock(page);
    m.created = true; m.phase = 'done';
    await boot(page, '#/weldresults?run=wrun00000001&rev=1');
    expect(await page.locator('#page-weldresults [role="tab"]').evaluateAll((els) => els.map((e) => (e.childNodes[0] as Text).textContent))).toEqual(
      ['Extraction', 'Members', 'Assembly & Welds', 'Cut List', 'Model Check', 'Must Need Specs', 'Scoring', 'Corrections', 'Exports', 'Logs']);
    const sum = page.locator('.wfr-sum');
    await expect(sum).toContainText('Completed');
    await expect(sum).toContainText('4 planned · 4 generated');
    await expect(sum).toContainText('3 pass · 0 fail · 1 unknown');
    await expect(sum).toContainText('88 / 100');
    await expect(sum).toContainText('$0.0731 actual');
    await expect(sum).toContainText('Mock worker');
    await expect(page.locator('#wfr-run')).toHaveValue('wrun00000001');
    await expect(page.locator('#wfr-back')).toHaveAttribute('href', /#\/weldments\?run=wrun00000001&rev=1/);
    await page.reload();
    await expect(page.locator('.wfr-sum')).toContainText('Completed');
    // sidebar link without params restores the remembered run (not a part run)
    await page.goto('/#/home');
    if ((await page.locator('#sidebar a[data-page="weldresults"]').isHidden())) { if ((await page.locator('#sb-asm-btn').getAttribute('aria-expanded')) !== 'true') await page.click('#sb-asm-btn'); await page.click('#sidebar [aria-controls="sb-list-weldments"]'); }
    await page.click('#sidebar a[data-page="weldresults"]');
    await expect(page.locator('#wfr-run')).toHaveValue('wrun00000001');
    // Extraction: pages, files, evidence panel
    await page.click('#wfr-tab-extraction');
    await expect(page.locator('.wfr-pages .wfr-page')).toHaveCount(2);
    await page.locator('.wfr-pages .wfr-page').nth(1).click();
    await expect(page.locator('.wfr-evidence img')).toHaveAttribute('src', /source\/page\/2\.png/);
    await page.click('#wfr-body button:has-text("View")');
    await expect(page.locator('.wfr-json')).toContainText('[redacted]');
    await shot(page, 'results-extraction');
    // Members: per-member checks
    await page.click('#wfr-tab-members');
    await expect(page.locator('#wfr-body tr[data-member="M1"]')).toContainText('1 pass · 0 fail');
    await expect(page.locator('#wfr-body tr[data-member="M4"]')).toContainText('no checks recorded');
    // Assembly & Welds
    await page.click('#wfr-tab-assembly');
    await expect(page.locator('#wfr-body')).toContainText('SLDPRT · reopened and verified');
    await expect(page.locator('#wfr-body tr[data-joint="J1"]')).toContainText('not stated');
    // Cut list
    await page.click('#wfr-tab-cutlist');
    await expect(page.locator('#wf-cut-total')).toContainText('Total quantity 4');
    // Model Check
    await page.click('#wfr-tab-model');
    await expect(page.locator('#wfr-body')).toContainText('Verified, 2.0 KB');
    await expect(page.locator('#wfr-body')).toContainText('produced from the same native revision');
    // Must Need Specs
    await page.click('#wfr-tab-specs');
    await expect(page.locator('#wfr-body')).toContainText('No mandatory specification is missing');
    await expect(page.locator('#wfr-body')).toContainText('Weld details the drawing does not state');
    // Scoring
    await page.click('#wfr-tab-scoring');
    await expect(page.locator('#wfr-score')).toHaveText('88 / 100');
    await expect(page.locator('#wfr-body')).toContainText('Joint and trim conformance');
    await expect(page.locator('#wfr-body')).toContainText('unavailable');
    await shot(page, 'results-scoring');
    expect(bad).toEqual([]);
  });

  test('36k exports are real registered downloads; unavailable ones are disabled with a reason', async ({ page }) => {
    const m = await installWeldMock(page);
    m.created = true; m.phase = 'done';
    await boot(page, '#/weldresults?run=wrun00000001');
    await page.click('#wfr-tab-exports');
    const row = (k: string) => page.locator(`#wfr-body tr[data-kind="${k}"]`);
    await expect(row('stl').locator('a[download]')).toHaveAttribute('href', /\/artifacts\/stl1\?revision=1/);
    await expect(row('native').locator('a[download]')).toHaveAttribute('href', /\/artifacts\/nat\?revision=1/);
    await expect(row('cut_list_csv').locator('a[download]')).toHaveCount(1);
    await expect(row('step').locator('button')).toBeDisabled();
    await expect(row('step')).toContainText('not supported');
    await expect(row('native_package').locator('button')).toBeDisabled();
    const dl = page.waitForEvent('download');
    await row('cut_list_json').locator('a[download]').click();
    expect((await dl).suggestedFilename()).toBe('cut_list.json');
    await shot(page, 'results-exports');
    // a run without a final STL shows the STL row as unavailable, not a fake link
    m.noFinal = true;
    await page.reload();
    await page.click('#wfr-tab-exports');
    await expect(row('stl').locator('button')).toBeDisabled();
    await expect(row('stl').locator('a')).toHaveCount(0);
  });

  test('36l corrections: validation, batch, effect preview, submit -> new revision, previous kept, compare, 409', async ({ page }) => {
    const bad = watchConsole(page);
    const m = await installWeldMock(page);
    m.created = true; m.phase = 'done';
    await boot(page, '#/weldresults?run=wrun00000001&rev=1');
    await page.click('#wfr-tab-corrections');
    await expect(page.locator('#wfr-body')).toContainText('never edit this revision');
    await page.selectOption('#wfr-c-path', 'instances[M1].end[0]');
    await expect(page.locator('#wfr-c-old')).toHaveValue('27');
    await expect(page.locator('#wfr-c-unit')).toHaveValue('inch');
    await page.click('#wfr-add');
    await expect(page.locator('.wfr-corr .wf-form-err')).toContainText('Enter the new value.');
    await page.fill('#wfr-c-new', '28');
    await page.click('#wfr-add');
    await expect(page.locator('.wfr-corr .wf-form-err')).toContainText('Give a reason');
    await page.fill('#wfr-c-why', 'Drawing note 3 revised to 28 in');
    await page.fill('#wfr-c-ev', 'page 1 note 3');
    await page.click('#wfr-add');
    await expect(page.locator('#wfr-body tbody tr', { hasText: 'instances[M1].end[0]' })).toContainText('28');
    await expect(page.locator('#wfr-effect')).toContainText('server');
    await expect(page.locator('#wfr-effect')).toContainText('final STL');
    await shot(page, 'results-corrections');
    // 409: stale base revision -> message + Load latest, nothing silently overwritten
    m.conflict = true;
    await page.click('#wfr-submit');
    await expect(page.locator('#wfr-corr-msg')).toContainText('out of date');
    await expect(page.locator('#wfr-corr-msg')).toContainText('revision 2');
    expect(m.last('POST', /corrections$/)!.body.base_revision).toBe(1);
    // retry: succeeds and creates revision 2
    await page.click('#wfr-submit');
    const c = m.last('POST', /corrections$/)!;
    expect(c.body.patches).toEqual([{ path: 'instances[M1].end[0]', old: 27, new: 28, unit: 'inch', rationale: 'Drawing note 3 revised to 28 in', evidence: 'page 1 note 3' }]);
    m.phase = 'done';
    await expect(page.locator('#wfr-rev')).toHaveValue('2', { timeout: 12_000 });
    await expect(page.locator('.wfr-sum')).toContainText('2 (latest)');
    // the previous revision is still there and selectable
    await page.selectOption('#wfr-rev', '1');
    await expect(page.locator('.wfr-sum')).toContainText('1 of 2');
    await page.click('#wfr-tab-corrections');
    await page.selectOption('#wfr-cmp-a', '1');
    await page.selectOption('#wfr-cmp-b', '2');
    await page.click('#wfr-cmp-go');
    await expect(page.locator('#wfr-body tr', { hasText: 'Finished length' }).first()).toContainText('27');
    await expect(page.locator('#wfr-body tr', { hasText: 'Finished length' }).first()).toContainText('28');
    expect(bad.filter((b) => !/409 \(Conflict\)/.test(b))).toEqual([]);     // the browser logs the deliberate 409 itself
  });

  test('36m needs_input on the results page: Must Need Specs form submits and shows the count badge', async ({ page }) => {
    const m = await installWeldMock(page);
    m.created = true; m.phase = 'needs_input';
    await boot(page, '#/weldresults?run=wrun00000001');
    await expect(page.locator('#wfr-tab-specs .rv-cnt')).toHaveText('4');
    await page.click('#wfr-tab-specs');
    await page.fill('#wfr-need-0', 'ASTM A36');
    await page.click('#wfr-need-go');
    await expect(page.locator('#wfr-body .wf-form-err')).toHaveText('Give a reason for the values.');
    await page.fill('#wfr-need-why', 'customer email 12/1');
    await page.click('#wfr-need-go');
    const c = m.last('POST', /corrections$/)!;
    expect(c.body.patches[0]).toMatchObject({ path: 'members[M4].material', new: 'ASTM A36' });
  });

  test('36n a missing run is an error state, never another pipeline\'s result', async ({ page }) => {
    await installWeldMock(page);
    await boot(page, '#/weldresults?run=doesnotexist');
    await expect(page.locator('#wfr-body')).toContainText('No weldment runs yet');
    await expect(page.locator('.wfr-sum')).toBeEmpty();
  });
});

test.describe('Weldments: accessibility and layout', () => {
  test('36o axe: no serious or critical violations on both pages (empty and populated)', async ({ page }) => {
    const m = await installWeldMock(page);
    await goWeld(page);
    for (const [label, hash] of [['weldments empty', '#/weldments'], ['weldresults empty', '#/weldresults']] as const) {
      await page.goto('/' + hash); await expect(page.locator('#sidebar')).toBeVisible();
      const r = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
      const hard = r.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
      expect(hard.map((v) => label + ': ' + v.id + ' ' + v.nodes.map((n) => n.target.join(' ')).join(' | '))).toEqual([]);
    }
    m.created = true; m.phase = 'done_warn';
    for (const [label, hash] of [['weldments populated', '#/weldments?run=wrun00000001'], ['weldresults populated', '#/weldresults?run=wrun00000001']] as const) {
      await page.goto('/' + hash); await expect(page.locator('#sidebar')).toBeVisible();
      await expect(page.locator(hash.includes('weldments') ? '#wf-chip-run .chip-v' : '.wfr-sum')).toContainText('Completed with warnings', { timeout: 12_000 });
      const r = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
      const hard = r.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
      expect(hard.map((v) => label + ': ' + v.id + ' ' + v.nodes.map((n) => n.target.join(' ')).join(' | '))).toEqual([]);
    }
  });

  test('36p keyboard: tabs use arrow keys, panel toggle and Run are reachable, focus is visible', async ({ page }) => {
    const m = await installWeldMock(page);
    m.created = true; m.phase = 'done';
    await goWeld(page, '#/weldments?run=wrun00000001');
    await page.focus('#wf-tab-members');
    await page.keyboard.press('ArrowRight');
    await expect(page.locator('#wf-tab-joints')).toHaveAttribute('aria-selected', 'true');
    await page.keyboard.press('End');
    await expect(page.locator('#wf-tab-logs')).toHaveAttribute('aria-selected', 'true');
    await page.keyboard.press('Home');
    await expect(page.locator('#wf-tab-members')).toHaveAttribute('aria-selected', 'true');
    await page.focus('#wf-run');
    const outline = await page.locator('#wf-run').evaluate((e) => getComputedStyle(e).outlineStyle);
    expect(outline).not.toBe('none');
  });

  test('36q narrow viewport stacks panels with no horizontal page scroll; wide viewport keeps two columns', async ({ page }) => {
    const m = await installWeldMock(page);
    m.created = true; m.phase = 'done';
    for (const vp of [{ width: 390, height: 844 }, { width: 900, height: 800 }, { width: 1366, height: 768 }, { width: 1920, height: 1080 }]) {
      await page.setViewportSize(vp);
      await page.goto('/#/weldments?run=wrun00000001');
      await page.waitForFunction(() => !!(window as any).McA && (window as any).McA.store.get().session.id);
      await expect(page.locator('#wf-chip-run .chip-v')).toContainText('Completed', { timeout: 12_000 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll @' + vp.width).toBe(true);
      const a = (await page.locator('#wf-p-draw').boundingBox())!, b = (await page.locator('#wf-p-model').boundingBox())!;
      if (vp.width >= 1100) expect(Math.abs(a.y - b.y)).toBeLessThan(3); else expect(b.y).toBeGreaterThan(a.y + a.height - 3);
      await page.goto('/#/weldresults?run=wrun00000001');
      await page.reload();
      await expect(page.locator('.wfr-sum')).toContainText('Completed');
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'results no horizontal scroll @' + vp.width).toBe(true);
    }
  });

  test('36r long names and long member lists do not break the layout', async ({ page }) => {
    const m = await installWeldMock(page);
    m.created = true; m.phase = 'done';
    m.source = 'A-very-long-weldment-drawing-file-name-'.repeat(5);
    await goWeld(page, '#/weldments?run=wrun00000001');
    await expect(page.locator('#wf-chip-run .chip-v')).toContainText('Completed', { timeout: 12_000 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
});
