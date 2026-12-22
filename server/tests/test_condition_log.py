"""Unduh log kondisi server dari dashboard (22/12)."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings

HEADER = "waktu;uptime_s;peristiwa;cpu_persen;load_1m\n"


def stamp(seconds_ago: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - seconds_ago))


@pytest.fixture
def log_path(tmp_path, monkeypatch):
    path = tmp_path / "atc-kondisi-server.csv"
    monkeypatch.setenv("ATC_CONDITION_LOG", str(path))
    get_settings.cache_clear()
    yield path
    get_settings.cache_clear()


def rows(body: bytes) -> list[str]:
    text = body.decode("utf-8")
    assert text.startswith("\ufeff"), "BOM agar Excel membaca UTF-8"
    return text[1:].splitlines()


def test_download_all_combines_rotated_and_current_with_one_header(admin_client, log_path):
    old = log_path.with_name(log_path.name + ".1")
    old.write_text(HEADER + f"{stamp(90000)};10;BOOT;5.0;0.1\n", encoding="utf-8")
    log_path.write_text(HEADER + f"{stamp(60)};20;;12.5;0.9\n{stamp(2)};22;USB;13.0;1.0\n", encoding="utf-8")
    r = admin_client.get("/api/admin/system/condition-log.csv")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "kondisi-server_" in r.headers["content-disposition"] and "_semua.csv" in r.headers["content-disposition"]
    lines = rows(r.content)
    assert lines[0] == HEADER.strip() and sum(1 for l in lines if l.startswith("waktu;")) == 1
    assert [l.split(";")[2] for l in lines[1:]] == ["BOOT", "", "USB"], "urut: berkas lama dulu"


def test_download_last_hours_only(admin_client, log_path):
    log_path.write_text(HEADER + f"{stamp(3 * 3600)};1;BOOT;1;1\n{stamp(1800)};2;;2;2\n{stamp(5)};3;;3;3\n",
                        encoding="utf-8")
    lines = rows(admin_client.get("/api/admin/system/condition-log.csv?hours=1").content)
    assert [l.split(";")[1] for l in lines[1:]] == ["2", "3"], "hanya 1 jam terakhir"
    assert admin_client.get("/api/admin/system/condition-log.csv?hours=0").status_code == 422


def test_missing_log_and_auth(admin_client, log_path):
    r = admin_client.get("/api/admin/system/condition-log.csv")
    assert r.status_code == 404 and "belum ada" in r.json()["detail"]
    assert TestClient(admin_client.app).get("/api/admin/system/condition-log.csv").status_code == 401
