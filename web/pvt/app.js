'use strict';

/*
 * Halaman PVT dengan routing hash:
 *   #/                                daftar shift
 *   #/shift/<shift_id>                daftar ATC pada shift
 *   #/shift/<shift_id>/peserta/<id>   PVT sebelum / sesudah shift
 *   #/simulasi                        latihan, hasil tidak disimpan
 * Perangkat masuk dengan kode PVT dari dashboard dan menyimpan tokennya di localStorage.
 * Hasil yang gagal terkirim disimpan di perangkat dan dikirim ulang (idempoten per pvt_run_id).
 */
(() => {
  const { h, randomKey } = window.Q;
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
  const title = (t) => h('h1', { class: 'title' }, t);
  const text = (t, cls = '') => h('p', { class: `text ${cls}`.trim() }, t);
  const SVG = 'http://www.w3.org/2000/svg';
  const chevron = (dir) => {
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('class', 'chev');
    const path = document.createElementNS(SVG, 'path');
    path.setAttribute('d', dir === 'left' ? 'M15 18l-6-6 6-6' : 'M9 18l6-6-6-6');
    svg.appendChild(path);
    return svg;
  };
  const back = (href, t) => h('a', { class: 'back', href }, chevron('left'), t);
  // Pudar di bawah daftar selama masih ada isi yang bisa digulir
  const markMore = (list) => list.classList.toggle('more', list.scrollTop + list.clientHeight < list.scrollHeight - 2);
  const show = (...children) => {
    main.replaceChildren(...children.filter((c) => c !== null && c !== undefined && c !== ''));
    for (const list of main.querySelectorAll('.list')) {
      list.addEventListener('scroll', () => markMore(list), { passive: true });
      requestAnimationFrame(() => markMore(list));
    }
  };
  // Kolom kanan boleh kosong, mis. layar "Menyimpan hasil…"
  const keep = (list = []) => list.filter((c) => c !== null && c !== undefined && c !== '');
  /** Kiri = judul dan teks, kanan = aksi atau daftar. */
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
    show(split([title('Masukkan kode PVT'),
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
    show(split([title('Halaman tidak dapat dimuat'), text(error.message)],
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
        // Dicoba lagi bila jaringan bermasalah atau akses berakhir (401); 4xx lain tidak akan berhasil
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
  const shiftHash = (id) => `#/shift/${encodeURIComponent(id)}`;

  const SHIFT_STATUS = { PLANNED: 'Belum dimulai', ACTIVE: 'Sedang berjalan', CLOSED: 'Sudah selesai' };
  const SHIFT_DOT = { PLANNED: 'act', ACTIVE: '', CLOSED: 'off' };

  async function pageShifts() {
    const [{ shifts }, left] = await Promise.all([api('GET', '/api/pvt/shifts'), flushPending()]);
    setConn(true);
    setTitle('Psychomotor Vigilance Test');
    show(split([title('Pilih shift'),
      left > 0 ? text(`${left} hasil tes belum terkirim; dicoba lagi otomatis.`, 'bad') : null,
      h('p', { class: 'text' }, h('a', { class: 'btn', href: '#/simulasi' }, `Latihan ${protocol.simulation_duration_s} detik`))],
    [h('div', { class: 'list-col' }, shifts.length === 0
      ? h('p', { class: 'empty' }, 'Belum ada shift yang terdaftar.')
      : h('div', { class: 'list' }, ...shifts.map((s) => h('a', { class: 'item', href: shiftHash(s.shift_id) },
        h('div', {}, h('div', { class: 'nm' }, s.label),
          h('div', { class: 'st' }, dot(SHIFT_DOT[s.status] || ''), SHIFT_STATUS[s.status] || s.status)),
        chevron('right')))))]));
  }

  // =====================================================================
  // Halaman 2: ATC terdaftar pada shift
  // =====================================================================
  async function pageShiftSubjects(shiftId) {
    const { shift, subjects } = await api('GET', `/api/pvt/shifts/${encodeURIComponent(shiftId)}/subjects`);
    setConn(true);
    setTitle(shift.label);
    show(back('#/', 'Daftar shift'), split([title('Pilih Partisipan')],
    [h('div', { class: 'list-col' }, subjects.length === 0
      ? h('p', { class: 'empty' }, shift.status === 'PLANNED'
        ? 'Belum ada ATC yang terdaftar untuk shift ini. Peneliti perlu menyiapkan shift terlebih dahulu.'
        : 'Tidak ada ATC yang terdaftar pada shift ini.')
      : h('div', { class: 'list' }, ...subjects.map((s) => h('a', { class: 'item', href: `${shiftHash(shift.shift_id)}/peserta/${encodeURIComponent(s.subject_id)}` },
        h('div', { class: 'nm' }, s.display_name), chevron('right')))))]));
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
    show(back(shiftHash(ov.shift.shift_id), 'Daftar ATC'), split([
      title(ov.subject.display_name)],
    [h('div', { class: 'phases' }, phaseCard('PRE'), phaseCard('POST'))]));
  }

  function instructions(ov, phase) {
    show(split([title(PHASE_TEXT[phase].title)], [h('div', { class: 'stack' },
      h('ol', { class: 'steps' },
        h('li', {}, h('b', {}, '01'), `Tes berlangsung ${Math.round(protocol.duration_s / 60 * 10) / 10} menit (PVT-B). Duduk nyaman dan fokus ke layar.`),
        h('li', {}, h('b', {}, '02'), 'Sebuah angka akan muncul di kotak pada waktu acak. Tekan kotak (atau Spasi) SECEPAT mungkin begitu angka muncul.'),
        h('li', {}, h('b', {}, '03'), 'Jangan menekan sebelum angka muncul. Jangan berpindah aplikasi selama tes.')),
      h('div', { class: 'btn-row' },
        // Tombol, bukan tautan: alamat layar instruksi sama dengan halaman fase
        h('button', { class: 'btn', type: 'button', onclick: () => void route() }, 'Batal'),
        h('button', { class: 'btn btn-primary', type: 'button', onclick: () => runReal(ov, phase) }, 'Mulai tes')))]));
  }

  // ---------- Layar selama tes ----------
  // Layar penuh dan orientasi dikunci agar kotak stimulus tidak bergeser bila HP berputar.
  // Bila tidak didukung (mis. iPhone, desktop), tes tetap berjalan.
  const isPortrait = () => window.matchMedia('(orientation: portrait)').matches;
  let screenInfo = null; // kondisi layar saat tes dimulai, ikut dikirim di device

  // API layar penuh/orientasi bisa tidak pernah selesai di sebagian Android, jadi setiap langkah dibatasi waktunya
  const within = (promise, ms) => Promise.race([Promise.resolve(promise), new Promise((r) => setTimeout(r, ms))]);

  async function holdScreen() {
    const portrait = isPortrait();
    let fullscreen = false;
    let locked = false;
    try {
      if (document.documentElement.requestFullscreen && !document.fullscreenElement) {
        await within(document.documentElement.requestFullscreen({ navigationUI: 'hide' }), 1000);
      }
      fullscreen = Boolean(document.fullscreenElement);
    } catch { /* ditolak browser: lanjut tanpa layar penuh */ }
    try {
      if (screen.orientation && screen.orientation.lock) {
        locked = await within(screen.orientation.lock(portrait ? 'portrait' : 'landscape').then(() => true), 1000) === true;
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
    try { if (document.fullscreenElement) await within(document.exitFullscreen(), 1000); } catch { /* abaikan */ }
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
      // Tidak ditunggu agar layar hasil tidak tertahan
      void releaseScreen();
    }
  }

  async function runReal(ov, phase) {
    // Ketuk ganda sebelum layar tes tampil tidak boleh menjalankan tes kedua
    if (running) {
      return;
    }
    running = true;
    const runId = `pvtweb-${randomKey()}`;
    const test = await runEngine(protocol.duration_s);
    running = false;
    const body = {
      pvt_run_id: runId, subject_id: ov.subject.subject_id, shift_id: ov.shift.shift_id, phase,
      status: test.status, test_started_at_utc: test.test_started_at_utc, test_ended_at_utc: test.test_ended_at_utc,
      elapsed_ms: test.elapsed_ms, trials: test.trials,
      device: deviceInfo()
    };
    const backHref = shiftHash(ov.shift.shift_id);
    show(split([title('Menyimpan hasil…')]));
    try {
      await api('POST', '/api/pvt/results', body);
      setConn(true);
      const done = test.status === 'COMPLETED';
      show(split([title(done ? 'Tes selesai, terima kasih.' : 'Tes dibatalkan'),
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
        show(split([title('Hasil belum terkirim'),
          text('Hasil disimpan di perangkat ini dan dikirim otomatis saat terhubung kembali.')],
        [stack(h('a', { class: 'btn btn-primary', href: '#/' }, 'Kembali ke daftar shift'))]));
        return;
      }
      show(split([title('Hasil tidak dapat disimpan'), text(error.message, 'bad')],
        [stack(h('a', { class: 'btn', href: backHref }, 'Kembali ke daftar ATC'))]));
    }
  }

  // =====================================================================
  // Halaman simulasi (latihan; tidak disimpan)
  // =====================================================================
  function pageSimulation() {
    setTitle('Simulasi');
    show(back('#/', 'Kembali'), split([title('Simulasi PVT'),
      text('Tekan kotak secepat mungkin saat angka muncul.')],
    [stack(h('button', { class: 'btn btn-primary', type: 'button', onclick: runSimulation }, 'Mulai simulasi'))]));
  }

  async function runSimulation() {
    if (running) {
      return;
    }
    running = true;
    const test = await runEngine(protocol.simulation_duration_s);
    running = false;
    const summary = window.PVTEngine.summarize(test.trials, protocol);
    const fact = (k, v) => h('div', {}, h('dt', {}, k), h('dd', {}, v));
    show(split([title(test.status === 'COMPLETED' ? 'Simulasi selesai' : 'Simulasi dibatalkan')],
    [h('div', { class: 'stack' }, h('dl', { class: 'facts' },
        fact('Stimulus', String(summary.n_trials)),
        fact('Waktu reaksi median', summary.median_rt_ms === null ? '—' : `${Math.round(summary.median_rt_ms)} ms`),
        fact(`Lambat (≥ ${protocol.lapse_threshold_ms} ms)`, String(summary.lapses)),
        fact('Terlalu cepat', String(summary.false_starts)),
        fact(`Tidak merespons (${protocol.timeout_ms / 1000} dtk, dihitung lambat)`, String(summary.timeouts)),
        fact('Performance score', summary.performance_score === null ? '—' : `${summary.performance_score}%`)),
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
