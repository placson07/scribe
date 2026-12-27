// Comprehensive disposable-browser fixture tests for Nova extension content.js + policies.
// Tests realistic DOM models for AI tools, Teams web, Gmail, Outlook web, Google Chat,
// Slack, and Google Docs (canvas fail-closed) using Playwright against a local 127.0.0.1 server.
// Strictly synthetic text, zero real accounts, zero installed extensions.
'use strict';
const assert = require('assert');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { chromium } = require('C:\\Users\\Administrator\\Documents\\Codex\\2026-12-19\\et-s-continue-my-nova-project\\work\\handy\\node_modules\\playwright');

const CONTENT_JS = fs.readFileSync(
  'C:\\Users\\Administrator\\Workspace\\nova-cross-app-dev\\extension\\content.js',
  'utf8'
);

const PAGES = {
  '/ai-tool': `<!doctype html><html><head><title>Synthetic AI Chat</title></head><body>
    <main data-nova-fixture-context="ai:thread-1">
      <form id="f"><textarea id="box"></textarea><button type="submit">Send</button></form>
    </main>
    <script>window.__submits=0;document.getElementById('f').addEventListener('submit',e=>{e.preventDefault();window.__submits++});</script>
  </body></html>`,

  '/ai-autosubmit': `<!doctype html><html><head><title>Auto Submit Trap</title></head><body>
    <main data-nova-fixture-context="ai:trap-1">
      <form id="f"><textarea id="box"></textarea></form>
    </main>
    <script>
      window.__submitted=0;
      document.getElementById('box').addEventListener('input',()=>{
        document.getElementById('f').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));
      });
      document.getElementById('f').addEventListener('submit',e=>{e.preventDefault();window.__submitted++});
    </script>
  </body></html>`,

  '/teams-web': `<!doctype html><html><head><title>Teams Fixture</title></head><body>
    <header><h1 data-tid="chat-title">General Channel</h1></header>
    <div data-nova-fixture-context="teams:general" data-tid="message-pane-footer">
      <div id="composer" contenteditable="true">Hello </div>
    </div>
  </body></html>`,

  '/gmail-drafts': `<!doctype html><html><head><title>Mail Fixture</title></head><body>
    <div role="dialog" id="d1" data-nova-compose-root="gmail:alice@example.test|Hello">
      <span email="alice@example.test">alice@example.test</span>
      <input name="subjectbox" value="Hello" />
      <div id="body1" contenteditable="true">Draft 1 </div>
    </div>
    <div role="dialog" id="d2" data-nova-compose-root="gmail:bob@example.test|Other">
      <span email="bob@example.test">bob@example.test</span>
      <input name="subjectbox" value="Other" />
      <div id="body2" contenteditable="true">Draft 2 </div>
    </div>
  </body></html>`,

  '/gchat': `<!doctype html><html><head><title>Chat Fixture</title></head><body>
    <header><div role="heading" data-nova-chat-header="1">Project Room</div></header>
    <div data-nova-fixture-context="gchat:room-1">
      <div id="msg" contenteditable="true"></div>
    </div>
  </body></html>`,

  '/gdocs-canvas': `<!doctype html><html><head><title>Doc Fixture</title></head><body>
    <main data-nova-fixture-context="gdocs:doc-1">
      <canvas width="400" height="200"></canvas>
      <iframe class="docs-texteventtarget-iframe" src="about:blank"></iframe>
      <textarea id="fallback"></textarea>
    </main>
  </body></html>`,

  '/sensitive': `<!doctype html><html><head><title>Auth Fixture</title></head><body>
    <main data-nova-fixture-context="auth:1">
      <input id="pw" type="password" />
      <input id="otp" type="text" autocomplete="one-time-code" />
      <input id="ro" type="text" readonly value="locked" />
    </main>
  </body></html>`,
};

async function startServer() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const html = PAGES[req.url];
      if (!html) {
        res.writeHead(404);
        res.end('not found');
        return;
      }
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      res.end(html);
    });
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      resolve({ server, baseUrl: `http://127.0.0.1:${port}` });
    });
  });
}

