// Captures REAL screenshots of the 3D -> 2D page of a running Solid Flow server (drawing fidelity v2): the setup rail with the Drawing quality section
// and the Verification tab with the fidelity summary of a finished job.  Not a test: run by hand against a server whose data folder holds a real job.
//   node helpers/capture_fidelity_ui.js <base_url> <out_dir>
const path = require('path');
const fs = require('fs');
const { chromium } = require('playwright');

(async () => {
  const base = process.argv[2], out = path.resolve(process.argv[3]);
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.goto(base + '/#/reverse', { waitUntil: 'networkidle' });
  await page.waitForTimeout(1500);
  await page.screenshot({ path: path.join(out, 'ui_3d2d_setup_full.png') });
  const dq = page.locator('#rv-acc-dq-btn');
  if (await dq.count()) {
    await dq.click();
    await page.waitForTimeout(300);
    await page.locator('#rv-acc-dq').screenshot({ path: path.join(out, 'ui_drawing_quality_section.png') });
    await page.screenshot({ path: path.join(out, 'ui_3d2d_setup_drawing_quality_open.png') });
  }
  // the first finished job, its Verification tab
  const card = page.locator('.rv-qref, [data-job], .rv-job').first();
  const tab = page.locator('#rv-tab-verification');
  if (!(await tab.count())) {
    const run = page.locator('[id^="rv-job-"], .rv-jobs button, .rv-runs button').first();
    if (await run.count()) { await run.click(); await page.waitForTimeout(1200); }
  }
  if (await tab.count()) {
    await tab.click();
    await page.waitForTimeout(800);
    await page.screenshot({ path: path.join(out, 'ui_verification_fidelity_full.png') });
    const fid = page.locator('#rv-fid');
    if (await fid.count()) await fid.scrollIntoViewIfNeeded();
    const cat = page.locator('#rv-fid-cat');
    if (await cat.count()) await cat.screenshot({ path: path.join(out, 'ui_fidelity_categories.png') });
    if (await fid.count()) await fid.screenshot({ path: path.join(out, 'ui_fidelity_state.png') });
    const st = page.locator('.rv-fstages');
    if (await st.count()) await st.screenshot({ path: path.join(out, 'ui_fidelity_stages.png') });
  }
  fs.writeFileSync(path.join(out, 'console_errors.json'), JSON.stringify(errors, null, 1));
  console.log(JSON.stringify({ out, console_errors: errors.length }));
  await browser.close();
})();
