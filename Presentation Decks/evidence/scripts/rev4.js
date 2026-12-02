const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach(); const D = '02_3D_to_2D/_pre/';
  await page.waitForTimeout(1500);
  await shot(page, D + '08_3d2d_complete_full.png', { part: '115C_ir', desc: 'Completed 3D to 2D workspace' });
  for (const t of ['overview','compare','inventory','plan','coverage','review','verification','files','logs']) {
    const b = page.locator('#rv-tab-' + t); if (!(await b.count())) continue; await b.click(); await page.waitForTimeout(1800);
    await shot(page, D + `08_3d2d_tab_${t}.png`, { part: '115C_ir', desc: '3D to 2D tab ' + t });
    if (t === 'overview') console.log((await page.evaluate(() => document.body.innerText)).replace(/\n+/g, ' | ').slice(0, 2500));
  }
  process.exit(0);
})();
