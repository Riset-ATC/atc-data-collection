'use strict';

/*
 * Aplikasi PVT (DEC-27): tiga halaman dengan routing hash.
 *   #/                                halaman awal: shift terdaftar (atau "Belum ada shift yang terdaftar") + tombol Simulasi
 *   #/shift/<shift_id>                ATC terdaftar pada shift (nama = catatan subjek)
 *   #/shift/<shift_id>/peserta/<id>   PVT sebelum shift (aktif hanya bila shift belum dimulai) / sesudah shift (aktif bila shift diakhiri)
 *   #/simulasi                        latihan; hasil TIDAK disimpan
 * Perangkat bebas (DEC-28): buka /pvt/ di perangkat apa pun lalu masukkan KODE PVT dari dashboard peneliti. Server memberi
 * perangkat ini token sendiri (disimpan di localStorage); bila kode diganti peneliti, perangkat diminta memasukkan kode baru.
 * Hasil yang gagal terkirim disimpan sementara di perangkat dan dikirim ulang (idempoten per pvt_run_id).
 *
 * Redesign 30/11: hanya tampilan halaman di luar tes. Mesin tes (engine.js), protokol, payload hasil, dan teks instruksi
 * tetap sama. Saat tes berjalan body diberi kelas `running` (halaman gelap seperti sebelumnya).
 * Redesign 4/12 (port prototipe v4): layar dua kolom landscape (teks | aksi/daftar), daftar menggulir di dalam kolomnya.
 */
