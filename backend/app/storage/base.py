"""Kontrak storage. Semua media lewat sini supaya bisa pindah lokal -> R2/S3 tanpa ubah fitur.

Aturan [00]: di produksi media WAJIB di object storage eksternal, bukan disk VPS.
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class StorageBackend(ABC):
    """Antarmuka minimal yang dibutuhkan aplikasi."""

    name: str

    @abstractmethod
    async def save(self, key: str, data: bytes, content_type: str) -> str:
        """Simpan bytes, kembalikan URL publik/internal yang bisa dipakai frontend."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Hapus objek. Tidak error bila objek sudah tidak ada."""

    @abstractmethod
    def public_url(self, key: str) -> str:
        """URL untuk key yang sudah tersimpan."""

    @abstractmethod
    def key_from_url(self, url: str) -> str | None:
        """Kebalikan dari public_url(): ambil key dari URL, None bila bukan milik backend ini.

        Dibutuhkan agar penghapusan aset bisa membersihkan objek storage, bukan hanya baris DB.
        """
