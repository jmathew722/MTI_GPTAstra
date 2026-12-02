const { attach, shot } = require('./lib'); const D = '02_3D_to_2D/_pre/';
(async () => {
  const { page } = await attach();
  for (const m of ['Side by side', 'Overlay', 'Difference']) {
    await page.getByText(m, { exact: true }).first().click().catch(() => {}); await page.waitForTimeout(2000);
    await shot(page, D + `09_3d2d_drawing_${m.replace(/ /g, '_').toLowerCase()}.png`, { part: '115C_ir', desc: 'Generated drawing viewer mode: ' + m });
  }
  await page.getByText('Side by side', { exact: true }).first().click().catch(() => {});
  await page.locator('#rv-left-src').click(); await page.waitForTimeout(2500);
  await shot(page, D + '09_3d2d_source_pdf_vs_generated.png', { part: '115C_ir', desc: 'Source reference PDF (left) next to generated drawing (right)' });
  await page.locator('#rv-left-3d').click(); await page.waitForTimeout(1200);
  for (const t of ['overview','compare','inventory','plan','coverage','review','verification','files','logs']) {
    await page.locator('#rv-tab-' + t).click(); await page.waitForTimeout(1500);
    await page.evaluate(() => document.querySelector('#rv-tab-overview').scrollIntoView({ block: 'start' })); await page.waitForTimeout(800);
    await shot(page, D + `08_3d2d_tab_${t}.png`, { part: '115C_ir', desc: '3D to 2D tab ' + t + ' (scrolled to panel)' });
  }
  await page.evaluate(() => window.scrollTo(0,0));
  process.exit(0);
})();
