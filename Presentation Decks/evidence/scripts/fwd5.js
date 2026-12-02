const { attach, shot } = require('./lib');
const fs = require('fs'), path = require('path');
(async () => {
  const { page } = await attach();
  const D = '01_2D_to_3D/_pre/';
  // close drawer
  const open = await page.evaluate(() => !!document.querySelector('#drs-overview')?.offsetParent);
  if (open) await page.click('#dr-toggle'); await page.waitForTimeout(1200);
  await shot(page, D + '04_2d3d_complete_hero.png', { part: 'A001151E', desc: 'Completed workspace, drawer closed' });
  await shot(page, D + '10_ui_stage_tracker_complete.png', { part: 'A001151E', desc: 'Stage tracker 100%, 2:09' }, page.locator('.run-lbl').first().locator('xpath=ancestor::*[contains(@class,"run") or self::section or self::div][1]'));
  for (const [v, n] of [['Isometric', 'iso'], ['Front', 'front'], ['Top', 'top'], ['Right', 'right']]) {
    await page.selectOption('#vp-3d-view', { label: v }).catch(async () => { await page.selectOption('#vp-3d-view', v); }); await page.waitForTimeout(1200);
    await shot(page, D + `04_2d3d_stl_${n}.png`, { part: 'A001151E', desc: 'STL viewer ' + v }, page.locator('#vp-3d-view').locator('xpath=ancestor::*[contains(@class,"panel") or contains(@class,"card") or self::section][1]'));
  }
  await page.selectOption('#vp-3d-view', { label: 'Isometric' });
  // runtime & cost expanded
  const rt = page.locator('#rt-acc-btn'); if ((await rt.getAttribute('aria-expanded')) !== 'true') await rt.click(); await page.waitForTimeout(800);
  await page.evaluate(() => document.querySelector('#rt-acc-btn').scrollIntoView({ block: 'start' }));
  await shot(page, D + '10_ui_runtime_cost_after.png', { part: 'A001151E', desc: 'Runtime & cost after run (actual from token usage)' });
  // export panel + real download
  await page.click('#acc-btn-export').catch(() => {}); await page.waitForTimeout(800);
  await page.evaluate(() => document.querySelector('#acc-btn-export').scrollIntoView({ block: 'start' }));
  await shot(page, D + '10_ui_export_panel.png', { part: 'A001151E', desc: 'Export panel' });
  const dl = path.join(__dirname, '..', 'demo_artifacts', 'fwd_A001151E'); fs.mkdirSync(dl, { recursive: true });
  const ck = async (id, on) => { const c = page.locator(id); if (await c.isChecked() !== on) await c.click(); };
  await ck('#exp-sldprt', true); await ck('#exp-stl', true); await ck('#exp-vba', false);
  const [d] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), page.click('#export-btn')]);
  const f = path.join(dl, d.suggestedFilename()); await d.saveAs(f); console.log('downloaded', f, fs.statSync(f).size);
  const [z] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), page.click('#zip-btn')]);
  const fz = path.join(dl, z.suggestedFilename()); await z.saveAs(fz); console.log('downloaded', fz, fs.statSync(fz).size);
  await shot(page, D + '10_ui_export_after_download.png', { part: 'A001151E', desc: 'Export panel after UI download' });
  process.exit(0);
})();
