'use strict';

/*
 * Dashboard peneliti (web, dilayani backend). Tidak mengontrol perekaman video (pilot/ tidak disentuh).
 * Halaman (navbar atas, routing hash): Monitoring (utama), Peserta (subjek), Tablet, Sesi.
 * Status PVT ditampilkan sebagai informasi saja.
 */
(() => {
  const { h, wib, duration, serverOffset, slotLabel } = window.Q;
  const KEY = 'q.researcher.key';
  const POLL_MS = 2000;
  const PAGES = ['monitoring', 'subjek', 'tablet', 'sesi'];

  const $ = (id) => document.getElementById(id);
  let apiKey = sessionStorage.getItem(KEY);
  let config = null;
  let page = 'monitoring';
  let offset = 0;
  let pollStarted = false;
  let data = { subjects: [], sessions: [], tablets: [] };
  let dataSig = '';
  let selected = null;          // sesi yang dipantau di halaman Monitoring
  let lastStatus = null;
  const tabletLinks = {};       // tablet_code -> URL tautan yang baru dibuat (ditampilkan sekali)
  const form = { subjectNote: '', label: '', shift: '', seq: '', total: '2', duration: '60', iv: false,
    ivPeriod: '60', ivReminder: '10', ivGrace: '20', ivDefer: '20', ivDuration: '300', swapA: '', swapB: '' };

  async function api(method, path, body, { raw = false } = {}) {
    const res = await fetch(path, {
      method,
      headers: { Authorization: `Bearer ${apiKey}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      cache: 'no-store'
    });
    if (raw && res.ok) {
      return res;
    }
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error((json.error && json.error.message) || `HTTP ${res.status}`);
      err.status = res.status;
      err.code = json.error && json.error.code;
      throw err;
    }
    return json;
  }

  function flash(message, isError = false) {
    const el = $('flash') || document.body.appendChild(h('div', { id: 'flash', class: 'flash', role: 'status' }));
    el.textContent = message;
    el.className = `flash ${isError ? 'flash-error' : ''}`;
    clearTimeout(flash.timer);
    flash.timer = setTimeout(() => el.remove(), 6000);
  }

  async function guarded(fn) {
    try {
      await fn();
    } catch (error) {
      if (error.status === 401) {
        logout();
        return;
      }
      flash(error.message, true);
    }
  }

  const tabletOf = (code) => data.tablets.find((t) => t.tablet_code === code) || null;
  const sessionOf = (id) => data.sessions.find((s) => s.session_id === id) || null;
  const isLocalHost = () => /^(localhost|127\.)/.test(location.hostname);

  // ---------- Login / boot ----------
  async function boot() {
    if (!apiKey) {
      $('login').hidden = false;
      return;
    }
    try {
      config = await api('GET', '/api/config');
    } catch {
      logout('Kunci tidak valid.');
      return;
    }
    $('login').hidden = true;
    $('page').hidden = false;
    $('nav').hidden = false;
    $('logout').hidden = false;
    $('server-mode').hidden = !config.test_mode;
    $('server-mode').textContent = 'SERVER MODE UJI';
    $('server-mode').className = 'badge badge-warn';
    page = routeFromHash();
    await loadData(true);
    navigate();
    if (!pollStarted) {
      pollStarted = true;
      void poll();
    }
  }

  function logout(message) {
    sessionStorage.removeItem(KEY);
    apiKey = null;
    $('page').hidden = true;
    $('nav').hidden = true;
    $('logout').hidden = true;
    $('login').hidden = false;
    $('login-error').textContent = message || '';
  }

  $('login-form').addEventListener('submit', (e) => {
    e.preventDefault();
    apiKey = $('login-key').value.trim();
    sessionStorage.setItem(KEY, apiKey);
    $('login-key').value = '';
    void boot();
  });
  $('logout').addEventListener('click', () => logout());

  // ---------- Routing (navbar atas) ----------
  function routeFromHash() {
    const m = /^#\/([a-z]+)/.exec(location.hash);
    return m && PAGES.includes(m[1]) ? m[1] : 'monitoring';
  }

  function navigate() {
    page = routeFromHash();
    document.querySelectorAll('#nav a').forEach((a) => a.classList.toggle('active', a.dataset.page === page));
    lastStatus = null;
    renderPage(true);
    if (page === 'monitoring') {
      void refreshStatus().catch(() => {});
    }
  }

  window.addEventListener('hashchange', () => {
    if (apiKey && config) {
      navigate();
    }
  });

  // ---------- Data & polling ----------
  async function loadData(force = false) {
    const [subjects, sessions, tablets] = await Promise.all([
      api('GET', '/api/subjects'), api('GET', '/api/sessions'), api('GET', '/api/tablets')]);
    data = { subjects: subjects.subjects, sessions: sessions.sessions, tablets: tablets.tablets };
    // last_seen berubah tiap polling tablet; jangan dianggap perubahan data (supaya form tidak dirender ulang terus).
    const sig = JSON.stringify([data.subjects, data.sessions, data.tablets.map((t) => ({ ...t, last_seen_at_utc: null }))]);
    const changed = sig !== dataSig;
    dataSig = sig;
    ensureSelected();
    if (changed && !force && page !== 'monitoring') {
      renderPage(false);
    }
    return changed;
  }

  /** Halaman Monitoring: default ke sesi ACTIVE, kalau tidak ada ke sesi terbaru. */
  function ensureSelected() {
    if (selected && sessionOf(selected)) {
      return;
    }
    const active = data.sessions.find((s) => s.status === 'ACTIVE');
    selected = active ? active.session_id : (data.sessions[0] ? data.sessions[0].session_id : null);
    lastStatus = null;
  }

  function setConn(ok) {
    $('conn').textContent = ok ? 'Server terhubung' : 'Server tidak terjangkau';
    $('conn').className = `badge ${ok ? 'badge-ok' : 'badge-bad'}`;
  }

  async function poll() {
    if (apiKey) {
      try {
        await loadData();
        if (page === 'monitoring') {
          await refreshStatus();
        }
        setConn(true);
      } catch (error) {
        if (error.status === 401) {
          logout();
        } else {
          setConn(false);
        }
      }
    }
    setTimeout(poll, POLL_MS);
  }

  async function refreshStatus() {
    if (!selected) {
      lastStatus = null;
      renderPage(false);
      return;
    }
    const requested = selected;
    const status = await api('GET', `/api/sessions/${requested}/status`);
    if (requested !== selected || page !== 'monitoring') {
      return;                                  // sesi/halaman sudah berganti selama permintaan berjalan
    }
    lastStatus = status;
    offset = serverOffset(status.server_time_utc);
    renderPage(false);
  }

  function isEditing() {
    const el = document.activeElement;
    return Boolean(el && $('page').contains(el) && ['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName));
  }

  function renderPage(force) {
    if (!force && isEditing()) {
      updateCountdowns();
      return;
    }
    const nodes = { monitoring: pageMonitoring, subjek: pageSubjects, tablet: pageTablets, sesi: pageSessions }[page]();
    $('page').replaceChildren(...nodes);
    updateCountdowns();
    if (page === 'monitoring' && selected) {
      void loadEvents();
      void loadCandidates();
    }
  }

  // ---------- Hapus permanen (DEC-24): konfirmasi dengan mengetik ID ----------
  function typedConfirm(what, id, warning) {
    const typed = window.prompt(`${warning}

Tindakan ini PERMANEN dan tidak bisa dibatalkan.
Ketik ${id} untuk menghapus ${what}:`);
    return typed !== null && typed.trim() === id;
  }

  async function afterChange() {
    await loadData(true);
    renderPage(true);
  }

  // =====================================================================
  // Halaman PESERTA (subject_id)
  // =====================================================================
  function pageSubjects() {
    return [
      h('div', { class: 'page-head' }, h('h2', {}, 'Peserta (subject_id)')),
      h('section', { class: 'card' },
        h('p', { class: 'muted small' }, 'subject_id anonim dan tetap lintas sesi. Jangan menulis nama atau data pribadi; simpan pemetaan nama ↔ subject_id di luar sistem ini.'),
        h('form', { class: 'row wrap', onsubmit: (e) => {
          e.preventDefault();
          void guarded(async () => {
            const note = form.subjectNote.trim();
            const { subject } = await api('POST', '/api/subjects', note ? { note } : {});
            form.subjectNote = '';
            flash(`subject_id dibuat: ${subject.subject_id}`);
            await afterChange();
          });
        } },
        h('input', { maxlength: '80', placeholder: 'Catatan non-PII (opsional)', 'aria-label': 'Catatan subjek', value: form.subjectNote,
          oninput: (e) => { form.subjectNote = e.target.value; } }),
        h('button', { class: 'btn btn-primary', type: 'submit' }, 'Buat subject_id'))),
      h('section', { class: 'card' },
        data.subjects.length === 0
          ? h('p', { class: 'muted' }, 'Belum ada peserta.')
          : h('table', { class: 'table' },
            h('thead', {}, h('tr', {}, ...['subject_id', 'Catatan', 'Tablet', 'Sesi', ''].map((t) => h('th', {}, t)))),
            h('tbody', {}, ...data.subjects.map((s) => h('tr', {},
              h('td', {}, h('code', {}, s.subject_id)),
              h('td', {}, s.note || '—'),
              h('td', {}, s.tablet_code ? slotLabel(s.tablet_code) : '—'),
              h('td', {}, String(s.session_count)),
              h('td', {}, h('button', { class: 'btn btn-small btn-danger', type: 'button',
                title: s.tablet_code ? 'Lepas dari tablet dulu' : (s.session_count > 0 ? 'Hapus sesinya dulu' : 'Hapus subject_id'),
                disabled: Boolean(s.tablet_code) || s.session_count > 0, onclick: () => deleteSubject(s) }, 'Hapus')))))))
    ];
  }

  function deleteSubject(s) {
    void guarded(async () => {
      if (!typedConfirm('subject_id', s.subject_id, `Hapus subject_id ${s.subject_id}?`)) {
        return;
      }
      await api('POST', `/api/subjects/${encodeURIComponent(s.subject_id)}/delete`, { confirm: s.subject_id });
      flash(`subject_id ${s.subject_id} dihapus`);
      await afterChange();
    });
  }

  // =====================================================================
  // Halaman TABLET (jumlah bebas; peserta ditaruh di tiap tablet; tautan dibuat otomatis)
  // =====================================================================
  function pageTablets() {
    const filled = data.tablets.filter((t) => t.subject_id);
    const freeSubjects = data.subjects.filter((s) => !s.tablet_code);
    const swapOptions = (current) => filled.map((t) => h('option', { value: t.tablet_code, selected: t.tablet_code === current },
      `${t.label} (${t.subject_id})`));
    if (!filled.some((t) => t.tablet_code === form.swapA)) {
      form.swapA = filled[0] ? filled[0].tablet_code : '';
    }
    if (!filled.some((t) => t.tablet_code === form.swapB) || form.swapB === form.swapA) {
      const other = filled.find((t) => t.tablet_code !== form.swapA);
      form.swapB = other ? other.tablet_code : '';
    }
    return [
      h('div', { class: 'page-head' },
        h('h2', {}, 'Tablet'),
        h('div', { class: 'row wrap' },
          h('button', { class: 'btn btn-primary', type: 'button', onclick: addTablet }, '+ Tambah tablet'),
          h('button', { class: 'btn btn-small', type: 'button', disabled: filled.length === 0, onclick: clearTablets }, 'Kosongkan semua tablet'))),
      h('p', { class: 'muted small' }, 'Tablet = satu tempat (tablet + webcam). Tambahkan tablet sebanyak yang dipakai, lalu taruh satu peserta di tiap tablet; '
        + 'tautan tablet dibuat otomatis dan cukup dibuka sekali di tablet. Saat sesi dimulai, peserta sesi = isi tablet.'),
      filled.length < 2 ? h('p', { class: 'muted small' }, 'Tukar peserta antar tablet tersedia bila minimal dua tablet sudah berisi peserta.') : h('section', { class: 'card' }, h('h3', {}, 'Tukar peserta antar tablet'),
        h('p', { class: 'muted small' }, 'Dipakai saat operator bertukar tempat. Tidak bisa dilakukan selagi tablet dipakai sesi yang ACTIVE.'),
        h('div', { class: 'row wrap' },
          h('select', { 'aria-label': 'Tablet pertama', onchange: (e) => { form.swapA = e.target.value; } }, ...swapOptions(form.swapA)),
          h('span', {}, '⇄'),
          h('select', { 'aria-label': 'Tablet kedua', onchange: (e) => { form.swapB = e.target.value; } }, ...swapOptions(form.swapB)),
          h('button', { class: 'btn', type: 'button', onclick: swapTablets }, 'Tukar'))),
      data.tablets.length === 0
        ? h('section', { class: 'card' }, h('p', { class: 'muted' }, 'Belum ada tablet. Klik "+ Tambah tablet".'))
        : h('div', { class: 'cols' }, ...data.tablets.map((t) => tabletCard(t, freeSubjects)))
    ];
  }

  function tabletCard(t, freeSubjects) {
    const link = tabletLinks[t.tablet_code];
    let chosen = freeSubjects[0] ? freeSubjects[0].subject_id : '';
    const subjectSel = h('select', { 'aria-label': `Peserta untuk ${t.label}`, onchange: (e) => { chosen = e.target.value; } },
      ...freeSubjects.map((s) => h('option', { value: s.subject_id }, `${s.subject_id}${s.note ? ` — ${s.note}` : ''}`)));
    return h('section', { class: `card tablet-card ${t.subject_id ? 'occupied' : ''}` },
      h('div', { class: 'row space' },
        h('h3', {}, t.label),
        h('span', { class: `badge ${t.online ? 'badge-ok' : 'badge-bad'}` },
          t.online ? 'tablet online' : (t.has_link ? 'tablet offline' : 'belum ada tautan'))),
      t.subject_id
        ? h('div', {},
          h('p', {}, 'Peserta: ', h('strong', {}, h('code', {}, t.subject_id))),
          h('button', { class: 'btn btn-small', type: 'button', onclick: () => removeSubject(t) }, 'Hapus peserta dari tablet'))
        : h('div', { class: 'empty-note' },
          h('p', { class: 'small' }, 'Tablet masih kosong. Tambahkan peserta:'),
          freeSubjects.length === 0
            ? h('p', { class: 'muted small' }, 'Tidak ada peserta yang bebas. Buat subject_id di halaman Peserta.')
            : h('div', { class: 'row wrap' }, subjectSel,
              h('button', { class: 'btn btn-primary btn-small', type: 'button', onclick: () => assignSubject(t, () => chosen) }, 'Tambahkan ke tablet'))),
      t.occupant ? h('p', { class: 'muted small' }, `Sedang dipakai sesi ${t.occupant.session_id} (${t.occupant.subject_id})`) : null,
      t.link_expired ? h('p', { class: 'warn small' }, 'Tautan kedaluwarsa; buat ulang.') : null,
      link ? h('div', { class: 'linkbox' },
        h('p', { class: 'small' }, `Tautan tablet (ditampilkan sekali; buka di tablet ${t.label}):`),
        h('input', { readonly: true, value: link, 'aria-label': `Tautan ${t.label}`, onclick: (e) => e.target.select() }),
        isLocalHost() ? h('p', { class: 'warn small' }, 'Alamat localhost hanya bisa dibuka di laptop ini. Untuk tablet, jalankan server dengan HOST=0.0.0.0 dan buka dashboard via IP laptop di Wi-Fi pilot.') : null) : null,
      h('div', { class: 'row wrap' },
        h('button', { class: 'btn btn-small', type: 'button', onclick: () => reissueLink(t) }, t.has_link ? 'Buat ulang tautan' : 'Buat tautan'),
        h('button', { class: 'btn btn-small btn-danger', type: 'button', onclick: () => deleteTablet(t) }, 'Hapus tablet')));
  }

  function addTablet() {
    void guarded(async () => {
      const out = await api('POST', '/api/tablets', {});
      flash(`${out.label} ditambahkan`);
      await afterChange();
    });
  }

  function assignSubject(t, getSubject) {
    void guarded(async () => {
      const subjectId = getSubject();
      if (!subjectId) {
        flash('Pilih peserta dulu', true);
        return;
      }
      const out = await api('POST', `/api/tablets/${encodeURIComponent(t.tablet_code)}/subject`, { subject_id: subjectId });
      if (out.tablet_url_path) {
        tabletLinks[t.tablet_code] = `${location.origin}${out.tablet_url_path}`;
        flash(`${subjectId} ditambahkan ke ${t.label}. Tautan tablet dibuat otomatis.`);
      } else {
        flash(`${subjectId} ditambahkan ke ${t.label}. Tablet sudah terhubung, tidak perlu tautan baru.`);
      }
      await afterChange();
    });
  }

  function removeSubject(t) {
    void guarded(async () => {
      if (!confirm(`Hapus ${t.subject_id} dari ${t.label}? Tablet menjadi kosong (tautan tablet tetap berlaku).`)) {
        return;
      }
      await api('POST', `/api/tablets/${encodeURIComponent(t.tablet_code)}/subject/remove`, {});
      flash(`${t.subject_id} dilepas dari ${t.label}`);
      await afterChange();
    });
  }

  function reissueLink(t) {
    void guarded(async () => {
      if (t.has_link && !confirm(`Buat ulang tautan ${t.label}? Tablet yang memakai tautan lama harus membuka tautan baru.`)) {
        return;
      }
      const out = await api('POST', `/api/tablets/${encodeURIComponent(t.tablet_code)}/token`, {});
      tabletLinks[t.tablet_code] = `${location.origin}${out.tablet_url_path}`;
      await afterChange();
    });
  }

  function deleteTablet(t) {
    void guarded(async () => {
      if (!confirm(`Hapus ${t.label}? Tautannya dicabut dan pesertanya dilepas. Data sesi lama tidak berubah.`)) {
        return;
      }
      await api('POST', `/api/tablets/${encodeURIComponent(t.tablet_code)}/delete`, {});
      delete tabletLinks[t.tablet_code];
      flash(`${t.label} dihapus`);
      await afterChange();
    });
  }

  function swapTablets() {
    void guarded(async () => {
      if (!form.swapA || !form.swapB || form.swapA === form.swapB) {
        flash('Pilih dua tablet yang berbeda', true);
        return;
      }
      const a = tabletOf(form.swapA);
      const b = tabletOf(form.swapB);
      if (!confirm(`Tukar ${a.subject_id} (${a.label}) dengan ${b.subject_id} (${b.label})?`)) {
        return;
      }
      await api('POST', '/api/tablets/swap', { a: form.swapA, b: form.swapB });
      flash('Peserta ditukar');
      await afterChange();
    });
  }

  function clearTablets() {
    void guarded(async () => {
      if (!confirm('Kosongkan SEMUA tablet dari peserta? Tautan tablet tetap berlaku.')) {
        return;
      }
      const out = await api('POST', '/api/tablets/clear', {});
      flash(`${out.cleared.length} tablet dikosongkan`);
      await afterChange();
    });
  }

  // =====================================================================
  // Halaman SESI (buat, mulai, akhiri, hapus)
  // =====================================================================
  function tabletReadiness() {
    const empty = data.tablets.filter((t) => !t.subject_id);
    if (data.tablets.length === 0) {
      return 'Belum ada tablet. Tambahkan tablet dan isi pesertanya di halaman Tablet sebelum memulai sesi.';
    }
    if (empty.length > 0) {
      return `${empty.map((t) => t.label).join(', ')} belum ada pesertanya. Tambahkan peserta ke tablet di halaman Tablet sebelum memulai sesi.`;
    }
    return null;
  }

  function pageSessions() {
    const notReady = tabletReadiness();
    const num = (key, label, attrs = {}) => h('label', {}, `${label} `,
      h('input', { type: 'number', value: form[key], oninput: (e) => { form[key] = e.target.value; }, 'aria-label': label, ...attrs }));
    return [
      h('div', { class: 'page-head' }, h('h2', {}, 'Sesi')),
      notReady
        ? h('div', { class: 'empty-note' }, h('strong', {}, 'Tablet belum siap. '), notReady, ' ', h('a', { href: '#/tablet' }, 'Buka halaman Tablet'))
        : h('p', { class: 'muted small' }, `Semua tablet terisi (${data.tablets.length}). Sesi yang dimulai memakai peserta yang ada di tablet saat itu.`),
      h('section', { class: 'card' }, h('h3', {}, 'Buat sesi'),
        h('form', { onsubmit: (e) => { e.preventDefault(); createSession(); } },
          h('input', { maxlength: '60', required: true, placeholder: 'Label sesi (tanpa nama orang)', 'aria-label': 'Label sesi', value: form.label,
            oninput: (e) => { form.label = e.target.value; } }),
          h('fieldset', { class: 'intervals' }, h('legend', {}, 'Shift dan durasi'),
            h('label', {}, 'Shift ', h('input', { maxlength: '20', placeholder: 'SHIFT-1', pattern: '[A-Za-z0-9][A-Za-z0-9-]{0,19}', value: form.shift,
              'aria-label': 'Kode shift (opsional)', oninput: (e) => { form.shift = e.target.value; } })),
            num('seq', 'Sesi ke-', { min: '1', max: '50', placeholder: '1' }),
            num('total', 'dari', { min: '1', max: '50', placeholder: '2' }),
            num('duration', 'Durasi (menit)', { min: '5', max: '720' }),
            h('p', { class: 'muted small' }, 'Sesi ditutup otomatis saat durasi habis. Bila "Sesi ke-" sama dengan "dari" (sesi terakhir shift), '
              + 'semua tablet otomatis dikosongkan dari peserta saat sesi itu berakhir. Shift opsional; hanya huruf/angka/tanda hubung, bukan nama orang.')),
          config.test_mode ? h('fieldset', { class: 'intervals' }, h('legend', {}, 'MODE UJI — interval dipercepat (detik)'),
            num('ivPeriod', 'Periode', { min: '5' }), num('ivReminder', 'Reminder', { min: '1' }), num('ivGrace', 'Grace', { min: '1' }),
            num('ivDefer', 'Pengingat tunda', { min: '1' }), num('ivDuration', 'Durasi sesi', { min: '5' }),
            h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: form.iv, onchange: (e) => { form.iv = e.target.checked; } }), ' Pakai interval uji')) : null,
          h('button', { class: 'btn btn-primary', type: 'submit' }, 'Buat sesi'))),
      h('section', { class: 'card' }, h('h3', {}, 'Daftar sesi'),
        data.sessions.length === 0
          ? h('p', { class: 'muted' }, 'Belum ada sesi.')
          : h('table', { class: 'table' },
            h('thead', {}, h('tr', {}, ...['Sesi', 'Shift', 'Status', 'Durasi', 'Mulai', 'Selesai', ''].map((t) => h('th', {}, t)))),
            h('tbody', {}, ...data.sessions.map(sessionRow))))
    ];
  }

  function sessionRow(s) {
    return h('tr', {},
      h('td', {}, h('code', {}, s.session_id), ` ${s.label}`, s.test_mode ? h('span', { class: 'pill st-TEST' }, 'UJI') : null),
      h('td', {}, s.shift_code ? `${s.shift_code}${s.shift_seq ? ` · ${s.shift_seq}${s.shift_sessions ? `/${s.shift_sessions}` : ''}` : ''}` : '—'),
      h('td', {}, h('span', { class: `pill st-${s.status}` }, s.status)),
      h('td', {}, `${Math.round(s.duration_ms / 6000) / 10} mnt`),
      h('td', {}, wib(s.started_at_utc, true)),
      h('td', {}, wib(s.ended_at_utc, true)),
      h('td', {}, h('div', { class: 'actions' },
        h('button', { class: 'btn btn-small', type: 'button', onclick: () => monitorSession(s.session_id) }, 'Pantau'),
        s.status === 'DRAFT' ? h('button', { class: 'btn btn-small btn-primary', type: 'button', onclick: () => sessionAction(s, 'start') }, 'Mulai') : null,
        s.status === 'ACTIVE' ? h('button', { class: 'btn btn-small btn-danger', type: 'button', onclick: () => sessionAction(s, 'end') }, 'Akhiri') : null,
        s.status !== 'ACTIVE' ? h('button', { class: 'btn btn-small btn-danger', type: 'button', onclick: () => deleteSession(s) }, 'Hapus') : null)));
  }

  function createSession() {
    void guarded(async () => {
      const body = { label: form.label };
      const shift = form.shift.trim().toUpperCase();
      if (shift) {
        body.shift_code = shift;
        if (form.seq) {
          body.shift_seq = Number(form.seq);
        }
        if (form.seq && form.total) {
          body.shift_sessions = Number(form.total);
        }
      }
      if (form.duration) {
        body.duration_minutes = Number(form.duration);
      }
      if (config.test_mode && form.iv) {
        body.intervals = { period_seconds: Number(form.ivPeriod), reminder_interval_seconds: Number(form.ivReminder),
          close_grace_seconds: Number(form.ivGrace), defer_reminder_seconds: Number(form.ivDefer), session_duration_seconds: Number(form.ivDuration) };
      }
      const { session } = await api('POST', '/api/sessions', body);
      form.label = '';
      if (body.shift_seq) {
        form.seq = String(body.shift_seq + 1);     // sesi berikutnya dalam shift yang sama
      }
      flash(`Sesi ${session.session_id} dibuat`);
      await afterChange();
    });
  }

  function monitorSession(id) {
    selected = id;
    lastStatus = null;
    location.hash = '#/monitoring';
  }

  function sessionAction(s, action) {
    const msg = action === 'end'
      ? `Akhiri sesi ${s.label}? Kuesioner yang belum dimulai akan ditandai MISSED; yang sedang diisi diberi grace period.`
      : `Mulai sesi ${s.label}? Peserta diambil dari isi tablet saat ini dan baseline tersedia untuk semuanya.`;
    if (!confirm(msg)) {
      return;
    }
    void guarded(async () => {
      await api('POST', `/api/sessions/${s.session_id}/${action}`, {});
      if (action === 'start') {
        selected = s.session_id;
      }
      await afterChange();
      if (page === 'monitoring') {
        await refreshStatus();
      }
    });
  }

  function deleteSession(sess) {
    void guarded(async () => {
      const warning = `Hapus sesi ${sess.session_id} (${sess.label})?
Semua jawaban KSS/SP-7, hasil PVT, tautan rekaman, dan audit sesi ini ikut terhapus. `
        + 'Unduh ekspor JSON dulu bila datanya masih diperlukan. File video di pilot/ tidak dihapus.';
      if (!typedConfirm('sesi', sess.session_id, warning)) {
        return;
      }
      const out = await api('POST', `/api/sessions/${encodeURIComponent(sess.session_id)}/delete`, { confirm: sess.session_id });
      flash(`Sesi ${sess.session_id} dihapus (${out.removed.assessments} kuesioner, ${out.removed.pvt_results} hasil PVT)`);
      if (selected === sess.session_id) {
        selected = null;
        lastStatus = null;
      }
      await afterChange();
    });
  }

  // =====================================================================
  // Halaman MONITORING (utama)
  // =====================================================================
  function pageMonitoring() {
    const picker = h('div', { class: 'page-head' },
      h('h2', {}, 'Monitoring'),
      data.sessions.length > 0 ? h('label', {}, 'Sesi ',
        h('select', { 'aria-label': 'Pilih sesi', onchange: (e) => { selected = e.target.value; lastStatus = null; e.target.blur(); renderPage(true); void refreshStatus().catch(() => {}); } },
          ...data.sessions.map((s) => h('option', { value: s.session_id, selected: s.session_id === selected },
            `${s.label} · ${s.session_id} · ${s.status}`)))) : null);
    if (data.sessions.length === 0) {
      return [picker, h('section', { class: 'card' }, h('p', { class: 'muted' }, 'Belum ada sesi. '),
        h('p', {}, h('a', { href: '#/sesi' }, 'Buat sesi'), ' setelah menambahkan tablet dan peserta (', h('a', { href: '#/tablet' }, 'halaman Tablet'), ').'))];
    }
    const s = lastStatus;
    if (!s) {
      return [picker, h('p', { class: 'muted' }, 'Memuat…')];
    }
    const sess = s.session;
    const intervals = `${sess.period_ms / 60000} mnt / reminder ${sess.reminder_interval_ms / 60000} mnt / grace ${sess.close_grace_ms / 60000} mnt`
      + ` · durasi ${Math.round(sess.duration_ms / 6000) / 10} mnt`;
    const shiftText = sess.shift_code ? ` · ${sess.shift_code}${sess.shift_seq ? ` sesi ke-${sess.shift_seq}${sess.shift_sessions ? ` dari ${sess.shift_sessions}` : ''}` : ''}` : '';
    const endReason = { researcher: 'ditutup peneliti', duration_elapsed: 'ditutup otomatis (durasi habis)' }[sess.end_reason];
    return [
      picker,
      h('section', { class: 'card' },
        h('div', { class: 'row space' },
          h('div', {}, h('h2', {}, `${sess.label} `, h('span', { class: `pill st-${sess.status}` }, sess.status)),
            h('p', { class: 'muted small' }, 'session_id ', h('code', {}, sess.session_id), `${shiftText} · ${intervals}`),
            sess.status === 'ACTIVE' && sess.planned_end_at_utc
              ? h('p', {}, 'Berakhir otomatis pukul ', h('strong', {}, wib(sess.planned_end_at_utc)), ' · sisa ',
                h('strong', { class: 'countdown', 'data-until': sess.planned_end_at_utc }, ''))
              : null,
            sess.test_mode ? h('p', { class: 'warn' }, 'MODE UJI: interval dipercepat, tidak sesuai protokol 15/2/5 menit.') : null),
          h('div', { class: 'row' },
            sess.status === 'DRAFT' ? h('button', { class: 'btn btn-primary', type: 'button', onclick: () => sessionAction(sessionOf(sess.session_id) || sess, 'start') }, 'Mulai sesi') : null,
            sess.status === 'ACTIVE' ? h('button', { class: 'btn btn-danger', type: 'button', onclick: () => sessionAction(sessionOf(sess.session_id) || sess, 'end') }, 'Akhiri sesi') : null)),
        h('p', { class: 'small' }, `Dibuat ${wib(sess.created_at_utc, true)} · Mulai ${wib(sess.started_at_utc, true)} · Selesai ${wib(sess.ended_at_utc, true)}`
          + (endReason ? ` (${endReason})` : '')
          + (sess.grace_until_utc ? ` · Grace s/d ${wib(sess.grace_until_utc)}` : '')),
        sess.status === 'DRAFT' ? h('p', { class: 'muted small' }, tabletReadiness() || 'Semua tablet terisi; sesi siap dimulai.') : null),
      s.participants.length > 0 ? h('div', { class: 'panels' }, ...s.participants.map(panel)) : null,
      h('section', { class: 'card' }, h('h3', {}, 'Integrasi PVT (sistem terpisah)'),
        h('p', { class: 'muted small' }, 'Impor file hasil PVT berformat pvt-result.v1 (.json/.jsonl). Status PVT hanya informasi dan tidak memengaruhi sesi.'),
        h('input', { type: 'file', accept: '.json,.jsonl,application/json', onchange: importPvt, 'aria-label': 'File hasil PVT' }),
        s.pvt_rejections ? h('p', { class: 'warn' }, `${s.pvt_rejections} impor PVT ditolak untuk sesi ini (lihat ekspor pvt_rejections).`) : null),
      h('section', { class: 'card' }, h('h3', {}, 'Ekspor'),
        h('div', { class: 'row wrap' },
          h('button', { class: 'btn btn-small', type: 'button', onclick: () => download('json') }, 'JSON lengkap'),
          ...config.csv_tables.map((t) => h('button', { class: 'btn btn-small', type: 'button', onclick: () => download('csv', t) }, `CSV ${t}`)))),
      recordingsCard(s),
      h('section', { class: 'card' }, h('h3', {}, 'Audit terbaru'), h('ol', { id: 'events', class: 'events small' }))
    ];
  }

  function panel(p) {
    const cur = p.current;
    const tablet = tabletOf(p.slot_code);
    const pvtRow = (phase) => {
      const x = p.pvt[phase];
      return h('li', {}, `PVT ${phase}: `, h('strong', {}, x.state),
        x.attempts ? ` (${x.attempts} percobaan${x.flags && x.flags.length ? `, flag: ${x.flags.join(', ')}` : ''})` : '');
    };
    return h('section', { class: 'card panel' },
      h('div', { class: 'row space' },
        h('h3', {}, slotLabel(p.slot_code)),
        h('span', { class: `badge ${p.online || (tablet && tablet.online) ? 'badge-ok' : 'badge-bad'}` },
          p.online ? 'online' : (tablet && tablet.online ? 'tablet online' : 'offline'))),
      h('p', { class: 'muted small' }, 'subject_id ', h('code', {}, p.subject_id), ' · ', h('code', {}, p.session_participant_id)),
      h('ul', { class: 'facts' },
        h('li', {}, 'Baseline: ', h('strong', {}, p.baseline_status), p.baseline_submitted_at_utc ? ` (${wib(p.baseline_submitted_at_utc)})` : ''),
        h('li', {}, 'Jadwal: ', h('strong', {}, p.schedule_state), p.schedule_anchor_at_utc ? ` · anchor ${wib(p.schedule_anchor_at_utc)}` : ''),
        cur ? h('li', {}, 'Aktif: ', h('strong', {}, `${cur.kind === 'BASELINE' ? 'Baseline' : `Berkala #${cur.slot_index}`} — ${cur.status}`),
          ` · due ${wib(cur.scheduled_at_utc)} · reminder ${cur.reminder_count}`,
          cur.status === 'DUE' ? h('span', { class: 'countdown', 'data-since': cur.scheduled_at_utc }, '') : null,
          cur.deferred_reason && cur.status === 'DEFERRED' ? ` · ditunda (${cur.deferred_reason})` : '') : null,
        p.next_due_at_utc ? h('li', {}, 'Berikutnya: ', wib(p.next_due_at_utc), ' ', h('span', { class: 'countdown', 'data-until': p.next_due_at_utc }, '')) : null,
        h('li', {}, 'Rekap: ', Object.entries(p.counts).map(([k, v]) => `${k} ${v}`).join(' · ') || '—'),
        h('li', {}, 'Terakhir terlihat: ', wib(p.last_seen_at_utc))),
      h('ul', { class: 'facts' }, pvtRow('PRE'), pvtRow('POST')),
      h('details', {}, h('summary', {}, 'Riwayat terbaru'),
        h('ul', { class: 'list small' }, ...p.recent.map((a) => h('li', {},
          `${a.kind === 'BASELINE' ? 'Baseline' : `#${a.slot_index}`} ${a.status}${a.status_reason ? ` (${a.status_reason})` : ''}`,
          a.kss_score ? ` · KSS ${a.kss_score} · SP-7 ${a.sp7_score}` : '',
          a.submitted_at_utc ? ` · ${wib(a.submitted_at_utc)}` : '')))));
  }

  // ---------- Rekaman (opsi A, DEC-23): hanya membaca folder pilot di laptop server ----------
  const METHOD_LABEL = { auto: 'otomatis', dashboard: 'dashboard', cli: 'CLI', api: 'API' };
  let candidateCache = { sessionId: null, at: 0, data: null };

  function recordingsCard(s) {
    return h('section', { class: 'card' }, h('h3', {}, 'Rekaman video'),
      h('p', { class: 'muted small' }, 'Rekam tetap dari aplikasi Electron (pilot/). Run yang selesai dan sebagian besar '
        + 'waktunya (> 50%) di dalam sesi ini ditautkan otomatis setelah sesi ditutup. Sistem ini hanya membaca folder pilot.'),
      h('h4', {}, 'Tertaut'),
      s.recordings.length === 0
        ? h('p', { class: 'muted small' }, 'Belum ada.')
        : h('ul', { class: 'list' }, ...s.recordings.map((r) => h('li', {},
          h('code', {}, `${r.test_id}/${r.run_id}`), ` · ${wib(r.recording_start_utc, true)} – ${wib(r.recording_end_utc, true)}`,
          ` · ${METHOD_LABEL[r.link_method] || r.link_method || '—'} · ${r.clock_note}`))),
      h('h4', {}, 'Terdeteksi di folder pilot'),
      h('div', { id: 'rec-candidates' }, renderCandidates(candidateCache.sessionId === selected ? candidateCache.data : null)));
  }

  async function loadCandidates(force = false) {
    if (!selected || (!force && candidateCache.sessionId === selected && Date.now() - candidateCache.at < 10000)) {
      return;
    }
    const sessionId = selected;
    try {
      const result = await api('GET', `/api/sessions/${sessionId}/recording-candidates`);
      candidateCache = { sessionId, at: Date.now(), data: result };
    } catch {
      candidateCache = { sessionId, at: Date.now(), data: { error: true } };
    }
    const el = $('rec-candidates');
    if (el && selected === sessionId) {
      el.replaceChildren(renderCandidates(candidateCache.data));
    }
  }

  function renderCandidates(result) {
    if (!result) {
      return h('p', { class: 'muted small' }, 'Memeriksa folder pilot…');
    }
    if (result.error) {
      return h('p', { class: 'warn small' }, 'Gagal membaca daftar rekaman.');
    }
    if (!result.available) {
      return h('p', { class: 'muted small' }, 'Folder pilot/results/raw tidak ditemukan di laptop server (atur PILOT_RESULTS_DIR). '
        + 'Bila merekam di laptop lain, salin folder run ke sini atau pakai npm run recording:link.');
    }
    const recheck = h('button', { class: 'btn btn-small', type: 'button', onclick: () => loadCandidates(true) }, 'Periksa ulang');
    if (result.candidates.length === 0) {
      return h('div', {}, h('p', { class: 'muted small' }, 'Belum ada run yang waktunya beririsan dengan sesi ini.'), recheck);
    }
    return h('div', {},
      h('ul', { class: 'list' }, ...result.candidates.map((c) => {
        const mine = c.linked_session_id === selected;
        const other = c.linked_session_id && !mine;
        return h('li', {},
          h('code', {}, `${c.test_id}/${c.run_id}`),
          ` · ${wib(c.recording_start_utc, true)} – ${c.finished ? wib(c.recording_end_utc, true) : 'masih merekam'}`,
          ` · ${Math.round(c.overlap_ratio_of_run * 100)}% di dalam sesi`,
          mine ? h('span', { class: 'pill st-ACTIVE' }, 'tertaut') : null,
          other ? h('span', { class: 'pill' }, `tertaut ke ${c.linked_session_id}`) : null,
          !c.linked_session_id ? h('button', { class: 'btn btn-small', type: 'button', onclick: () => guarded(async () => {
            await api('POST', `/api/sessions/${selected}/recordings/link`, { test_id: c.test_id, run_id: c.run_id });
            flash(`Run ${c.test_id}/${c.run_id} ditautkan`);
            await loadCandidates(true);
            await refreshStatus();
          }) }, 'Tautkan') : null);
      })),
      result.unreadable_runs ? h('p', { class: 'warn small' }, `${result.unreadable_runs} run tidak terbaca (meta.json rusak/tidak lengkap).`) : null,
      recheck);
  }

  async function loadEvents() {
    if (!selected) {
      return;
    }
    const sessionId = selected;
    const { events } = await api('GET', `/api/sessions/${sessionId}/events`);
    const el = $('events');
    if (!el || selected !== sessionId) {
      return;
    }
    el.replaceChildren(...events.slice(-25).reverse().map((e) => h('li', {},
      h('code', {}, wib(e.at_utc)), ` ${e.actor} · ${e.type}`, e.entity_id ? ` · ${e.entity_id}` : '')));
  }

  function importPvt(e) {
    const file = e.target.files[0];
    if (!file) {
      return;
    }
    void guarded(async () => {
      const content = await file.text();
      const res = await api('POST', '/api/pvt-results/import', { file_name: file.name, content });
      const rejected = res.results.filter((r) => r.outcome === 'rejected').map((r) => `${r.pvt_run_id || '?'}: ${r.code}`);
      flash(`PVT: ${res.created} baru, ${res.duplicate} duplikat, ${res.rejected} ditolak${rejected.length ? ` (${rejected.join('; ')})` : ''}`,
        res.rejected > 0);
      e.target.value = '';
      await refreshStatus();
    });
  }

  function download(format, table) {
    void guarded(async () => {
      const qs = format === 'csv' ? `?format=csv&table=${table}` : '?format=json';
      const res = await api('GET', `/api/sessions/${selected}/export${qs}`, undefined, { raw: true });
      const blob = format === 'csv' ? await res.blob() : new Blob([JSON.stringify(await res.json(), null, 2)], { type: 'application/json' });
      const a = h('a', { href: URL.createObjectURL(blob), download: `${selected}_${table || 'export'}.${format}` });
      document.body.append(a);
      a.click();
      setTimeout(() => {
        URL.revokeObjectURL(a.href);
        a.remove();
      }, 1000);
    });
  }

  function updateCountdowns() {
    const now = Date.now() + offset;
    document.querySelectorAll('.countdown').forEach((el) => {
      if (el.dataset.since) {
        el.textContent = ` (terlambat ${duration(now - Date.parse(el.dataset.since))})`;
      } else if (el.dataset.until) {
        el.textContent = `(${duration(Date.parse(el.dataset.until) - now)})`;
      }
    });
  }

  setInterval(() => {
    $('clock').textContent = wib(new Date(Date.now() + offset).toISOString());
    updateCountdowns();
  }, 1000);

  void boot();
})();
