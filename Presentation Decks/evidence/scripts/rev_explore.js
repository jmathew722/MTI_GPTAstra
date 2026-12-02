const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach();
  await page.goto('http://127.0.0.1:8251/#/reverse'); await page.waitForTimeout(3000);
  await shot(page, '02_3D_to_2D/_pre/06_3d2d_empty_full.png', { desc: '3D to 2D empty' });
  console.log(await page.evaluate(() => [...document.querySelectorAll('button,input,select,summary,textarea')].filter(e => e.offsetParent || e.type === 'file').map(e => e.tagName + '#' + e.id + '[' + (e.type || '') + '] ' + (e.textContent || e.value || e.placeholder || '').trim().slice(0, 40)).join('\n')));
  process.exit(0);
})();
