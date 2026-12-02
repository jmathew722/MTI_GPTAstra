const { attach, shot } = require('./lib');
const fs = require('fs');
(async () => {
  const { page } = await attach();
  await page.click('#save-part-btn'); await page.waitForTimeout(3000);
  await shot(page, '01_2D_to_3D/_pre/02_2d3d_saved_ready.png', { part: 'A001151E', desc: 'Part saved to session, ready to run' });
  await page.click('#mat-acc-btn'); await page.waitForTimeout(1500);
  await shot(page, '03_UI_Changes/10_ui_material_selection_open.png', { part: 'A001151E', desc: 'Material Selection panel (MTI library selector) before run' });
  await page.click('#mat-acc-btn'); await page.waitForTimeout(500);
  const t0 = Date.now(); let last = ''; let n = 0;
  await page.click('#run-btn'); console.log('RUN CLICKED', new Date().toISOString());
  while (Date.now() - t0 < 20 * 60 * 1000) {
    await page.waitForTimeout(4000);
    const st = await page.evaluate(() => ({
      stages: [...document.querySelectorAll('.stepper *, [class*=stage]')].length,
      txt: (document.querySelector('header, .topbar, main')?.innerText || '').slice(0, 300).replace(/\n/g, ' | '),
      rt: document.querySelector('#rt-acc-btn')?.parentElement?.innerText.replace(/\n/g, ' | ').slice(0, 400),
      run: document.querySelector('#run-btn')?.innerText }));
    const key = st.txt + st.rt + st.run;
    if (key !== last) { last = key; n++; console.log(Math.round((Date.now() - t0) / 1000) + 's', st.run, '::', st.rt.slice(0, 200)); await shot(page, `01_2D_to_3D/_pre/03_2d3d_running_${String(n).padStart(2, '0')}.png`, { part: 'A001151E', desc: 'live: ' + st.run + ' ' + st.rt.slice(0, 80), elapsed_s: Math.round((Date.now() - t0) / 1000) }); }
    if (/Run Pipeline/i.test(st.run || '') && !/Running|Cancel/i.test(st.rt || '') && (Date.now() - t0) > 15000) break;
  }
  process.exit(0);
})();
