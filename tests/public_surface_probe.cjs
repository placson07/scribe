const fs = require('fs'), os = require('os'), path = require('path');
const { chromium } = require('playwright');
const EXT_DIR = 'C:\\Users\\Administrator\\Workspace\\nova-cross-app-dev\\extension';
const EXT_ID = 'ngbheddadbhgjhkpgfaaedonoklpggeh';
(async () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'nova-pub-'));
  const ctx = await chromium.launchPersistentContext(d, {
    headless: false, channel: 'msedge',
    args: [`--disable-extensions-except=${EXT_DIR}`, `--load-extension=${EXT_DIR}`, '--no-first-run', '--no-default-browser-check'],
  });
  try {
    let [sw] = ctx.serviceWorkers();
    if (!sw) sw = await ctx.waitForEvent('serviceworker', { timeout: 10000 });
    await new Promise(r => setTimeout(r, 1500));
    const swStatus = await sw.evaluate(() => ({ err: globalThis.__novaLastError || null }));
    const p = ctx.pages()[0] || await ctx.newPage();
    await p.goto(`chrome-extension://${EXT_ID}/popup.html`);
    await new Promise(r => setTimeout(r, 1000));
    console.log('POPUP_STATUS:', await p.textContent('#bridgeStatus'), 'SW_ERR:', swStatus.err);
    const tab = await ctx.newPage();
    for (const u of ['https://www.perplexity.ai/', 'https://chatgpt.com/']) {
      try {
        await tab.goto(u, { waitUntil: 'domcontentloaded', timeout: 12000 });
        await new Promise(r => setTimeout(r, 2500));
        const info = await tab.evaluate(() => ({
          url: location.href,
          title: document.title,
          hasTextarea: !!document.querySelector('textarea'),
          hasCE: !!document.querySelector('[contenteditable=true]'),
          captcha: !!document.querySelector('iframe[src*=challenges],iframe[src*=turnstile],#challenge-form,.cf-challenge'),
        }));
        console.log('SURFACE:', JSON.stringify(info));
      } catch (e) {
        console.log('SURFACE_ERR:', u, e.message);
      }
    }
  } finally {
    await ctx.close();
    fs.rmSync(d, { recursive: true, force: true });
  }
})().catch(e => { console.error(e); process.exit(1); });
