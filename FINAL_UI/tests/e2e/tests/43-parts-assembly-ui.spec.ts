import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import { boot, watchConsole } from '../helpers/app';

/**
 * Parts -> Assembly against the REAL server with the MOCK worker (no SolidWorks, no API cost). Inputs come from the packaged benchmark's
 * Input_Parts / Assembly_Drawing / BOM folders only (never Evaluator_Only).
 */
const BENCH = path.resolve(__dirname, '../../../../SolidFlow_Assembly_Tests/Benchmarks/Level_3');

async function useMock(page) {
  await page.locator('#pa-worker').selectOption('mock');
}

const SHOTS = process.env.PA_SHOTS ? path.resolve(process.env.PA_SHOTS) : '';
async function shot(page, name: string) { if (!SHOTS) return; fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name + '.png'), fullPage: true }); }

test.describe('Parts -> Assembly', () => {
  test('43a sidebar item opens the page; empty state is honest; Run is disabled with a reason', async ({ page }) => {
    const bad = watchConsole(page);
    await boot(page, '#/home');
    await page.locator('.sb-item[data-page="parts-assembly"]').click();
    await expect(page.locator('#page-parts-assembly')).toBeVisible();
    await expect(page.locator('#page-parts-assembly h1')).toHaveText(/Parts/);
    await expect(page.locator('#pa-run')).toHaveAttribute('aria-disabled', 'true');
    await expect(page.locator('#pa-run-why')).not.toBeEmpty();
    await expect(page.locator('#pa-vmsg')).toContainText('No job yet');
    await expect(page.locator('#pa-fulldef')).toBeChecked();
    await expect(page.locator('#pa-fulldef')).toBeDisabled();
    await expect(page.locator('#pa-exploded')).toBeChecked();
    await expect(page.locator('#pa-recording')).not.toBeChecked();
    await expect(page.locator('#pa-recording-note')).toContainText('OBS Studio');
    await expect(page.locator('#pa-worker option[value="mock"]')).toContainText('never verified');
    await expect(page.locator('.pa-ex[data-enabled="false"]').first()).toBeVisible();
    expect(bad).toEqual([]);
  });

  test('43b upload the packaged inputs: manifest, BOM validation, mock job -> viewer -> exploded -> exports', async ({ page }) => {
    const bad = watchConsole(page);
    await boot(page, '#/parts-assembly');
    await useMock(page);
    const parts = fs.readdirSync(path.join(BENCH, 'Input_Parts')).map((f) => path.join(BENCH, 'Input_Parts', f));
    await page.locator('#pa-parts-files').setInputFiles(parts);
    await page.locator('#pa-drawing').setInputFiles(path.join(BENCH, 'Assembly_Drawing', 'Assembly.pdf'));
    await page.locator('#pa-bom').setInputFiles(path.join(BENCH, 'BOM', 'components.csv'));
    await expect(page.locator('#pa-parts-count')).toContainText(`${parts.length} file`);
    await expect(page.locator('.pa-sum')).toContainText('Sum of quantities');
    await expect(page.locator('.pa-msgs')).toContainText('agree');
    await expect(page.locator('#pa-run')).toHaveAttribute('aria-disabled', 'false');
    await page.locator('#pa-run').click();
    await expect(page.locator('#pa-state .pa-chip')).toHaveText('PREVIEW', { timeout: 30000 });
    await expect(page.locator('.pa-stage[data-status="done"]').first()).toBeVisible();
    await expect(page.locator('#pa-list li')).toHaveCount(6);
    await expect(page.locator('#pa-bar')).toHaveAttribute('aria-valuenow', '100');
    await expect(page.locator('.pa-note[data-tone="info"]')).toContainText('never verified');
    // selection and mode switch
    await page.locator('#pa-list li button').nth(1).click();
    await expect(page.locator('#pa-list li.is-sel')).toHaveCount(1);
    await page.locator('.pa-vtools [data-mode="exploded"]').click();
    await expect(page.locator('.pa-vtools [data-mode="exploded"]')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.locator('.pa-modenote')).toContainText('illustrative interpolation');
    await page.waitForTimeout(1200);
    await shot(page, 'parts-assembly-exploded');
    // exports: registered ones are links, the missing recording is disabled with a reason; mock files are not verified
    const link = page.locator('.pa-ex[data-type="step"] a');
    await expect(link).toHaveAttribute('href', /\/artifacts\/assembly\.step$/);
    await expect(page.locator('.pa-ex[data-type="step"] .badge-c')).toHaveText('not verified');
    const r = await page.request.get((await link.getAttribute('href'))!);
    expect(r.status()).toBe(200);
    await expect(page.locator('.pa-ex[data-type="recording_mp4"] [aria-disabled="true"]')).toBeVisible();
    await expect(page.locator('.pa-ex[data-type="recording_mp4"] .reason')).toContainText('OBS Studio');
    // results panel collapses
    await expect(page.locator('#pa-res-body')).toContainText('Full definition');
    await page.locator('#pa-res-toggle').click();
    await expect(page.locator('#pa-res-body')).toBeHidden();
    await expect(page.locator('#pa-res-toggle')).toHaveAttribute('aria-expanded', 'false');
    // leaving and returning reconnects to the same job
    await page.evaluate(() => { location.hash = '#/home'; });
    await page.evaluate(() => { location.hash = '#/parts-assembly'; });
    await expect(page.locator('#pa-list li')).toHaveCount(6, { timeout: 15000 });
    expect(bad).toEqual([]);
  });

  test('43c packaged benchmark fills the form, a BOM mismatch blocks Run, an invalid transforms.json shows a banner', async ({ page }) => {
    const bad = watchConsole(page);
    await boot(page, '#/parts-assembly');
    await useMock(page);
    await page.locator('#pa-bench').selectOption('Level_3');
    await expect(page.locator('.pa-sum')).toContainText('Sum of quantities');
    await expect(page.locator('#pa-run')).toHaveAttribute('aria-disabled', 'false');
    await expect(page.locator('#pa-parts-count')).toContainText('file');
    // a corrupt transforms.json must be reported, never half-rendered
    await page.route('**/artifacts/transforms.json', async (route) => {
      const r = await route.fetch(); const j = await r.json();
      j.occurrences[0].assembled = [1, 2, 3];
      await route.fulfill({ response: r, json: j });
    });
    await page.locator('#pa-run').click();
    await expect(page.locator('#pa-state .pa-chip')).toHaveText('PREVIEW', { timeout: 30000 });
    await expect(page.locator('#pa-vbanner')).toContainText('assembled');
    await expect(page.locator('#pa-list li')).toHaveCount(0);      // invalid transforms: nothing is half-rendered
    await expect(page.locator('#pa-vmsg')).toContainText('cannot be shown');
    expect(bad).toEqual([]);
  });

  test('43d every existing page route still loads without console errors', async ({ page }) => {
    const bad = watchConsole(page);
    const missing: string[] = [];
    page.on('response', (r) => { if (r.status() === 404) missing.push(r.url()); });
    for (const route of ['home', 'workspace', 'reverse', 'projects', 'results', 'assembly?mode=design', 'assembly?mode=weldments', 'weldresults', 'scoring', 'recent', 'help', 'settings', 'parts-assembly']) {
      await boot(page, '#/' + route);
      await expect(page.locator('#page-' + route.split('?')[0])).toBeVisible();
    }
    // /api/assemblies/* answers 404 when the server runs without MCAGENT_ASSEMBLY=1 (the isolated e2e server does): that is the Assembly page's own "off" state, not a regression
    const unexpected = missing.filter((u) => !u.includes('/api/assemblies/'));
    expect(unexpected).toEqual([]);
    expect(bad.filter((m) => !/Failed to load resource.*404/.test(m))).toEqual([]);
  });

  test('43e narrow screens stack the columns', async ({ page }) => {
    await page.setViewportSize({ width: 900, height: 800 });
    await boot(page, '#/parts-assembly');
    const cols = await page.locator('.pa-grid').evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(' ').length);
    expect(cols).toBe(1);
  });
});