(() => {
  const { h, wib, randomKey } = window.Q;
  const TOKEN_KEY = 'q.pvt.device';
  const PENDING_KEY = 'q.pvt.pending';
  const main = document.getElementById('main');
  const conn = document.getElementById('conn');
  const connText = document.getElementById('conn-text');
  const titleEl = document.getElementById('title');

  let token = localStorage.getItem(TOKEN_KEY);
  let protocol = null;
  let running = false;                          // jangan berpindah halaman di tengah tes

  async function api(method, path, body) {
    const res = await fetch(path, {
      method,
      headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      cache: 'no-store'
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error((json.error && json.error.message) || `HTTP ${res.status}`);
      err.status = res.status;
      err.code = json.error && json.error.code;
      throw err;
    }
    return json;
  }

  function setConn(ok) {
    connText.textContent = ok ? 'Terhubung' : 'Koneksi terputus';
    conn.className = `conn${ok ? '' : ' off'}`;
  }

  // ---------- Komponen tampilan ----------
  const dot = (kind = '') => h('span', { class: `dot ${kind}`.trim(), 'aria-hidden': 'true' });
  const label = (...c) => h('p', { class: 'label' }, ...c);
  const title = (t) => h('h1', { class: 'title' }, t);
  const text = (t, cls = '') => h('p', { class: `text ${cls}`.trim() }, t);
  const back = (href, t) => h('a', { class: 'back', href }, `← ${t}`);
  // Daftar yang menggulir diberi pudar di bawah selama masih ada isi di bawahnya (6/12): item terakhir yang
  // terpotong di HP tidak terlihat seperti tampilan rusak.
  const markMore = (list) => list.classList.toggle('more', list.scrollTop + list.clientHeight < list.scrollHeight - 2);
  const show = (...children) => {
    main.replaceChildren(...children.filter((c) => c !== null && c !== undefined && c !== ''));
    for (const list of main.querySelectorAll('.list')) {
      list.addEventListener('scroll', () => markMore(list), { passive: true });
      requestAnimationFrame(() => markMore(list));
    }
  };
  const keep = (list) => list.filter((c) => c !== null && c !== undefined && c !== '');
  /** Layar landscape: kiri = konteks (label/judul/teks), kanan = aksi, daftar, atau panel. */
  const split = (left, right, cls = '') => h('div', { class: `split ${cls}`.trim() }, h('div', {}, ...keep(left)), ...keep(right));
  const stack = (...buttons) => h('div', { class: 'stack' }, ...keep(buttons));
  const setTitle = (t) => { titleEl.textContent = t; };

  // ---------- Masuk dengan kode PVT ----------
  function codePage(message) {
    running = false;
    protocol = null;
    setTitle('Psychomotor Vigilance Test');
    const input = h('input', { class: 'code-input', inputmode: 'text', autocomplete: 'off', autocapitalize: 'characters', spellcheck: 'false',
      maxlength: '12', placeholder: 'KODE', 'aria-label': 'Kode PVT' });
    const error = h('p', { class: 'err', role: 'alert' }, message || '');
    const submit = async (e) => {
      e.preventDefault();
      try {
        const res = await fetch('/api/pvt/session', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ code: input.value }), cache: 'no-store' });
        const json = await res.json().catch(() => ({}));
        if (!res.ok) {
          error.textContent = (json.error && json.error.message) || `Gagal masuk (HTTP ${res.status})`;
          input.select();
          return;
        }
        token = json.token;
        localStorage.setItem(TOKEN_KEY, token);
        location.hash = '#/';
        void route();
      } catch {
        error.textContent = 'Server tidak terjangkau. Periksa Wi-Fi lalu coba lagi.';
      }
    };
    show(split([label('Perangkat belum terdaftar'), title('Masukkan kode PVT'),
      text('Kode ada di dashboard peneliti.')],
    [h('div', {}, h('form', { class: 'code', onsubmit: submit }, input, h('button', { class: 'btn btn-primary', type: 'submit' }, 'Masuk')), error)]));
    connText.textContent = 'Belum masuk';
    conn.className = 'conn idle';
    input.focus();
  }

  function forgetDevice(message) {
    localStorage.removeItem(TOKEN_KEY);
    token = null;
    codePage(message);
  }

  function handleError(error) {
    if (error.status === 401) {
      forgetDevice('Akses perangkat ini sudah berakhir (kode PVT diganti atau kedaluwarsa). Masukkan kode terbaru.');
      return;
    }
    setConn(false);
    show(split([label(dot('bad'), 'Terjadi kesalahan'), title('Halaman tidak dapat dimuat'), text(error.message)],
      [stack(h('button', { class: 'btn btn-primary', type: 'button', onclick: () => route() }, 'Coba lagi'))]));
  }

  // ---------- Hasil tertunda (gagal terkirim) ----------
  const pending = () => JSON.parse(localStorage.getItem(PENDING_KEY) || '[]');
  const savePending = (list) => localStorage.setItem(PENDING_KEY, JSON.stringify(list));

  async function flushPending() {
    const left = [];
    for (const item of pending()) {
      try {
        await api('POST', '/api/pvt/results', item);
      } catch (error) {
        // Simpan untuk dicoba lagi bila jaringan/server bermasalah atau akses perangkat berakhir (401: tunggu kode baru).
        // 4xx lain tidak akan berhasil dikirim ulang (mis. sudah tersimpan / target berubah).
        if (!error.status || error.status >= 500 || error.status === 401) {
          left.push(item);
        }
      }
    }
    savePending(left);
    return left.length;
  }

  // =====================================================================
  // Halaman 1: shift terdaftar (halaman awal)
  // =====================================================================
  const SHIFT_STATUS = { PLANNED: 'Belum dimulai', ACTIVE: 'Sedang berjalan', CLOSED: 'Sudah selesai' };
  const shiftHash = (id) => `#/shift/${encodeURIComponent(id)}`;

  async function pageShifts() {
    const [{ shifts }, left] = await Promise.all([api('GET', '/api/pvt/shifts'), flushPending()]);
    setConn(true);
    setTitle('Psychomotor Vigilance Test');
    show(split([title('Pilih shift'),
      left > 0 ? text(`${left} hasil tes belum terkirim; dicoba lagi otomatis.`, 'bad') : null,
      h('p', { class: 'text' }, h('a', { class: 'btn', href: '#/simulasi' }, `Latihan ${protocol.simulation_duration_s} detik`))],
    [h('div', { class: 'list-col' }, shifts.length === 0
      ? h('p', { class: 'empty' }, 'Belum ada shift yang terdaftar.')
      : h('div', { class: 'list' }, ...shifts.map((s) => h('a', { class: `item${s.status === 'ACTIVE' ? ' live' : ''}`, href: shiftHash(s.shift_id) },
        h('div', {}, h('div', { class: 'nm' }, s.label),
          h('div', { class: 'st' }, h('span', {}, dot(s.status === 'ACTIVE' ? '' : s.status === 'PLANNED' ? 'act' : ''), SHIFT_STATUS[s.status] || s.status),
            s.scheduled_start_at_utc ? h('span', {}, `Jadwal ${wib(s.scheduled_start_at_utc, true)}`) : null)),
        h('span', { class: 'go', 'aria-hidden': 'true' }, '→')))))]));
  }

  // =====================================================================
  // Halaman 2: ATC terdaftar pada shift
  // =====================================================================
  async function pageShiftSubjects(shiftId) {
    const { shift, subjects } = await api('GET', `/api/pvt/shifts/${encodeURIComponent(shiftId)}/subjects`);
    setConn(true);
    setTitle(shift.label);
    const mark = (done, what) => h('span', {}, done ? dot() : null, `${what} — ${done ? 'selesai' : 'belum'}`);
    show(split([back('#/', 'Daftar shift'),
      label(`${shift.label} · ${(SHIFT_STATUS[shift.status] || shift.status).toLowerCase()}`
        + `${shift.scheduled_start_at_utc ? ` · jadwal ${wib(shift.scheduled_start_at_utc, true)}` : ''}`),
      title('Pilih nama Anda')],
    [h('div', { class: 'list-col' }, subjects.length === 0
      ? h('p', { class: 'empty' }, shift.status === 'PLANNED'
        ? 'Belum ada ATC yang terdaftar untuk shift ini. Peneliti perlu menyiapkan shift terlebih dahulu.'
        : 'Tidak ada ATC yang terdaftar pada shift ini.')
      : h('div', { class: 'list' }, ...subjects.map((s) => h('a', { class: 'item', href: `${shiftHash(shift.shift_id)}/peserta/${encodeURIComponent(s.subject_id)}` },
        h('div', {}, h('div', { class: 'nm' }, s.display_name), h('div', { class: 'st' }, mark(s.pre_done, 'PVT awal'), mark(s.post_done, 'PVT akhir'))),
        h('span', { class: 'go', 'aria-hidden': 'true' }, '→')))))]));
  }

  // =====================================================================
  // Halaman 3: pengerjaan PVT (PRE / POST) untuk ATC pada shift
  // =====================================================================
  const PHASE_TEXT = {
    PRE: { title: 'PVT awal (sebelum shift)', button: 'Mulai PVT awal' },
    POST: { title: 'PVT akhir (setelah shift)', button: 'Mulai PVT akhir' }
  };

  async function pageSubject(shiftId, subjectId) {
    const ov = await api('GET', `/api/pvt/shifts/${encodeURIComponent(shiftId)}/subjects/${encodeURIComponent(subjectId)}`);
    setConn(true);
    setTitle(ov.shift.label);
    const phaseCard = (phase) => {
      const info = ov[phase];
      return h('section', { class: `phase${info.available ? '' : ' off'}` },
        h('h2', {}, PHASE_TEXT[phase].title),
        info.reason ? h('p', {}, info.done ? dot() : null, info.reason) : null,
        h('button', { class: `btn ${info.available ? 'btn-primary' : ''}`, type: 'button', disabled: !info.available,
          onclick: () => instructions(ov, phase) }, PHASE_TEXT[phase].button));
    };
    show(split([back(shiftHash(ov.shift.shift_id), 'Daftar ATC'),
      label(`Shift: ${ov.shift.label} — ${(SHIFT_STATUS[ov.shift.status] || '').toLowerCase()}`),
      title(ov.subject.display_name)],
    [h('div', { class: 'phases' }, phaseCard('PRE'), phaseCard('POST'))]));
  }

  function instructions(ov, phase) {
    show(split([label(`${ov.subject.display_name} · Shift: ${ov.shift.label}`), title(PHASE_TEXT[phase].title)], [h('div', { class: 'stack' },
      h('ol', { class: 'steps' },
        h('li', {}, h('b', {}, '01'), `Tes berlangsung ${Math.round(protocol.duration_s / 60 * 10) / 10} menit (PVT-B). Duduk nyaman dan fokus ke layar.`),
        h('li', {}, h('b', {}, '02'), 'Sebuah angka akan muncul di kotak pada waktu acak. Tekan kotak (atau Spasi) SECEPAT mungkin begitu angka muncul.'),
        h('li', {}, h('b', {}, '03'), 'Jangan menekan sebelum angka muncul. Jangan berpindah aplikasi selama tes.')),
      h('div', { class: 'btn-row' },
        // Tombol, bukan tautan: layar instruksi memakai alamat yang sama dengan halaman fase, jadi tautan ke
        // alamat itu tidak memicu apa pun (bug 6/12). Kembali = muat ulang halaman fase.
        h('button', { class: 'btn', type: 'button', onclick: () => void route() }, 'Batal'),
        h('button', { class: 'btn btn-primary', type: 'button', onclick: () => runReal(ov, phase) }, 'Mulai tes')))]));
  }

  // ---------- Layar selama tes (6/12) ----------
  // Layar penuh + orientasi dikunci sesuai posisi saat "Mulai" ditekan, supaya kotak stimulus tidak
  // bergeser bila HP berputar. Tidak didukung (mis. iPhone, desktop): tes tetap berjalan seperti biasa.
  const isPortrait = () => window.matchMedia('(orientation: portrait)').matches;
  let screenInfo = null; // kondisi layar saat tes dimulai, ikut dikirim di device

  async function holdScreen() {
    const portrait = isPortrait();
    let fullscreen = false;
    let locked = false;
    try {
      if (document.documentElement.requestFullscreen && !document.fullscreenElement) {
        await document.documentElement.requestFullscreen({ navigationUI: 'hide' });
      }
      fullscreen = Boolean(document.fullscreenElement);
    } catch { /* ditolak browser: lanjut tanpa layar penuh */ }
    try {
      if (screen.orientation && screen.orientation.lock) {
        await screen.orientation.lock(portrait ? 'portrait' : 'landscape');
        locked = true;
      }
    } catch { /* tidak didukung */ }
    await new Promise((r) => setTimeout(r, 250)); // tata letak selesai menyesuaikan layar penuh
    screenInfo = {
      orientation: portrait ? 'portrait' : 'landscape',
      viewport: `${window.innerWidth}x${window.innerHeight}`,
      fullscreen,
      orientation_locked: locked,
    };
  }

  async function releaseScreen() {
    try { if (screen.orientation && screen.orientation.unlock) screen.orientation.unlock(); } catch { /* abaikan */ }
    try { if (document.fullscreenElement) await document.exitFullscreen(); } catch { /* abaikan */ }
  }

  function deviceInfo() {
    const short = Math.min(screen.width, screen.height);
    return {
      user_agent: navigator.userAgent.slice(0, 300),
      screen: `${screen.width}x${screen.height}`,
      dpr: Math.round((window.devicePixelRatio || 1) * 100) / 100,
      form: short < 600 ? 'hp' : 'tablet',
      touch: (navigator.maxTouchPoints || 0) > 0,
      input: 'pointer/keyboard',
      ...(screenInfo || {}),
    };
  }

  async function runEngine(durationS) {
    document.body.classList.add('running');
    await holdScreen();
    try {
      return await window.PVTEngine.run(main, protocol, durationS);
    } finally {
      document.body.classList.remove('running');
      // Tidak ditunggu: di sebagian HP Android janji exitFullscreen/unlock tidak pernah selesai, sehingga
      // layar hasil (mis. setelah "Batalkan tes") tidak muncul. Hasil ditampilkan dulu, layar dilepas di belakang.
      void releaseScreen();
    }
  }

  async function runReal(ov, phase) {
    running = true;
    const runId = `pvtweb-${randomKey()}`;
    const result = await runEngine(protocol.duration_s);
    running = false;
    const body = {
      pvt_run_id: runId, subject_id: ov.subject.subject_id, shift_id: ov.shift.shift_id, phase,
      status: result.status, test_started_at_utc: result.test_started_at_utc, test_ended_at_utc: result.test_ended_at_utc,
      elapsed_ms: result.elapsed_ms, trials: result.trials,
      device: deviceInfo()
    };
    const backHref = shiftHash(ov.shift.shift_id);
    show(split([label('Mohon tunggu'), title('Menyimpan hasil…')]));
    try {
      const out = await api('POST', '/api/pvt/results', body);
      setConn(true);
      const done = result.status === 'COMPLETED';
      show(split([label(done ? dot() : dot('act'), done ? `Tersimpan · ${wib(out.result.received_at_utc)}` : 'Tes dibatalkan'),
        title(done ? 'Tes selesai, terima kasih.' : 'Tes dibatalkan'),
        done ? null : text('Anda bisa mengulang tes.')],
      [stack(h('a', { class: 'btn btn-primary', href: backHref }, 'Selesai'))]));
    } catch (error) {
      if (error.status === 401) {
        savePending([...pending(), body]);
        forgetDevice('Hasil tes disimpan sementara di perangkat ini karena kode PVT sudah diganti. Masukkan kode terbaru; hasil akan dikirim otomatis.');
        return;
      }
      if (!error.status || error.status >= 500) {
        savePending([...pending(), body]);
        show(split([label(dot('bad'), 'Koneksi terputus'), title('Hasil belum terkirim'),
          text('Hasil disimpan di perangkat ini dan dikirim otomatis saat terhubung kembali.')],
        [stack(h('a', { class: 'btn btn-primary', href: '#/' }, 'Kembali ke daftar shift'))]));
        return;
      }
      show(split([label(dot('bad'), 'Gagal'), title('Hasil tidak dapat disimpan'), text(error.message, 'bad')],
        [stack(h('a', { class: 'btn', href: backHref }, 'Kembali ke daftar ATC'))]));
    }
  }

  // =====================================================================
  // Halaman simulasi (latihan; tidak disimpan)
  // =====================================================================
  function pageSimulation() {
    setTitle('Simulasi');
    show(split([back('#/', 'Kembali'), label('Latihan · hasil tidak disimpan'), title('Simulasi PVT'),
      text('Tekan kotak secepat mungkin saat angka muncul.')],
    [stack(h('button', { class: 'btn btn-primary', type: 'button', onclick: runSimulation }, 'Mulai simulasi'))]));
  }

  async function runSimulation() {
    running = true;
    const result = await runEngine(protocol.simulation_duration_s);
    running = false;
    const s = window.PVTEngine.summarize(result.trials, protocol);
    const fact = (k, v) => h('div', {}, h('dt', {}, k), h('dd', {}, v));
    show(split([label('Hasil simulasi tidak dikirim ke server'), title(result.status === 'COMPLETED' ? 'Simulasi selesai' : 'Simulasi dibatalkan')],
    [h('div', { class: 'stack' }, h('dl', { class: 'facts' },
        fact('Stimulus', String(s.n_trials)),
        fact('Waktu reaksi median', s.median_rt_ms === null ? '—' : `${Math.round(s.median_rt_ms)} ms`),
        fact(`Lambat (≥ ${protocol.lapse_threshold_ms} ms)`, String(s.lapses)),
        fact('Terlalu cepat', String(s.false_starts)),
        fact(`Tidak merespons (${protocol.timeout_ms / 1000} dtk, dihitung lambat)`, String(s.timeouts)),
        fact('Performance score', s.performance_score === null ? '—' : `${s.performance_score}%`)),
      h('div', { class: 'btn-row' },
        h('a', { class: 'btn', href: '#/' }, 'Daftar shift'),
        h('button', { class: 'btn btn-primary', type: 'button', onclick: runSimulation }, 'Ulangi')))]));
  }

  // ---------- Routing ----------
  async function route() {
    if (running) {
      return;
    }
    if (!token) {
      codePage();
      return;
    }
    try {
      if (!protocol) {
        protocol = (await api('GET', '/api/pvt/config')).protocol;
        document.getElementById('test-mode').hidden = !protocol.test_mode;
      }
      const hash = location.hash || '#/';
      const subjectMatch = /^#\/shift\/([^/]+)\/peserta\/([^/]+)$/.exec(hash);
      const shiftMatch = /^#\/shift\/([^/]+)$/.exec(hash);
      if (subjectMatch) {
        await pageSubject(decodeURIComponent(subjectMatch[1]), decodeURIComponent(subjectMatch[2]));
      } else if (shiftMatch) {
        await pageShiftSubjects(decodeURIComponent(shiftMatch[1]));
      } else if (hash === '#/simulasi') {
        pageSimulation();
      } else {
        await pageShifts();
      }
    } catch (error) {
      handleError(error);
    }
  }

  window.addEventListener('hashchange', () => {
    if (running) {
      return;                                  // tombol kembali browser tidak memutus tes yang sedang berjalan
    }
    void route();
  });

  if (!token) {
    codePage();
  } else {
    void route();
  }
})();
