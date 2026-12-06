// Screenshot prototipe UI lokal (docs/ux-redesign/prototipe): setiap layar × setiap arah.
//   node tools/ux/proto-shots.mjs
import { chromium } from '../../web/node_modules/playwright/index.mjs';
import { mkdirSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const file = pathToFileURL(resolve('docs/ux-redesign/prototipe/index.html')).href;
const out = 'docs/ux-redesign/prototipe/screens';
mkdirSync(out, { recursive: true });
const browser = await chromium.launch();
const errors = [];
for (const arah of process.argv.slice(2).length ? process.argv.slice(2) : ['strip', 'instrumen']) {
  const tablet = await browser.newPage({ viewport: { width: 800, height: 1280 } });
  const laptop = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  for (const p of [tablet, laptop]) p.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
  await tablet.goto(`${file}#${arah}/tablet-kss`);
  const screens = await tablet.evaluate(() => window.PROTO_SCREENS);
  for (const s of screens) {
    const page = s.startsWith('admin') ? laptop : tablet;
    await page.goto(`${file}#${arah}/${s}`);
    await page.waitForTimeout(100);
    // Target sentuh < 48 px di layar tablet = temuan.
    if (page === tablet) {
      const small = await page.$$eval('button, a', (els) => els.filter((e) => {
        const r = e.getBoundingClientRect();
        return r.width > 0 && (r.height < 48 || r.width < 48);
      }).map((e) => e.textContent.trim().slice(0, 30)));
      if (small.length) errors.push(`${arah}/${s}: target < 48px: ${small.join(', ')}`);
    }
    await page.screenshot({ path: `${out}/${arah}-${s}.png`, fullPage: true });
  }
  console.log(arah, screens.length, 'layar');
}
await browser.close();
console.log(errors.length ? errors.join('\n') : 'OK: tanpa error konsol, semua target ≥ 48 px');
