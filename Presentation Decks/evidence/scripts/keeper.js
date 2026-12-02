// Launches a NEW headed Chromium window on the live SolidFlow UI and keeps it alive (CDP on :9333) so driver scripts can attach.
const { chromium } = require('../../../FINAL_UI/tests/e2e/node_modules/@playwright/test');
(async () => {
  const url = process.argv[2] || 'http://127.0.0.1:8251/';
  const b = await chromium.launch({ headless: false, args: ['--remote-debugging-port=9333', '--window-size=1920,1080', '--window-position=0,0', '--force-dark-mode'] });
  const ctx = await b.newContext({ viewport: null, colorScheme: 'dark' });
  const p = await ctx.newPage(); await p.goto(url);
  console.log('keeper ready', url);
  setInterval(() => {}, 1 << 30);
})();
