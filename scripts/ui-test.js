'use strict';

/**
 * Uji UI dashboard di browser sungguhan (Chrome/Edge headless) lewat Chrome DevTools Protocol. Tanpa paket npm.
 *   npm run ui            (browser dicari otomatis; atau atur CHROME_PATH)
 * Menjalankan server sungguhan dengan DB sementara, lalu memeriksa: kartu Masuk saja sebelum login, navbar, halaman
 * Peserta/Tablet/Sesi/Monitoring, tablet bisa ditambah/dihapus dan diisi peserta (tautan otomatis), Mulai ditolak bila ada
 * tablet kosong, halaman tablet peserta, dan tablet kosong otomatis di akhir shift.
 * Tangkapan layar ditulis ke test-output/ui-shots/ (di-gitignore).
 */
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const assert = require('node:assert/strict');

const Q = path.join(__dirname, '..');
const OUT = path.join(Q, 'test-output', 'ui-shots');
fs.mkdirSync(OUT, { recursive: true });
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'q-cdp-'));
const KEY = 'ui-test-key-0123456789abcdefghijk';
const PORT = 20000 + Math.floor(Math.random() * 800);
const CDP = 21000 + Math.floor(Math.random() * 800);
const base = `http://127.0.0.1:${PORT}`;
const CHROME = [process.env.CHROME_PATH,
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'].filter(Boolean).find((p) => fs.existsSync(p));
if (!CHROME) {
  console.error('Chrome/Edge tidak ditemukan. Atur CHROME_PATH ke browser berbasis Chromium.');
  process.exit(2);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let server;
let chrome;
let ws;
let msgId = 0;
const pending = new Map();
const consoleErrors = [];

function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++msgId;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function ev(expression) {
  const res = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (res.exceptionDetails) {
    throw new Error(`evaluate gagal: ${res.exceptionDetails.exception ? res.exceptionDetails.exception.description : res.exceptionDetails.text}\n${expression.slice(0, 200)}`);
  }
  return res.result.value;
}

async function waitFor(expr, label, timeout = 8000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {
    try {
      if (await ev(expr)) {
        return;
      }
    } catch { /* halaman berpindah */ }
    await sleep(100);
  }
  throw new Error(`timeout menunggu: ${label}`);
}

async function shot(name) {
  const { data } = await send('Page.captureScreenshot', { format: 'png' });
  fs.writeFileSync(path.join(OUT, `${name}.png`), Buffer.from(data, 'base64'));
}

const clickBtn = (text, scope = 'document') => ev(`(() => { const b = [...${scope}.querySelectorAll('button')].find((x) => x.textContent.trim() === ${JSON.stringify(text)} && !x.disabled); if (!b) return false; b.click(); return true; })()`);
const setInput = (selector, value) => ev(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); el.value = ${JSON.stringify(value)}; el.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
const text = (selector) => ev(`document.querySelector(${JSON.stringify(selector)}) ? document.querySelector(${JSON.stringify(selector)}).innerText : null`);
const go = async (hash) => { await ev(`location.hash = ${JSON.stringify(hash)}`); await sleep(400); };
const api = async (method, p, body, token = KEY) => {
  const res = await fetch(base + p, { method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
  return { status: res.status, json: await res.json().catch(() => null) };
};

(async () => {
  server = spawn(process.execPath, ['src/server.js', '--test-mode'], { cwd: Q, stdio: 'pipe', env: { ...process.env,
    RESEARCHER_API_KEY: KEY, PORT: String(PORT), DB_PATH: path.join(tmp, 'q.sqlite'), PILOT_RESULTS_DIR: path.join(tmp, 'none') } });
  let slog = '';
  server.stdout.on('data', (d) => { slog += d; });
  server.stderr.on('data', (d) => { slog += d; });
  chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${CDP}`, `--user-data-dir=${path.join(tmp, 'chrome')}`,
    '--no-first-run', '--no-default-browser-check', '--window-size=1440,1000', 'about:blank'], { stdio: 'ignore' });
  try {
    for (let i = 0; i < 60; i += 1) {
      try { if ((await fetch(`${base}/health`)).ok) break; } catch { /* belum */ }
      await sleep(100);
    }
    let targets;
    for (let i = 0; i < 80; i += 1) {
      try { targets = await (await fetch(`http://127.0.0.1:${CDP}/json`)).json(); if (targets.some((t) => t.type === 'page')) break; } catch { /* belum */ }
      await sleep(150);
    }
    const target = targets.find((t) => t.type === 'page');
    ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
    ws.onmessage = (m) => {
      const msg = JSON.parse(m.data);
      if (msg.id && pending.has(msg.id)) {
        const p = pending.get(msg.id);
        pending.delete(msg.id);
        msg.error ? p.reject(new Error(msg.error.message)) : p.resolve(msg.result);
      } else if (msg.method === 'Runtime.exceptionThrown') {
        consoleErrors.push(msg.params.exceptionDetails.exception ? msg.params.exceptionDetails.exception.description : msg.params.exceptionDetails.text);
      } else if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
        consoleErrors.push(msg.params.args.map((a) => a.value || a.description).join(' '));
      }
    };
    await send('Runtime.enable');
    await send('Page.enable');
    await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });

    // --- 1. Sebelum login: hanya kartu Masuk yang terlihat (bug atribut hidden)
    await send('Page.navigate', { url: `${base}/researcher/` });
    await waitFor("document.getElementById('login') && !document.getElementById('login').hidden", 'form login');
    const vis = await ev(`(() => { const v = (id) => { const e = document.getElementById(id); return e.offsetParent !== null || getComputedStyle(e).display !== 'none'; };
      return { login: v('login'), page: v('page'), nav: v('nav'), logout: v('logout') }; })()`);
    assert.deepEqual(vis, { login: true, page: false, nav: false, logout: false }, 'sebelum login hanya kartu Masuk terlihat');
    await shot('01-login');

    // --- 2. Login
    await ev(`sessionStorage.setItem('q.researcher.key', ${JSON.stringify(KEY)})`);
    await send('Page.navigate', { url: `${base}/researcher/` });
    await waitFor("!document.getElementById('nav').hidden", 'navbar setelah login');
    await ev('window.confirm = () => true; window.prompt = (m) => { const mm = /Ketik (\\S+) untuk/.exec(m); return mm ? mm[1] : null; }; true');
    const navText = await ev("[...document.querySelectorAll('#nav a')].map((a) => a.textContent.trim())");
    assert.deepEqual(navText, ['Monitoring', 'Peserta', 'Tablet', 'Sesi']);
    assert.match(await text('#page'), /Monitoring/);
    assert.match(await text('#page'), /Belum ada sesi/, 'halaman utama = monitoring, kosong dulu');
    await shot('02-monitoring-kosong');

    // --- 3. Halaman Peserta: buat 3 subject_id
    await go('#/subjek');
    for (let i = 0; i < 3; i += 1) {
      assert.ok(await clickBtn('Buat subject_id'));
      await waitFor(`document.querySelectorAll('.table tbody tr').length === ${i + 1}`, `subjek ${i + 1}`);
    }
    await shot('03-peserta');

    // --- 4. Halaman Tablet: tambah 3 tablet (jumlah bebas), isi 2, tautan otomatis
    await go('#/tablet');
    for (let i = 0; i < 3; i += 1) {
      assert.ok(await clickBtn('+ Tambah tablet'));
      await waitFor(`document.querySelectorAll('.tablet-card').length === ${i + 1}`, `tablet ${i + 1}`);
    }
    assert.deepEqual(await ev("[...document.querySelectorAll('.tablet-card h3')].map((e) => e.textContent)"), ['Tablet 1', 'Tablet 2', 'Tablet 3']);
    for (let i = 0; i < 2; i += 1) {
      const ok = await ev(`(() => { const card = document.querySelectorAll('.tablet-card')[${i}]; const b = [...card.querySelectorAll('button')].find((x) => x.textContent.trim() === 'Tambahkan ke tablet'); if (!b) return false; b.click(); return true; })()`);
      assert.ok(ok, `tombol tambah di tablet ${i + 1}`);
      await waitFor(`document.querySelectorAll('.tablet-card')[${i}].querySelector('.linkbox input') !== null`, `tautan otomatis tablet ${i + 1}`);
    }
    const links = await ev("[...document.querySelectorAll('.tablet-card .linkbox input')].map((e) => e.value)");
    assert.equal(links.length, 2);
    assert.ok(links.every((l) => /\/p\/#s=/.test(l)), 'tautan tablet otomatis');
    await shot('04-tablet');

    // --- 5. Halaman Sesi: tablet 3 kosong → peringatan, Mulai ditolak dengan pesan jelas
    await go('#/sesi');
    assert.match(await text('.empty-note'), /Tablet 3 belum ada pesertanya/);
    await setInput('input[aria-label="Label sesi"]', 'Sesi uji UI');
    await setInput('input[placeholder="SHIFT-1"]', 'shift-1');
    await setInput('input[aria-label="Sesi ke-"]', '1');
    await setInput('input[aria-label="dari"]', '1');
    assert.ok(await clickBtn('Buat sesi'));
    await waitFor("document.querySelectorAll('.table tbody tr').length === 1", 'sesi terbuat');
    assert.ok(await clickBtn('Mulai'));
    await waitFor("document.getElementById('flash') && /Tablet 3 belum ada pesertanya/.test(document.getElementById('flash').textContent)", 'pesan tablet kosong');
    await shot('05-sesi-ditolak');
    const draft = (await api('GET', '/api/sessions')).json.sessions[0];
    assert.equal(draft.status, 'DRAFT');
    assert.equal(draft.shift_sessions, 1);

    // --- 6. Hapus tablet 3 → semua terisi → Mulai berhasil
    await go('#/tablet');
    const delOk = await ev(`(() => { const card = document.querySelectorAll('.tablet-card')[2]; const b = [...card.querySelectorAll('button')].find((x) => x.textContent.trim() === 'Hapus tablet'); b.click(); return true; })()`);
    assert.ok(delOk);
    await waitFor("document.querySelectorAll('.tablet-card').length === 2", 'tablet 3 terhapus');
    await go('#/sesi');
    assert.match(await text('#page'), /Semua tablet terisi \(2\)/);
    assert.ok(await clickBtn('Mulai'));
    await waitFor("[...document.querySelectorAll('.table tbody tr .pill')].some((p) => p.textContent === 'ACTIVE')", 'sesi ACTIVE');
    await shot('06-sesi-aktif');

    // --- 7. Monitoring: dua panel tablet dengan peserta
    await go('#/monitoring');
    await waitFor("document.querySelectorAll('.panel').length === 2", 'dua panel peserta');
    const panels = await ev("[...document.querySelectorAll('.panel')].map((p) => p.querySelector('h3').textContent + '|' + p.innerText.match(/SUB-[A-Z0-9]+/)[0])");
    assert.deepEqual(panels.map((p) => p.split('|')[0]), ['Tablet 1', 'Tablet 2']);
    await shot('07-monitoring-aktif');

    // --- 8. Tablet peserta: tautan tablet membuka halaman peserta yang melayani peserta tablet itu
    const tabletUrl = links[0].replace(/^https?:\/\/[^/]+/, base);
    await send('Page.navigate', { url: tabletUrl });
    await waitFor("document.getElementById('who') && /Tablet 1 · SUB-/.test(document.getElementById('who').textContent)", 'header tablet peserta');
    assert.match(await text('#main'), /Baseline|baseline/);
    await shot('08-tablet-peserta');

    // --- 9. Tukar peserta tidak boleh selagi sesi ACTIVE; akhiri lalu tukar lewat UI
    await send('Page.navigate', { url: `${base}/researcher/#/tablet` });
    await waitFor("!document.getElementById('nav').hidden && document.querySelectorAll('.tablet-card').length === 2", 'halaman tablet lagi');
    await ev('window.confirm = () => true; true');
    const before = await ev("[...document.querySelectorAll('.tablet-card code')].map((c) => c.textContent)");
    assert.ok(await clickBtn('Tukar'));
    await waitFor("document.getElementById('flash') && /sedang dipakai sesi/.test(document.getElementById('flash').textContent)", 'swap ditolak saat ACTIVE');
    await go('#/sesi');
    assert.ok(await clickBtn('Akhiri'));
    await waitFor("[...document.querySelectorAll('.table tbody tr .pill')].some((p) => p.textContent === 'CLOSED')", 'sesi CLOSED');
    // shift_sessions=1 dan seq=1 → sesi terakhir shift: tablet otomatis kosong
    await go('#/tablet');
    await waitFor("document.querySelectorAll('.tablet-card .empty-note').length === 2", 'tablet kosong otomatis di akhir shift');
    await shot('09-tablet-kosong-akhir-shift');
    assert.equal((await api('GET', '/api/tablets')).json.tablets.every((t) => t.subject_id === null && t.has_link), true);
    assert.ok(before.length === 2);

    // --- 10. Tidak ada error JavaScript di konsol
    assert.deepEqual(consoleErrors, [], `error konsol: ${consoleErrors.join(' | ')}`);
    console.log('UJI UI DI CHROME LULUS. Screenshot di', OUT);
  } catch (error) {
    console.error('GAGAL:', error.message);
    if (consoleErrors.length) console.error('error konsol:', consoleErrors);
    try { await shot('gagal'); } catch { /* abaikan */ }
    console.error('--- log server ---\n', slog.slice(-800));
    process.exitCode = 1;
  } finally {
    try { ws && ws.close(); } catch { /* abaikan */ }
    chrome && chrome.kill();
    server && server.kill();
    await sleep(700);
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch { /* chrome masih menahan berkas */ }
  }
})();
