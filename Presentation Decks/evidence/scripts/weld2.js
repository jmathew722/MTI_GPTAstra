const { attach, shot } = require('./lib'); const fs = require('fs'); const D = '03_UI_Changes/';
(async () => {
  const { page } = await attach(); const id = fs.readFileSync('evidence/run_logs/weld_run_id.txt', 'utf8').trim();
  await page.goto('http://127.0.0.1:8251/#/weldresults?run=' + id); await page.waitForTimeout(3000);
  for (const t of ['extraction','members','assembly','cutlist','model','specs','scoring','corrections','exports','logs']) {
    await page.click('#wfr-tab-' + t); await page.waitForTimeout(1500);
    await shot(page, D + `10_ui_weldresults_${t}.png`, { part: id, desc: 'Weldment Pipeline Results: ' + t });
  }
  process.exit(0);
})();
