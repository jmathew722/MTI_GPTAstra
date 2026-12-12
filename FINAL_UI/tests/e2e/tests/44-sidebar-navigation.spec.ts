import { test, expect } from '@playwright/test';
import { boot, watchConsole } from '../helpers/app';

/** The left navigation: Home / Pipelines (Workspace > Pipeline Results, 3D -> 2D, Assembly > Parts -> Assembly, Assembly Design, Weldments > Weldment Pipeline Results) /
 *  Library (Projects > Recent Files, Scoring) with Help and Settings pinned at the bottom. */
const LINKS: Array<[string, string, string]> = [
  ['home', '#/home', '#page-home'],
  ['workspace', '#/workspace', '#page-workspace'],
  ['results', '#/results', '#page-results'],
  ['reverse', '#/reverse', '#page-reverse'],
  ['parts-assembly', '#/parts-assembly', '#page-parts-assembly'],
  ['projects', '#/projects', '#page-projects'],
  ['recent', '#/recent', '#page-recent'],
  ['scoring', '#/scoring', '#page-scoring'],
  ['help', '#/help', '#page-help'],
  ['settings', '#/settings', '#page-settings'],
];
const expanded = (page: any, sel: string) => page.locator(sel).getAttribute('aria-expanded');

test.describe('Sidebar navigation', () => {
  test('44a structure and order: sections, parents with children, Help/Settings pinned', async ({ page }) => {
    const bad = watchConsole(page);
    await boot(page, '#/home');
    const labels = await page.locator('#sidebar .sb-nav .sb-item .sb-label').allTextContents();
    expect(labels).toEqual(['Home', '2D → 3D Workspace', 'Pipeline Results', '3D → 2D Workspace', 'Assembly', 'Parts → Assembly', 'Assembly Design', 'Weldments', 'Weldment Pipeline Results', 'Projects', 'Recent Files', 'Scoring', 'Help', 'Settings']);
    expect(await page.locator('#sidebar .sb-section-label').allTextContents()).toEqual(['Pipelines', 'Library']);
    // Pipeline Results is a child of Workspace; Weldment Pipeline Results of Weldments (inside Assembly); Recent Files of Projects
    await expect(page.locator('#sidebar [data-group="workspace"] a[data-page="results"]')).toHaveCount(1);
    await expect(page.locator('#sidebar [data-group="assembly"] [data-group="weldments"] a[data-page="weldresults"]')).toHaveCount(1);
    await expect(page.locator('#sidebar [data-group="projects"] a[data-page="recent"]')).toHaveCount(1);
    // Projects sits above Scoring, which is the last main item; Help and Settings are in the pinned bottom list
    const main = await page.locator('#sidebar .sb-main > li .sb-item[data-page]').evaluateAll((els) => els.map((e) => e.getAttribute('data-page')));
    expect(main.slice(-2)).toEqual(['recent', 'scoring']);
    expect(await page.locator('#sidebar .sb-bottom .sb-item').evaluateAll((els) => els.map((e) => e.getAttribute('data-page')))).toEqual(['help', 'settings']);
    expect(bad).toEqual([]);
  });

  test('44b every link opens its page and is marked current; the group holding it opens', async ({ page }) => {
    const bad = watchConsole(page);
    await boot(page, '#/home');
    for (const [p, hash, sel] of LINKS) {
      await page.goto('/' + hash);
      await expect(page.locator(sel)).toBeVisible();
      await expect(page.locator(`#sidebar .sb-item[data-page="${p}"]`).first()).toHaveAttribute('aria-current', 'page');
      await expect(page.locator(`#sidebar .sb-item[data-page="${p}"]`).first()).toBeVisible();      // never left inside a closed group
    }
    expect(bad).toEqual([]);                      // the app pages above are console-clean
    for (const mode of ['design', 'weldments']) {
      await page.goto(`/#/assembly?mode=${mode}`);
      await expect(page.locator(`#sidebar a[data-page="assembly"][data-mode="${mode}"]`)).toHaveAttribute('aria-current', 'page');
      await expect(page.locator(`#sidebar a[data-page="assembly"][data-mode="${mode}"]`)).toBeVisible();
    }
    await page.goto('/#/weldresults');
    await expect(page.locator('#sidebar a[data-page="weldresults"]')).toBeVisible();
    await expect(page.locator('#sidebar a[data-page="weldresults"]')).toHaveAttribute('aria-current', 'page');
    // (the Assembly pages ask the Assembly API, which is OFF unless MCAGENT_ASSEMBLY=1, so their 404s are not asserted here)
  });

  test('44c parents stay clickable pages; the caret toggles the children and the choice persists', async ({ page }) => {
    await boot(page, '#/home');
    await page.click('#sidebar a[data-page="workspace"]');
    await expect(page).toHaveURL(/#\/workspace/);
    const caret = '#sidebar [aria-controls="sb-list-workspace"]';
    await expect(page.locator('#sb-list-workspace')).toBeVisible();          // opened by being on its parent route
    await page.click(caret);
    expect(await expanded(page, caret)).toBe('false');
    await expect(page.locator('#sb-list-workspace')).toBeHidden();
    await page.goto('/#/home');
    await page.reload(); await expect(page.locator('#sidebar')).toBeVisible();   // a fresh load away from the Workspace route
    await page.waitForFunction(() => !!(window as any).McA && (window as any).McA.store.get().session.id);
    expect(await expanded(page, caret)).toBe('false');                         // remembered
    await page.click(caret);
    await expect(page.locator('#sb-list-workspace a[data-page="results"]')).toBeVisible();
    await page.click('#sb-list-workspace a[data-page="results"]');
    await expect(page).toHaveURL(/#\/results/);
    // Assembly: default open, whole row toggles, remembered
    await page.goto('/#/home');
    const asm = '#sb-asm-btn';
    expect(await expanded(page, asm)).toBe('true');
    await page.click(asm);
    await expect(page.locator('#sb-asm-list')).toBeHidden();
    await page.click(asm);
    await expect(page.locator('#sb-asm-list a[data-page="parts-assembly"]')).toBeVisible();
    await page.click('#sidebar [aria-controls="sb-list-weldments"]');
    await expect(page.locator('#sb-list-weldments a[data-page="weldresults"]')).toBeVisible();
    await page.click('#sb-list-weldments a[data-page="weldresults"]');
    await expect(page).toHaveURL(/#\/weldresults/);
  });

  test('44d keyboard: Down opens and enters a group, arrows move, Escape closes and returns focus', async ({ page }) => {
    await boot(page, '#/home');
    await page.click('#sb-asm-btn');                                                // close it
    await expect(page.locator('#sb-asm-list')).toBeHidden();
    await page.focus('#sb-asm-btn');
    await page.keyboard.press('ArrowDown');
    await expect(page.locator('#sb-asm-list')).toBeVisible();
    await expect(page.locator('#sb-asm-list a[data-page="parts-assembly"]')).toBeFocused();
    await page.keyboard.press('ArrowDown');
    await expect(page.locator('#sb-asm-list a[data-mode="design"]')).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(page.locator('#sb-asm-list')).toBeHidden();
    await expect(page.locator('#sb-asm-btn')).toBeFocused();
  });

  test('44e fits: no clipped or overlapping rows and no sideways scroll at 1440x900 and 1366x768, all groups open', async ({ page }) => {
    for (const [w, h] of [[1440, 900], [1366, 768]]) {
      await page.setViewportSize({ width: w, height: h });
      await boot(page, '#/home');
      for (const g of ['workspace', 'weldments', 'projects']) {
        const c = page.locator(`#sidebar [aria-controls="sb-list-${g}"]`);
        if ((await c.getAttribute('aria-expanded')) !== 'true') await c.click();
      }
      if ((await expanded(page, '#sb-asm-btn')) !== 'true') await page.click('#sb-asm-btn');
      const m = await page.evaluate(() => {
        const sb = document.getElementById('sidebar')!, main = sb.querySelector('.sb-main') as HTMLElement, bottom = sb.querySelector('.sb-bottom') as HTMLElement;
        const r = sb.getBoundingClientRect(), bb = bottom.getBoundingClientRect(), mr = main.getBoundingClientRect();
        const rows = Array.from(sb.querySelectorAll('.sb-item')).filter((e) => (e as HTMLElement).offsetParent) as HTMLElement[];
        const wide = rows.filter((e) => e.scrollWidth > e.clientWidth + 1).length;
        return { sbInside: r.bottom <= innerHeight + 1 && r.top >= 0, bottomVisible: bb.bottom <= r.bottom + 1 && bb.top >= mr.bottom - 1, scrollX: document.documentElement.scrollWidth > innerWidth, wide, rows: rows.length };
      });
      expect(m.sbInside).toBe(true);
      expect(m.bottomVisible).toBe(true);        // Help / Settings never overlap the scrolling list
      expect(m.scrollX).toBe(false);
      expect(m.wide).toBe(0);                    // no label is clipped
      expect(m.rows).toBeGreaterThanOrEqual(14);
    }
  });

  test('44f collapsed rail keeps every page reachable (icons with tooltips); phone width opens as a drawer', async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 });
    await boot(page, '#/home');
    await page.click('#sb-toggle');
    await expect(page.locator('#sidebar')).toHaveClass(/is-collapsed/);
    for (const p of ['workspace', 'results', 'reverse', 'parts-assembly', 'weldresults', 'projects', 'recent', 'scoring']) {
      const el = page.locator(`#sidebar .sb-item[data-page="${p}"]`).first();
      if (p === 'parts-assembly' || p === 'weldresults') await page.goto('/#/' + p);       // inside a disclosure: shown once its group is open
      await expect(el).toBeVisible();
      await expect(el).toHaveAttribute('data-tip', /.+/);
    }
    await page.click('#sb-toggle');
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/#/home');
    await page.click('#sb-menu');
    await expect(page.locator('#sidebar a[data-page="results"]')).toBeAttached();
    await page.click('#sidebar a[data-page="reverse"]');
    await expect(page).toHaveURL(/#\/reverse/);
  });
});
