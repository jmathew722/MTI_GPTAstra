const { attach } = require('./lib'); (async () => { const { page } = await attach(); console.log(await page.evaluate(() => location.hash)); process.exit(0); })();
