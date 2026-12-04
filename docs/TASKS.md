#### Tahap 4: Galeri Referensi 50–100 Visual & Integrasi AI Render Studio
- [ ] Seed minimal **60 data referensi booth terkurasi** terbagi rata ke 4 kategori (`tech-minimalist`, `fnb-industrial`, `luxury-cosmetic`, `automotive`) menggunakan aset visual SVG/PNG lokal yang valid (bukan broken external URL) agar galeri 50–100 pilihan langsung tampil penuh dan cepat diuji.
- [ ] Bangun halaman **Reference Explorer** (`/references` + drawer/modal di dalam `/projects/{id}`) dengan filter kategori, style tags, pencarian, pagination/limit hingga 100 item, dan tombol **"Gunakan sebagai Base Kanvas"** (`POST /api/projects/{id}/apply-reference`).
- [ ] Pastikan saat referensi diterapkan ke proyek, gambar referensi langsung termuat rapi di `BackgroundLayer` kanvas editor (sekalipun rapikan kontras inspector & thumbnail aset jika diperlukan).
- [ ] Implementasikan `AIProvider` ABC (`MockRenderAdapter` + `ExternalHTTPRenderAdapter`) dan `PromptEnhancer` (Hermes) sesuai `docs/AI_PIPELINE.md` dan `docs/API_CONTRACT.md` — tetap nol dependensi AI berat lokal di VPS.
- [ ] Hubungkan tombol **"Enhance Prompt"** dan **"Generate Final PNG"** di editor kanvas: otomatis ekspor 3 peta (`composite`, `protection_mask`, `layout_guide`) -> kirim ke `POST /api/projects/{id}/render` -> polling status `GET /api/render-jobs/{job_id}` -> tampilkan hasil render di panel kanan / modal perbandingan Before–After + tombol **Download PNG** + riwayat render.
- [ ] Verifikasi di browser nyata: buka galeri 60 referensi -> filter kategori -> pilih referensi ke kanvas -> posisikan aset -> klik Enhance Prompt -> klik Generate -> hasil PNG muncul (`naturalWidth > 0`) dan bisa diunduh, plus `npm run lint`, `npm run build`, dan tes backend exit 0.

#### Tahap 5: Dashboard Admin & AI Trainer Studio
- [ ] Bangun halaman `/admin` dengan proteksi role `admin` (non-admin wajib ditolak 403):
  - Tab **Kurasi Referensi**: upload multi-gambar, import URL dengan proteksi SSRF, approve/reject, edit kategori & tag, toggle `used_for_training`.
  - Tab **LoRA Trainer Studio**: pilih kategori + seleksi kumpulan referensi approved -> buat job training LoRA -> pantau status & aktifkan model LoRA per kategori + endpoint webhook HMAC.
  - Tab **Konfigurasi RAB**: ubah harga satuan per m2 dinding, lantai, dan paket lighting.
  - Tab **System Monitor**: metrik total user, proyek, referensi, antrean render, dan status live/mock API.
- [ ] Verifikasi browser nyata alur admin & penolakan 403 untuk non-admin.

#### Tahap 6: Fitur Pro (Live Lighting Preview, Instant RAB, Export PDF & WebAR 1:1)
- [ ] **Live Lighting & Ambience Preview** langsung di kanvas (`Expo Hall Bright`, `Warm Gallery`, `Tech Neon`, `Daylight Atrium`) dengan overlay pencahayaan/bayangan real-time.
- [ ] **Instant RAB Estimator Panel** di halaman editor kanvas yang terhitung otomatis berdasarkan dimensi booth, tipe bukaan, lantai, lighting, dan total harga aset terpasang (`GET /api/projects/{id}/rab`).
- [ ] **Export PDF Layout Sheet** (client-side): memuat gambar kanvas/render final, tabel dimensi seluruh aset, dan rincian estimasi RAB.
- [ ] **WebAR / 3D Scale 1:1 Preview** (`/projects/{id}/ar` + QR Code): proyeksi skala nyata P x L x T berbasis Three.js / model-viewer ringan di browser.
- [ ] Verifikasi browser nyata seluruh fitur Tahap 6.

#### Tahap 7: Hardening Produksi & Deployment VPS 2 vCPU
- [ ] Siapkan `.env.example`, template systemd service (port 5050 & 8001, port 5000 tetap tidak disentuh), contoh konfigurasi Nginx reverse proxy, dan panduan mengisi API key live (BG Removal, Hermes LLM, Flux/ControlNet Worker, Cloudflare R2).
- [ ] Audit keamanan menyeluruh (SSRF, path traversal, auth admin, batas upload, secret hygiene, cek penggunaan RAM/CPU).
- [ ] Final check `npm run lint`, `npm run build`, seluruh pytest backend, dan verifikasi end-to-end semua halaman utama di port 5050.
