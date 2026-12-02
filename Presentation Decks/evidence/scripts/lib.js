const fs = require('fs'), path = require('path'), crypto = require('crypto');
const { chromium } = require('../../../FINAL_UI/tests/e2e/node_modules/@playwright/test');
const ROOT = path.resolve(__dirname, '../..');
const MAN = path.join(ROOT, 'evidence', 'Screenshot_Manifest.json');
exports.ROOT = ROOT;
exports.attach = async () => {
  const b = await chromium.connectOverCDP('http://127.0.0.1:9333');
  const ctx = b.contexts()[0]; const page = ctx.pages()[0];
  const cdp = await ctx.newCDPSession(page);
  await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 2, mobile: false });
  return { b, page, cdp };
};
let man = []; try { man = JSON.parse(fs.readFileSync(MAN, 'utf8')); } catch (e) {}
exports.shot = async (page, rel, meta = {}, locator = null) => {
  const f = path.join(ROOT, 'screenshots', rel); fs.mkdirSync(path.dirname(f), { recursive: true });
  if (locator) await locator.screenshot({ path: f }); else await page.screenshot({ path: f, fullPage: !!meta.full });
  const h = crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex');
  const rec = { id: rel.replace(/[\/]/g, '_'), path: 'screenshots/' + rel, ts: new Date().toISOString(), tz: 'America/New_York (EST)', route: await page.evaluate(() => location.hash), viewport: '1920x1080@2x', sha256: h, ...meta };
  man = man.filter(r => r.path !== rec.path); man.push(rec);
  fs.writeFileSync(MAN, JSON.stringify(man, null, 1));
  console.log('shot', rel); return rec;
};
