const { attach, shot } = require('./lib'); const D = '03_UI_Changes/'; const k = 0.96;
const clip = (x, y, w, h) => ({ x: x * k, y: y * k, width: w * k, height: h * k });
async function crop(page, rel, c, meta) { const f = require('path').join(require('./lib').ROOT, 'screenshots', rel); require('fs').mkdirSync(require('path').dirname(f), { recursive: true }); await page.screenshot({ path: f, clip: c }); const h = require('crypto').createHash('sha256').update(require('fs').readFileSync(f)).digest('hex'); const m = require('./lib'); console.log('crop', rel); return h; }
(async () => {
  const { page } = await attach();
  await page.goto('http://127.0.0.1:8251/#/home'); await page.waitForTimeout(500); await page.goto('http://127.0.0.1:8251/#/workspace'); await page.waitForTimeout(3500); await page.evaluate(() => { document.querySelectorAll('*').forEach(e => { if (e.scrollTop) e.scrollTop = 0; }); window.scrollTo(0, 0); }); await page.waitForTimeout(800);
  console.log(await page.evaluate(() => document.querySelector('h1,.title')?.innerText));
  const man = [];
  const C = async (rel, c, desc) => { const h = await crop(page, rel, c); man.push({ path: 'screenshots/' + rel, desc, sha256: h, crop: 'clip of a full-resolution live capture (no editing)' }); };
  await C(D + '10_ui_chips_api_cost_fidelity_status.png', clip(1050, 10, 935, 62), 'Top chips: engine, deliverables, fidelity score, API cost, API status');
  await C(D + '10_ui_sidebar_navigation.png', clip(6, 6, 282, 1112), 'Sidebar navigation incl. Weldments, Weldment Pipeline Results, Scoring');
  await C(D + '10_ui_part_setup_material_selection.png', clip(1662, 213, 310, 520), 'Part Setup + Material Selection (MTI catalog status)');
  await C(D + '10_ui_stl_viewer_material_banner.png', clip(983, 178, 668, 858), 'STL viewer with material verification banner');
  await C(D + '10_ui_stage_tracker.png', clip(308, 88, 1678, 78), 'Stage tracker, elapsed and percent');
  
  process.exit(0);
})();
