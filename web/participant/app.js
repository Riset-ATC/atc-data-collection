'use strict';

/*
 * Website peserta (HP/tablet). Hanya KSS + SP-7. Tidak ada modul PVT (DEC-21).
 * Status selalu dari server; countdown di sini hanya tampilan. Identitas berasal dari token,
 * tidak ada participant_id yang dikirim dari halaman ini.
 */
(() => {
  const { h, wib, duration, serverOffset, randomKey, slotLabel } = window.Q;
  const I = window.INSTRUMENTS;
  const TOKEN_KEY = 'q.participant.token';
  const POLL_MS = 5000;
  // Getar (23/11): tanpa suara. Hanya untuk kuesioner BERKALA (baseline tidak bergetar): saat jatuh tempo dan tiap
  // pengingat dari server (terlambat-mulai tiap 2 menit, penundaan sekali). Chrome baru mengizinkan getar setelah
  // layar diketuk sekali sejak halaman dibuka; tablet tanpa motor getar diam saja tanpa error.
  const VIBRATE_PATTERN = [400, 200, 400, 200, 400];

  const els = {
    main: document.getElementById('main'),
    banner: document.getElementById('banner'),
    who: document.getElementById('who'),
    conn: document.getElementById('conn'),
    clock: document.getElementById('clock'),
    testMode: document.getElementById('test-mode')
  };

  // Token dari tautan peneliti: #t=... (per orang) atau #s=... (per tablet/stasiun, DEC-25). Keduanya dikirim sebagai
  // Bearer yang sama; server yang membedakan. Hash tidak dikirim ke server; dihapus dari URL setelah dibaca.
  const hashParams = new URLSearchParams(location.hash.slice(1));
  const hashToken = hashParams.get('s') || hashParams.get('t');
  if (hashToken) {
    localStorage.setItem(TOKEN_KEY, hashToken);
    history.replaceState(null, '', location.pathname);
  }
  const token = localStorage.getItem(TOKEN_KEY);

  let status = null;
  let lastParticipantId;      // untuk mendeteksi pergantian orang pada tablet yang sama
  let offset = 0;
  let renderedKey = '';
  let busy = false;
  const ackedReminders = new Set();
  const vibrated = new Set();  // `due:<assessment_id>` / `rem:<reminder_id>` yang sudah memicu getar

  async function api(method, path, body, extraHeaders = {}) {
    const res = await fetch(path, {
      method,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(body ? { 'Content-Type': 'application/json' } : {}),
        ...extraHeaders
      },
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

  async function poll() {
    try {
      status = await api('GET', '/api/participant/me/status');
      offset = serverOffset(status.server_time_utc);
      setConn(true);
      render();
    } catch (error) {
      if (error.status === 401) {
        showFatal('Tautan tidak berlaku atau sudah kedaluwarsa. Minta tautan baru kepada peneliti.');
        return;
      }
      setConn(false);
    } finally {
      setTimeout(poll, POLL_MS);
    }
  }

  function setConn(online) {
    els.conn.textContent = online ? 'Terhubung' : 'Koneksi terputus — mencoba lagi';
    els.conn.className = `badge ${online ? 'badge-ok' : 'badge-bad'}`;
  }

  function showFatal(message) {
    els.main.replaceChildren(h('section', { class: 'card' }, h('h2', {}, 'Tidak dapat masuk'), h('p', {}, message)));
    els.conn.textContent = 'Tidak terhubung';
  }

  /** Tablet yang sama dipakai orang berbeda (DEC-25): buang draf/kunci milik orang sebelumnya dari penyimpanan tab ini. */
  function resetIfPersonChanged(participantId) {
    if (lastParticipantId !== undefined && lastParticipantId !== participantId) {
      for (const key of Object.keys(sessionStorage)) {
        if (key.startsWith('q.draft.') || key.startsWith('q.idem.')) {
          sessionStorage.removeItem(key);
        }
      }
      renderedKey = '';
      ackedReminders.clear();
    }
    lastParticipantId = participantId;
  }

  function renderIdleStation(s) {
    resetIfPersonChanged(null);
    els.who.textContent = `${s.station.label || slotLabel(s.station.slot_code)} · menunggu sesi`;
    els.testMode.hidden = true;
    els.banner.hidden = true;
    const up = s.upcoming_session;
    const key = `idle|${up ? up.label : ''}|${s.station.assigned_subject_id || ''}`;
    if (key === renderedKey) {
      return;
    }
    renderedKey = key;
    els.main.replaceChildren(card('Menunggu sesi berikutnya',
      'Belum ada sesi yang aktif untuk tempat ini. Halaman akan berganti sendiri ketika peneliti memulai sesi.',
      s.station.assigned_subject_id ? h('p', { class: 'muted' }, `Peserta terdaftar di tablet ini: ${s.station.assigned_subject_id}`) : h('p', { class: 'muted' }, 'Belum ada peserta yang didaftarkan ke tablet ini.'),
      up ? h('p', { class: 'muted' }, `Sesi berikutnya sudah disiapkan${up.shift_code ? ` (${up.shift_code}${up.shift_seq ? ` #${up.shift_seq}` : ''})` : ''}.`) : null));
  }

  function render() {
    const s = status;
    if (s.idle) {
      renderIdleStation(s);
      return;
    }
    resetIfPersonChanged(s.participant.session_participant_id);
    els.who.textContent = `${slotLabel(s.participant.slot_code)} · ${s.participant.subject_id} · ${s.session.label}`;
    els.testMode.hidden = !s.session.test_mode;
    renderBanner();
    vibrateIfNew();
    const cur = s.current;
    // Hindari render ulang form saat peserta sedang memilih jawaban.
    const key = [s.session.status, cur && cur.assessment_id, cur && cur.status].join('|');
    if (key === renderedKey && cur && cur.status === 'IN_PROGRESS') {
      return;
    }
    renderedKey = key;
    if (s.session.status === 'DRAFT') {
      els.main.replaceChildren(card('Menunggu sesi dimulai', 'Peneliti belum memulai sesi. Halaman ini akan diperbarui otomatis.'));
    } else if (cur && cur.status === 'IN_PROGRESS') {
      els.main.replaceChildren(renderForm(cur));
    } else if (cur && (cur.status === 'DUE' || cur.status === 'DEFERRED')) {
      els.main.replaceChildren(renderAvailable(cur));
    } else if (s.session.status === 'CLOSED') {
      els.main.replaceChildren(card('Sesi telah selesai', 'Terima kasih. Tidak ada kuesioner lagi pada sesi ini.'));
    } else {
      els.main.replaceChildren(renderIdle());
    }
  }

  function renderBanner() {
    const r = status.reminder;
    const cur = status.current;
    const st = cur && cur.status;
    // Kuesioner berkala yang baru jatuh tempo (28/11): banner langsung tampil bersama getar, tidak
    // menunggu pengingat 2 menit. Baseline tetap tanpa banner; yang ditunda menunggu pengingatnya.
    if (!r && cur && cur.kind === 'PERIODIC' && st === 'DUE') {
      els.banner.hidden = false;
      els.banner.textContent = `${kindLabel(cur)} sudah tersedia sejak ${wib(cur.scheduled_at_utc)}. `
        + 'Isi saat aman, atau pilih "Tunda" bila sedang bertugas.';
      return;
    }
    if (!r || (st !== 'DUE' && st !== 'DEFERRED')) {
      els.banner.hidden = true;
      return;
    }
    els.banner.hidden = false;
    els.banner.textContent = r.kind === 'DEFER'
      ? `Pengingat: kuesioner yang Anda tunda pukul ${wib(status.current.deferred_at_utc)} masih menunggu. `
        + 'Mohon diisi bila sudah aman; tekan "Saya siap mengisi sekarang".'
      : `Pengingat: kuesioner menunggu sejak ${wib(status.current.scheduled_at_utc)}. `
        + 'Isi saat aman, atau pilih "Tunda" bila sedang bertugas.';
    if (!ackedReminders.has(r.reminder_id)) {
      ackedReminders.add(r.reminder_id);
      // Mencatat bahwa banner benar-benar dirender (bukan bukti dibaca).
      api('POST', `/api/participant/reminders/${encodeURIComponent(r.reminder_id)}/ack`, {}).catch(() => ackedReminders.delete(r.reminder_id));
    }
  }

  /** Satu getar per kejadian baru: kuesioner berkala jatuh tempo, atau pengingat baru untuknya. */
  function vibrateIfNew() {
    const cur = status.current;
    if (!cur || cur.kind !== 'PERIODIC' || (cur.status !== 'DUE' && cur.status !== 'DEFERRED')) {
      return;
    }
    const keys = [];
    if (cur.status === 'DUE') {
      keys.push(`due:${cur.assessment_id}`);
    }
    if (status.reminder) {
      keys.push(`rem:${status.reminder.reminder_id}`);
    }
    const fresh = keys.filter((k) => !vibrated.has(k));
    if (fresh.length === 0) {
      return;
    }
    fresh.forEach((k) => vibrated.add(k));
    try {
      if (typeof navigator.vibrate === 'function') {
        navigator.vibrate(VIBRATE_PATTERN);
      }
    } catch {
      // Perangkat/browser tanpa dukungan getar: banner tetap tampil.
    }
  }

  function card(title, text, ...extra) {
    return h('section', { class: 'card' }, h('h2', {}, title), h('p', {}, text), ...extra);
  }

  function kindLabel(a) {
    return a.kind === 'BASELINE' ? 'Kuesioner awal (baseline)' : `Kuesioner berkala #${a.slot_index}`;
  }

  function renderIdle() {
    const next = status.next_due_at_utc;
    const countdown = h('p', { class: 'big', id: 'countdown' }, '—');
    const tickCountdown = () => {
      if (!next) {
        return;
      }
      countdown.textContent = duration(Date.parse(next) - (Date.now() + offset));
    };
    tickCountdown();
    const end = status.session.planned_end_at_utc;
    let text = 'Menunggu jadwal dari server.';
    if (next) {
      text = `Kuesioner berikutnya sekitar ${wib(next)}.`;
    } else if (end && status.participant.schedule_anchor_at_utc) {
      text = `Tidak ada kuesioner berkala lagi. Sesi berakhir pukul ${wib(end)}.`;
    }
    return card('Tidak ada kuesioner saat ini', text,
      next ? countdown : null,
      status.last_submitted_at_utc ? h('p', { class: 'muted' }, `Terakhir tersimpan: ${wib(status.last_submitted_at_utc)}`) : null);
  }

  function renderAvailable(a) {
    const deferred = a.status === 'DEFERRED';
    const startBtn = h('button', { class: 'btn btn-primary', type: 'button', onclick: () => act(() =>
      api('POST', `/api/participant/assessments/${a.assessment_id}/start`, { client_time: new Date().toISOString() })) },
    deferred ? 'Saya siap mengisi sekarang' : 'Mulai Mengisi');
    const deferBtn = deferred ? null : h('button', { class: 'btn', type: 'button', onclick: () => act(() =>
      api('POST', `/api/participant/assessments/${a.assessment_id}/defer`, { reason: 'tugas_operasional' })) },
    'Tunda karena tugas operasional');
    return h('section', { class: 'card' },
      h('h2', {}, kindLabel(a)),
      h('p', {}, deferred
        ? `Ditunda pukul ${wib(a.deferred_at_utc)}. Pengingat lembut akan muncul sekali setelah ${Math.round(status.session.defer_reminder_ms / 60000 * 10) / 10} menit. Tekan tombol di bawah bila sudah aman.`
        : `Tersedia sejak ${wib(a.scheduled_at_utc)}. Tekan "Mulai Mengisi" ketika aman.`),
      h('div', { class: 'actions' }, startBtn, deferBtn));
  }

  function renderForm(a) {
    const answers = loadDraft(a.assessment_id);
    const submit = h('button', { class: 'btn btn-primary', type: 'button', disabled: true }, 'Simpan jawaban');
    const note = h('p', { class: 'muted', role: 'status' }, 'Pilih satu jawaban pada setiap skala.');
    const update = () => {
      submit.disabled = !(answers.kss_score && answers.sp7_score) || busy;
      saveDraft(a.assessment_id, answers);
    };
    const scale = (inst) => h('fieldset', { class: 'scale' },
      h('legend', {}, inst.title),
      h('p', { class: 'question' }, inst.question),
      ...inst.options.map((o) => {
        const btn = h('button', { type: 'button', class: 'opt', 'aria-pressed': answers[inst.key] === o.value ? 'true' : 'false',
          onclick: () => {
            answers[inst.key] = o.value;
            btn.parentElement.querySelectorAll('.opt').forEach((b) => b.setAttribute('aria-pressed', 'false'));
            btn.setAttribute('aria-pressed', 'true');
            update();
          } },
        h('span', { class: 'opt-num' }, String(o.value)),
        h('span', { class: 'opt-text' }, o.id, h('small', {}, o.en)));
        return btn;
      }));
    submit.addEventListener('click', async () => {
      // Kunci idempotency per assessment: retry setelah koneksi putus memakai kunci yang sama.
      const idemKey = sessionStorage.getItem(`q.idem.${a.assessment_id}`) || randomKey();
      sessionStorage.setItem(`q.idem.${a.assessment_id}`, idemKey);
      busy = true;
      update();
      note.textContent = 'Menyimpan…';
      try {
        const res = await api('POST', `/api/participant/assessments/${a.assessment_id}/submit`,
          { kss_score: answers.kss_score, sp7_score: answers.sp7_score, client_time: new Date().toISOString() },
          { 'Idempotency-Key': idemKey });
        sessionStorage.removeItem(`q.draft.${a.assessment_id}`);
        renderedKey = '';
        els.main.replaceChildren(card('Jawaban tersimpan',
          `Server menyimpan jawaban pukul ${wib(res.assessment.submitted_at_utc)}.`
          + (res.assessment.submitted_after_session_end ? ' (Disimpan setelah sesi berakhir.)' : '')));
        setTimeout(() => {
          renderedKey = '';
          void refreshNow();
        }, 4000);
      } catch (error) {
        note.textContent = error.status ? `Gagal: ${error.message}` : 'Koneksi terputus. Jawaban belum tersimpan — tekan Simpan lagi.';
      } finally {
        busy = false;
        update();
      }
    });
    const grace = status.session.status === 'CLOSED' && status.session.grace_until_utc
      ? h('p', { class: 'warn' }, `Sesi telah berakhir. Jawaban masih dapat disimpan hingga ${wib(status.session.grace_until_utc)}.`)
      : null;
    const translation = h('p', { class: 'muted small' }, `Label instrumen: ${I.translationStatus}.`);
    update();
    return h('section', { class: 'card' }, h('h2', {}, kindLabel(a)), grace, scale(I.kss), scale(I.sp7),
      h('div', { class: 'actions sticky' }, submit), note, translation);
  }

  function loadDraft(id) {
    try {
      return JSON.parse(sessionStorage.getItem(`q.draft.${id}`)) || {};
    } catch {
      return {};
    }
  }

  function saveDraft(id, answers) {
    sessionStorage.setItem(`q.draft.${id}`, JSON.stringify(answers));
  }

  async function act(fn) {
    if (busy) {
      return;
    }
    busy = true;
    try {
      await fn();
      renderedKey = '';
      await refreshNow();
    } catch (error) {
      els.banner.hidden = false;
      els.banner.textContent = error.status ? `Gagal: ${error.message}` : 'Koneksi terputus, coba lagi.';
    } finally {
      busy = false;
    }
  }

  async function refreshNow() {
    try {
      status = await api('GET', '/api/participant/me/status');
      offset = serverOffset(status.server_time_utc);
      setConn(true);
      render();
    } catch {
      setConn(false);
    }
  }

  setInterval(() => {
    els.clock.textContent = wib(new Date(Date.now() + offset).toISOString());
    const cd = document.getElementById('countdown');
    if (cd && status && status.next_due_at_utc) {
      cd.textContent = duration(Date.parse(status.next_due_at_utc) - (Date.now() + offset));
    }
  }, 1000);

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && token) {
      void refreshNow();
    }
  });

  if (!token) {
    showFatal('Buka halaman ini melalui tautan peserta yang diberikan peneliti.');
  } else {
    void poll();
  }
})();
