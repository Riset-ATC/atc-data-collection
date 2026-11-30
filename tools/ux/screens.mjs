// Screenshot semua layar aplikasi (dev lokal) untuk audit/verifikasi redesign UI.
//
//   node tools/ux/screens.mjs <folder keluaran>
//
// Butuh: dev server berjalan (Vite :5173, FastAPI :8000 dengan ATC_TEST_MODE=true, MediaMTX dev) dan
// env ATC_ADMIN_TOKEN = token cookie admin (dibuat dari ATC_SECRET_KEY lokal). Membuat data contoh di
// database DEV (subjek "Contoh", shift "Contoh UI"), bukan di server.
// Viewport: tablet portrait 800×1280 (Android 10") dan laptop 1440×900.
import { chromium } from '../../web/node_modules/playwright/index.mjs';
import { mkdirSync } from 'node:fs';

const OUT = process.argv[2] || 'screens';
const BASE = process.env.ATC_BASE || 'http://127.0.0.1:5173';
const TOKEN = process.env.ATC_ADMIN_TOKEN;
if (!TOKEN) throw new Error('ATC_ADMIN_TOKEN belum diisi');
mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const errors = [];
const watch = (page, name) => page.on('console', (m) => m.type() === 'error' && errors.push(`${name}: ${m.text()}`));

// ---- Admin (laptop) ----
const admin = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await admin.addCookies([{ name: 'atc_admin', value: TOKEN, url: BASE }]);
const api = admin.request;
const call = async (method, path, data) => {
  const r = await api.fetch(`${BASE}${path}`, { method, data });
  if (!r.ok()) throw new Error(`${method} ${path} → ${r.status()} ${await r.text()}`);
  return r.json();
};
const shot = async (page, name) => {
  await page.waitForTimeout(1200);
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true });
  console.log('📸', name);
};

// Data contoh: dua subjek + shift siap (dibatalkan dulu bila ada shift lama yang masih merekam).
const shifts = await call('GET', '/api/admin/shifts');
for (const s of shifts.filter((x) => x.status === 'recording')) await call('POST', `/api/admin/shifts/${s.shift_id}/stop`);
const a = await call('POST', '/api/admin/subjects', { note: 'Budi Santoso' });
const b = await call('POST', '/api/admin/subjects', { note: 'Citra Lestari' });
const shift = await call('POST', '/api/admin/shifts', {
  label: 'Contoh UI', assignments: { meja1: a.subject_id, meja2: b.subject_id }, max_duration_min: 60,
});
const link = await call('POST', '/api/admin/stations/meja1/tablet-link', {});
const code = await call('POST', '/api/admin/pvt-access/code', {});

const ap = await admin.newPage();
watch(ap, 'admin');
for (const [path, name] of [['/admin', 'admin-monitor-siap'], ['/admin/shift', 'admin-shift'], ['/admin/subjek', 'admin-subjek'],
  ['/admin/tablet', 'admin-tablet-pvt'], ['/admin/sistem', 'admin-sistem']]) {
  await ap.goto(`${BASE}${path}`);
  await shot(ap, name);
}

// ---- Tablet KSS/SP-7 (portrait) ----
const tab = await browser.newContext({ viewport: { width: 800, height: 1280 }, hasTouch: true, isMobile: true });
const tp = await tab.newPage();
watch(tp, 'tablet');
await tp.goto(`${BASE}${link.tablet_url_path}`);
await shot(tp, 'tablet-menunggu-sesi');

await call('POST', `/api/admin/shifts/${shift.shift_id}/start`);
await tp.waitForTimeout(9000); // segmen pertama + polling tablet 5 dtk
await ap.goto(`${BASE}/admin`);
await shot(ap, 'admin-monitor-merekam');
await shot(tp, 'tablet-baseline-tersedia');
await tp.getByRole('button', { name: /Mulai mengisi/i }).click();
await shot(tp, 'tablet-mengisi');
const opt = (n) => tp.locator('.opts .opt').nth(n);
if (await tp.locator('fieldset').count()) { // tampilan lama: satu halaman
  await tp.locator('fieldset').nth(0).locator('.opt').nth(2).click();
  await tp.locator('fieldset').nth(1).locator('.opt').nth(1).click();
} else {                                     // tampilan baru: 2 langkah
  // KSS (bila ATC_QUESTIONNAIRE_KSS=true) lalu SP-7; tanpa KSS langsung SP-7 satu langkah.
  const lanjut = tp.getByRole('button', { name: 'Lanjut' });
  if (await lanjut.count()) {
    await opt(2).click();
    await shot(tp, 'tablet-mengisi-kss');
    await lanjut.click();
  }
  await opt(1).click();
}
await shot(tp, 'tablet-mengisi-terpilih');
await tp.getByRole('button', { name: /Simpan jawaban/ }).click();
await shot(tp, 'tablet-tersimpan');
await tp.waitForTimeout(5000);
await shot(tp, 'tablet-menunggu-berikutnya');

// ---- PVT (portrait) ----
const pvtCtx = await browser.newContext({ viewport: { width: 800, height: 1280 }, hasTouch: true, isMobile: true });
const pp = await pvtCtx.newPage();
watch(pp, 'pvt');
await pp.goto(`${BASE}/pvt/`);
await shot(pp, 'pvt-kode');
await pp.locator('input').fill(code.code);
await pp.getByRole('button', { name: 'Masuk' }).click();
await shot(pp, 'pvt-daftar-shift');
await pp.goto(`${BASE}/pvt/#/simulasi`);
await shot(pp, 'pvt-simulasi');
await pp.getByRole('button', { name: /Mulai simulasi/ }).click();
await pp.waitForTimeout(800);
await pp.screenshot({ path: `${OUT}/pvt-tes-menunggu.png` });
await pp.waitForSelector('.stim-on', { timeout: 8000 }).catch(() => {});
await pp.screenshot({ path: `${OUT}/pvt-tes-stimulus.png` });
await pp.locator('.stim-area').dispatchEvent('pointerdown');
await pp.waitForTimeout(150);
await pp.screenshot({ path: `${OUT}/pvt-tes-umpanbalik.png` });

await call('POST', `/api/admin/shifts/${shift.shift_id}/stop`);
await browser.close();
console.log(errors.length ? `Error konsol:\n${errors.join('\n')}` : 'Tidak ada error konsol');
