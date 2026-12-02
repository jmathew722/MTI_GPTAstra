const { attach, shot } = require('./lib'); const D = '03_UI_Changes/'; const k = 0.96; const path = require('path'), fs = require('fs'), crypto = require('crypto');
const clip = (x, y, w, h) => ({ x: x * k, y: y * k, width: w * k, height: h * k });
(async () => {
  const { page } = await attach();
  await page.goto('http://127.0.0.1:8251/#/reverse'); await page.waitForTimeout(4000);
  console.log((await page.evaluate(() => document.body.innerText)).slice(0, 300).replace(/\n/g, ' | '));
  await shot(page, D + '10_ui_3d2d_full_after_nav.png', { desc: '3D to 2D page after navigation (state restored?)' });
  process.exit(0);
})();
