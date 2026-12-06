'use strict';

/* Utilitas bersama. Semua teks data dimasukkan lewat textContent (bukan innerHTML) untuk mencegah XSS. */
window.Q = (() => {
  const wibTime = new Intl.DateTimeFormat('id-ID', {
    timeZone: 'Asia/Jakarta', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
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
  function wib(isoString) {
    return isoString ? `${wibTime.format(new Date(isoString))} WIB` : '—';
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

  return { h, wib, serverOffset, randomKey };
})();
