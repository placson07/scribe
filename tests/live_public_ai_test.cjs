const fs = require('fs'), os = require('os'), path = require('path');
const { chromium } = require('playwright');
const CONTENT_JS = fs.readFileSync('C:\\Users\\Administrator\\Workspace\\nova-cross-app-dev\\extension\\content.js', 'utf8');

(async () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'nova-live-ai2-'));
  const ctx = await chromium.launchPersistentContext(d, {
    headless: false, channel: 'msedge',
    args: ['--no-first-run', '--no-default-browser-check'],
  });
  try {
    const page = ctx.pages()[0] || await ctx.newPage();

    // 1. Live unauthenticated ChatGPT (evaluate bypasses page CSP just like extension isolated world)
    await page.goto('https://chatgpt.com/', { waitUntil: 'domcontentloaded', timeout: 15000 });
    await page.bringToFront();
    await page.waitForSelector('textarea', { timeout: 10000 });
    await page.click('textarea');
    await page.evaluate(CONTENT_JS);
    const cg = await page.evaluate(() => {
      const el = document.activeElement;
      const before = el.value || '';
      const c = globalThis.__novaContentTest.capture('ai_chatgpt');
      if (c.result !== 'captured') return { c, tag: el.tagName, id: el.id };
      const r = globalThis.__novaContentTest.commit({ ticket: c.ticket, deadline: Date.now() + 5000 }, 'synthetic unsent nova test');
      const after = el.value || '';
      return { c, r, tag: el.tagName, before, after, stillSameUrl: location.pathname };
    });
    console.log('LIVE_CHATGPT:', JSON.stringify(cg));

    // 2. Live unauthenticated Perplexity (contenteditable)
    await page.goto('https://www.perplexity.ai/', { waitUntil: 'domcontentloaded', timeout: 15000 });
    await page.bringToFront();
    await page.waitForSelector('[contenteditable="true"]', { timeout: 10000 });
    await page.click('[contenteditable="true"]');
    await page.evaluate(CONTENT_JS);
    const px = await page.evaluate(() => {
      const el = document.activeElement;
      const c = globalThis.__novaContentTest.capture('ai_perplexity');
      if (c.result !== 'captured') return { c, tag: el.tagName, isCE: !!el.isContentEditable };
      const r = globalThis.__novaContentTest.commit({ ticket: c.ticket, deadline: Date.now() + 5000 }, 'synthetic unsent nova test');
      return { c, r, tag: el.tagName, textAfter: (el.innerText || el.textContent || '').trim(), stillSameUrl: location.pathname };
    });
    console.log('LIVE_PERPLEXITY:', JSON.stringify(px));
  } finally {
    await ctx.close();
    fs.rmSync(d, { recursive: true, force: true });
  }
})().catch(e => { console.error(e); process.exit(1); });
