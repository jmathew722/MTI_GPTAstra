const { attach, shot } = require('./lib');
(async () => {
  const { page } = await attach();
  await page.goto('http://127.0.0.1:8251/#/workspace'); await page.waitForTimeout(3000);
  const b = page.locator('#mat-acc-btn'); if ((await b.getAttribute('aria-expanded')) !== 'true') await b.click(); await page.waitForTimeout(1500);
  console.log(await page.evaluate(() => document.querySelector('#mat-acc-btn').parentElement.innerText.replace(/\n/g, ' | ').slice(0, 1200)));
  console.log(await page.evaluate(() => [...document.querySelectorAll('#mat-acc-btn ~ * select, #mat-acc-btn ~ * input, #mat-acc-btn ~ * button')].map(e => e.tagName + '#' + e.id + ' ' + (e.textContent || e.value).trim().slice(0, 40)).join('\n')));
  process.exit(0);
})();
