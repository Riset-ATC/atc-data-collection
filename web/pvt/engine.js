'use strict';

/*
 * Mesin tes PVT (Psychomotor Vigilance Test) di browser. Dipakai halaman tes dan simulasi.
 * - Stimulus: penghitung milidetik muncul di kotak; peserta menekan layar (atau Spasi/Enter) secepat mungkin.
 * - Protokol PVT-B (DEC-29; Basner dkk. 2011) dari server: ISI acak 1–4 dtk TERMASUK 1 dtk tampilan RT, sehingga setelah
 *   umpan balik jedanya 0–3 dtk; tidak merespons 30 dtk = lapse; lapse ≥ 355 ms; false start < 100 ms atau tanpa stimulus.
 * - Waktu memakai clock monotonic (performance.now / event.timeStamp). Onset diambil dari timestamp requestAnimationFrame
 *   pada frame yang menampilkan stimulus, jadi RT bisa sedikit lebih besar (± satu frame layar, ~16 ms pada 60 Hz).
 * - Klasifikasi di sini hanya untuk umpan balik; server menghitung ulang klasifikasi resmi.
 */
window.PVTEngine = (() => {
  const { h } = window.Q;
  const r1 = (v) => Math.round(v * 10) / 10;

  function classify(t, p) {
    if (t.stimulus_onset_ms === null) {
      return 'FALSE_START';
    }
    if (t.rt_ms === null) {
      return 'TIMEOUT';
    }
    if (t.rt_ms < p.false_start_threshold_ms) {
      return 'FALSE_START';
    }
    return t.rt_ms >= p.lapse_threshold_ms ? 'LAPSE' : 'VALID';
  }

  /** Sama dengan ringkasan server (src/services/pvtWeb.js): TIMEOUT = lapse dengan RT = timeout. */
  function summarize(trials, p) {
    const rts = trials.filter((t) => t.outcome === 'VALID' || t.outcome === 'LAPSE' || t.outcome === 'TIMEOUT')
      .map((t) => (t.outcome === 'TIMEOUT' ? p.timeout_ms : t.rt_ms)).sort((a, b) => a - b);
    const count = (o) => trials.filter((t) => t.outcome === o).length;
    const meanOf = (list) => (list.length === 0 ? null : list.reduce((a, b) => a + b, 0) / list.length);
    const tenth = Math.max(1, Math.round(rts.length * 0.1));
    const median = rts.length === 0 ? null : (rts.length % 2 ? rts[(rts.length - 1) / 2] : (rts[rts.length / 2 - 1] + rts[rts.length / 2]) / 2);
    const falseStarts = count('FALSE_START');
    const timeouts = count('TIMEOUT');
    const lapses = count('LAPSE') + timeouts;
    const denominator = rts.length + falseStarts;
    return {
      n_trials: trials.length,
      n_valid: count('VALID'),
      median_rt_ms: median === null ? null : r1(median),
      mean_rt_ms: rts.length ? r1(meanOf(rts)) : null,
      mean_inv_rt: rts.length ? Math.round(meanOf(rts.map((rt) => 1000 / rt)) * 1000) / 1000 : null,
      fastest10_rt_ms: rts.length ? r1(meanOf(rts.slice(0, tenth))) : null,
      lapses,
      false_starts: falseStarts,
      timeouts,
      performance_score: denominator === 0 ? null : r1(100 * (1 - (lapses + falseStarts) / denominator))
    };
  }

  /**
   * Jalankan tes di dalam `root`. Resolve dengan { status: 'COMPLETED'|'ABORTED', trials, test_started_at_utc,
   * test_ended_at_utc, elapsed_ms }.
   */
  function run(root, protocol, durationS) {
    return new Promise((resolve) => {
      const trials = [];
      let phase = 'isi';
      let onset = null;
      let isiTimer = null;
      let timeoutTimer = null;
      let endTimer = null;
      let rafId = null;
      let clockTimer = null;
      const t0 = performance.now();
      const startedIso = new Date().toISOString();
      const durationMs = durationS * 1000;

      const display = h('div', { class: 'stim-display', 'aria-live': 'off' }, '');
      const hint = h('p', { class: 'stim-hint' }, 'Tekan layar secepat mungkin saat angka muncul. Jangan menekan sebelum angka muncul.');
      const remaining = h('span', { class: 'remaining' }, '');
      const area = h('div', { class: 'stim-area', role: 'button', tabindex: '0', 'aria-label': 'Area respons PVT' }, display);
      const abortBtn = h('button', { class: 'btn btn-small', type: 'button', onclick: () => finish('ABORTED') }, 'Batalkan tes');
      root.replaceChildren(h('div', { class: 'test-wrap' }, h('div', { class: 'test-bar' }, remaining, abortBtn), area, hint));

      const elapsed = () => performance.now() - t0;
      const record = (t) => {
        const trial = { index: trials.length + 1, ...t };
        trial.outcome = classify(trial, protocol);
        trials.push(trial);
        return trial;
      };

      function updateRemaining() {
        const left = Math.max(0, Math.ceil((durationMs - elapsed()) / 1000));
        remaining.textContent = `Sisa ${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`;
      }

      function scheduleNext(afterFeedback = false) {
        if (phase === 'done') {
          return;
        }
        if (elapsed() >= durationMs) {
          finish('COMPLETED');
          return;
        }
        phase = 'isi';
        onset = null;
        area.classList.remove('stim-on', 'stim-bad');
        display.textContent = '';
        const isi = protocol.isi_ms.min + Math.random() * (protocol.isi_ms.max - protocol.isi_ms.min);
        const wait = afterFeedback && protocol.isi_ms.includes_feedback ? Math.max(0, isi - (protocol.feedback_ms || 0)) : isi;
        isiTimer = setTimeout(showStimulus, wait);
      }

      function showStimulus() {
        rafId = requestAnimationFrame((ts) => {
          if (phase !== 'isi') {
            return;
          }
          phase = 'stim';
          onset = ts;
          area.classList.add('stim-on');
          const tick = (now) => {
            if (phase !== 'stim') {
              return;
            }
            display.textContent = String(Math.max(0, Math.round(now - onset)));
            rafId = requestAnimationFrame(tick);
          };
          display.textContent = '0';
          rafId = requestAnimationFrame(tick);
          timeoutTimer = setTimeout(onTimeout, protocol.timeout_ms);
        });
      }

      function feedback(text, bad, ms = protocol.feedback_ms || 1000) {
        phase = 'feedback';
        display.textContent = text;
        area.classList.toggle('stim-bad', bad);
        setTimeout(() => scheduleNext(true), ms);
      }

      function onTimeout() {
        if (phase !== 'stim') {
          return;
        }
        cancelAnimationFrame(rafId);
        record({ stimulus_onset_ms: r1(onset - t0), response_ms: null, rt_ms: null });
        feedback('Tidak merespons', true);
      }

      function respond(ev) {
        const t = ev && ev.timeStamp > 0 ? ev.timeStamp : performance.now();
        if (phase === 'isi') {
          clearTimeout(isiTimer);
          cancelAnimationFrame(rafId);
          record({ stimulus_onset_ms: null, response_ms: r1(t - t0), rt_ms: null });
          feedback('Terlalu cepat', true);
        } else if (phase === 'stim') {
          clearTimeout(timeoutTimer);
          cancelAnimationFrame(rafId);
          const trial = record({ stimulus_onset_ms: r1(onset - t0), response_ms: r1(t - t0), rt_ms: r1(Math.max(0, t - onset)) });
          feedback(trial.outcome === 'FALSE_START' ? 'Terlalu cepat' : String(Math.round(trial.rt_ms)), trial.outcome !== 'VALID');
        }
      }

      const onPointer = (ev) => {
        ev.preventDefault();
        respond(ev);
      };
      const onKey = (ev) => {
        if (ev.code === 'Space' || ev.code === 'Enter') {
          ev.preventDefault();
          if (!ev.repeat) {
            respond(ev);
          }
        }
      };
      area.addEventListener('pointerdown', onPointer);
      document.addEventListener('keydown', onKey);

      function finish(status) {
        if (phase === 'done') {
          return;
        }
        phase = 'done';
        clearTimeout(isiTimer);
        clearTimeout(timeoutTimer);
        clearTimeout(endTimer);
        clearInterval(clockTimer);
        cancelAnimationFrame(rafId);
        area.removeEventListener('pointerdown', onPointer);
        document.removeEventListener('keydown', onKey);
        resolve({ status, trials, test_started_at_utc: startedIso, test_ended_at_utc: new Date().toISOString(), elapsed_ms: Math.round(elapsed()) });
      }

      // Tes berakhir tepat pada durasi bila sedang menunggu stimulus; bila stimulus sedang tampil, ditunggu sampai direspons/timeout.
      endTimer = setTimeout(() => {
        if (phase === 'isi') {
          finish('COMPLETED');
        }
      }, durationMs);
      clockTimer = setInterval(updateRemaining, 250);
      updateRemaining();
      area.focus();
      scheduleNext();
    });
  }

  return { run, classify, summarize };
})();
