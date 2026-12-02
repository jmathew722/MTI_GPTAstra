const { attach } = require('./lib'); const fs = require('fs');
(async () => { const { page } = await attach(); const id = fs.readFileSync('evidence/run_logs/weld_run_id.txt', 'utf8').trim();
  await page.goto('http://127.0.0.1:8251/#/weldments?run=' + id); await page.waitForTimeout(3000); console.log(await page.evaluate(() => location.hash + ' | ' + document.querySelector('#wf-chip-run')?.innerText.replace(/\n/g, ' '))); process.exit(0); })();
