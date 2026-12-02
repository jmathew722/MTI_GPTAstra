const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach(); const D = '02_3D_to_2D/_pre/';
  await page.locator('#rv-acc-prov-btn').click().catch(() => {}); await page.waitForTimeout(1000);
  await shot(page, D + '06_3d2d_provenance.png', { desc: 'Provenance and extraction panel' });
  await page.locator('#rv-acc-prov-btn').click().catch(() => {});
  const t0 = Date.now(); let last = ''; let n = 0;
  await page.click('#rv-run-sel'); console.log('RUN CLICKED', new Date().toISOString());
  while (Date.now() - t0 < 15 * 60 * 1000) {
    await page.waitForTimeout(5000);
    const s = await page.evaluate(() => {
      const t = document.body.innerText; const m = t.match(/(Queued|Running|Preparing|Opening|Extract\w*|Replicat\w*|Layout\w*|Dimension\w*|Exporting|Verif\w*|Completed|Failed|Needs review|Cancelled)[^\n]{0,60}/g) || [];
      return m.slice(0, 6).join(' / ') + ' || ' + (document.querySelector('.rv-progress, [class*=stage]')?.innerText || '').replace(/\n/g, ' ').slice(0, 150); });
    const key = s.replace(/\d+(:\d+)?s?\b/g, '#');
    if (key !== last) { last = key; n++; console.log(Math.round((Date.now() - t0) / 1000) + 's', s.slice(0, 300)); await shot(page, D + `07_3d2d_running_${String(n).padStart(2, '0')}.png`, { desc: 'live: ' + s.slice(0, 100), elapsed_s: Math.round((Date.now() - t0) / 1000) }); }
    if (/Completed|Failed|Needs review|Cancelled/.test(s) && !/Running/.test(s) && Date.now() - t0 > 20000) break;
  }
  process.exit(0);
})();
