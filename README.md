# Virtual Exhibition Booth Designer & AI Studio

Booth design web app: tata letak presisi skala nyata (cm) di kanvas, lalu AI eksternal
menyatukan cahaya, bayangan, material, dan estetika pameran menjadi render PNG.

## Stack
- Frontend: Next.js (App Router) + TypeScript + Tailwind CSS + react-konva — `frontend/` (port 5050)
- Backend: FastAPI (Python 3.12, uv) — `backend/` (port 8001)
- DB: SQLite WAL (dev/single-VPS) / PostgreSQL (multi-writer/prod skala lebih besar)
- Storage: object storage eksternal (Cloudflare R2 / S3) — tidak menyimpan media di disk VPS
- AI: 100% API eksternal (BGRemoval, Replicate/GPU serverless, LoRA training). TIDAK ada model di VPS.

## Struktur
```
docs/        Single Source of Truth (00-09, DEPLOYMENT.md, TASKS.md)
frontend/    Next.js app
backend/     FastAPI app
deploy/      Template systemd & Nginx (tanpa secret)
```

## Menjalankan (dev)
```bash
# backend
cd backend && cp .env.example .env && uv run uvicorn app.main:app --reload --port 8001

# frontend
cd frontend && cp .env.local.example .env.local && npm run dev   # port 5050
```

## Deployment produksi (ringkas)

Arsitektur: `Client → Nginx :443 → Next.js :5050 → /api/* & /media/* → FastAPI :8001`.
Port 5050/8001 hanya bind `127.0.0.1`; hanya Nginx (80/443) exposed. Database SQLite WAL
atau PostgreSQL; media wajib object storage R2/S3 (bukan `local` di production). AI 100%
eksternal; tidak ada model di VPS.

1. **Backend venv & dependency pin**
   ```bash
   cd backend
   python3.12 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```
   `requirements.txt` mem-pin **`opentelemetry-api==1.39.1`**. Jangan jalankan
   `uv lock --upgrade` / `uv sync` yang dapat menggeser pin; verifikasi dengan
   `.venv/bin/python -m pip show opentelemetry-api` (harus `1.39.1`).
2. **Konfigurasi**: `cp backend/.env.example backend/.env`, `chmod 600 backend/.env`,
   lalu isi `JWT_SECRET`, `DATABASE_URL`, `S3_*`, kunci AI. File `.env` tidak ikut Git.
3. **Migrasi Alembic dengan backup DB**: stop backend → backup SQLite (`sqlite3 .backup`)
   atau Postgres (`pg_dump -Fc`) → `.venv/bin/alembic upgrade head` → start backend →
   cek `/api/health`.
4. **Replicate / AI render**: isi `GPU_RENDER_API_URL`+`GPU_RENDER_API_KEY`
   (atau `BG_REMOVAL_*`) dan set `AI_RENDER_FORCE_MOCK=true` untuk mock/tanpa biaya,
   `false` untuk render riil. `BOOTH_ALLOW_PRIVATE_URLS` harus `false` di production.
5. **Frontend**: `npm ci && npm run build` (dengan `API_INTERNAL_URL` benar saat build),
   lalu pasang template `deploy/systemd/*.example` dan `deploy/nginx/booth-ai-studio.conf.example`.
6. **Restart & health**:
   ```bash
   sudo systemctl restart booth-ai-backend.service booth-ai-frontend.service
   systemctl is-active booth-ai-backend.service booth-ai-frontend.service
   curl -i http://127.0.0.1:8001/api/health
   curl -sS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:5050
   ```

Panduan lengkap (backup, Alembic, Nginx/TLS, rollback, checklist keamanan):
lihat **`docs/DEPLOYMENT.md`**. Untuk urutan cepat, lihat `docs/GO_LIVE_GUIDE.md`.

## Aturan keras
Lihat `docs/00-AGENTS.md`. Ringkas: tanpa model AI lokal, tanpa media di disk VPS,
eksekusi bertahap dengan konfirmasi user per fase.