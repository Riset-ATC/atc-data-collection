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
 */
(() => {
  const { h, wib, randomKey } = window.Q;
  const TOKEN_KEY = 'q.pvt.device';
  const PENDING_KEY = 'q.pvt.pending';
  const main = document.getElementById('main');
  const conn = document.getElementById('conn');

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
    conn.textContent = ok ? 'Terhubung' : 'Koneksi terputus';
    conn.className = `badge ${ok ? 'badge-ok' : 'badge-bad'}`;
  }

  function card(title, ...children) {
    return h('section', { class: 'card' }, h('h2', {}, title), ...children);
  }

  // ---------- Masuk dengan kode PVT ----------
  function codePage(message) {
    running = false;
    protocol = null;
    const input = h('input', { class: 'code-input', inputmode: 'text', autocomplete: 'off', autocapitalize: 'characters', spellcheck: 'false',
      maxlength: '12', placeholder: 'KODE', 'aria-label': 'Kode PVT' });
    const error = h('p', { class: 'warn', role: 'alert' }, message || '');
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
    main.replaceChildren(card('Masukkan kode PVT',
      h('p', { class: 'muted' }, 'Kode 6 karakter ada di dashboard peneliti (halaman Tablet → Akses PVT). Cukup sekali per perangkat; '
        + 'perangkat ini akan diminta kode lagi bila peneliti menggantinya.'),
      h('form', { class: 'row', onsubmit: submit }, input, h('button', { class: 'btn btn-primary btn-big', type: 'submit' }, 'Masuk')),
      error));
    conn.textContent = 'Belum masuk';
    conn.className = 'badge';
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
    main.replaceChildren(card('Terjadi kesalahan', h('p', {}, error.message),
      h('button', { class: 'btn', type: 'button', onclick: () => route() }, 'Coba lagi')));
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
    main.replaceChildren(
      card('Pilih shift',
        h('p', { class: 'muted' }, 'PVT sebelum shift dikerjakan selama shift belum dimulai; PVT sesudah shift dikerjakan setelah shift diakhiri.'),
        shifts.length === 0
          ? h('p', { class: 'empty' }, 'Belum ada shift yang terdaftar.')
          : h('div', { class: 'subject-grid' }, ...shifts.map((s) => h('a', { class: `subject-btn shift-btn st-${s.status}`, href: shiftHash(s.shift_id) },
            h('span', { class: 'subject-name' }, s.label),
            h('span', { class: 'shift-meta' }, SHIFT_STATUS[s.status] || s.status),
            s.scheduled_start_at_utc ? h('span', { class: 'shift-meta' }, `Jadwal ${wib(s.scheduled_start_at_utc, true)}`) : null)))),
      card('Simulasi PVT',
        h('p', { class: 'muted' }, `Latihan ${protocol.simulation_duration_s} detik untuk mengenal tes. Hasil latihan tidak disimpan.`),
        h('a', { class: 'btn btn-primary', href: '#/simulasi' }, 'Mulai simulasi')),
      left > 0 ? h('p', { class: 'warn' }, `${left} hasil tes belum terkirim ke server dan akan dicoba lagi otomatis.`) : '');
  }

  // =====================================================================
  // Halaman 2: ATC terdaftar pada shift
  // =====================================================================
  async function pageShiftSubjects(shiftId) {
    const { shift, subjects } = await api('GET', `/api/pvt/shifts/${encodeURIComponent(shiftId)}/subjects`);
    setConn(true);
    const mark = (done) => (done ? '✓' : '—');
    main.replaceChildren(
      h('div', { class: 'page-head' },
        h('div', {}, h('h2', {}, shift.label), h('p', { class: 'muted' }, `${SHIFT_STATUS[shift.status] || shift.status}`
          + `${shift.scheduled_start_at_utc ? ` · jadwal ${wib(shift.scheduled_start_at_utc, true)}` : ''}`)),
        h('a', { class: 'btn', href: '#/' }, '← Daftar shift')),
      card('Pilih nama Anda',
        subjects.length === 0
          ? h('p', { class: 'empty' }, shift.status === 'PLANNED'
            ? 'Belum ada ATC yang terdaftar untuk shift ini. Peneliti perlu menaruh peserta di tablet terlebih dahulu.'
            : 'Tidak ada ATC yang terdaftar pada shift ini.')
          : h('div', { class: 'subject-grid' }, ...subjects.map((s) => h('a', { class: 'subject-btn', href: `${shiftHash(shift.shift_id)}/peserta/${encodeURIComponent(s.subject_id)}` },
            h('span', { class: 'subject-name' }, s.display_name),
            h('span', { class: 'shift-meta' }, `Sebelum ${mark(s.pre_done)} · Sesudah ${mark(s.post_done)}`))))));
  }

  // =====================================================================
  // Halaman 3: pengerjaan PVT (PRE / POST) untuk ATC pada shift
  // =====================================================================
  const PHASE_TEXT = {
    PRE: { title: 'PVT sebelum shift dimulai', button: 'Mulai PVT sebelum shift' },
    POST: { title: 'PVT sesudah shift selesai', button: 'Mulai PVT sesudah shift' }
  };

  async function pageSubject(shiftId, subjectId) {
    const ov = await api('GET', `/api/pvt/shifts/${encodeURIComponent(shiftId)}/subjects/${encodeURIComponent(subjectId)}`);
    setConn(true);
    const phaseCard = (phase) => {
      const info = ov[phase];
      return h('section', { class: `card phase-card ${info.available ? '' : 'phase-off'}` },
        h('h2', {}, PHASE_TEXT[phase].title),
        info.reason ? h('p', { class: info.done ? 'ok' : 'muted' }, info.reason) : null,
        h('button', { class: 'btn btn-primary btn-big', type: 'button', disabled: !info.available,
          onclick: () => instructions(ov, phase) }, PHASE_TEXT[phase].button));
    };
    main.replaceChildren(
      h('div', { class: 'page-head' },
        h('div', {}, h('h2', {}, ov.subject.display_name), h('p', { class: 'muted' }, `Shift: ${ov.shift.label} — ${(SHIFT_STATUS[ov.shift.status] || '').toLowerCase()}`)),
        h('a', { class: 'btn', href: shiftHash(ov.shift.shift_id) }, '← Daftar ATC')),
      h('div', { class: 'cols' }, phaseCard('PRE'), phaseCard('POST')));
  }

  function instructions(ov, phase) {
    main.replaceChildren(card(`${PHASE_TEXT[phase].title} — ${ov.subject.display_name}`,
      h('ol', { class: 'steps' },
        h('li', {}, `Tes berlangsung ${Math.round(protocol.duration_s / 60 * 10) / 10} menit (PVT-B). Duduk nyaman dan fokus ke layar.`),
        h('li', {}, 'Sebuah angka akan muncul di kotak pada waktu acak. Tekan kotak (atau Spasi) SECEPAT mungkin begitu angka muncul.'),
        h('li', {}, 'Jangan menekan sebelum angka muncul. Jangan berpindah aplikasi selama tes.')),
      h('p', { class: 'muted' }, `Shift: ${ov.shift.label}`),
      h('div', { class: 'row' },
        h('button', { class: 'btn btn-primary btn-big', type: 'button', onclick: () => runReal(ov, phase) }, 'Mulai tes'),
        h('a', { class: 'btn', href: `${shiftHash(ov.shift.shift_id)}/peserta/${encodeURIComponent(ov.subject.subject_id)}` }, 'Batal'))));
  }

  async function runReal(ov, phase) {
    running = true;
    const runId = `pvtweb-${randomKey()}`;
    const result = await window.PVTEngine.run(main, protocol, protocol.duration_s);
    running = false;
    const body = {
      pvt_run_id: runId, subject_id: ov.subject.subject_id, shift_id: ov.shift.shift_id, phase,
      status: result.status, test_started_at_utc: result.test_started_at_utc, test_ended_at_utc: result.test_ended_at_utc,
      elapsed_ms: result.elapsed_ms, trials: result.trials,
      device: { user_agent: navigator.userAgent.slice(0, 300), screen: `${screen.width}x${screen.height}`, input: 'pointer/keyboard' }
    };
    const back = shiftHash(ov.shift.shift_id);
    main.replaceChildren(card('Menyimpan hasil…', h('p', { class: 'muted' }, 'Mohon tunggu.')));
    try {
      const out = await api('POST', '/api/pvt/results', body);
      setConn(true);
      main.replaceChildren(card(result.status === 'COMPLETED' ? 'Tes selesai dan tersimpan' : 'Tes dibatalkan',
        h('p', {}, result.status === 'COMPLETED'
          ? `Terima kasih, ${ov.subject.display_name}. Hasil ${phase === 'PRE' ? 'sebelum' : 'sesudah'} shift tersimpan pukul ${wib(out.result.received_at_utc)}.`
          : 'Percobaan yang dibatalkan tetap dicatat. Anda bisa mengulang tes dari halaman sebelumnya.'),
        h('a', { class: 'btn btn-primary', href: back }, 'Selesai')));
    } catch (error) {
      if (error.status === 401) {
        savePending([...pending(), body]);
        forgetDevice('Hasil tes disimpan sementara di perangkat ini karena kode PVT sudah diganti. Masukkan kode terbaru; hasil akan dikirim otomatis.');
        return;
      }
      if (!error.status || error.status >= 500) {
        savePending([...pending(), body]);
        main.replaceChildren(card('Hasil belum terkirim',
          h('p', {}, 'Koneksi ke server terputus. Hasil disimpan sementara di perangkat ini dan akan dikirim otomatis saat terhubung kembali.'),
          h('a', { class: 'btn btn-primary', href: '#/' }, 'Kembali ke daftar shift')));
        return;
      }
      main.replaceChildren(card('Hasil tidak dapat disimpan', h('p', {}, error.message), h('a', { class: 'btn', href: back }, 'Kembali ke daftar ATC')));
    }
  }

  // =====================================================================
  // Halaman simulasi (latihan; tidak disimpan)
  // =====================================================================
  function pageSimulation() {
    main.replaceChildren(card('Simulasi PVT',
      h('p', {}, `Latihan ${protocol.simulation_duration_s} detik. Tekan kotak secepat mungkin saat angka muncul. Hasil latihan tidak disimpan.`),
      h('div', { class: 'row' },
        h('button', { class: 'btn btn-primary btn-big', type: 'button', onclick: runSimulation }, 'Mulai simulasi'),
        h('a', { class: 'btn', href: '#/' }, '← Kembali'))));
  }

  async function runSimulation() {
    running = true;
    const result = await window.PVTEngine.run(main, protocol, protocol.simulation_duration_s);
    running = false;
    const s = window.PVTEngine.summarize(result.trials, protocol);
    main.replaceChildren(card(result.status === 'COMPLETED' ? 'Simulasi selesai' : 'Simulasi dibatalkan',
      h('ul', { class: 'facts' },
        h('li', {}, `Stimulus: ${s.n_trials}`),
        h('li', {}, `Waktu reaksi median: ${s.median_rt_ms === null ? '—' : `${Math.round(s.median_rt_ms)} ms`}`),
        h('li', {}, `Lambat (≥ ${protocol.lapse_threshold_ms} ms): ${s.lapses}`),
        h('li', {}, `Terlalu cepat: ${s.false_starts}`),
        h('li', {}, `Tidak merespons (${protocol.timeout_ms / 1000} dtk, dihitung lambat): ${s.timeouts}`),
        h('li', {}, `Performance score: ${s.performance_score === null ? '—' : `${s.performance_score}%`}`)),
      h('p', { class: 'muted' }, 'Hasil simulasi tidak dikirim ke server.'),
      h('div', { class: 'row' },
        h('button', { class: 'btn btn-primary', type: 'button', onclick: runSimulation }, 'Ulangi'),
        h('a', { class: 'btn', href: '#/' }, 'Kembali ke daftar shift'))));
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
