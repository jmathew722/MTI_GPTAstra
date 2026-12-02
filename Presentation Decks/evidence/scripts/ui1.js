const { attach, shot } = require('./lib'); const D = '03_UI_Changes/';
(async () => {
  const { page } = await attach();
  for (const [h, n, d] of [['scoring','10_ui_scoring_page','Scoring page (grading spectrum, fidelity rubric)'],['projects','10_ui_projects','Projects: previews, newest first, run time/cost'],['recent','10_ui_recent_files','Recent Files'],['results','10_ui_pipeline_results_page','Pipeline Results page'],['help','10_ui_help','Help'],['settings','10_ui_settings','Settings (materials library, providers)']]) {
    await page.goto('http://127.0.0.1:8251/#/' + h); await page.waitForTimeout(3500);
    await shot(page, D + n + '.png', { desc: d });
  }
  await page.goto('http://127.0.0.1:8251/#/weldments'); await page.waitForTimeout(3500);
  await shot(page, D + '10_ui_weldments_empty.png', { desc: 'Weldments workspace empty state' });
  console.log(await page.evaluate(() => [...document.querySelectorAll('button,input,select,summary')].filter(e => e.offsetParent || e.type === 'file').map(e => e.tagName + '#' + e.id + ' ' + (e.textContent || e.value || '').trim().slice(0, 40)).join('\n')));
  process.exit(0);
})();