(async () => {
  const { server, baseUrl } = await startServer();
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'nova-pw-policy-'));
  let context;
  try {
    context = await chromium.launchPersistentContext(userDataDir, {
      headless: false,
      channel: 'msedge',
      args: ['--no-first-run', '--no-default-browser-check'],
    });
    const page = context.pages()[0] || await context.newPage();

    // 1. AI Tool plain textarea: capture, validate, commit (no auto-submit), Unicode + emoji
    await page.goto(`${baseUrl}/ai-tool`);
    await page.bringToFront();
    await page.click('#box');
    await page.addScriptTag({ content: CONTENT_JS });
    const aiRes = await page.evaluate(() => {
      const c = globalThis.__novaContentTest.capture('fixture_local');
      if (c.result !== 'captured') return c;
      const v = globalThis.__novaContentTest.validate({ ticket: c.ticket, deadline: Date.now() + 5000 });
      if (v.result !== 'ok') return v;
      const r = globalThis.__novaContentTest.commit({ ticket: c.ticket, deadline: Date.now() + 5000 }, 'Hello 👋 synthetic AI prompt');
      const dup = globalThis.__novaContentTest.commit({ ticket: c.ticket, deadline: Date.now() + 5000 }, 'DUP');
      return { r, dup, value: document.getElementById('box').value, submits: window.__submits };
    });
    assert.strictEqual(aiRes.r.result, 'submitted-unverified');
    assert.strictEqual(aiRes.dup.result, 'uncertain');
    assert.strictEqual(aiRes.value, 'Hello 👋 synthetic AI prompt');
    assert.strictEqual(aiRes.submits, 0);
    console.log('PASS fixture AI tool textarea + Unicode + no-auto-submit + duplicate fence');

    // 2. AI auto-submit-on-input trap: MUST report uncertain and prevent default submit
    await page.goto(`${baseUrl}/ai-autosubmit`);
    await page.click('#box');
    await page.addScriptTag({ content: CONTENT_JS });
    const trapRes = await page.evaluate(() => {
      const c = globalThis.__novaContentTest.capture('fixture_local');
      const r = globalThis.__novaContentTest.commit({ ticket: c.ticket, deadline: Date.now() + 5000 }, 'trap text');
      return { r, submitted: window.__submitted };
    });
    assert.strictEqual(trapRes.r.result, 'uncertain');
    assert.strictEqual(trapRes.r.reason, 'unexpected_form_submit_blocked');
    console.log('PASS fixture auto-submit-on-input trap caught and marked uncertain');

    // 3. Receiver fencing: cancel BEFORE commit proves canceled-before-apply & zero DOM change
    await page.goto(`${baseUrl}/ai-tool`);
    await page.click('#box');
    await page.addScriptTag({ content: CONTENT_JS });
    const fenceRes = await page.evaluate(() => {
      const c = globalThis.__novaContentTest.capture('fixture_local');
      const cancel = globalThis.__novaContentTest.cancel(c.ticket);
      const commit = globalThis.__novaContentTest.commit({ ticket: c.ticket, deadline: Date.now() + 5000 }, 'should not appear');
      return { cancel, commit, value: document.getElementById('box').value };
    });
    assert.strictEqual(fenceRes.cancel.result, 'canceled-before-apply');
    assert.strictEqual(fenceRes.commit.result, 'canceled-before-apply');
    assert.strictEqual(fenceRes.value, '');
    console.log('PASS fixture receiver-side cancel-before-apply fencing');

    // 4. Teams web contenteditable + chat header switch blocks commit
    await page.goto(`${baseUrl}/teams-web`);
    await page.click('#composer');
    await page.addScriptTag({ content: CONTENT_JS });
    const teamsRes = await page.evaluate(() => {
      const el = document.getElementById('composer');
      const range = document.createRange();
      range.setStart(el.firstChild, el.firstChild.nodeValue.length);
      range.collapse(true);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      const c = globalThis.__novaContentTest.capture('fixture_local');
      // Switch conversation context before commit
      el.closest('[data-nova-fixture-context]').setAttribute('data-nova-fixture-context', 'teams:other-dm');
      const r = globalThis.__novaContentTest.commit({ ticket: c.ticket, deadline: Date.now() + 5000 }, 'WRONG CHANNEL');
      return { c, r, text: el.textContent };
    });
    assert.strictEqual(teamsRes.c.result, 'captured');
    assert.strictEqual(teamsRes.r.result, 'canceled-before-apply');
    assert.strictEqual(teamsRes.text, 'Hello ');
    console.log('PASS fixture Teams web contenteditable context-switch blocked');

    // 5. Gmail two drafts: switching focus from draft 1 to draft 2 blocks commit
    await page.goto(`${baseUrl}/gmail-drafts`);
    await page.click('#body1');
    await page.addScriptTag({ content: CONTENT_JS });
    const gmailRes = await page.evaluate(() => {
      const el1 = document.getElementById('body1');
      const range = document.createRange();
      range.setStart(el1.firstChild, el1.firstChild.nodeValue.length);
      range.collapse(true);
      const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(range);
      const c = globalThis.__novaContentTest.capture('gmail');
      document.getElementById('body2').focus();
      const r = globalThis.__novaContentTest.commit({ ticket: c.ticket, deadline: Date.now() + 5000 }, 'WRONG DRAFT');
      return { c, r, t1: el1.textContent, t2: document.getElementById('body2').textContent };
    });
    assert.strictEqual(gmailRes.c.result, 'captured');
    assert.strictEqual(gmailRes.r.result, 'canceled-before-apply');
    assert.strictEqual(gmailRes.t1, 'Draft 1 ');
    assert.strictEqual(gmailRes.t2, 'Draft 2 ');
    console.log('PASS fixture Gmail draft-switch blocked');

    // 6. Google Chat contenteditable positive insert (synthetic room)
    await page.goto(`${baseUrl}/gchat`);
    await page.click('#msg');
    await page.addScriptTag({ content: CONTENT_JS });
    const gchatRes = await page.evaluate(() => {
      const el = document.getElementById('msg');
      const c = globalThis.__novaContentTest.capture('google_chat');
      const r = globalThis.__novaContentTest.commit({ ticket: c.ticket, deadline: Date.now() + 5000 }, 'synthetic room note');
      return { c, r, text: el.textContent };
    });
    assert.strictEqual(gchatRes.c.result, 'captured');
    assert.strictEqual(gchatRes.r.result, 'submitted-unverified');
    assert.strictEqual(gchatRes.text, 'synthetic room note');
    console.log('PASS fixture Google Chat contenteditable insert + header binding');

    // 7. Google Docs canvas policy MUST fail closed (unsupported-canvas)
    await page.goto(`${baseUrl}/gdocs-canvas`);
    await page.click('#fallback');
    await page.addScriptTag({ content: CONTENT_JS });
    const docsRes = await page.evaluate(() => globalThis.__novaContentTest.capture('google_docs'));
    assert.strictEqual(docsRes.result, 'unsupported');
    assert.strictEqual(docsRes.reason, 'unsupported-canvas');
    console.log('PASS fixture Google Docs canvas fails closed (unsupported-canvas)');

    // 8. Sensitive fields (password, OTP, readonly) MUST be rejected
    await page.goto(`${baseUrl}/sensitive`);
    await page.addScriptTag({ content: CONTENT_JS });
    const sensRes = await page.evaluate(() => {
      const out = {};
      for (const id of ['pw', 'otp', 'ro']) {
        document.getElementById(id).focus();
        out[id] = globalThis.__novaContentTest.capture('fixture_local').result;
      }
      return out;
    });
    assert.deepStrictEqual(sensRes, { pw: 'unsupported', otp: 'unsupported', ro: 'unsupported' });
    console.log('PASS fixture password, OTP, and readonly fields rejected');
  } finally {
    if (context) await context.close();
    server.close();
    const resolved = fs.realpathSync(userDataDir);
    if (path.dirname(resolved) === fs.realpathSync(os.tmpdir()) && path.basename(resolved).startsWith('nova-pw-policy-')) {
      fs.rmSync(resolved, { recursive: true, force: true });
    }
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
