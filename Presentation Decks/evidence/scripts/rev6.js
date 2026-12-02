const { attach, shot } = require('./lib'); const fs = require('fs'), crypto = require('crypto');
(async () => {
  const { page } = await attach();
  for (const [id, n] of [['rv-exp-slddrw', 'drawing.slddrw'], ['rv-exp-pdf', 'drawing.pdf']]) {
    let resp; const h = r => { if (/\/export|\/files\//.test(r.url())) resp = r; }; page.on('response', h);
    const [d] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), page.click('#' + id)]); await page.waitForTimeout(1500); page.off('response', h);
    let b = null; try { b = await resp.body(); } catch (e) { console.log('nobody', e.message); }
    console.log(id, 'suggested', d.suggestedFilename(), 'resp', resp && resp.url(), resp && resp.status(), b && b.length, b && crypto.createHash('sha256').update(b).digest('hex').slice(0, 16));
    if (b) fs.writeFileSync('evidence/demo_artifacts/rev_115C_ir/ui_download_' + d.suggestedFilename(), b);
  }
  process.exit(0);
})();
