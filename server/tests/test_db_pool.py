"""Regresi 21/12: FastAPI macet karena pool koneksi DB habis (QueuePool 5 + 10).

Endpoint `def` + `Depends(get_db)` memegang koneksi sampai request selesai, termasuk saat
FastAPI memvalidasi respons di threadpool (slot kedua). Bila request serentak lebih banyak
dari kapasitas pool, semua slot threadpool (40) terisi thread yang menunggu koneksi, sementara
pemegang koneksi menunggu slot threadpool → saling tunggu; dashboard yang terus polling membuat
antrean tidak pernah surut (di server: 2.486 error `QueuePool limit ... reached` dalam 30 menit).
"""

from __future__ import annotations

import asyncio
import time

import httpx2 as httpx

from app.db import get_engine

# Lebih banyak dari pool lama (5 + 10 = 15) dan dari threadpool (40).
CONCURRENT = 120


def test_pool_never_blocks_checkout():
    pool = get_engine().pool
    assert pool._max_overflow == -1, "pool harus tanpa batas overflow agar checkout tidak pernah menunggu"


def test_many_concurrent_dashboard_requests_do_not_deadlock(admin_client):
    a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    assert admin_client.post(
        "/api/admin/shifts", json={"label": "Beban", "assignments": {"meja1": a, "meja2": b}}
    ).status_code == 201
    cookies = dict(admin_client.cookies)
    app = admin_client.app

    async def burst() -> list[int]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", cookies=cookies) as c:
            # Pola dashboard: daftar shift (response_model) + status meja, serentak.
            urls = ["/api/admin/shifts?status=prepared", "/api/admin/shifts", "/api/admin/subjects"]
            tasks = [c.get(urls[i % len(urls)]) for i in range(CONCURRENT)]
            responses = await asyncio.wait_for(asyncio.gather(*tasks), timeout=60)
            return [r.status_code for r in responses]

    started = time.monotonic()
    codes = asyncio.run(burst())
    elapsed = time.monotonic() - started
    assert codes.count(200) == CONCURRENT, {c: codes.count(c) for c in set(codes)}
    # Sebelum perbaikan: macet sampai pool_timeout (30 dtk) lalu 500 QueuePool.
    assert elapsed < 25, f"{CONCURRENT} request butuh {elapsed:.1f} dtk"
