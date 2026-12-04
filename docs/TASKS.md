#### Tahap 4: Galeri Referensi 50–100 Visual & Integrasi AI Render Studio
- [x] Seed minimal 60 data referensi booth terkurasi (referensi `db/seeds/references.py`).
- [x] Bangun halaman Reference Explorer (`/references`, `GET /api/references`, `POST /api/projects/{id}/apply-reference`).
- [ ] Pastikan saat referensi diterapkan, aset termuat di `BackgroundLayer` (perlu verifikasi integrasi frontend).
- [ ] Implementasikan `AIProvider` ABC sesuai `docs/AI_PIPELINE.md`.
- [ ] Hubungkan tombol "Enhance Prompt" & "Generate Final PNG" ke API (`POST /api/projects/{id}/render`, `GET /api/render-jobs/{job_id}`).
- [ ] Verifikasi end-to-end hasil PNG render.

#### Tahap 5: Dashboard Admin & AI Trainer Studio
- [x] Bangun halaman `/admin` (proteksi 403, `GET /api/admin/references`).
- [x] Kurasi Referensi & Konfigurasi RAB (GET/PUT `api/admin/rab-config`).
- [ ] Tab LoRA Trainer Studio (belum diimplementasi).
- [ ] Tab System Monitor (belum diimplementasi).

#### Tahap 6: Fitur Pro (Live Lighting Preview, Instant RAB, Export PDF & WebAR 1:1)
- [ ] Live Lighting & Ambience Preview.
- [x] Instant RAB Estimator Panel (`GET /api/projects/{id}/rab` terverifikasi di test).
- [ ] Export PDF Layout Sheet.
- [x] WebAR / 3D Scale 1:1 Preview (`GET /api/projects/{id}/ar-preview` terverifikasi di test).

#### Tahap 7: Hardening Produksi & Deployment VPS 2 vCPU
- [ ] Siapkan .env.example, template systemd, dan panduan konfigurasi live.
- [x] Audit keamanan awal (SSRF di `config.py` diperketat).
- [ ] Final check keseluruhan fitur di lingkungan produksi.