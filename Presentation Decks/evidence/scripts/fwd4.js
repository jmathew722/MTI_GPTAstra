const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach();
  const ids = ['overview','extraction','build_plan','verification','material','flags','model_check','must_meet','corrections','files','cost','console','events','scoring_rubric'];
  for (const id of ids) {
    const el = page.locator('#drs-' + id); if (!(await el.count())) continue;
    await el.click().catch(() => {}); await page.waitForTimeout(1500);
    await shot(page, `01_2D_to_3D/_pre/05_2d3d_results_${id}.png`, { part: 'A001151E', desc: 'Results: ' + id });
  }
  process.exit(0);
})();
