# Keputusan Teknis (ADR-0001) — Triase Audit Skema Tahap 1

Audit independen (subagent) membandingkan DB live vs `docs/03-DATABASE_SCHEMA.md`.
Hasil: 6 temuan. Berikut triase + tindakan. Semua diverifikasi ulang lewat query langsung.

## DITERIMA & DIPERBAIKI

### A1. `alembic_version` kosong — DB tidak pernah ter-stamp (BUG NYATA)
Gejala: `alembic upgrade head` melaporkan sukses dan 8 tabel tercipta, tetapi
`SELECT * FROM alembic_version` kosong dan `alembic current` tidak menghasilkan apa pun.
Akar masalah: SQLite memakai non-transactional DDL, sehingga Alembic tidak melakukan
COMMIT pada koneksi; baris versi hilang saat koneksi ditutup.
Perbaikan: `connection.commit()` eksplisit setelah `run_migrations()` di `alembic/env.py`.
Verifikasi: `alembic current` -> `c1e2a8c79de3 (head)`; round-trip
upgrade -> downgrade base -> upgrade berhasil (10 tabel -> 1 tabel -> 10 tabel).

### A2. `rab_pricing_config.id` tanpa kata kunci AUTOINCREMENT
Spec menulis `INTEGER PRIMARY KEY AUTOINCREMENT`; SQLAlchemy hanya memancarkannya bila
opsi dialek `sqlite_autoincrement` diset.
Perbaikan: `__table_args__ = {"sqlite_autoincrement": True}` + atribut sama di migrasi.
Verifikasi: DDL live = `id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT`.

## DITOLAK (implementasi sudah sesuai spec)

### R1. `projects.reference_id` tanpa ON DELETE CASCADE
Spec [03] hanya menulis `FOREIGN KEY -> curated_references(id)` tanpa aturan ON DELETE.
Menambahkan CASCADE berarti menghapus sebuah project ketika satu gambar referensi
dihapus admin — kehilangan data yang tidak diinginkan. Dipertahankan tanpa CASCADE.

### R2. `render_jobs.lora_id` tanpa ON DELETE CASCADE
Alasan sama: menghapus versi LoRA tidak boleh menghapus riwayat render job (audit trail
produksi). FK tetap ada, perilaku default (RESTRICT/NO ACTION) adalah pilihan yang benar.

## DITERIMA SEBAGAI DEVIASI DISENGAJA (didokumentasikan, tidak diubah)

### D1. Kolom yang di spec hanya `DEFAULT` menjadi `NOT NULL DEFAULT`
28 kolom (users.role, users.credits, projects.booth_*, curated_references.status,
render_jobs.status, rab_pricing_config.updated_at, dst.).
Alasan: `DEFAULT` di spec mengimplikasikan nilai selalu ada; membiarkannya nullable
membuka celah NULL yang merusak perbandingan status (`status IS NULL` bukan state valid).
Status: sengaja. Bila kelak butuh nullable, ubah lewat migrasi baru, bukan edit riwayat.

### D2. Kolom string `TEXT` menjadi `VARCHAR(n)`
13 kolom (email, name, title, category_slug, status, unit, resolution, dst.).
Alasan: panjang eksplisit memberi validasi di PostgreSQL dan index yang efisien.
Di SQLite affinity-nya identik, jadi tidak ada perubahan perilaku sekarang.
Status: sengaja. Bila ingin 100% literal TEXT, cukup ganti tipe di model + satu migrasi batch.

## Catatan tambahan dari auditor
`app/storage/` masih berupa README (abstraksi storage belum ada kelas/ABC-nya).
Ini benar: implementasi abstraksi storage adalah bagian Fase 1.2 yang belum dieksekusi;
konfigurasi (`storage_backend`, `s3_*`) sudah tersedia di `app/core/config.py`.
