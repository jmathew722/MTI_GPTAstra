const { attach, shot } = require('./lib');
const fs = require('fs'), path = require('path');
(async () => {
  const { page } = await attach();

  const D='01_2D_to_3D/_pre/'; const dl = path.join(__dirname, '..', 'demo_artifacts', 'fwd_A001151E'); fs.mkdirSync(dl,{recursive:true});
  // export panel + real download
  const eb = page.locator('#acc-btn-export'); if ((await eb.getAttribute('aria-expanded')) !== 'true') await eb.click(); await page.waitForTimeout(800);
  await page.evaluate(() => document.querySelector('#acc-btn-export').scrollIntoView({ block: 'start' }));
  await shot(page, D + '10_ui_export_panel.png', { part: 'A001151E', desc: 'Export panel' });
  
  const ck = async (id, on) => { const c = page.locator(id); if (await c.isChecked() !== on) await c.click(); };
  await ck('#exp-sldprt', true); await ck('#exp-stl', true); await ck('#exp-vba', false);
  const [d] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), page.click('#export-btn')]);
  const f = path.join(dl, d.suggestedFilename()); const r = await fetch(d.url()); fs.writeFileSync(f, Buffer.from(await r.arrayBuffer())); console.log('downloaded', f, fs.statSync(f).size, d.url());
  const [z] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), page.click('#zip-btn')]);
  const fz = path.join(dl, z.suggestedFilename()); const r2 = await fetch(z.url()); fs.writeFileSync(fz, Buffer.from(await r2.arrayBuffer())); console.log('downloaded', fz, fs.statSync(fz).size, z.url());
  await shot(page, D + '10_ui_export_after_download.png', { part: 'A001151E', desc: 'Export panel after UI download' });
  process.exit(0);
})();
