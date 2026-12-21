#!/usr/bin/env python3
"""Bangunkan mic OBSBOT Tiny dengan menulis ulang volumenya setiap kamera mulai (21/12).

Temuan di nuc-riset: setelah dicolok, mic OBSBOT Tiny (USB 3564:fef0) mengirim sampel NOL
(−91 dB, sunyi total) walau dilaporkan di volume maksimum dan tidak di-mute. Begitu volume
kontrol "OBSBOT Tiny Microphone" ditulis (nilai apa pun di atas 0), suaranya langsung masuk
(±−25 dB saat ada percakapan). Kernel juga memperingatkan kontrol ini saat dicolok:
"Unlikely big volume step count (=14592), linear volume or wrong cval->res?".

Pemakaian: mic-volume.py <perangkat ALSA, mis. plughw:2 atau plughw:CARD=Tiny,DEV=0>
Hanya kartu USB yang ID-nya ada di ATC_MIC_REFRESH_USBIDS (bawaan: OBSBOT Tiny) yang disentuh.
Volume ditulis dua kali (nilai lain lalu nilai tujuan) karena driver melewati penulisan yang
nilainya tidak berubah. Nilai tujuan = nilai sekarang, kecuali tepat maksimum (diturunkan satu
langkah sebagai pengaman; penguatannya praktis sama). Memakai libasound lewat ctypes (tidak perlu
alsa-utils). Tidak pernah menggagalkan kamera: masalah hanya dicetak ke stderr, keluar 0.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
from pathlib import Path

DEFAULT_USBIDS = "3564:fef0"  # OBSBOT Tiny
PROC = Path(os.environ.get("ATC_PROC_ASOUND", "/proc/asound"))


def card_index(device: str) -> int | None:
    """`plughw:2` / `hw:2,0` / `plughw:CARD=Tiny,DEV=0` → nomor kartu."""
    spec = re.sub(r"^(plug)?hw:", "", device).split(",")[0]
    if spec.startswith("CARD="):
        spec = spec[5:]
    if spec.isdigit():
        return int(spec)
    link = PROC / spec  # /proc/asound/Tiny -> card2
    match = re.fullmatch(r"card(\d+)", os.readlink(link)) if link.is_symlink() else None
    return int(match[1]) if match else None


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 0
    card = card_index(argv[1])
    if card is None:
        return 0
    try:
        usbid = (PROC / f"card{card}" / "usbid").read_text().strip()
    except OSError:
        return 0  # bukan kartu USB
    wanted = {x.strip().lower() for x in os.environ.get("ATC_MIC_REFRESH_USBIDS", DEFAULT_USBIDS).split(",") if x.strip()}
    if usbid.lower() not in wanted:
        return 0

    try:
        alsa = ctypes.CDLL("libasound.so.2")
    except OSError as exc:
        print(f"mic-volume: libasound tidak ada ({exc}); volume mic kartu {card} tidak diperiksa", file=sys.stderr)
        return 0
    alsa.snd_mixer_first_elem.restype = ctypes.c_void_p
    alsa.snd_mixer_elem_next.restype = ctypes.c_void_p
    alsa.snd_mixer_selem_get_name.restype = ctypes.c_char_p
    mixer = ctypes.c_void_p()
    if (
        alsa.snd_mixer_open(ctypes.byref(mixer), 0) < 0
        or alsa.snd_mixer_attach(mixer, f"hw:{card}".encode()) < 0
        or alsa.snd_mixer_selem_register(mixer, None, None) < 0
        or alsa.snd_mixer_load(mixer) < 0
    ):
        print(f"mic-volume: mixer kartu {card} tidak bisa dibuka (user di grup audio?)", file=sys.stderr)
        return 0
    try:
        elem = alsa.snd_mixer_first_elem(mixer)
        while elem:
            e = ctypes.c_void_p(elem)
            if alsa.snd_mixer_selem_has_capture_volume(e):
                lo, hi, cur = ctypes.c_long(), ctypes.c_long(), ctypes.c_long()
                alsa.snd_mixer_selem_get_capture_volume_range(e, ctypes.byref(lo), ctypes.byref(hi))
                alsa.snd_mixer_selem_get_capture_volume(e, 0, ctypes.byref(cur))
                if hi.value - lo.value >= 2:
                    target = min(max(cur.value, lo.value + 1), hi.value - 1)
                    nudge = target - 1 if target - 1 > lo.value else target + 1
                    alsa.snd_mixer_selem_set_capture_volume_all(e, ctypes.c_long(nudge))
                    alsa.snd_mixer_selem_set_capture_volume_all(e, ctypes.c_long(target))
                    name = alsa.snd_mixer_selem_get_name(e).decode(errors="replace")
                    print(
                        f"mic-volume: {usbid} kartu {card} '{name}' volume ditulis ulang {cur.value} -> {target}",
                        file=sys.stderr,
                    )
            elem = alsa.snd_mixer_elem_next(e)
    finally:
        alsa.snd_mixer_close(mixer)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:  # noqa: BLE001 - kamera tetap jalan walau pemeriksaan gagal
        print(f"mic-volume: gagal memeriksa volume ({exc})", file=sys.stderr)
        sys.exit(0)
