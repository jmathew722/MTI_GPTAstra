const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach(); const D = '02_3D_to_2D/_pre/';
  await page.setInputFiles('#rv-files', 'C:/Users/joeka/OneDrive/Desktop/UI_Astra/FINAL_OUTPUTs/A001151E/115C_ir.SLDPRT'); await page.waitForTimeout(6000);
  await shot(page, D + '06_3d2d_setup_full.png', { part: '115C_ir (from forward run 030d579b4384)', desc: '3D to 2D setup after importing native SLDPRT' });
  for (const [id, n] of [['rv-acc-tpl-btn', 'template'], ['rv-acc-ref-btn', 'reference'], ['rv-acc-adv-btn', 'advanced'], ['rv-acc-rt-btn', 'runtime']]) {
    const b = page.locator('#' + id); if ((await b.getAttribute('aria-expanded')) !== 'true') await b.click(); await page.waitForTimeout(1200);
    await b.scrollIntoViewIfNeeded();
    await shot(page, D + `06_3d2d_setup_${n}.png`, { desc: 'Setup accordion: ' + n });
    console.log(n, '::', await page.evaluate(i => document.getElementById(i).closest('section,div.acc,.accordion,div')?.parentElement?.innerText.replace(/\n/g, ' | ').slice(0, 700), id));
  }
  process.exit(0);
})();
