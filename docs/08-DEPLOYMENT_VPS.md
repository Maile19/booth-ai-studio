### [08] DEPLOYMENT_VPS — Panduan Produksi VPS 2 vCPU

> **Catatan:** runbook produksi terkini ada di `docs/DEPLOYMENT.md` (port 8001/5050,
> template `deploy/`, pin `opentelemetry-api==1.39.1`). Bagian ini masih memuat
> variabel/port usang (5000/8000, `APP_ENV`, `LOCAL_MEDIA_DIR`, `R2_*`); jangan
> dipakai untuk deploy baru.

#### 1. Aturan Resource & Port
- **Port 5000 (`ai-image-studio`) DILARANG disentuh/dihentikan.**
- Aplikasi Booth AI berjalan di:
  - **Frontend (Next.js standalone production):** `127.0.0.1:5050`
  - **Backend (FastAPI + Uvicorn):** `127.0.0.1:8001` (maksimal `--workers 2`, `--limit-concurrency 40` agar RAM stabil di bawah 600 MB).
- Jangan gunakan Docker stack berat (Redis + Postgres + Nginx + Node + Python container terpisah) bila RAM VPS <= 4 GB. Gunakan **systemd service** (atau PM2) + **SQLite WAL mode** + **Nginx host** agar total pemakaian RAM tetap ringan (< 1.2 GB).

#### 2. Optimasi Build di VPS 2 vCPU
- Pastikan swap minimal 2 GB tersedia sebelum `npm run build` jika RAM fisik kecil.
- Jalankan build dengan batasan heap agar tidak OOM:
  `NODE_OPTIONS="--max-old-space-size=1536" npm run build`
- Gunakan `output: "standalone"` di `next.config.ts` bila cocok untuk produksi ringan.

#### 3. Reverse Proxy Nginx (Contoh Konfigurasi)
- Proxy `/` → `http://127.0.0.1:5050`
- Proxy `/api/` dan `/media/` → `http://127.0.0.1:8001`
- Set `client_max_body_size 25M;` (untuk upload foto aset & batch referensi).
- Set `proxy_read_timeout 180s;` khusus endpoint `/api/projects/*/render`.
- Aktifkan gzip/brotli dan cache header untuk `/_next/static/`.

#### 4. Daftar Variabel Lingkungan (`.env.example` — Jangan Commit Secret Asli)
```env
APP_ENV=production
BACKEND_PORT=8001
FRONTEND_PORT=5050
DATABASE_URL=sqlite:///./data/booth_ai.db
JWT_SECRET=change-me-32-chars-minimum
WEBHOOK_HMAC_SECRET=change-me-webhook-secret

# Storage (local | r2 | s3)
STORAGE_BACKEND=local
LOCAL_MEDIA_DIR=./media
R2_ENDPOINT_URL=
R2_ACCESS_KEY_ID=
R2_SECRET_ACCESS_KEY=
R2_BUCKET_NAME=
R2_PUBLIC_BASE_URL=

# External AI APIs (kosongkan untuk Mock/Fallback Mode aman)
BG_REMOVAL_API_URL=
BG_REMOVAL_API_KEY=
LLM_API_URL=
LLM_API_KEY=
LLM_MODEL_NAME=hermes-3-llama-3.1-70b
AI_RENDER_API_URL=
AI_RENDER_API_KEY=
LORA_TRAIN_API_URL=
LORA_TRAIN_API_KEY=

#### 4. Daftar Variabel Lingkungan (.env.example — Jangan Commit Secret Asli)
APP_ENV=production
BACKEND_PORT=8001
FRONTEND_PORT=5050
DATABASE_URL=sqlite:///./data/booth_ai.db
JWT_SECRET=change-me-32-chars-minimum
WEBHOOK_HMAC_SECRET=change-me-webhook-secret
STORAGE_BACKEND=local
LOCAL_MEDIA_DIR=./media
R2_ENDPOINT_URL=
R2_ACCESS_KEY_ID=
R2_SECRET_ACCESS_KEY=
R2_BUCKET_NAME=
R2_PUBLIC_BASE_URL=
BG_REMOVAL_API_URL=
BG_REMOVAL_API_KEY=
LLM_API_URL=
LLM_API_KEY=
LLM_MODEL_NAME=hermes-3-llama-3.1-70b
AI_RENDER_API_URL=
AI_RENDER_API_KEY=
LORA_TRAIN_API_URL=
LORA_TRAIN_API_KEY=

#### 5. Keamanan Wajib
- Validasi path file pada `StorageBackend` agar bebas path traversal (pakai UUID filename, jangan pernah gunakan raw filename user di path filesystem).
- Proteksi SSRF pada fitur `import-url` (hanya izinkan skema http/https, resolve DNS lalu tolak IP loopback/private/link-local).
- Pastikan `.env` ada di `.gitignore` dan tidak pernah tampil di log maupun response API.


