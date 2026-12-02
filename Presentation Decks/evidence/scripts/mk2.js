const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach();
  await page.goto('http://127.0.0.1:8251/#/projects'); await page.waitForTimeout(3000);
  const row = page.locator('tr, .proj-row').filter({ hasText: 'A001921E' }).first();
  await row.getByText('Results', { exact: false }).first().click(); await page.waitForTimeout(4000);
  console.log(await page.evaluate(() => location.hash + ' ' + document.title));
  console.log(await page.evaluate(() => [...document.querySelectorAll('a,button')].filter(e => e.offsetParent && /markup|flags/i.test(e.textContent + e.id)).map(e => e.id + '|' + e.textContent.trim().slice(0, 40)).join('\n')));
  await shot(page, '03_UI_Changes/10_ui_results_A001921E_open.png', { part: 'A001921E', desc: 'Pipeline Results for A001921E (Nov 25 run, older example with real engineering flags)' });
  process.exit(0);
})();
