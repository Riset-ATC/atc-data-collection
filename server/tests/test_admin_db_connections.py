"""Regresi uji 27/11: dependency login admin tidak boleh menahan koneksi database selama endpoint berjalan.

Dulu `require_admin` memakai `get_db` (koneksi ditahan sampai respons selesai) sementara endpoint seperti
/api/admin/events dan /api/admin/stations membuka sesi kedua. Saat ±15 request dashboard bersamaan, pool
koneksi (5+10) habis dan API macet sampai di-restart.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from app.db import get_engine
from app.routers import admin as admin_router


def test_admin_auth_releases_connection_before_endpoint(admin_client, monkeypatch):
    seen = []
    original = admin_router._recent_events

    def spy(after_id, limit):
        seen.append(get_engine().pool.checkedout())
        return original(after_id, limit)

    monkeypatch.setattr(admin_router, "_recent_events", spy)
    assert admin_client.get("/api/admin/events").status_code == 200
    assert seen == [0], "tidak ada koneksi yang masih dipegang dependency login saat endpoint berjalan"


def test_many_concurrent_dashboard_requests_do_not_exhaust_pool(admin_client):
    # Meja dibuat dulu (di server sudah ada sejak instalasi); yang diuji di sini hanya pool koneksi.
    assert admin_client.get("/api/admin/stations").status_code == 200
    paths = ["/api/admin/events", "/api/admin/stations", "/api/admin/shifts?status=recording", "/api/admin/tablets"] * 15
    with ThreadPoolExecutor(max_workers=30) as pool:
        codes = list(pool.map(lambda p: admin_client.get(p).status_code, paths))
    assert codes == [200] * len(paths)
    assert get_engine().pool.checkedout() == 0
