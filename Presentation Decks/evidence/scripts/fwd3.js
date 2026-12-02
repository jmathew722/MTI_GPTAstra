const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach();
  await page.waitForTimeout(1000);
  await shot(page, '01_2D_to_3D/_pre/04_2d3d_complete_full.png', { part: 'A001151E', desc: 'Completed workspace' });
  await page.click('#dr-toggle'); await page.waitForTimeout(2500);
  await shot(page, '01_2D_to_3D/_pre/05_2d3d_results_open.png', { part: 'A001151E', desc: 'Pipeline Results drawer open' });
  const tabs = await page.evaluate(() => [...document.querySelectorAll('[role=tab], .dr-tab, .tab')].filter(e => e.offsetParent).map(e => e.id + '|' + e.className.toString().slice(0, 30) + '|' + e.textContent.trim().slice(0, 30)));
  console.log(tabs.join('\n'));
  process.exit(0);
})();
