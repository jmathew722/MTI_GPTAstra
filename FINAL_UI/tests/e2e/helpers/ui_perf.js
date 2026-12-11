// Measured UI performance of the Assembly page (real server, mock worker, headless Chromium). Usage: node helpers/ui_perf.js <baseUrl> <out.json>
const { chromium } = require('../node_modules/playwright');
const fs = require('fs');
const base = process.argv[2] || 'http://127.0.0.1:8210';
const out = process.argv[3] || 'ui_perf.json';
const q = (xs, p) => { xs = xs.slice().sort((a, b) => a - b); return xs[Math.min(xs.length - 1, Math.round(p * (xs.length - 1)))]; };
(async () => {
  const browser = await chromium.launch();
  const res = { viewport: '1440x900', base, loads: [], run: [], typing: [] };
  for (let i = 0; i < 8; i++) {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const p = await ctx.newPage();
    const t0 = Date.now();
    await p.goto(base + '/#/assembly?mode=design');
    await p.waitForSelector('#asm-run', { state: 'visible' });
    await p.waitForFunction(() => window.McA && window.McA.store.get().session.id);
    const nav = await p.evaluate(() => { const n = performance.getEntriesByType('navigation')[0]; const lcp = performance.getEntriesByType('paint').map(e => [e.name, Math.round(e.startTime)]); return { dcl: Math.round(n.domContentLoadedEventEnd), load: Math.round(n.loadEventEnd), paint: lcp, js: performance.getEntriesByType('resource').filter(r => r.name.endsWith('.js')).length, transfer: Math.round(performance.getEntriesByType('resource').reduce((a, r) => a + (r.transferSize || 0), 0) / 1024) }; });
    res.loads.push({ ready_ms: Date.now() - t0, ...nav });
    if (i < 5) {
      await p.locator('#asm-fixture').selectOption('bolted_plate');
      await p.locator('#asm-worker').selectOption('mock');
      await p.waitForTimeout(1500);                 // the draft analysis (debounced) must have finished: Run is gated on it
      await p.waitForSelector('#asm-run:not([aria-disabled="true"])');
      const t1 = Date.now();
      await p.locator('#asm-run').click();
      await p.waitForFunction(() => /completed/i.test((document.querySelector('#asm-chip-run .chip-v') || {}).textContent || ''), null, { timeout: 60000 });
      res.run.push(Date.now() - t1);
    }
    await ctx.close();
  }
  const ready = res.loads.map(x => x.ready_ms);
  res.summary = { ready_p50_ms: q(ready, 0.5), ready_p95_ms: q(ready, 0.95), dcl_p50_ms: q(res.loads.map(x => x.dcl), 0.5), fcp_p50_ms: q(res.loads.map(x => (x.paint.find(e => e[0] === 'first-contentful-paint') || [0, 0])[1]), 0.5),
    js_files: res.loads[0].js, transfer_kb: res.loads[0].transfer, mock_run_click_to_completed_p50_ms: q(res.run, 0.5), mock_run_n: res.run.length };
  fs.writeFileSync(out, JSON.stringify(res, null, 2));
  console.log(JSON.stringify(res.summary));
  await browser.close();
})();
