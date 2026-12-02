const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach();
  await page.goto('http://127.0.0.1:8251/#/home'); await page.reload(); await page.waitForTimeout(3000);
  await shot(page, '00_home/01_home_full.png', { status: 'live', desc: 'Home, current build' });
  await page.setInputFiles('#home-file', 'C:/Users/joeka/OneDrive/Desktop/UI_Astra/data/inputs/simple_parts/A001151E.PDF'); await page.waitForTimeout(2500);
  await shot(page, '01_2D_to_3D/_pre/02_2d3d_import_home.png', { part: 'A001151E', desc: 'PDF chosen on Home' });
  await page.click('#home-create'); await page.waitForTimeout(5000);
  await page.waitForTimeout(3000);
  await shot(page, '01_2D_to_3D/_pre/02_2d3d_import_full.png', { part: 'A001151E', desc: 'Workspace after import, before run' });
  await page.click('#rt-acc-btn').catch(()=>{}); await page.waitForTimeout(1500);
  await shot(page, '01_2D_to_3D/_pre/02_2d3d_runtime_cost_before.png', { part: 'A001151E', desc: 'Runtime & cost panel before run (estimate)' });
  console.log(await page.evaluate(() => document.querySelector('#rt-acc-btn')?.parentElement?.innerText?.slice(0, 600)));
  process.exit(0);
})();
