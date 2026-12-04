// Screenshot semua layar aplikasi (dev lokal) untuk audit/verifikasi redesign UI (versi 4/12).
//
//   node tools/ux/screens.mjs <folder keluaran>
//
// Butuh: dev server berjalan (Vite :5173, FastAPI :8000 dengan ATC_TEST_MODE=true, MediaMTX dev) dan
// env ATC_ADMIN_TOKEN = token cookie admin (dibuat dari ATC_SECRET_KEY lokal). Membuat data contoh di
// database DEV (partisipan "Budi Santoso"/"Citra Lestari", shift "Contoh UI"), bukan di server.
//
// Viewport:
//   - Admin: laptop 1440×900 dan 1024×768.
//   - Tablet SP-7 & PVT (landscape): tablet 1280×800, HP landscape 915×340, HP kecil 740×300; plus mode gelap.
// Cek otomatis di tablet/PVT: halaman tidak boleh scroll, target sentuh ≥ 44 px, dan tidak ada error konsol.
import { chromium } from '../../web/node_modules/playwright/index.mjs';
import { mkdirSync } from 'node:fs';

const OUT = process.argv[2] || 'screens';
const BASE = process.env.ATC_BASE || 'http://127.0.0.1:5173';
const TOKEN = process.env.ATC_ADMIN_TOKEN;
if (!TOKEN) throw new Error('ATC_ADMIN_TOKEN belum diisi');
mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
// Pengaman: bila ada langkah yang macet (mis. browser kehabisan memori), hentikan dengan pesan, jangan menggantung.
const watchdog = setTimeout(() => { console.error('Macet > 8 menit, dihentikan'); process.exit(2); }, 8 * 60 * 1000);
const errors = [];
const problems = [];
const watch = (page, name) => {
  page.on('console', (m) => m.type() === 'error' && !/401 \(Unauthorized\)/.test(m.text()) && errors.push(`${name}: ${m.text()}`));
  page.on('pageerror', (e) => errors.push(`${name}: ${e.message}`));
};
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// ---- Admin ----
const admin = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await admin.addCookies([{ name: 'atc_admin', value: TOKEN, url: BASE }]);
const call = async (method, path, data) => {
  const r = await admin.request.fetch(`${BASE}${path}`, { method, data });
  if (!r.ok()) throw new Error(`${method} ${path} → ${r.status()} ${await r.text()}`);
  return r.json();
};
const ap = await admin.newPage();
watch(ap, 'admin');
const shot = async (page, name, full = true) => {
  await page.waitForTimeout(1200);
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: full });
  console.log('📸', name);
};

// Data contoh: hentikan shift lama yang masih merekam, batalkan yang masih disiapkan, lalu buat shift baru.
for (const s of await call('GET', '/api/admin/shifts?status=recording')) await call('POST', `/api/admin/shifts/${s.shift_id}/stop`);
await wait(1500);
for (const s of await call('GET', '/api/admin/shifts?status=prepared')) await call('POST', `/api/admin/shifts/${s.shift_id}/cancel`).catch(() => {});
const a = await call('POST', '/api/admin/subjects', { note: 'Budi Santoso' });
const b = await call('POST', '/api/admin/subjects', { note: 'Citra Lestari' });
const shift = await call('POST', '/api/admin/shifts', { label: 'Contoh UI', assignments: { meja1: a.subject_id, meja2: b.subject_id }, max_duration_min: 60 });
const link = await call('POST', '/api/admin/stations/meja1/tablet-link', {});
const code = await call('POST', '/api/admin/pvt-access/code', {});

for (const [path, name] of [['/admin', 'admin-rekaman-siap'], ['/admin/shift', 'admin-atur-shift'], ['/admin/partisipan', 'admin-partisipan'],
  ['/admin/kuesioner-pvt', 'admin-kuesioner-pvt'], ['/admin/sistem', 'admin-sistem']]) {
  await ap.goto(`${BASE}${path}`);
  await shot(ap, name);
}

// ---- Tablet & PVT: satu halaman per viewport ----
const VIEWPORTS = [
  ['tablet', { width: 1280, height: 800 }],
  ['hp', { width: 915, height: 340 }],
  ['hpkecil', { width: 740, height: 300 }],
];
async function openAll(prefix, url, scheme = 'light') {
  const pages = [];
  for (const [vname, viewport] of VIEWPORTS) {
    const ctx = await browser.newContext({ viewport, hasTouch: true, isMobile: true, colorScheme: scheme });
    const page = await ctx.newPage();
    watch(page, `${prefix}-${vname}`);
    // Kadang navigasi pertama di konteks baru dibatalkan Chromium (ERR_ABORTED); coba sekali lagi.
    await page.goto(url).catch(async () => { await wait(1000); await page.goto(url); });
    pages.push([vname, page]);
  }
  return pages;
}
/** Screenshot tiap viewport + cek: tanpa scroll, target sentuh ≥ 44 px. */
async function shotAll(pages, prefix, name) {
  await wait(1500);
  for (const [vname, page] of pages) {
    await page.screenshot({ path: `${OUT}/${prefix}-${name}-${vname}.png` });
    const check = await page.evaluate(() => {
      const el = document.scrollingElement;
      const scroll = el.scrollHeight > innerHeight + 1 || el.scrollWidth > innerWidth + 1;
      const small = [...document.querySelectorAll('button, a.btn, a.item, a.back, .opt, input')]
        .filter((e) => e.offsetParent !== null)
        .map((e) => [e.textContent.trim().slice(0, 30) || e.getAttribute('aria-label') || e.tagName, Math.round(e.getBoundingClientRect().height)])
        .filter(([, hgt]) => hgt < 44);
      return { scroll, small };
    });
    if (check.scroll) problems.push(`${prefix}-${name}-${vname}: halaman bisa di-scroll`);
    if (check.small.length) problems.push(`${prefix}-${name}-${vname}: target < 44 px ${JSON.stringify(check.small)}`);
  }
  console.log('📸', `${prefix}-${name}`);
}
const first = (pages) => pages[0][1];
const closeAll = async (pages) => { for (const [, page] of pages) await page.context().close(); };

