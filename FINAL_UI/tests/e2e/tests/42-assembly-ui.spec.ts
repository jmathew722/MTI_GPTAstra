import { test, expect, Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import { boot, watchConsole } from '../helpers/app';

/**
 * Assembly workspace against the REAL server (flag MCAGENT_ASSEMBLY=1, temp MCAGENT_DATA) with the MOCK worker: no SolidWorks, no API cost.
 * It proves the UI behaves per docs/assembly/API.md; the CAD output itself is proven by tools/assembly_live.py (docs/assembly/FINAL_REPORT.md).
 * Screenshots are opt-in: ASM_SHOTS=<dir>.
 */
const SHOTS = process.env.ASM_SHOTS ? path.resolve(process.env.ASM_SHOTS) : '';
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, name + '.png') });
}

test.describe('Assembly: navigation, design workspace, weldments migration', () => {
  test('42a sidebar group opens Assembly Design and Weldments; legacy #/weldments redirects', async ({ page }) => {
    const bad = watchConsole(page);
    await boot(page, '#/home');
    if ((await page.locator('#sb-asm-btn').getAttribute('aria-expanded')) !== 'true') await page.locator('#sb-asm-btn').click();   // open by default
    await expect(page.locator('#sb-asm-list')).toBeVisible();
    await page.locator('#sb-asm-list a[data-mode="design"]').click();
    await expect(page.locator('#page-assembly')).toBeVisible();
    await expect(page.locator('#asm-mode-design')).toBeVisible();
    await shot(page, 'assembly-design-1440x900');
    await page.evaluate(() => { location.hash = '#/weldments'; });
    await expect(page.locator('#page-assembly')).toBeVisible();
    await expect(page.locator('#asm-mode-weldments')).toBeVisible();
    await expect(page.locator('#page-weldments')).toBeVisible();
    await shot(page, 'assembly-weldments-1440x900');
    expect(bad).toEqual([]);
  });

  test('42b a fixture runs on the mock worker and is honest: provisional, no definitive score, no final model', async ({ page }) => {
    const bad = watchConsole(page);
    await boot(page, '#/assembly?mode=design');
    await expect(page.locator('#asm-mode-design')).toBeVisible();
    await page.locator('#asm-fixture').selectOption('offset_bracket');
    await page.locator('#asm-worker').selectOption('mock');
    await page.locator('#asm-run').click();
    await expect(page.locator('#asm-chip-run .chip-v')).toContainText(/completed/i, { timeout: 30_000 });
    await expect(page.locator('#asm-chip-worker')).toContainText(/mock/i);
    await expect(page.locator('#asm-mode-design')).toContainText(/provisional|not final|unknown/i);
    await shot(page, 'assembly-run-mock-1440x900');
    expect(bad).toEqual([]);
  });

  test('42c a plan with a missing configuration cannot be run: the blocking finding is shown and Run says why', async ({ page }) => {
    await boot(page, '#/assembly?mode=design');
    await page.locator('#asm-fixture').selectOption('missing_config');
    await page.locator('#asm-worker').selectOption('mock');
    await expect(page.locator('#asm-run')).toHaveAttribute('aria-disabled', 'true');
    await expect(page.locator('#asm-run-reason')).toContainText(/blocking/i);
    await expect(page.locator('#asm-mode-design')).toContainText(/MISSING_CONFIG|configuration/i);
    await shot(page, 'assembly-blocked-1440x900');
  });

  test('42d phone width has no horizontal page scroll', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/#/assembly?mode=design');                      // the sidebar is a collapsed drawer at phone width
    await page.waitForFunction(() => !!(window as any).McA && (window as any).McA.store.get().session.id);
    await expect(page.locator('#page-assembly')).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(1);
    await shot(page, 'assembly-design-390x844');
  });
});
