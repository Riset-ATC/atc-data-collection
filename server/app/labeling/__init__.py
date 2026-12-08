"""Pelabelan awal fatigue (weak labeling): PERCLOS dari kamera wajah + SP-7.

Modul `core`, `config`, `store`, `service`, dan `session` hanya memakai library standar dan
SQLAlchemy sehingga aman diimpor oleh API. MediaPipe dan PyAV hanya diimpor oleh `landmarker`
dan `sources`, yang dipakai proses pelabelan terpisah (`python -m app.labeling`).
"""
