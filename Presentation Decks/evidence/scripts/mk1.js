const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach();
  await page.goto('http://127.0.0.1:8251/#/projects'); await page.waitForTimeout(3000);
  const rows = await page.evaluate(() => [...document.querySelectorAll('tr, .proj-row, .card')].map(e => e.innerText.replace(/\n/g, ' ').slice(0, 120)).filter(t => /A0019|A0406|A0402/.test(t)).slice(0, 8)); console.log(rows.join('\n'));
  console.log(await page.evaluate(() => [...document.querySelectorAll('button,a')].filter(e => e.offsetParent && /open|results|workspace/i.test(e.textContent)).slice(0, 8).map(e => e.textContent.trim() + '|' + (e.getAttribute('href') || e.id)).join('\n')));
  process.exit(0);
})();
