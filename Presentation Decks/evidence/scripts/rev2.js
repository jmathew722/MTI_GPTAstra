const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach(); const D = '02_3D_to_2D/_pre/';
  await page.getByText('Match reference', { exact: true }).first().click(); await page.waitForTimeout(4000);
  await page.waitForTimeout(1500);
  await shot(page, D + '06_3d2d_reference_match_mode.png', { desc: 'Reference drawing: Match reference mode' });
  console.log(await page.evaluate(() => document.getElementById('rv-acc-ref-btn').parentElement.innerText.replace(/\n/g, ' | ').slice(0, 1500)));
  console.log(await page.evaluate(() => [...document.querySelectorAll('input,select,button')].filter(e => e.offsetParent && /ref|match|cand|auto/i.test(e.id + e.className + e.textContent)).map(e => e.tagName + '#' + e.id + ' ' + e.textContent.trim().slice(0, 50)).join('\n')));
  process.exit(0);
})();
