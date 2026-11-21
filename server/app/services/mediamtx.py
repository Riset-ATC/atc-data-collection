"""Klien async Control API MediaMTX v1.21.3 (C6; arsitektur §5, §6).

- Async (`httpx2`), sehingga panggilan ke MediaMTX tidak memblokir event loop FastAPI
  (kebalikan masalah P9 PLTU).
- Control API hanya terikat ke `127.0.0.1:9997` (konfigurasi MediaMTX).
- Satu klien HTTP dibuat per pemanggilan. Biayanya kecil (loopback, beberapa panggilan
  per detik) dan menghindari pool koneksi yang terikat ke event loop tertentu.
- Semua kegagalan diubah menjadi `MediaMTXError` dengan pesan yang bisa ditampilkan.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx2 as httpx

DEFAULT_TIMEOUT_S = 3.0
_PAGE_SIZE = 100


class MediaMTXError(Exception):
    """MediaMTX tidak bisa dihubungi atau membalas dengan error."""


class MediaMTXClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self._transport = transport  # diisi MockTransport saat pengujian

    async def _request(self, method: str, path: str, json: dict | None = None) -> httpx.Response:
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, timeout=self.timeout_s, transport=self._transport
            ) as client:
                return await client.request(method, path, json=json)
        except httpx.TimeoutException as exc:
            raise MediaMTXError(f"MediaMTX tidak menjawab dalam {self.timeout_s:g} detik ({self.base_url})") from exc
        except httpx.HTTPError as exc:
            raise MediaMTXError(f"MediaMTX tidak bisa dihubungi di {self.base_url}: {exc}") from exc

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and body.get("error"):
            return str(body["error"])
        return response.text[:200] or response.reason_phrase

    async def list_paths(self) -> dict[str, dict[str, Any]]:
        """Semua path yang sedang dikenal MediaMTX, {nama: objek Path}."""
        items: dict[str, dict[str, Any]] = {}
        page = 0
        while True:
            response = await self._request("GET", f"/v3/paths/list?page={page}&itemsPerPage={_PAGE_SIZE}")
            if response.status_code != 200:
                raise MediaMTXError(f"Gagal membaca daftar path MediaMTX: {self._error_detail(response)}")
            body = response.json()
            for item in body.get("items") or []:
                items[item["name"]] = item
            page += 1
            if page >= int(body.get("pageCount") or 1):
                return items

    async def get_path(self, name: str) -> dict[str, Any] | None:
        """Status satu path; None bila MediaMTX belum mengenal path itu."""
        response = await self._request("GET", f"/v3/paths/get/{quote(name, safe='')}")
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise MediaMTXError(f"Gagal membaca path {name}: {self._error_detail(response)}")
        return response.json()

    async def get_path_config(self, name: str) -> dict[str, Any]:
        """Konfigurasi path yang sedang berlaku (mis. `record`, `recordPath`).

        PATCH tidak ditulis ke file konfigurasi (spike C2): setelah MediaMTX restart,
        `record` kembali `false`. Nilai ini dipakai untuk mendeteksi hal itu.
        """
        response = await self._request("GET", f"/v3/config/paths/get/{quote(name, safe='')}")
        if response.status_code != 200:
            raise MediaMTXError(f"Gagal membaca konfigurasi path {name}: {self._error_detail(response)}")
        return response.json()

    async def patch_path_config(self, name: str, changes: dict[str, Any]) -> None:
        """Ubah konfigurasi path yang sedang berjalan (mis. record/recordPath; dipakai C7).

        Hasil spike C2: PATCH hanya me-reload konfigurasi; path dan FFmpeg tidak restart.
        """
        response = await self._request("PATCH", f"/v3/config/paths/patch/{quote(name, safe='')}", json=changes)
        if response.status_code != 200:
            raise MediaMTXError(f"Gagal mengubah konfigurasi path {name}: {self._error_detail(response)}")


def summarize_path(item: dict[str, Any] | None) -> dict[str, Any]:
    """Ringkas objek Path MediaMTX untuk panel status admin (arsitektur §5, §16)."""
    if item is None:
        return {"known": False, "available": False}
    tracks = []
    for track in item.get("tracks2") or []:
        props = track.get("codecProps") or {}
        tracks.append(
            {
                "codec": track.get("codec"),
                "width": props.get("width"),
                "height": props.get("height"),
            }
        )
    return {
        "known": True,
        "available": bool(item.get("available")),
        "available_since": item.get("availableTime"),
        "online": bool(item.get("online")),
        "tracks": tracks,
        "inbound_bytes": item.get("inboundBytes"),
        "inbound_frames_in_error": item.get("inboundFramesInError"),
        "readers": len(item.get("readers") or []),
    }