const tablet = await openAll('tablet', `${BASE}${link.tablet_url_path}`);
await shotAll(tablet, 'tablet', 'menunggu-sesi');

await call('POST', `/api/admin/shifts/${shift.shift_id}/start`);
await wait(9000); // segmen pertama + polling tablet 5 dtk
await ap.goto(`${BASE}/admin`);
await shot(ap, 'admin-rekaman-merekam');
await ap.goto(`${BASE}/admin/aktivitas`);
await shot(ap, 'admin-aktivitas');
await shotAll(tablet, 'tablet', 'baseline-tersedia');
await first(tablet).getByRole('button', { name: /Mulai mengisi/i }).click();
await wait(6000); // halaman lain menyusul lewat polling
await shotAll(tablet, 'tablet', 'mengisi');
for (const [, page] of tablet) await page.locator('.opt').nth(3).click();
await shotAll(tablet, 'tablet', 'mengisi-terpilih');
await first(tablet).getByRole('button', { name: /Simpan jawaban/ }).click();
await first(tablet).waitForTimeout(800);
await first(tablet).screenshot({ path: `${OUT}/tablet-tersimpan-tablet.png` });
await wait(6000);
await shotAll(tablet, 'tablet', 'menunggu-berikutnya');
await closeAll(tablet); // tutup dulu sebelum membuka konteks baru: terlalu banyak konteks sekaligus membuat browser macet
const dark = await openAll('tablet-gelap', `${BASE}${link.tablet_url_path}`, 'dark');
await shotAll(dark, 'tablet-gelap', 'menunggu-berikutnya');
await closeAll(dark);

// ---- PVT ----
const pvt = await openAll('pvt', `${BASE}/pvt/`);
await shotAll(pvt, 'pvt', 'kode');
for (const [, page] of pvt) {
  await page.locator('input').fill(code.code);
  await page.getByRole('button', { name: 'Masuk' }).click();
}
await shotAll(pvt, 'pvt', 'daftar-shift');
for (const [, page] of pvt) await page.goto(`${BASE}/pvt/#/shift/${encodeURIComponent(shift.shift_id)}`);
await shotAll(pvt, 'pvt', 'daftar-atc');
for (const [, page] of pvt) await page.goto(`${BASE}/pvt/#/shift/${encodeURIComponent(shift.shift_id)}/peserta/${encodeURIComponent(a.subject_id)}`);
await shotAll(pvt, 'pvt', 'fase');
for (const [, page] of pvt) await page.goto(`${BASE}/pvt/#/simulasi`);
await shotAll(pvt, 'pvt', 'simulasi');
for (const [vname, page] of pvt) {
  await page.getByRole('button', { name: /Mulai simulasi/ }).click();
  await page.waitForSelector('.stim-on', { timeout: 10000 }).catch(() => {});
  await page.screenshot({ path: `${OUT}/pvt-tes-stimulus-${vname}.png` });
  await page.locator('.stim-area').dispatchEvent('pointerdown');
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${OUT}/pvt-tes-umpanbalik-${vname}.png` });
}
console.log('📸 pvt-tes');
await closeAll(pvt);
const pvtDark = await openAll('pvt-gelap', `${BASE}/pvt/`, 'dark');
for (const [, page] of pvtDark) {
  await page.locator('input').fill(code.code);
  await page.getByRole('button', { name: 'Masuk' }).click();
  await page.waitForTimeout(800);
  await page.goto(`${BASE}/pvt/#/shift/${encodeURIComponent(shift.shift_id)}`);
}
await shotAll(pvtDark, 'pvt-gelap', 'daftar-atc');

await call('POST', `/api/admin/shifts/${shift.shift_id}/stop`);
await browser.close();
clearTimeout(watchdog);
console.log(problems.length ? `Masalah tata letak:\n${problems.join('\n')}` : 'Tata letak: tanpa scroll, target sentuh ≥ 44 px');
console.log(errors.length ? `Error konsol:\n${errors.join('\n')}` : 'Tidak ada error konsol');
