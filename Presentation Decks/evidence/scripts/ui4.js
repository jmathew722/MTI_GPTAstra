const { attach } = require('./lib'); const D = '03_UI_Changes/'; const k = 0.96; const path = require('path'), fs = require('fs'), crypto = require('crypto');
const ROOT = require('./lib').ROOT; const clip = (x, y, w, h) => ({ x: x * k, y: y * k, width: w * k, height: h * k });
(async () => {
  const { page } = await attach(); await page.goto('http://127.0.0.1:8251/#/home'); await page.waitForTimeout(500); await page.goto('http://127.0.0.1:8251/#/reverse'); await page.waitForTimeout(4500); await page.evaluate(() => { document.querySelectorAll('*').forEach(e => { if (e.scrollTop) e.scrollTop = 0; }); window.scrollTo(0, 0); }); await page.waitForTimeout(800); const out = [];
  const C = async (rel, c, desc) => { const f = path.join(ROOT, 'screenshots', rel); fs.mkdirSync(path.dirname(f), { recursive: true }); await page.screenshot({ path: f, clip: c }); out.push({ path: 'screenshots/' + rel, desc, sha256: crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex'), ts: new Date().toISOString(), crop: 'clip of live capture, unedited' }); console.log('crop', rel); };
  await C(D + '10_ui_3d2d_stage_tracker_10_stages.png', clip(320, 48, 1650, 100), '3D to 2D 10-stage run tracker incl. Compare and correct, Verification (warning)');
  await C(D + '10_ui_3d2d_drawing_viewer_compare_modes.png', clip(967, 160, 632, 630), 'Generated drawing viewer: sheet nav, Needs Review, Side by side / Overlay / Difference');
  await C(D + '10_ui_3d2d_batch_queue.png', clip(320, 800, 1266, 188), 'Batch queue: runtime 333.6 s, coverage 63.3%, 23 open review items, PDF/SLDDRW/STL files');
  await C(D + '10_ui_3d2d_setup_rail_export.png', clip(1610, 160, 358, 826), 'Setup rail: reference mode, run, estimate, draft-review export gating');
  
  process.exit(0);
})();
