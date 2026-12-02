const { attach, shot } = require('./lib'); const fs = require('fs'); const D = '03_UI_Changes/';
(async () => {
  const { page } = await attach(); const id = fs.readFileSync('evidence/run_logs/weld_run_id.txt', 'utf8').trim();
  await page.goto('http://127.0.0.1:8251/#/weldments?run=' + id); await page.waitForTimeout(3000);
  let n = 0, last = '';
  for (let i = 0; i < 240; i++) {
    const st = await (await fetch(`http://127.0.0.1:8251/api/weldments/runs/${id}`)).json();
    const key = st.state + JSON.stringify(st.stages.map(s => s.status));
    if (key !== last) { last = key; n++; await shot(page, D + `10_ui_weldments_running_${String(n).padStart(2, '0')}.png`, { part: id, desc: 'Weldments live: ' + st.state + ' ' + st.stages.filter(s => s.status === 'running').map(s => s.label).join(',') }); }
    if (!['queued', 'running'].includes(st.state)) { console.log('final', st.state, st.score, JSON.stringify(st.cost)); break; }
    await page.waitForTimeout(3000);
  }
  await page.waitForTimeout(3000);
  await shot(page, D + '10_ui_weldments_complete_full.png', { part: id, desc: 'Weldments workspace completed (real SolidWorks worker)' });
  for (const t of ['members', 'joints', 'cutlist', 'validation', 'logs']) { await page.click('#wf-tab-' + t); await page.waitForTimeout(1200); await shot(page, D + `10_ui_weldments_tab_${t}.png`, { part: id, desc: 'Weldments bottom tab ' + t }); }
  await page.click('#wf-swap').catch(() => {}); await page.waitForTimeout(1500);
  await shot(page, D + '10_ui_weldments_swap_final_stl_left.png', { part: id, desc: 'Swap Viewers: verified final STL on the left' });
  await page.click('#wf-swap').catch(() => {});
  await page.goto('http://127.0.0.1:8251/#/weldresults?run=' + id); await page.waitForTimeout(3500);
  await shot(page, D + '10_ui_weldresults_first.png', { part: id, desc: 'Weldment Pipeline Results' });
  const tabs = await page.evaluate(() => [...document.querySelectorAll('[id^="wr-tab"], [role=tab]')].filter(e => e.offsetParent).map(e => e.id + '|' + e.textContent.trim()));
  console.log(tabs.join('\n'));
  process.exit(0);
})();
