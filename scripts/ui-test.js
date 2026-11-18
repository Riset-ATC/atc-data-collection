'use strict';

/**
 * Uji UI dashboard di browser sungguhan (Chrome/Edge headless) lewat Chrome DevTools Protocol. Tanpa paket npm.
 *   npm run ui            (browser dicari otomatis; atau atur CHROME_PATH)
 * Menjalankan server sungguhan dengan DB sementara, lalu memeriksa: kartu Masuk saja sebelum login, navbar, halaman
 * Peserta/Tablet/Sesi/Monitoring, tablet bisa ditambah/dihapus dan diisi peserta (tautan otomatis), Mulai ditolak bila ada
 * tablet kosong, halaman Shift (Mulai shift, sesi 2 setelah tukar, Akhiri shift), halaman tablet peserta, dan sistem PVT
 * (kode PVT, daftar shift → ATC terdaftar, PVT sebelum shift hanya sebelum shift dimulai, sesudah shift hanya setelah diakhiri,
 * cek jeda antar stimulus PVT-B 1–4 dtk, simulasi). Durasi uji PVT 15 dtk (MODE UJI).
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
    RESEARCHER_API_KEY: KEY, PORT: String(PORT), DB_PATH: path.join(tmp, 'q.sqlite'), PILOT_RESULTS_DIR: path.join(tmp, 'none'), PVT_TEST_DURATION_SECONDS: '15' } });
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
    await send('Emulation.setTimezoneOverride', { timezoneId: 'Asia/Jakarta' });     // jadwal shift diisi dalam WIB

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
    assert.deepEqual(navText, ['Monitoring', 'Peserta', 'Tablet', 'Shift']);
    assert.match(await text('#page'), /Monitoring/);
    assert.match(await text('#page'), /Belum ada sesi/, 'halaman utama = monitoring, kosong dulu');
    await shot('02-monitoring-kosong');

    // --- 3. Halaman Peserta: buat 3 subject_id dengan nama tampilan (dipakai di halaman PVT)
    await go('#/subjek');
    const names = ['Alfa', 'Bravo', 'Charlie'];
    for (let i = 0; i < 3; i += 1) {
      await setInput('input[aria-label="Nama tampilan subjek"]', names[i]);
      assert.ok(await clickBtn('Buat subject_id'));
      await waitFor(`document.querySelectorAll('.table tbody tr').length === ${i + 1}`, `subjek ${i + 1}`);
    }
    await shot('03-peserta');

    // --- 4. Halaman Tablet: tambah 3 tablet (jumlah bebas), isi 2, tautan otomatis; kode akses PVT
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
    assert.ok(await clickBtn('Buat kode PVT'));
    await waitFor("document.querySelector('.pvt-code') !== null", 'kode PVT tampil');
    const pvtCode = await text('.pvt-code');
    assert.match(pvtCode, /^[0-9A-Z]{6}$/);
    const pvtUrl = `${base}/pvt/`;
    await shot('04-tablet');

    // --- 5. Halaman Shift: tablet 3 kosong → peringatan; buat shift; Mulai shift ditolak dengan pesan jelas
    await go('#/shift');
    assert.match(await text('.empty-note'), /Tablet 3 belum ada pesertanya/);
    await setInput('input[aria-label="Label shift"]', 'Shift Uji UI');
    await setInput('input[aria-label="Jadwal mulai shift"]', '2026-11-18T08:00');
    assert.ok(await clickBtn('Buat shift'));
    await waitFor("document.querySelectorAll('.shift-card').length === 1", 'shift terbuat');
    assert.match(await text('.shift-card'), /Terjadwal/);
    assert.match(await text('.shift-card'), /Sesi 1[\s\S]*Sesi 2/);
    assert.ok(await clickBtn('Mulai shift (sesi 1)'));
    await waitFor("document.getElementById('flash') && /Tablet 3 belum ada pesertanya/.test(document.getElementById('flash').textContent)", 'pesan tablet kosong');
    await shot('05-shift-ditolak');
    const planned = (await api('GET', '/api/shifts')).json.shifts[0];
    assert.equal(planned.status, 'PLANNED');
    assert.equal(planned.scheduled_start_at_utc, '2026-11-18T01:00:00.000Z', 'jadwal WIB 08:00 → 01:00 UTC');

    // --- 6. Hapus tablet 3 → kedua tablet terisi (ATC terdaftar untuk shift yang belum dimulai)
    await go('#/tablet');
    const delOk = await ev(`(() => { const card = document.querySelectorAll('.tablet-card')[2]; const b = [...card.querySelectorAll('button')].find((x) => x.textContent.trim() === 'Hapus tablet'); b.click(); return true; })()`);
    assert.ok(delOk);
    await waitFor("document.querySelectorAll('.tablet-card').length === 2", 'tablet 3 terhapus');

    // --- 7. PVT SEBELUM shift dimulai: kode → daftar shift → ATC terdaftar → PVT sebelum shift (aktif) → tersimpan; simulasi
    const autoPress = () => ev(`window.__auto = window.__auto || setInterval(() => { const a = document.querySelector('.stim-area.stim-on');
      if (a) a.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true })); }, 120); true`);
    const loginWithCode = async (code) => {
      await waitFor("document.querySelector('.code-input') !== null", 'form kode PVT');
      await setInput('.code-input', code);
      assert.ok(await clickBtn('Masuk'));
      await waitFor("document.querySelectorAll('.shift-btn').length === 1", 'daftar shift di PVT');
    };
    const openAlfa = async () => {
      await waitFor("document.querySelectorAll('.shift-btn').length === 1", 'daftar shift di PVT');
      await ev("document.querySelector('.shift-btn').click(); true");
      await waitFor("document.querySelectorAll('.subject-btn').length === 2", 'ATC terdaftar pada shift');
      assert.deepEqual(await ev("[...document.querySelectorAll('.subject-name')].map((e) => e.textContent)"), ['Alfa', 'Bravo']);
      await ev("[...document.querySelectorAll('.subject-btn')].find((a) => a.querySelector('.subject-name').textContent === 'Alfa').click(); true");
      await waitFor("document.querySelectorAll('.phase-card').length === 2", 'halaman pengerjaan PVT');
    };
    const phaseEnabled = () => ev("[...document.querySelectorAll('.phase-card button')].map((b) => !b.disabled)");
    const runTest = async (buttonText, shotName) => {
      await autoPress();
      assert.ok(await clickBtn(buttonText));
      await waitFor("[...document.querySelectorAll('button')].some((b) => b.textContent === 'Mulai tes')", 'instruksi tes');
      assert.ok(await clickBtn('Mulai tes'));
      await waitFor("document.querySelector('.stim-area') !== null", 'area tes');
      if (shotName) {
        await shot(shotName);
      }
      await waitFor("/Tes selesai dan tersimpan/.test(document.getElementById('main').innerText)", 'tes PVT tersimpan', 60000);
    };

    await send('Page.navigate', { url: pvtUrl });
    await waitFor("document.querySelector('.code-input') !== null", 'form kode PVT');
    await shot('09a-pvt-kode');
    await setInput('.code-input', 'SALAH1');
    assert.ok(await clickBtn('Masuk'));
    await waitFor("/Kode PVT salah/.test(document.getElementById('main').innerText)", 'kode salah ditolak');
    await loginWithCode(pvtCode.toLowerCase());
    await ev("localStorage.clear(); true");
    await send('Page.navigate', { url: pvtUrl });
    await loginWithCode(pvtCode);
    assert.equal((await api('GET', '/api/pvt-access')).json.devices, 2, 'dua perangkat masuk dengan kode yang sama');
    assert.match(await text('#main'), /Shift Uji UI[\s\S]*Belum dimulai/);
    assert.match(await text('#main'), /Simulasi PVT/);
    await shot('09-pvt-shift');
    await openAlfa();
    await shot('10-pvt-pengerjaan');
    assert.deepEqual(await phaseEnabled(), [true, false], 'shift belum dimulai: hanya PVT sebelum shift');
    await runTest('Mulai PVT sebelum shift', '11-pvt-tes');
    await shot('12-pvt-tersimpan');
    let sh = (await api('GET', '/api/shifts')).json.shifts[0];
    assert.deepEqual(sh.pvt_completed.map((p) => p.phase), ['PRE']);
    await ev("location.hash = '#/'; true");
    await openAlfa();
    assert.deepEqual(await phaseEnabled(), [false, false], 'PRE sudah dikerjakan');
    assert.match(await text('#main'), /Sudah dikerjakan/);
    await ev("location.hash = '#/simulasi'; true");
    await waitFor("[...document.querySelectorAll('button')].some((b) => b.textContent === 'Mulai simulasi')", 'halaman simulasi');
    assert.ok(await clickBtn('Mulai simulasi'));
    await waitFor("/Simulasi selesai/.test(document.getElementById('main').innerText)", 'simulasi selesai', 60000);
    await shot('13-pvt-simulasi');
    assert.equal((await api('GET', '/api/shifts')).json.shifts[0].pvt_completed.length, 1, 'simulasi tidak disimpan');

    // --- 8. Mulai shift (sesi 1); PVT sebelum shift kini terkunci
    await send('Page.navigate', { url: `${base}/researcher/#/shift` });
    await waitFor("!document.getElementById('nav').hidden && document.querySelectorAll('.shift-card').length === 1", 'halaman shift');
    await ev('window.confirm = () => true; window.prompt = (m) => { const mm = /Ketik (\\S+) untuk/.exec(m); return mm ? mm[1] : null; }; true');
    assert.match(await text('#page'), /Semua tablet terisi \(2\)/);
    assert.ok(await clickBtn('Mulai shift (sesi 1)'));
    await waitFor("/Berjalan/.test(document.querySelector('.shift-card').innerText)", 'shift berjalan');
    await shot('06-shift-berjalan');

    // PVT-B: jarak onset→onset dikurangi RT = umpan balik 1 dtk + jeda acak 0–3 dtk → harus di 1–4 dtk (toleransi frame/timer).
    sh = (await api('GET', '/api/shifts')).json.shifts[0];
    const s1 = sh.sessions[0].session_id;
    const csv = await (await fetch(`${base}/api/sessions/${s1}/export?format=csv&table=pvt_trials`,
      { headers: { Authorization: `Bearer ${KEY}` } })).text();
    const rows = csv.replace(/^﻿/, '').trim().split(/\r?\n/);
    const head = rows[0].split(',');
    const col = (name) => head.indexOf(name);
    const trials = rows.slice(1).map((r) => r.split(',')).map((c) => ({ onset: c[col('stimulus_onset_ms')] === '' ? null : Number(c[col('stimulus_onset_ms')]),
      rt: c[col('rt_ms')] === '' ? null : Number(c[col('rt_ms')]) })).filter((t) => t.onset !== null);
    assert.ok(trials.length >= 3, `cukup stimulus untuk memeriksa ISI (${trials.length})`);
    const gaps = [];
    for (let i = 1; i < trials.length; i += 1) {
      gaps.push(trials[i].onset - trials[i - 1].onset - (trials[i - 1].rt ?? 0));
    }
    assert.ok(gaps.every((g) => g >= 950 && g <= 4150), `jeda PVT-B 1–4 dtk, didapat: ${gaps.map((g) => Math.round(g)).join(', ')} ms`);
    console.log(`  jeda antar stimulus PVT-B (ms): ${gaps.map((g) => Math.round(g)).join(', ')}`);

    // --- 9. Monitoring: dua panel tablet dengan peserta, info shift
    await go('#/monitoring');
    await waitFor("document.querySelectorAll('.panel').length === 2", 'dua panel peserta');
    const panels = await ev("[...document.querySelectorAll('.panel')].map((p) => p.querySelector('h3').textContent)");
    assert.deepEqual(panels, ['Tablet 1', 'Tablet 2']);
    assert.match(await text('#page'), /Shift Uji UI \(Berjalan\) sesi 1 dari 2/);
    await shot('07-monitoring-aktif');

    // --- 10. Tablet peserta: tautan tablet membuka halaman peserta yang melayani peserta tablet itu
    await send('Page.navigate', { url: links[0].replace(/^https?:\/\/[^/]+/, base) });
    await waitFor("document.getElementById('who') && /Tablet 1 · SUB-/.test(document.getElementById('who').textContent)", 'header tablet peserta');
    assert.match(await text('#main'), /Baseline|baseline/);
    await shot('08-tablet-peserta');

    // --- 11. PVT selama shift berjalan: keduanya terkunci
    await send('Page.navigate', { url: pvtUrl });
    await openAlfa();
    assert.deepEqual(await phaseEnabled(), [false, false], 'shift berjalan: keduanya terkunci');

    // --- 12. Sesi 2: akhiri sesi 1 → tukar peserta di Tablet → Mulai sesi 2 → Akhiri shift → tablet kosong
    await send('Page.navigate', { url: `${base}/researcher/#/monitoring` });
    await waitFor("!document.getElementById('nav').hidden && document.querySelectorAll('.panel').length === 2", 'monitoring lagi');
    await ev('window.confirm = () => true; true');
    assert.ok(await clickBtn('Akhiri sesi'));
    await waitFor("/sesi 1 dari 2/.test(document.getElementById('page').innerText) && !/Akhiri sesi/.test(document.getElementById('page').innerText)", 'sesi 1 selesai');
    await go('#/tablet');
    assert.ok(await clickBtn('Tukar'));
    await waitFor("document.getElementById('flash') && /Peserta ditukar/.test(document.getElementById('flash').textContent)", 'tukar peserta');
    await go('#/shift');
    assert.ok(await clickBtn('Mulai sesi 2'));
    await waitFor("(document.querySelector('.shift-card').innerText.match(/ACTIVE/g) || []).length === 1 && /CLOSED/.test(document.querySelector('.shift-card').innerText)", 'sesi 2 berjalan');
    await shot('14-shift-sesi2');
    assert.ok(await clickBtn('Akhiri shift'));
    await waitFor("/Selesai/.test(document.querySelector('.shift-card').innerText)", 'shift selesai');
    await go('#/tablet');
    await waitFor("document.querySelectorAll('.tablet-card .empty-note').length === 2", 'tablet kosong di akhir shift');
    await shot('15-tablet-kosong-akhir-shift');
    assert.equal((await api('GET', '/api/tablets')).json.tablets.every((t) => t.subject_id === null && t.has_link), true);

    // --- 13. PVT SESUDAH shift diakhiri: hanya tombol sesudah shift yang aktif → tersimpan
    await send('Page.navigate', { url: pvtUrl });
    await waitFor("/Sudah selesai/.test(document.getElementById('main').innerText)", 'shift selesai di PVT');
    await openAlfa();
    assert.deepEqual(await phaseEnabled(), [false, true], 'shift selesai: hanya PVT sesudah shift');
    await runTest('Mulai PVT sesudah shift');
    await shot('16-pvt-sesudah-tersimpan');
    assert.deepEqual((await api('GET', '/api/shifts')).json.shifts[0].pvt_completed.map((p) => p.phase).sort(), ['POST', 'PRE']);
    await ev('clearInterval(window.__auto); true');

    // --- 14. Tidak ada error JavaScript di konsol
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
