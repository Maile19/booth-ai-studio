# Virtual Exhibition Booth Designer & AI Studio

Booth design web app: tata letak presisi skala nyata (cm) di kanvas, lalu AI eksternal
menyatukan cahaya, bayangan, material, dan estetika pameran menjadi render PNG.

## Stack
- Frontend: Next.js (App Router) + TypeScript + Tailwind CSS + react-konva — `frontend/` (port 5000)
- Backend: FastAPI (Python 3.12, uv) — `backend/` (port 8000)
- DB: SQLite WAL (dev) / PostgreSQL (prod)
- Storage: object storage eksternal (Cloudflare R2 / S3) — tidak menyimpan media di disk VPS
- AI: 100% API eksternal (BGRemoval, ComfyUI/Flux serverless, LoRA training). TIDAK ada model di VPS.

## Struktur
```
docs/        Single Source of Truth (00-09 dari master bundle)
frontend/    Next.js app
backend/     FastAPI app
```

## Menjalankan (dev)
```bash
# backend
cd backend && cp .env.example .env && uv run uvicorn app.main:app --reload --port 8000

# frontend
cd frontend && cp .env.local.example .env.local && npm run dev   # PORT=5000
```

## Aturan keras
Lihat `docs/00-AGENTS.md`. Ringkas: tanpa model AI lokal, tanpa media di disk VPS,
eksekusi bertahap dengan konfirmasi user per fase.
