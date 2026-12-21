"""deploy/mic-volume.py (21/12): mic OBSBOT Tiny sunyi setelah dicolok sampai volumenya ditulis ulang."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "mic-volume.py"


def load(monkeypatch, proc: Path):
    monkeypatch.setenv("ATC_PROC_ASOUND", str(proc))
    spec = importlib.util.spec_from_file_location("mic_volume", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def proc(tmp_path: Path) -> Path:
    root = tmp_path / "asound"
    for n, usbid in ((2, "3564:fef0"), (3, "3564:fef9")):
        (root / f"card{n}").mkdir(parents=True)
        (root / f"card{n}" / "usbid").write_text(usbid + "\n")
    (root / "card0").mkdir()  # kartu non-USB (tanpa usbid)
    try:
        os.symlink("card2", root / "Tiny")
    except OSError:
        pass  # Windows tanpa hak symlink: hanya kasus CARD=<nama> yang dilewati
    return root


@pytest.mark.parametrize(
    "device, expected",
    [("plughw:2", 2), ("hw:2,0", 2), ("plughw:CARD=Tiny,DEV=0", 2), ("plughw:CARD=Lain,DEV=0", None)],
)
def test_card_index(monkeypatch, proc, device, expected):
    if device == "plughw:CARD=Tiny,DEV=0" and not (proc / "Tiny").is_symlink():
        pytest.skip("symlink tidak didukung di sistem ini")
    assert load(monkeypatch, proc).card_index(device) == expected


def test_other_cards_are_not_touched(monkeypatch, proc):
    """Kartu yang bukan OBSBOT Tiny (atau bukan USB) selesai tanpa membuka mixer sama sekali."""
    module = load(monkeypatch, proc)

    def boom(*_a, **_k):  # noqa: ANN002, ANN003
        raise AssertionError("mixer tidak boleh dibuka")

    monkeypatch.setattr(module.ctypes, "CDLL", boom)
    for device in ("plughw:3", "plughw:0", "plughw:9"):
        assert module.main(["mic-volume.py", device]) == 0


def test_never_fails_the_camera(monkeypatch, proc, capsys):
    """Tanpa libasound (mis. Windows), kartu OBSBOT hanya dilaporkan, skrip tetap keluar 0."""
    module = load(monkeypatch, proc)

    def missing(*_a, **_k):  # noqa: ANN002, ANN003
        raise OSError("libasound.so.2 tidak ada")

    monkeypatch.setattr(module.ctypes, "CDLL", missing)
    assert module.main(["mic-volume.py", "plughw:2"]) == 0
    assert "libasound tidak ada" in capsys.readouterr().err
