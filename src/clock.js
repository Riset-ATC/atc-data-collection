'use strict';

/**
 * Sumber waktu yang dapat diganti (dependency injection).
 * Produksi memakai jam sistem; tes memakai fake clock agar tidak menunggu 15 menit sungguhan.
 * Timestamp yang disimpan selalu waktu nyata dari clock ini — tidak ada "jam dipercepat".
 */
const systemClock = Object.freeze({
  now: () => Date.now()
});

function createFakeClock(startIso = '2026-11-15T01:00:00.000Z') {
  let current = Date.parse(startIso);
  return {
    now: () => current,
    set(isoOrMs) {
      current = typeof isoOrMs === 'number' ? isoOrMs : Date.parse(isoOrMs);
    },
    advance(ms) {
      current += ms;
    }
  };
}

module.exports = { systemClock, createFakeClock };
