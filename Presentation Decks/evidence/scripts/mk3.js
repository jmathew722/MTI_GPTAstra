const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach();
  await page.locator('a:visible, button:visible').filter({ hasText: /^Engineering flags/ }).first().click(); await page.waitForTimeout(2500);
  await shot(page, '03_UI_Changes/10_ui_engineering_markup_A001921E.png', { part: 'A001921E', desc: 'Pipeline Results page: Engineering flags for A001921E (Nov 25 run, real flags; NOT the Dec 2 demo part)' });
  await page.getByText('Overview', { exact: true }).first().click().catch(() => {});
  process.exit(0);
})();
