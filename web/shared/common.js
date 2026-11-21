'use strict';

/* Utilitas bersama. Semua teks data dimasukkan lewat textContent (bukan innerHTML) untuk mencegah XSS. */
window.Q = (() => {
  const wibTime = new Intl.DateTimeFormat('id-ID', {
    timeZone: 'Asia/Jakarta', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
  });
  const wibDateTime = new Intl.DateTimeFormat('id-ID', {
    timeZone: 'Asia/Jakarta', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
  });

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) {
        continue;
      }
      if (k === 'class') {
        el.className = v;
      } else if (k.startsWith('on') && typeof v === 'function') {
        el.addEventListener(k.slice(2), v);
      } else if (v === true) {
        el.setAttribute(k, '');
      } else {
        el.setAttribute(k, String(v));
      }
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) {
        continue;
      }
      el.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return el;
  }

  /** Format WIB untuk tampilan. Data tetap UTC di server. */
  function wib(isoString, withDate = false) {
    if (!isoString) {
      return '—';
    }
    return `${(withDate ? wibDateTime : wibTime).format(new Date(isoString))} WIB`;
  }

  function duration(ms) {
    const sign = ms < 0 ? '-' : '';
    const total = Math.floor(Math.abs(ms) / 1000);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${sign}${m}:${String(s).padStart(2, '0')}`;
  }

  /** Selisih jam server − jam perangkat, hanya untuk countdown visual. */
  function serverOffset(serverIso) {
    return Date.parse(serverIso) - Date.now();
  }

  function randomKey() {
    const bytes = new Uint8Array(18);
    crypto.getRandomValues(bytes);
    return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  }

  /** TABLET-3 → "Tablet 3"; kode lain ditampilkan apa adanya. */
  function slotLabel(code) {
    const m = /^TABLET-([0-9]+)$/.exec(String(code));
    return m ? `Tablet ${m[1]}` : String(code);
  }

  return { h, wib, duration, serverOffset, randomKey, slotLabel };
})();
