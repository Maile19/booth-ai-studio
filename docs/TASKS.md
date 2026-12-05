#### Tahap 4: Galeri Referensi 50–100 Visual & Integrasi AI Render Studio
- [x] Seed minimal 60 data referensi booth terkurasi (File: `backend/seed_refs.py`).
- [x] Bangun halaman Reference Explorer (File: `frontend/components/ReferenceSelectorModal.tsx`, `GET /api/references`).
- [x] Pastikan saat referensi diterapkan, aset termuat di `BackgroundLayer` (Verified).
- [x] Implementasikan `AIProvider` ABC (File: `backend/app/adapters/ai_render.py`).
- [x] Hubungkan tombol "Enhance Prompt" & "Generate Final PNG" (Files: `frontend/components/AIRenderStudioPanel.tsx`, `backend/app/api/render.py`).
- [x] Verifikasi end-to-end hasil PNG render (Test: `backend/tests/test_phase4.py` -> 100% Passed).

#### Tahap 5: Dashboard Admin & AI Trainer Studio
- [x] Bangun halaman `/admin` (proteksi 403, `GET /api/admin/references`).
- [x] Kurasi Referensi & Konfigurasi RAB (GET/PUT `api/admin/rab-config`).
- [x] Tab LoRA Trainer Studio (File: `backend/app/api/routes/admin.py`, `frontend/app/admin/page.tsx`).
- [x] Tab System Monitor (File: `backend/app/services/system_monitor.py`, `backend/app/api/routes/admin.py`).

#### Tahap 6: Fitur Pro (Live Lighting Preview, Instant RAB, Export PDF & WebAR 1:1)
- [x] Live Lighting & Ambience Preview — 4 preset (`expo_daylight`, `warm_boutique`, `dramatic_spotlight`, `neon_futuristic`) + 3 slider (intensity 0–2, warmth 0–1, ambience 0–1), debounce 400ms PATCH `/api/projects/{id}`, overlay non-interactive + CSS filter di `KonvaStage` (Files: `frontend/components/canvas/LightingPanel.tsx`, `frontend/components/canvas/CanvasWorkspace.tsx`, `frontend/components/canvas/KonvaStage.tsx`, `frontend/lib/api.ts` `updateProjectLighting`; backend `439f192`).
- [x] Instant RAB Estimator Panel (`GET /api/projects/{id}/rab` terverifikasi di `tests/test_phase6.py`).
- [x] Export PDF Layout Sheet — `GET /api/projects/{id}/export-pdf` via `reportlab`, preview render + tabel aset + breakdown RAB Rupiah; download Blob (`frontend/components/canvas/CanvasWorkspace.tsx` tombol + `downloadPdf()`, `frontend/lib/api.ts` `exportProjectPdf`, `backend/app/services/pdf_exporter.py`, `backend/tests/test_phase6.py` `test_export_pdf*`).
- [x] WebAR / 3D Scale 1:1 Preview (`GET /api/projects/{id}/ar-preview` terverifikasi di `tests/test_phase6.py`).

#### Tahap 7: Hardening Produksi & Deployment VPS 2 vCPU
- [x] Template konfigurasi & panduan deployment — `.env.example` (root) memuat seluruh variabel aktif (App/Auth, DB/Storage, AI/Replicate, Frontend) dengan placeholder aman; `backend/.env.example` dilengkapi `JWT_SECRET`, `AI_RENDER_FORCE_MOCK`, `BOOTH_ALLOW_PRIVATE_URLS`, `WEBHOOK_HMAC_SECRET`, `S3_*`; template `deploy/systemd/booth-ai-backend.service.example`, `deploy/systemd/booth-ai-frontend.service.example`, `deploy/nginx/booth-ai-studio.conf.example`; runbook `docs/DEPLOYMENT.md` + ringkasan `README.md` (arsitektur, venv, pin `opentelemetry-api==1.39.1`, Alembic + backup DB, Replicate/mock toggle, restart/health).
- [x] Hardening, secret scan & bersihkan 2 warning ESLint — `.gitignore` menambahkan `*.bak*`, `*.backup`, `!.env.local.example`; audit `git ls-files`: 0 file `.env`/`*.db`/`_storage`/`.bak` ter-track; `git grep` pattern `r8_`, `sk-(live|proj)_`, `AKIA`, `BEGIN PRIVATE KEY` = 0 match; `frontend/app/projects/[id]/ar/page.tsx` dan `frontend/components/ReferenceSelectorModal.tsx` dibersihkan; `npm run lint` = 0 errors, 0 warnings.
- [x] Final check keseluruhan fitur di lingkungan produksi — backend `pytest -vv`: **24 passed, 1 warning** (warning `StarletteDeprecationWarning` dari `fastapi/testclient`, bukan kegagalan tes); frontend `npm run build`: compiled successfully, TypeScript lulus, 7 route; `git status` bersih setelah commit; push ke `origin/main`.
- [x] Verifikasi live setelah restart frontend — `booth-ai-backend` & `booth-ai-frontend` `active`; `/api/health` 200 (DB 11 tabel); `http://127.0.0.1:5050` 200; `https://imaging.apologets.com` 200; `/api/admin/system-monitor` tanpa token 401.
- [x] Sinkronisasi `docs/TASKS.md` — seluruh checkbox Tahap 7 `[x]`; `grep -n "\- \[ \]" docs/TASKS.md` = 0 baris.

> Catatan lingkungan live: backend yang berjalan masih memakai `ENVIRONMENT=development`
> dan `STORAGE_BACKEND=local` sesuai `.env` yang ada (tidak diubah mengikuti aturan
> operasi). Template production dan `docs/DEPLOYMENT.md` menuntut
> `ENVIRONMENT=production` + `STORAGE_BACKEND=s3`; migrasi storage production
> merupakan langkah terpisah setelah backup.