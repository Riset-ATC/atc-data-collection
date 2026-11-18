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
  const PAGES = ['monitoring', 'subjek', 'tablet', 'shift'];

  const $ = (id) => document.getElementById(id);
  let apiKey = sessionStorage.getItem(KEY);
  let config = null;
  let page = 'monitoring';
  let offset = 0;
  let pollStarted = false;
  let data = { subjects: [], sessions: [], tablets: [], shifts: [], pvtAccess: null };
  let dataSig = '';
  let selected = null;          // sesi yang dipantau di halaman Monitoring
  let lastStatus = null;
  const tabletLinks = {};       // tablet_code -> URL tautan yang baru dibuat (ditampilkan sekali)
    const form = { subjectNote: '', label: '', scheduled: '', duration: '60', iv: false,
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
    const [subjects, sessions, tablets, shiftList, pvtAccess] = await Promise.all([
      api('GET', '/api/subjects'), api('GET', '/api/sessions'), api('GET', '/api/tablets'), api('GET', '/api/shifts'), api('GET', '/api/pvt-access')]);
    data = { subjects: subjects.subjects, sessions: sessions.sessions, tablets: tablets.tablets, shifts: shiftList.shifts, pvtAccess };
    // last_seen berubah tiap polling tablet; jangan dianggap perubahan data (supaya form tidak dirender ulang terus).
    const sig = JSON.stringify([data.subjects, data.sessions, data.shifts, data.pvtAccess.code, data.pvtAccess.devices,
      data.tablets.map((t) => ({ ...t, last_seen_at_utc: null }))]);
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
    const nodes = { monitoring: pageMonitoring, subjek: pageSubjects, tablet: pageTablets, shift: pageShifts }[page]();
    $('page').replaceChildren(...nodes.filter((n) => n !== null && n !== undefined));   // null → bukan teks 'null'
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
        h('p', { class: 'muted small' }, 'subject_id anonim dan tetap lintas sesi. Catatan dipakai sebagai NAMA TAMPILAN pada tombol di halaman PVT. '
          + 'Gunakan alias atau inisial yang dikenali operator, bukan nama lengkap (data penelitian tidak boleh memuat identitas asli, DEC-20).'),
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
        h('input', { maxlength: '80', placeholder: 'Nama tampilan PVT (alias/inisial)', 'aria-label': 'Nama tampilan subjek', value: form.subjectNote,
          oninput: (e) => { form.subjectNote = e.target.value; } }),
        h('button', { class: 'btn btn-primary', type: 'submit' }, 'Buat subject_id'))),
      h('section', { class: 'card' },
        data.subjects.length === 0
          ? h('p', { class: 'muted' }, 'Belum ada peserta.')
          : h('table', { class: 'table' },
            h('thead', {}, h('tr', {}, ...['subject_id', 'Nama tampilan (PVT)', 'Tablet', 'Sesi', ''].map((t) => h('th', {}, t)))),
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
      pvtAccessCard(),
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

  /** DEC-28: akses PVT dengan kode — perangkat bebas (mis. tablet anggota peneliti), banyak perangkat sekaligus. */
  function pvtAccessCard() {
    const acc = data.pvtAccess || {};
    const url = `${location.origin}/pvt/`;
    return h('section', { class: 'card' },
      h('div', { class: 'row space' }, h('h3', {}, 'Akses PVT'),
        acc.code ? h('span', { class: `badge ${acc.devices_online ? 'badge-ok' : 'badge-bad'}` },
          `${acc.devices_online} perangkat online · ${acc.devices} perangkat masuk`) : null),
      h('p', { class: 'muted small' }, 'Buka alamat di bawah pada perangkat APA PUN (tablet anggota peneliti, laptop, HP) lalu masukkan kode. '
        + 'Banyak perangkat boleh dipakai bersamaan. Mengganti kode mengeluarkan semua perangkat.'),
      acc.code
        ? h('div', { class: 'pvt-access' },
          h('div', {}, h('p', { class: 'small muted' }, 'Alamat'), h('p', {}, h('code', {}, url))),
          h('div', {}, h('p', { class: 'small muted' }, 'Kode PVT'), h('p', { class: 'pvt-code' }, acc.code)),
          h('p', { class: 'small muted' }, `Berlaku sampai ${wib(acc.expires_at_utc, true)}`))
        : h('p', { class: acc.expired ? 'warn' : 'muted' }, acc.expired ? 'Kode PVT sudah kedaluwarsa. Buat kode baru.' : 'Belum ada kode PVT.'),
      isLocalHost() ? h('p', { class: 'warn small' }, 'Alamat localhost hanya bisa dibuka di laptop ini. Untuk perangkat lain, jalankan server dengan HOST=0.0.0.0 dan buka dashboard via IP laptop di Wi-Fi pilot.') : null,
      h('button', { class: 'btn btn-small', type: 'button', onclick: rotatePvtCode }, acc.code ? 'Ganti kode PVT' : 'Buat kode PVT'));
  }

  function rotatePvtCode() {
    void guarded(async () => {
      const acc = data.pvtAccess || {};
      if (acc.code && !confirm(`Ganti kode PVT? Semua perangkat yang sedang masuk (${acc.devices}) harus memasukkan kode baru. Hasil tes yang belum terkirim tetap aman di perangkat.`)) {
        return;
      }
      const out = await api('POST', '/api/pvt-access/code', {});
      flash(`Kode PVT baru: ${out.code}`);
      await afterChange();
    });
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
  // Halaman SHIFT (DEC-27): satu shift = dua sesi. Jadwal mulai hanya penanda; peneliti menekan Mulai shift dan Mulai sesi 2.
  // =====================================================================
  function tabletReadiness() {
    const empty = data.tablets.filter((t) => !t.subject_id);
    if (data.tablets.length === 0) {
      return 'Belum ada tablet. Tambahkan tablet dan isi pesertanya di halaman Tablet sebelum memulai shift.';
    }
    if (empty.length > 0) {
      return `${empty.map((t) => t.label).join(', ')} belum ada pesertanya. Tambahkan peserta ke tablet di halaman Tablet sebelum memulai.`;
    }
    return null;
  }

  const SHIFT_STATUS = { PLANNED: 'Terjadwal', ACTIVE: 'Berjalan', CLOSED: 'Selesai' };

  function pageShifts() {
    const notReady = tabletReadiness();
    const num = (key, label, attrs = {}) => h('label', {}, `${label} `,
      h('input', { type: 'number', value: form[key], oninput: (e) => { form[key] = e.target.value; }, 'aria-label': label, ...attrs }));
    return [
      h('div', { class: 'page-head' }, h('h2', {}, 'Shift')),
      notReady
        ? h('div', { class: 'empty-note' }, h('strong', {}, 'Tablet belum siap. '), notReady, ' ', h('a', { href: '#/tablet' }, 'Buka halaman Tablet'))
        : h('p', { class: 'muted small' }, `Semua tablet terisi (${data.tablets.length}). Sesi yang dimulai memakai peserta yang ada di tablet saat itu.`),
      h('section', { class: 'card' }, h('h3', {}, 'Buat shift'),
        h('p', { class: 'muted small' }, 'Satu shift berisi dua sesi berurutan. Waktu mulai hanya jadwal: shift baru berjalan saat Anda menekan "Mulai shift". '
          + 'Sesi 2 dimulai manual setelah operator bertukar tempat. Setelah sesi 2 selesai, shift berakhir dan semua tablet dikosongkan.'),
        h('form', { onsubmit: (e) => { e.preventDefault(); createShift(); } },
          h('input', { maxlength: '48', required: true, placeholder: 'Label shift (mis. Shift Pagi 18 Nov; tanpa nama orang)', 'aria-label': 'Label shift',
            value: form.label, oninput: (e) => { form.label = e.target.value; } }),
          h('fieldset', { class: 'intervals' }, h('legend', {}, 'Jadwal dan durasi'),
            h('label', {}, 'Jadwal mulai (WIB) ', h('input', { type: 'datetime-local', value: form.scheduled, 'aria-label': 'Jadwal mulai shift',
              oninput: (e) => { form.scheduled = e.target.value; } })),
            num('duration', 'Durasi tiap sesi (menit)', { min: '5', max: '720' }),
            h('p', { class: 'muted small' }, 'Contoh: durasi 60 menit → satu shift = 2 sesi × 60 menit (ditambah jeda saat bertukar tempat).')),
          config.test_mode ? h('fieldset', { class: 'intervals' }, h('legend', {}, 'MODE UJI — interval dipercepat (detik)'),
            num('ivPeriod', 'Periode', { min: '5' }), num('ivReminder', 'Reminder', { min: '1' }), num('ivGrace', 'Grace', { min: '1' }),
            num('ivDefer', 'Pengingat tunda', { min: '1' }), num('ivDuration', 'Durasi sesi', { min: '5' }),
            h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: form.iv, onchange: (e) => { form.iv = e.target.checked; } }), ' Pakai interval uji')) : null,
          h('button', { class: 'btn btn-primary', type: 'submit' }, 'Buat shift'))),
      data.shifts.length === 0
        ? h('section', { class: 'card' }, h('p', { class: 'muted' }, 'Belum ada shift.'))
        : h('div', { class: 'cols' }, ...data.shifts.map(shiftCard))
    ];
  }

  function shiftCard(sh) {
    const late = sh.status === 'PLANNED' && sh.scheduled_start_at_utc && Date.parse(sh.scheduled_start_at_utc) < Date.now() + offset;
    const running = sh.sessions.find((s) => s.status === 'ACTIVE');
    const nextDraft = sh.sessions.find((s) => s.status === 'DRAFT');
    const pvtOf = (subjectId, phase) => sh.pvt_completed.some((p) => p.subject_id === subjectId && p.phase === phase);
    const subjectName = (id) => {
      const s = data.subjects.find((x) => x.subject_id === id);
      return s && s.note ? `${s.note} (${id})` : id;
    };
    return h('section', { class: 'card shift-card' },
      h('div', { class: 'row space' },
        h('div', {}, h('h3', {}, sh.label, ' ', h('span', { class: `pill st-${sh.status}` }, SHIFT_STATUS[sh.status] || sh.status),
          sh.test_mode ? h('span', { class: 'pill st-TEST' }, 'UJI') : null),
        h('p', { class: 'muted small' }, h('code', {}, sh.shift_id), ` · 2 sesi × ${Math.round(sh.session_duration_ms / 6000) / 10} mnt`))),
      h('p', { class: late ? 'warn small' : 'small' },
        `Jadwal: ${sh.scheduled_start_at_utc ? wib(sh.scheduled_start_at_utc, true) : '—'}${late ? ' (lewat jadwal, belum dimulai)' : ''}`
        + ` · Mulai: ${wib(sh.started_at_utc, true)} · Selesai: ${wib(sh.ended_at_utc, true)}`
        + (sh.end_reason ? ` (${sh.end_reason === 'completed' ? 'sesi 2 selesai' : 'diakhiri peneliti'})` : '')),
      h('table', { class: 'table' },
        h('thead', {}, h('tr', {}, ...['Sesi', 'Status', 'Mulai', 'Selesai', ''].map((t) => h('th', {}, t)))),
        h('tbody', {}, ...sh.sessions.map((s) => h('tr', {},
          h('td', {}, `Sesi ${s.shift_seq}`),
          h('td', {}, h('span', { class: `pill st-${s.status}` }, s.status)),
          h('td', {}, wib(s.started_at_utc, true)),
          h('td', {}, wib(s.ended_at_utc, true)),
          h('td', {}, h('button', { class: 'btn btn-small', type: 'button', onclick: () => monitorSession(s.session_id) }, 'Pantau')))))),
      sh.participants.length > 0 ? h('div', { class: 'small' }, h('strong', {}, 'PVT: '),
        ...sh.participants.map((id) => h('span', { class: 'pvt-chip' },
          `${subjectName(id)} — sebelum ${pvtOf(id, 'PRE') ? '✓' : '✗'} · sesudah ${pvtOf(id, 'POST') ? '✓' : '✗'}`))) : null,
      h('div', { class: 'row wrap' },
        sh.status === 'PLANNED' ? h('button', { class: 'btn btn-primary', type: 'button', onclick: () => shiftAction(sh, 'start') }, 'Mulai shift (sesi 1)') : null,
        sh.status === 'ACTIVE' && !running && nextDraft
          ? h('button', { class: 'btn btn-primary', type: 'button', onclick: () => shiftAction(sh, 'next') }, `Mulai sesi ${nextDraft.shift_seq}`) : null,
        sh.status === 'ACTIVE' && !running && nextDraft
          ? h('a', { class: 'btn btn-small', href: '#/tablet' }, 'Tukar peserta antar tablet') : null,
        sh.status === 'ACTIVE' ? h('button', { class: 'btn btn-danger', type: 'button', onclick: () => shiftAction(sh, 'end') }, 'Akhiri shift') : null,
        sh.status !== 'ACTIVE' ? h('button', { class: 'btn btn-small btn-danger', type: 'button', onclick: () => deleteShift(sh) }, 'Hapus shift') : null));
  }

  function createShift() {
    void guarded(async () => {
      const body = { label: form.label };
      if (form.scheduled) {
        const t = new Date(form.scheduled);              // datetime-local = jam lokal perangkat peneliti (WIB)
        if (Number.isNaN(t.getTime())) {
          flash('Jadwal mulai tidak valid', true);
          return;
        }
        body.scheduled_start_at_utc = t.toISOString();
      }
      if (form.duration) {
        body.session_duration_minutes = Number(form.duration);
      }
      if (config.test_mode && form.iv) {
        body.intervals = { period_seconds: Number(form.ivPeriod), reminder_interval_seconds: Number(form.ivReminder),
          close_grace_seconds: Number(form.ivGrace), defer_reminder_seconds: Number(form.ivDefer), session_duration_seconds: Number(form.ivDuration) };
      }
      const { shift } = await api('POST', '/api/shifts', body);
      form.label = '';
      form.scheduled = '';
      flash(`Shift "${shift.label}" dibuat (2 sesi)`);
      await afterChange();
    });
  }

  function shiftAction(sh, action) {
    const msg = {
      start: `Mulai shift "${sh.label}"? Sesi 1 dimulai dengan peserta yang ada di tablet saat ini.`,
      next: `Mulai sesi 2 shift "${sh.label}"?\n\nPastikan operator SUDAH bertukar tempat dan peserta sudah ditukar di halaman Tablet. Peserta sesi 2 = isi tablet saat ini.`,
      end: `Akhiri shift "${sh.label}" sekarang? Sesi yang berjalan ditutup, sesi yang belum dimulai tidak dijalankan, dan semua tablet dikosongkan.`
    }[action];
    if (!confirm(msg)) {
      return;
    }
    void guarded(async () => {
      const { shift } = await api('POST', `/api/shifts/${encodeURIComponent(sh.shift_id)}/${action}`, {});
      const running = shift.sessions.find((s) => s.status === 'ACTIVE');
      if (running) {
        selected = running.session_id;
      }
      flash({ start: 'Shift dimulai (sesi 1)', next: 'Sesi 2 dimulai', end: 'Shift diakhiri' }[action]);
      await afterChange();
      if (page === 'monitoring') {
        await refreshStatus();
      }
    });
  }

  function deleteShift(sh) {
    void guarded(async () => {
      const warning = `Hapus shift "${sh.label}" (${sh.shift_id})?
Kedua sesinya beserta semua jawaban KSS/SP-7, hasil PVT shift ini, tautan rekaman, dan audit ikut terhapus. `
        + 'Unduh ekspor JSON tiap sesi dulu bila datanya masih diperlukan. File video di pilot/ tidak dihapus.';
      if (!typedConfirm('shift', sh.shift_id, warning)) {
        return;
      }
      const out = await api('POST', `/api/shifts/${encodeURIComponent(sh.shift_id)}/delete`, { confirm: sh.shift_id });
      flash(`Shift dihapus (${out.removed.sessions} sesi, ${out.removed.assessments} kuesioner, ${out.removed.pvt_results} hasil PVT)`);
      if (sh.sessions.some((s) => s.session_id === selected)) {
        selected = null;
        lastStatus = null;
      }
      await afterChange();
    });
  }

  function monitorSession(id) {
    selected = id;
    lastStatus = null;
    location.hash = '#/monitoring';
  }

  /** Akhiri satu sesi (shift tetap berjalan bila masih ada sesi berikutnya). */
  function endSession(sess) {
    if (!confirm(`Akhiri ${sess.label}? Kuesioner yang belum dimulai ditandai MISSED; yang sedang diisi diberi grace period.`)) {
      return;
    }
    void guarded(async () => {
      await api('POST', `/api/sessions/${sess.session_id}/end`, {});
      await afterChange();
      await refreshStatus();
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
        h('p', {}, h('a', { href: '#/shift' }, 'Buat shift'), ' setelah menambahkan tablet dan peserta (', h('a', { href: '#/tablet' }, 'halaman Tablet'), ').'))];
    }
    const s = lastStatus;
    if (!s) {
      return [picker, h('p', { class: 'muted' }, 'Memuat…')];
    }
    const sess = s.session;
    const intervals = `${sess.period_ms / 60000} mnt / reminder ${sess.reminder_interval_ms / 60000} mnt / grace ${sess.close_grace_ms / 60000} mnt`
      + ` · durasi ${Math.round(sess.duration_ms / 6000) / 10} mnt`;
    const shiftText = s.shift ? ` · ${s.shift.label} (${SHIFT_STATUS[s.shift.status] || s.shift.status}) sesi ${sess.shift_seq} dari ${sess.shift_sessions}`
      : (sess.shift_code ? ` · ${sess.shift_code}${sess.shift_seq ? ` sesi ke-${sess.shift_seq}` : ''}` : '');
    const shiftRow = s.shift ? data.shifts.find((x) => x.shift_id === s.shift.shift_id) : null;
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
            shiftRow && shiftRow.status === 'PLANNED' && sess.shift_seq === 1
              ? h('button', { class: 'btn btn-primary', type: 'button', onclick: () => shiftAction(shiftRow, 'start') }, 'Mulai shift (sesi 1)') : null,
            shiftRow && shiftRow.status === 'ACTIVE' && sess.status === 'DRAFT' && !shiftRow.sessions.some((x) => x.status === 'ACTIVE')
              ? h('button', { class: 'btn btn-primary', type: 'button', onclick: () => shiftAction(shiftRow, 'next') }, `Mulai sesi ${sess.shift_seq}`) : null,
            sess.status === 'ACTIVE' ? h('button', { class: 'btn btn-danger', type: 'button', onclick: () => endSession(sess) }, 'Akhiri sesi') : null,
            shiftRow && shiftRow.status === 'ACTIVE' ? h('button', { class: 'btn btn-small btn-danger', type: 'button', onclick: () => shiftAction(shiftRow, 'end') }, 'Akhiri shift') : null)),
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
