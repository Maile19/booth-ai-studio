### [06] API_CONTRACT — Kontrak REST API (Backend Port 8001)

Aturan umum:
- Base path: `/api` (di-proxy dari Next.js port `5050` ke FastAPI port `8001`).
- Semua payload request menggunakan Pydantic `ConfigDict(extra="forbid")`.
- Autentikasi: JWT Bearer Token (`Authorization: Bearer <token>`) atau HttpOnly Cookie; endpoint `/api/admin/*` wajib memeriksa `user.role == "admin"` (403 jika bukan).
- Format error seragam: `{"detail": "pesan jelas", "code": "ERROR_CODE"}`.

#### 1. Auth & Health
- `GET /api/health` → `200 OK` `{ "status": "ok", "db": "ok", "ai_mode": "mock|live", "bg_removal_mode": "skipped|live" }`
- `POST /api/auth/register` → `{ email, password, name }`
- `POST /api/auth/login` → `{ email, password }` → `{ access_token, user }`
- `GET /api/auth/me` → profil user + sisa `credits`

#### 2. Projects & Booth Setup (Sudah ada, pastikan konsisten)
- `GET /api/projects` → daftar proyek milik user
- `POST /api/projects` → buat proyek baru (dimensi 50–3000 cm, `booth_type`)
- `GET /api/projects/{project_id}` → detail proyek + reference aktif + ringkasan RAB
- `PATCH /api/projects/{project_id}` → update dimensi, `reference_id`, `lighting_preset`, judul
- `DELETE /api/projects/{project_id}`

#### 3. User Assets & Canvas Placements (Sudah ada di Tahap 2–3)
- `GET /api/assets`, `POST /api/assets` (multipart + `dim_length_cm`, `dim_width_cm`, `dim_height_cm`, `estimated_unit_price`), `DELETE /api/assets/{asset_id}`
- `GET /api/projects/{project_id}/placements`
- `POST /api/projects/{project_id}/placements`
- `PATCH /api/projects/{project_id}/placements/{placement_id}`
- `DELETE /api/projects/{project_id}/placements/{placement_id}`
- `PUT /api/projects/{project_id}/canvas-state`

#### 4. Curated References Feed (50–100 Visual per Kategori)
- `GET /api/references`
  - Query params: `category_slug`, `style_tag`, `q`, `page` (default 1), `limit` (default 60, maks 100).
  - Hanya mengembalikan item berstatus `approved`.
  - Response: `{ items: [...], total, page, limit, categories: [{ slug, label, count }] }`
- `POST /api/projects/{project_id}/apply-reference`
  - Body: `{ reference_id, mode: "style_reference" | "background_base" }`
  - Memperbarui `projects.reference_id` dan mengembalikan data referensi untuk langsung dimuat di `BackgroundLayer` kanvas.

#### 5. AI Prompt Enhancer & Render Jobs
- `POST /api/ai/enhance-prompt`
  - Body: `{ project_id, prompt_raw, lighting_preset, lora_id? }`
  - Response: `{ prompt_enhanced, negative_prompt, mode: "mock|live" }`
- `POST /api/projects/{project_id}/render` (multipart/form-data atau JSON base64 tervalidasi batas ukuran)
  - Input: `composite_file`, `mask_file`, `layout_guide_file`, `prompt_raw`, `prompt_enhanced?`, `lora_id?`, `strictness_level` (0.0–1.0), `lighting_preset`.
  - Response `202 Accepted`: `{ job_id, status: "queued", mode: "mock|live" }`
- `GET /api/render-jobs/{job_id}` → status terkini, `output_png_url`, `render_time_ms`, `error_message`.
- `GET /api/projects/{project_id}/render-jobs` → riwayat render proyek + link unduh PNG.

#### 6. Instant RAB Estimator & Export/Share
- `GET /api/projects/{project_id}/rab`
  - Menghitung otomatis:
    - Luas lantai ($P \times L$ dalam $m^2$) × harga flooring terpilih (`floor_carpet_m2` / `floor_vinyl_m2`)
    - Luas dinding/backdrop (berdasarkan `booth_type`: Inline = 3 sisi, Corner = 2 sisi, Peninsula = 1 sisi, Island = 0 dinding keliling + struktur tengah) × `wall_m2`
    - Paket lighting berdasarkan `lighting_preset`
    - Total `estimated_unit_price` seluruh aset yang ditempatkan di `canvas_placements`.
  - Response: `{ breakdown: [...], subtotal_structure, subtotal_assets, grand_total, currency: "IDR" }`
- `GET /api/projects/{project_id}/ar-preview` → mengembalikan metadata dimensi nyata (`width_m`, `length_m`, `height_m`, `texture_url`) untuk tampilan WebAR/3D skala 1:1 di browser.

#### 7. Admin & AI Trainer Dashboard (Wajib Role `admin`)
- `GET /api/admin/references` (semua status: `pending`, `approved`, `rejected`)
- `POST /api/admin/references/upload` (multi-file upload + kategori + tags)
- `POST /api/admin/references/import-url` (import dari URL dengan proteksi SSRF)
- `PATCH /api/admin/references/{ref_id}` (approve/reject, edit kategori, tags, `used_for_training`)
- `DELETE /api/admin/references/{ref_id}`
- `GET /api/admin/loras` → daftar model LoRA & status training
- `POST /api/admin/loras/train` → `{ name, category_slug, base_model, trigger_word, reference_ids[] }`
- `PATCH /api/admin/loras/{lora_id}` → aktifkan/nonaktifkan (`is_active`)
- `GET /api/admin/rab-config` & `PUT /api/admin/rab-config` → ubah tarif per $m^2$ dan item RAB
- `GET /api/admin/metrics` → ringkasan jumlah user, proyek, referensi, antrean render, dan status koneksi API eksternal
- `POST /api/webhooks/lora-training` → penerima callback status training (verifikasi HMAC).
