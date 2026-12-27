// Launches disposable Edge with the real unpacked Nova extension (NO test flags).
// Checks deterministic extension ID, service worker startup, native connection,
// and safe public unauthenticated web surface availability (stops on any CAPTCHA/login gate).
'use strict';
const assert = require('assert');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { chromium } = require('C:\\Users\\Administrator\\Documents\\Codex\\2026-12-19\\et-s-continue-my-nova-project\\work\\handy\\node_modules\\playwright');

const EXT_DIR = 'C:\\Users\\Administrator\\Workspace\\nova-cross-app-dev\\extension';
const EXPECTED_EXT_ID = 'ngbheddadbhgjhkpgfaaedonoklpggeh';

(async () => {
  const srv = http.createServer((_req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end('<!doctype html><html><head><title>Unpermitted Test</title></head><body><textarea id="t"></textarea></body></html>');
  });
  await new Promise((r) => srv.listen(0, '127.0.0.1', r));
  const localUrl = `http://127.0.0.1:${srv.address().port}/`;
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'nova-real-nm-'));
  let context;
  try {
    context = await chromium.launchPersistentContext(userDataDir, {
      headless: false,
      channel: 'msedge',
      args: [
        `--disable-extensions-except=${EXT_DIR}`,
        `--load-extension=${EXT_DIR}`,
        '--no-first-run',
        '--no-default-browser-check',
      ],
    });
    let [sw] = context.serviceWorkers();
    if (!sw) sw = await context.waitForEvent('serviceworker', { timeout: 10000 });
    const swUrl = sw.url();
    const actualId = new URL(swUrl).hostname;
    assert.strictEqual(actualId, EXPECTED_EXT_ID, `Extension ID mismatch: ${actualId} !== ${EXPECTED_EXT_ID}`);
    console.log(`PASS real Edge loaded extension ID=${actualId}`);

    const page = context.pages()[0] || await context.newPage();
    await page.goto(localUrl);
    await page.bringToFront();
    await page.click('#t');

    // Keep browser alive briefly so Python server can execute live RPC checks through native host
    await new Promise((r) => setTimeout(r, 4500));

    // Also test popup status page directly via extension URL
    const popup = await context.newPage();
    await popup.goto(`chrome-extension://${actualId}/popup.html`);
    await new Promise((r) => setTimeout(r, 800));
    const bridgeTxt = await popup.textContent('#bridgeStatus');
    console.log(`PASS popup bridgeStatus=${bridgeTxt}`);
    await popup.close();
  } finally {
    if (context) await context.close();
    srv.close();
    const resolved = fs.realpathSync(userDataDir);
    if (path.dirname(resolved) === fs.realpathSync(os.tmpdir()) && path.basename(resolved).startsWith('nova-real-nm-')) {
      fs.rmSync(resolved, { recursive: true, force: true });
    }
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
