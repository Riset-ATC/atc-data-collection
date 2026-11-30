'use strict';

/*
 * Website peserta (tablet). Kuesioner SP-7 (KSS diarsipkan 30/11; tampil lagi bila server mengirim
 * session.kss_enabled = true, yaitu ATC_QUESTIONNAIRE_KSS=true). Tidak ada modul PVT (DEC-21).
 * Status selalu dari server; countdown & penggaris di sini hanya tampilan. Identitas berasal dari token,
 * tidak ada participant_id yang dikirim dari halaman ini.
 *
 * Redesign 30/11 ("Instrumen waktu", docs/ux-redesign/riset-dan-arah.md): hanya tampilan & alur layar yang berubah.
 * API, polling, draf, idempotency, pengingat, getar, dan teks instrumen tetap sama. Kuesioner dipecah 2 langkah
 * (KSS lalu SP-7) tetapi kedua jawaban tetap dikirim bersama dalam SATU submit seperti sebelumnya.
 * CSP halaman ini melarang atribut style inline: posisi penggaris diatur lewat element.style (CSSOM).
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
    deskLabel: document.getElementById('desk-label'),
    deskNo: document.getElementById('desk-no'),
    who: document.getElementById('who'),
    conn: document.getElementById('conn'),
    connText: document.getElementById('conn-text'),
    clock: document.getElementById('clock'),
    testMode: document.getElementById('test-mode')
  };

  // Jam tampilan HH.MM (WIB). Data tetap UTC dari server.
  const hmFmt = new Intl.DateTimeFormat('id-ID', { timeZone: 'Asia/Jakarta', hour: '2-digit', minute: '2-digit', hour12: false });
  const hm = (iso) => (iso ? hmFmt.format(new Date(iso)) : '—');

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
    els.connText.textContent = online ? 'Terhubung' : 'Tidak terhubung — mencoba lagi';
    els.conn.className = `conn${online ? '' : ' off'}`;
  }

  // ---------- Komponen tampilan ----------
  const dot = (kind = '') => h('span', { class: `dot ${kind}`.trim(), 'aria-hidden': 'true' });
  const label = (...children) => h('p', { class: 'label' }, ...children);
  const title = (text) => h('h1', { class: 'title' }, text);
  const text = (t) => h('p', { class: 'text' }, t);
  const grow = () => h('div', { class: 'grow' });
  const actions = (...buttons) => h('div', { class: `actions${buttons.filter(Boolean).length === 2 && buttons[0] && buttons[0].classList.contains('btn-soft') ? ' two' : ''}` }, ...buttons);
  const button = (cls, textContent, onclick, attrs = {}) => h('button', { class: `btn ${cls}`.trim(), type: 'button', onclick, ...attrs }, textContent);
  const screen = (...children) => els.main.replaceChildren(...children.filter(Boolean));

  function setBezel(deskName, who) {
    const m = /(\d+)\s*$/.exec(deskName || '');
    els.deskLabel.textContent = m ? deskName.slice(0, m.index).trim() || 'Meja' : (deskName || 'Tablet');
    els.deskNo.textContent = m ? m[1].padStart(2, '0') : '';
    els.who.replaceChildren(...who);
  }

  function showFatal(message) {
    setBezel('Tablet', ['Tidak dapat masuk']);
    screen(label(dot('bad'), 'Tautan tidak berlaku'), title('Tidak dapat masuk'), text(message), grow());
    els.connText.textContent = 'Tidak terhubung';
    els.conn.className = 'conn off';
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
    setBezel(s.station.label || slotLabel(s.station.slot_code), ['Menunggu sesi']);
    els.testMode.hidden = true;
    els.banner.hidden = true;
    const up = s.upcoming_session;
    const key = `idle|${up ? up.label : ''}|${s.station.assigned_subject_id || ''}`;
    if (key === renderedKey) {
      return;
    }
    renderedKey = key;
    screen(
      label('Belum ada sesi aktif'),
      title('Menunggu sesi dimulai'),
      text('Halaman ini berganti sendiri saat peneliti memulai sesi. Tidak ada yang perlu Anda lakukan.'),
      h('dl', { class: 'kv' },
        h('div', {}, h('dt', {}, 'Peserta di tablet ini'), h('dd', {}, s.station.assigned_subject_id || 'Belum didaftarkan')),
        h('div', {}, h('dt', {}, 'Sesi berikutnya'), h('dd', {}, up ? `Sudah disiapkan${up.shift_code ? ` · ${up.shift_code}${up.shift_seq ? ` #${up.shift_seq}` : ''}` : ''}` : '—'))),
      grow());
  }

  function render() {
    const s = status;
    if (s.idle) {
      renderIdleStation(s);
      return;
    }
    resetIfPersonChanged(s.participant.session_participant_id);
    setBezel(slotLabel(s.participant.slot_code), [s.session.label, h('span', {}, ` · ${s.participant.subject_id}`)]);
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
      screen(label('Sesi disiapkan'), title('Menunggu sesi dimulai'), text('Peneliti belum memulai sesi. Halaman ini diperbarui otomatis.'), grow());
    } else if (cur && cur.status === 'IN_PROGRESS') {
      screen(...renderForm(cur));
    } else if (cur && (cur.status === 'DUE' || cur.status === 'DEFERRED')) {
      screen(...renderAvailable(cur));
    } else if (s.session.status === 'CLOSED') {
      screen(label(`${s.session.label} berakhir${s.session.ended_at_utc ? ` · ${hm(s.session.ended_at_utc)}` : ''}`),
        title('Tidak ada kuesioner lagi di sesi ini'),
        text('Terima kasih. Bila Anda pindah meja, tablet meja baru menampilkan kuesioner awal untuk Anda.'), grow());
    } else {
      screen(...renderIdle());
    }
  }

  function showBanner(kind, strong, rest, time) {
    els.banner.hidden = false;
    els.banner.className = `flag${kind === 'bad' ? ' bad' : ''}`;
    els.banner.replaceChildren(h('b', {}, strong), h('span', {}, rest), time ? h('span', { class: 't' }, time) : null);
  }

  function renderBanner() {
    const r = status.reminder;
    const cur = status.current;
    const st = cur && cur.status;
    // Kuesioner berkala yang baru jatuh tempo (28/11): banner langsung tampil bersama getar, tidak
    // menunggu pengingat 2 menit. Baseline tetap tanpa banner; yang ditunda menunggu pengingatnya.
    if (!r && cur && cur.kind === 'PERIODIC' && st === 'DUE') {
      showBanner('', `${kindLabel(cur)} sudah tersedia`, 'Isi saat aman, atau pilih "Tunda" bila sedang bertugas.', hm(cur.scheduled_at_utc));
      return;
    }
    if (!r || (st !== 'DUE' && st !== 'DEFERRED')) {
      els.banner.hidden = true;
      return;
    }
    if (r.kind === 'DEFER') {
      showBanner('', 'Pengingat: kuesioner yang Anda tunda masih menunggu',
        `Ditunda pukul ${wib(status.current.deferred_at_utc)}. Mohon diisi bila sudah aman; tekan "Saya siap mengisi sekarang".`, hm(r.reminder_due_at_utc));
    } else {
      showBanner('', `Pengingat: ${kindLabel(cur).toLowerCase()} menunggu`,
        `Menunggu sejak ${wib(status.current.scheduled_at_utc)}. Isi saat aman, atau pilih "Tunda" bila sedang bertugas.`, hm(r.reminder_due_at_utc));
    }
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

  function kindLabel(a) {
    return a.kind === 'BASELINE' ? 'Kuesioner awal (baseline)' : `Kuesioner berkala #${a.slot_index}`;
  }

  // ---------- Menunggu: penggaris 15 menit ----------
  let ruler = null; // { big, fill, now } diperbarui tiap detik

  function renderIdle() {
    const next = status.next_due_at_utc;
    const end = status.session.planned_end_at_utc;
    let heading = 'Menunggu jadwal dari server';
    if (next) {
      heading = 'Silakan kembali bertugas';
    } else if (end && status.participant.schedule_anchor_at_utc) {
      heading = 'Tidak ada kuesioner berkala lagi';
    }
    ruler = null;
    const parts = [label('Tidak ada kuesioner saat ini'), title(heading)];
    if (next) {
      const big = h('div', { class: 'big', id: 'countdown' }, '—');
      const fill = h('div', { class: 'fill' });
      const now = h('div', { class: 'now' });
      ruler = { big, fill, now };
      parts.push(h('div', { class: 'ruler', role: 'timer', 'aria-label': `Kuesioner berikutnya pukul ${hm(next)}` },
        h('div', { class: 'ruler-head' }, big, h('div', { class: 'ruler-next' }, 'Kuesioner berikutnya', h('b', {}, hm(next)))),
        h('div', { class: 'scale', 'aria-hidden': 'true' }, h('div', { class: 'ticks' }), fill, now,
          h('div', { class: 'nums' }, h('span', {}, '0'), h('span', {}, '5'), h('span', {}, '10'), h('span', {}, '15 mnt')))));
      tickRuler();
    } else if (end && status.participant.schedule_anchor_at_utc) {
      parts.push(text(`Sesi direncanakan berakhir pukul ${hm(end)}.`));
    }
    const rows = [];
    if (status.last_submitted_at_utc) {
      rows.push(h('div', { class: 'log-row' }, h('span', { class: 't' }, hm(status.last_submitted_at_utc)), h('span', {}, 'Jawaban terakhir'),
        h('span', { class: 's' }, dot(), 'Tersimpan')));
    }
    if (next) {
      rows.push(h('div', { class: 'log-row next' }, h('span', { class: 't' }, hm(next)), h('span', {}, 'Kuesioner berikutnya'),
        h('span', { class: 's' }, dot('act'), 'Berikutnya')));
    }
    if (end) {
      rows.push(h('div', { class: 'log-row' }, h('span', { class: 't' }, hm(end)), h('span', {}, 'Rencana akhir sesi'), h('span', { class: 's' }, '')));
    }
    if (rows.length) {
      parts.push(h('div', { class: 'log' }, ...rows));
    }
    parts.push(grow());
    return parts;
  }

  function tickRuler() {
    if (!ruler || !status || !status.next_due_at_utc) {
      return;
    }
    const left = Date.parse(status.next_due_at_utc) - (Date.now() + offset);
    const period = status.session.period_ms || 15 * 60 * 1000;
    ruler.big.textContent = duration(Math.max(0, left));
    const pct = Math.min(100, Math.max(0, 100 * (1 - left / period)));
    ruler.fill.style.width = `${pct}%`;
    ruler.now.style.left = `${pct}%`;
    ruler.now.className = `now${pct < 10 ? ' start' : pct > 90 ? ' end' : ''}`;
  }

  // ---------- Tersedia / ditunda ----------
  function renderAvailable(a) {
    const deferred = a.status === 'DEFERRED';
    const baseline = a.kind === 'BASELINE';
    const startBtn = button('btn-primary', deferred ? 'Saya siap mengisi sekarang' : 'Mulai mengisi', () => act(() =>
      api('POST', `/api/participant/assessments/${a.assessment_id}/start`, { client_time: new Date().toISOString() })));
    const deferBtn = deferred ? null : button('', 'Tunda karena tugas operasional', () => act(() =>
      api('POST', `/api/participant/assessments/${a.assessment_id}/defer`, { reason: 'tugas_operasional' })));
    if (deferred) {
      return [label(dot('act'), `Ditunda pukul ${hm(a.deferred_at_utc)}`), title(`${kindLabel(a)} menunggu Anda siap`),
        text(`Pengingat lembut akan muncul sekali setelah ${Math.round(status.session.defer_reminder_ms / 60000 * 10) / 10} menit. Tekan tombol di bawah bila sudah aman.`),
        grow(), actions(startBtn)];
    }
    return [label(dot('act'), baseline ? `${status.session.label} · tersedia sejak ${hm(a.scheduled_at_utc)}` : `Tersedia sejak ${hm(a.scheduled_at_utc)}`),
      title(baseline ? 'Isi kuesioner awal' : kindLabel(a)),
      text(baseline
        ? (status.session.kss_enabled
          ? 'Dua pertanyaan singkat tentang rasa kantuk dan lelah Anda saat ini. Tekan "Mulai mengisi" ketika aman.'
          : 'Satu pertanyaan singkat tentang rasa lelah Anda saat ini. Tekan "Mulai mengisi" ketika aman.')
        : 'Isi saat aman. Sedang memandu lalu lintas? Tunda dulu — pengingat muncul lagi nanti.'),
      grow(), actions(startBtn, deferBtn)];
  }

  // ---------- Mengisi: satu langkah per instrumen (SP-7; KSS lalu SP-7 bila KSS aktif), satu submit ----------
  function renderForm(a) {
    const answers = loadDraft(a.assessment_id);
    const insts = status.session.kss_enabled ? [I.kss, I.sp7] : [I.sp7];
    const total = insts.length;
    let step = 1;
    const parts = [];
    const host = h('div', { class: 'qhost' });
    const note = h('p', { class: 'note', role: 'status' }, '');
    const optLabel = (inst, v) => (inst.options.find((o) => o.value === v) || {}).id || '';

    const scale = (inst) => h('div', { class: 'opts', role: 'group', 'aria-label': inst.title },
      ...inst.options.map((o) => {
        const btn = h('button', { type: 'button', class: 'opt', 'aria-pressed': answers[inst.key] === o.value ? 'true' : 'false',
          onclick: () => {
            answers[inst.key] = o.value;
            btn.parentElement.querySelectorAll('.opt').forEach((b) => b.setAttribute('aria-pressed', 'false'));
            btn.setAttribute('aria-pressed', 'true');
            saveDraft(a.assessment_id, answers);
            updateButtons();
          } },
        h('span', { class: 'opt-num' }, String(o.value)),
        h('span', { class: 'opt-text' }, o.id, h('small', {}, o.en)));
        return btn;
      }));

    const nextBtn = button('btn-primary', 'Lanjut', () => { step = Math.min(total, step + 1); draw(); });
    const backBtn = button('btn-soft', 'Kembali', () => { step = Math.max(1, step - 1); draw(); });
    const submit = button('btn-primary', 'Simpan jawaban', null, { disabled: true });
    function updateButtons() {
      nextBtn.disabled = !answers[insts[step - 1].key];
      submit.disabled = !insts.every((inst) => answers[inst.key]) || busy;
    }

    const grace = status.session.status === 'CLOSED' && status.session.grace_until_utc
      ? h('p', { class: 'grace' }, `Sesi telah berakhir. Jawaban masih dapat disimpan hingga ${wib(status.session.grace_until_utc)}.`)
      : null;

    function draw() {
      const inst = insts[step - 1];
      const last = step === total;
      const prev = step > 1 ? insts[step - 2] : null;
      const bar = total > 1
        ? h('div', { class: 'qbar' }, h('span', { class: 'mono' }, `${step} / ${total}`),
          h('span', { class: 'seg', 'aria-hidden': 'true' }, ...insts.map((_, i) => h('i', { class: i < step ? 'on' : '' }))),
          prev && answers[prev.key]
            ? h('span', { class: 'prev' }, `${prev.title.split(' ')[0]} `, h('b', {}, String(answers[prev.key])), ` ${optLabel(prev, answers[prev.key])}`)
            : h('span', { class: 'mono' }, kindLabel(a)))
        : h('div', { class: 'qbar' }, h('span', { class: 'mono' }, kindLabel(a)));
      host.replaceChildren(...[bar, label(inst.title), h('h1', { class: 'qtitle' }, inst.question), grace, scale(inst),
        last ? h('p', { class: 'translation' }, `Label instrumen: ${I.translationStatus}.`) : null].filter(Boolean));
      const act = !last ? h('div', { class: 'actions' }, nextBtn)
        : step > 1 ? h('div', { class: 'actions two' }, backBtn, submit) : h('div', { class: 'actions' }, submit);
      footer.replaceChildren(act, note);
      note.textContent = last ? (total > 1 ? 'Pilih satu jawaban pada setiap skala.' : 'Pilih satu jawaban.') : '';
      note.className = 'note';
      updateButtons();
      window.scrollTo(0, 0);
    }

    submit.addEventListener('click', async () => {
      // Kunci idempotency per assessment: retry setelah koneksi putus memakai kunci yang sama.
      const idemKey = sessionStorage.getItem(`q.idem.${a.assessment_id}`) || randomKey();
      sessionStorage.setItem(`q.idem.${a.assessment_id}`, idemKey);
      busy = true;
      updateButtons();
      note.textContent = 'Menyimpan…';
      note.className = 'note';
      try {
        const res = await api('POST', `/api/participant/assessments/${a.assessment_id}/submit`,
          { ...(status.session.kss_enabled ? { kss_score: answers.kss_score } : {}), sp7_score: answers.sp7_score, client_time: new Date().toISOString() },
          { 'Idempotency-Key': idemKey });
        sessionStorage.removeItem(`q.draft.${a.assessment_id}`);
        renderedKey = '';
        screen(label(dot(), `Tersimpan di server · ${wib(res.assessment.submitted_at_utc)}`),
          title('Terima kasih, jawaban tersimpan'),
          res.assessment.submitted_after_session_end ? text('Disimpan setelah sesi berakhir.') : null,
          h('dl', { class: `kv${total === 1 ? ' one' : ''}` }, ...insts.map((inst) => h('div', {},
            h('dt', {}, inst === I.kss ? 'KSS · kantuk' : 'SP-7 · lelah'),
            h('dd', {}, h('span', { class: 'mono' }, String(answers[inst.key])), optLabel(inst, answers[inst.key]))))),
          grow());
        setTimeout(() => {
          renderedKey = '';
          void refreshNow();
        }, 4000);
      } catch (error) {
        note.textContent = error.status ? `Gagal: ${error.message}` : 'Koneksi terputus. Jawaban belum tersimpan — tekan Simpan lagi; jawaban tidak tercatat dua kali.';
        note.className = 'note bad';
      } finally {
        busy = false;
        updateButtons();
      }
    });

    const footer = h('div', { class: 'qfoot' });
    draw();
    parts.push(host, grow(), footer);
    return parts;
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
      showBanner('bad', 'Gagal', error.status ? error.message : 'Koneksi terputus, coba lagi.');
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
    els.clock.textContent = hm(new Date(Date.now() + offset).toISOString());
    tickRuler();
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
