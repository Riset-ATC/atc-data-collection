'use strict';

const http = require('node:http');
const { loadConfig, assertStartable } = require('./config');
const { openDatabase } = require('./db');
const { systemClock } = require('./clock');
const { createApp } = require('./app');

function start({ config = loadConfig(), clock = systemClock } = {}) {
  assertStartable(config);
  const db = openDatabase(config.dbPath, { now: clock.now });
  const app = createApp({ db, clock, config });
  const server = http.createServer((req, res) => {
    void app.handle(req, res);
  });

  const runTick = () => {
    try {
      app.tick();
    } catch (error) {
      // Scheduler error tidak boleh mematikan server; tick berikutnya mencoba lagi dari data DB.
      console.error('Scheduler tick gagal:', error);
    }
  };
  runTick(); // pulihkan status setelah restart sebelum menerima request
  const timer = setInterval(runTick, config.tickMs);

  const ready = new Promise((resolve) => {
    server.listen(config.port, config.host, () => resolve(server.address()));
  });

  async function stop() {
    clearInterval(timer);
    await new Promise((resolve) => server.close(resolve));
    db.close();
  }

  return { server, app, db, ready, stop };
}

if (require.main === module) {
  let instance;
  try {
    instance = start();
  } catch (error) {
    console.error(error.message);
    process.exit(1);
  }
  instance.ready.then((address) => {
    const { config } = instance.app.ctx;
    console.log(`Questionnaire service berjalan di http://${address.address}:${address.port}`);
    console.log(`  Dashboard peneliti : http://${address.address}:${address.port}/researcher/`);
    console.log(`  Database           : ${config.dbPath}`);
    if (config.testMode) {
      console.log('  MODE UJI aktif: interval per sesi boleh dipercepat (diberi label di UI dan ekspor).');
    }
    if (config.host === '0.0.0.0') {
      console.log('  PERINGATAN: server menerima koneksi dari jaringan. Gunakan hanya Wi-Fi pilot yang terisolasi.');
    }
  });
  const shutdown = (signal) => {
    console.log(`${signal} diterima, menutup server...`);
    instance.stop().then(() => process.exit(0)).catch(() => process.exit(1));
  };
  process.on('SIGINT', () => shutdown('SIGINT'));
  process.on('SIGTERM', () => shutdown('SIGTERM'));
}

module.exports = { start };
