// Visible disposable Edge driver for live_worker_edge_e2e.py.
// Zero personal accounts, zero cookies, zero Enter/Send, stops on any CAPTCHA.
'use strict';
const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { chromium } = require('C:\\Users\\Administrator\\Documents\\Codex\\2026-12-19\\et-s-continue-my-nova-project\\work\\handy\\node_modules\\playwright');

const EXT_DIR = 'C:\\Users\\Administrator\\Workspace\\nova-cross-app-dev\\extension';
const EXT_ID = 'ngbheddadbhgjhkpgfaaedonoklpggeh';

(async () => {
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'nova-live-worker-edge-'));
  let ctx;
  try {
    ctx = await chromium.launchPersistentContext(userDataDir, {
      headless: false,
      channel: 'msedge',
      args: [
        `--disable-extensions-except=${EXT_DIR}`,
        `--load-extension=${EXT_DIR}`,
        '--no-first-run',
        '--no-default-browser-check',
      ],
    });
    let [sw] = ctx.serviceWorkers();
    if (!sw) sw = await ctx.waitForEvent('serviceworker', { timeout: 10000 });
    const actualId = new URL(sw.url()).hostname;
    assert.strictEqual(actualId, EXT_ID, `Extension ID mismatch: ${actualId}`);
    console.log(`EXT_ID_OK=${actualId}`);

    // 1. Check popup reports Connected when real speech21.py worker is serving the pipe
    const popup = ctx.pages()[0] || await ctx.newPage();
    await popup.goto(`chrome-extension://${EXT_ID}/popup.html`);
    await new Promise((r) => setTimeout(r, 1500));
    const bridgeTxt = (await popup.textContent('#bridgeStatus')).trim();
    const noteTxt = (await popup.textContent('#note')).trim();
    const swDiag = await sw.evaluate(() => ({
      hasPort: typeof port !== 'undefined' ? Boolean(port) : 'scoped',
      lastError: globalThis.__novaLastError || null,
    }));
    console.log(`POPUP_BRIDGE_STATUS=${bridgeTxt} NOTE=${JSON.stringify(noteTxt)} SW_DIAG=${JSON.stringify(swDiag)}`);

    // 2. Open fresh unauthenticated ChatGPT tab (check for CAPTCHA first)
    const tab = await ctx.newPage();
    await tab.goto('https://chatgpt.com/', { waitUntil: 'domcontentloaded', timeout: 15000 });
    await tab.bringToFront();
    await new Promise((r) => setTimeout(r, 2000));
    const surface = await tab.evaluate(() => ({
      url: location.href,
      hasTextarea: !!document.querySelector('textarea'),
      captcha: !!document.querySelector('iframe[src*=challenges],iframe[src*=turnstile],#challenge-form,.cf-challenge'),
    }));
    console.log(`CHATGPT_SURFACE=${JSON.stringify(surface)}`);
    if (surface.captcha) {
      console.log('STOP_CAPTCHA=true');
      return;
    }
    if (surface.hasTextarea) {
      await tab.click('textarea');
    }

    // Keep browser alive so Python driver sends bridge:capture (verifying fail-closed before Allow Origin)
    await new Promise((r) => setTimeout(r, 4500));

    // Also inspect what popup policy/permission displays for ChatGPT (opened as extension tab)
    await tab.evaluate(() => {});
    const swInfo = await sw.evaluate(() => ({
      lastError: globalThis.__novaLastError || null,
    }));
    console.log(`SW_INFO=${JSON.stringify(swInfo)}`);
  } finally {
    if (ctx) await ctx.close();
    const resolved = fs.realpathSync(userDataDir);
    if (path.dirname(resolved) === fs.realpathSync(os.tmpdir()) && path.basename(resolved).startsWith('nova-live-worker-edge-')) {
      fs.rmSync(resolved, { recursive: true, force: true });
    }
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
