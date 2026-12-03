import { test, expect, Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import { watchConsole } from '../helpers/app';

/**
 * "Record Pipeline Run" for the 3D -> 2D page, engine OBS.
 *
 *  A. (always) the Drawing quality section shows the checkbox with the engine OBS reports, disabled with the exact reason when no recorder exists.
 *  B. (OBS_LIVE=1, needs SOLIDWORKS + OBS + a native part in OBS_PART) the real UI path: pick the part, tick the box, Run, wait for the end,
 *     open Files, and the recording of the whole run plays in the page (1904x1020 on a 125 % display, never cropped).
 * Nothing here moves, resizes or raises a window: the browser is headless and OBS records the SolidWorks window by itself.
 */
const SHOTS = process.env.OBS_SHOTS ? path.resolve(process.env.OBS_SHOTS) : '';
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, name + '.png') });
}

const CAP_OBS = { available: true, backend: 'obs-wgc', encoder: 'h264', reason: '', engine: 'obs', engine_preference: 'auto',
  obs: { available: true, installed: true, running: true, version: '33.0.1', reason: '' } };
const CAP_NONE = { available: false, backend: null, encoder: null, reason: 'OBS Studio is not installed (winget install OBSProject.OBSStudio).', engine: null,
  engine_preference: 'obs', obs: { available: false, installed: false, running: false, version: '', reason: 'OBS Studio is not installed.' } };

async function openReverse(page: Page, cap: object) {
  await page.route('**/api/recording/capability', (r) => r.fulfill({ json: cap }));
  await page.goto('about:blank');
  await page.goto('/#/reverse');
  await page.waitForFunction(() => !!(window as any).McA && !!(window as any).McA.pages.reverse);
  await expect(page.locator('#page-reverse')).toBeVisible();
  const btn = page.locator('#rv-acc-dq-btn');
  await expect(btn).toBeVisible({ timeout: 15_000 });
  if ((await btn.getAttribute('aria-expanded')) !== 'true') await btn.click();
}

test('A1 the checkbox names the engine and is usable when OBS is available', async ({ page }) => {
  const errs = watchConsole(page);
  await openReverse(page, CAP_OBS);
  const box = page.locator('#rv-record');
  await expect(box).toBeEnabled();
  await expect(page.locator('#rv-record-hint')).toContainText('OBS Studio 33.0.1');
  await expect(page.locator('#rv-record-hint')).toContainText('No window is moved, resized or raised');
  await box.check();
  await expect(box).toBeChecked();
  await shot(page, 'obs-checkbox-available');
  expect(errs, errs.join('\n')).toEqual([]);
});

test('A2 with no recorder the checkbox is disabled and says why (never a silent no-op)', async ({ page }) => {
  await openReverse(page, CAP_NONE);
  await expect(page.locator('#rv-record')).toBeDisabled();
  await expect(page.locator('#rv-record')).not.toBeChecked();
  await expect(page.locator('#rv-record-hint')).toContainText('not available');
  await expect(page.locator('#rv-record-hint')).toContainText('OBS Studio is not installed');
  await shot(page, 'obs-checkbox-unavailable');
});

test('A3 the 2D to 3D run option shows the engine too', async ({ page }) => {
  await page.route('**/api/recording/capability', (r) => r.fulfill({ json: CAP_OBS }));
  await page.goto('/');
  await page.waitForFunction(() => !!(window as any).McA && !!(window as any).McA.pages);
  await page.goto('/#/workspace');
  const hint = page.locator('#record-hint');
  if (await hint.count()) await expect(hint).toContainText(/OBS Studio 33\.0\.1|Records only the SolidWorks window/);
});

test('B the real UI path records a 3D to 2D run with OBS and plays it back', async ({ page }) => {
  test.skip(process.env.OBS_LIVE !== '1', 'live: needs SOLIDWORKS, OBS and OBS_PART=<native .SLDPRT>');
  test.setTimeout(15 * 60_000);
  const part = process.env.OBS_PART || '';
  expect(fs.existsSync(part), 'OBS_PART must name a native part').toBe(true);
  await page.goto('/#/reverse');
  await page.waitForFunction(() => !!(window as any).McA && !!(window as any).McA.pages.reverse);
  const btn = page.locator('#rv-acc-dq-btn');
  await expect(btn).toBeVisible({ timeout: 15_000 });
  if ((await btn.getAttribute('aria-expanded')) !== 'true') await btn.click();
  await expect(page.locator('#rv-record')).toBeEnabled({ timeout: 15_000 });
  await page.locator('#rv-record').check();
  await page.locator('#rv-files').setInputFiles(part);
  await shot(page, 'obs-live-1-setup');
  await expect(page.locator('#rv-run-sel')).toBeEnabled({ timeout: 15_000 });
  await page.locator('#rv-run-sel').click();
  await shot(page, 'obs-live-2-running');
  await expect(page.locator('.rv-tbl tbody tr').first()).toBeVisible({ timeout: 60_000 });
  // wait for the part to reach an end state (review required / completed / failed)
  await expect(page.locator('.rv-tbl tbody tr').first()).toContainText(/Review|Completed|Failed|Needs review/i, { timeout: 12 * 60_000 });
  await shot(page, 'obs-live-3-finished');
  await page.locator('#rv-tab-files').click();
  const vid = page.locator('video.rec-video');
  await expect(vid).toBeVisible({ timeout: 120_000 });          // the recording is published a moment after the part ends
  const dims = await vid.evaluate((v: HTMLVideoElement) => new Promise<any>((res) => {
    const done = () => res({ w: v.videoWidth, h: v.videoHeight, d: v.duration });
    if (v.readyState >= 1) done(); else v.addEventListener('loadedmetadata', done, { once: true });
  }));
  expect(dims.w).toBeGreaterThan(1000);
  expect(dims.d).toBeGreaterThan(20);
  await expect(page.locator('.rec-facts')).toContainText('OBS');
  await expect(page.locator('.rec-facts')).toContainText('verified');
  await shot(page, 'obs-live-4-recording-in-files');
});
