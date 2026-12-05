# Deployment Production — Booth AI Studio

Panduan ringkas untuk VPS 2 vCPU yang menjalankan Booth AI Studio:
Next.js (frontend) di `127.0.0.1:5050`, FastAPI (backend) di `127.0.0.1:8001`,
dan Nginx sebagai reverse proxy + TLS. Port aplikasi **tidak** dibuka ke publik;
hanya Nginx (80/443) yang listen.

> Runbook ini menggantikan variabel yang sudah usang di `docs/08-DEPLOYMENT_VPS.md`
> (port 5000/8000, `APP_ENV`, `LOCAL_MEDIA_DIR`, `R2_*`). Untuk deploy baru,
> gunakan file di `deploy/` dan template `.env.example`.

---

## 1. Arsitektur layanan

```
Client
  │  HTTPS 443
  ▼
Nginx (imaging.apologets.com)
  ├── /            → Next.js  (127.0.0.1:5050)  ── SSR / RSC / client
  ├── /api/*       → FastAPI  (127.0.0.1:8001)  ── proses bisnis + AI client
  └── /media/*     → FastAPI  (127.0.0.1:8001)  ── hanya STORAGE_BACKEND=local
```

- **Backend:** FastAPI + Uvicorn, 2 worker, `--limit-concurrency 40` untuk menjaga RAM
  di bawah 600 MB. SQLite WAL (single-VPS) atau PostgreSQL (multi-writer/HA).
- **Frontend:** Next.js standalone/`next start` di port 5050. `/api/*` di-proxy ulang
  ke backend, jadi klien memakai path relatif dan tidak perlu CORS ekstra ke browser.
- **Storage:** object storage eksternal (Cloudflare R2 / S3-compatible). `STORAGE_BACKEND=local`
  **ditolak saat `ENVIRONMENT=production`** oleh fail-closed storage factory.
- **AI:** 100% API eksternal (BG Removal, Replicate/GPU render, LoRA training).
  Tidak ada model di VPS. Set `AI_RENDER_FORCE_MOCK=true` bila belum ingin memanggil
  biaya/GPU eksternal.

Persyaratan: Python 3.12, Node 20/22, Nginx, Certbot, dan swap 2 GB bila RAM fisik < 4 GB.

---

## 2. Install backend (venv + pin dependency)

```bash
cd /home/ubuntu/workspace/booth-ai-studio/backend
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip

# Pakai requirements.txt, BUKAN `uv sync` yang dapat menggeser pin.
.venv/bin/python -m pip install -r requirements.txt
```

> **Pin `opentelemetry-api==1.39.1`.** `requirements.txt` mem-pin versi ini.
> Jangan jalankan `uv lock --upgrade` / `uv sync` tanpa memeriksa ulang lock:
> lock dapat membawa versi lain dan mengubah dependency observability. Jika memakai
> uv, gunakan `uv pip install -r requirements.txt` agar pin di `requirements.txt`
> terus dipakai, lalu verifikasi:
> ```bash
> .venv/bin/python -m pip show opentelemetry-api | grep Version
> # expected: Version: 1.39.1
> ```

Konfigurasi:

```bash
cd /home/ubuntu/workspace/booth-ai-studio/backend
cp .env.example .env
chmod 600 .env
# Isi nilai nyata: JWT_SECRET, DATABASE_URL, S3_*, kunci API AI, dll.
# Jangan commit .env dan jangan menampilkannya di log/screenshot.
```

Untuk deployment service systemd, salin template root ke
`/etc/booth-ai-studio/backend.env` (mode `600`, owner `ubuntu`) dan hapus baris
variabel frontend yang tidak dipakai. Unit backend memakai
`EnvironmentFile=/etc/booth-ai-studio/backend.env` dan `API_PORT` untuk
`--port ${API_PORT}`.

---

## 3. Migrasi database Alembic (selalu backup dulu)

**Prasyarat:** hentikan backend sebelum memigrasi SQLite agar file DB tidak
tertulis saat copy.

```bash
cd /home/ubuntu/workspace/booth-ai-studio/backend
sudo systemctl stop booth-ai-backend.service

# Backup SQLite (aman untuk single writer):
STAMP=$(date +%Y%m%d-%H%M%S)
cp -a booth_prod.db "booth_prod.db.$STAMP.bak" 2>/dev/null || true
sqlite3 booth_prod.db ".backup 'booth_prod.db.$STAMP.bak'" 2>/dev/null || true

# Backup Postgres (jika dipakai):
# pg_dump -Fc -h 127.0.0.1 -U booth booth_ai > /var/backups/booth_ai_$STAMP.dump

.venv/bin/alembic current          # pastikan posisi migrasi saat ini
.venv/bin/alembic upgrade head     # terapkan migrasi
.venv/bin/alembic current          # verifikasi pada head

sudo systemctl start booth-ai-backend.service
curl -sS http://127.0.0.1:8001/api/health
```

Jika migrasi bermasalah: hentikan service, kembalikan file backup ke nama DB,
`alembic downgrade -1` hanya bila head yang lama benar-benar mendukung, lalu start.

---

## 4. Replicate / AI render & mock toggle

Isi kredensil di `backend/.env` (atau `/etc/booth-ai-studio/backend.env`):

```dotenv
# Canonical untuk render GPU/backend ini (alias AI_RENDER_* juga didukung
# untuk render, tetapi GPU_* diprioritaskan bila keduanya terisi).
GPU_RENDER_API_URL=owner/model:version
GPU_RENDER_API_KEY=<REPLICATE_API_KEY>
BG_REMOVAL_API_URL=bria/remove-background
BG_REMOVAL_API_KEY=<BG_REMOVAL_API_KEY>
```

- `AI_RENDER_FORCE_MOCK=true` → render memakai `MockRenderAdapter`, tanpa jaringan/GPU.
  Cocok untuk smoke test dan VPS yang belum punya kunci. Tidak menghasilkan hasil
  visual produksi.
- `AI_RENDER_FORCE_MOCK=false` → memanggil provider riil. Pastikan URL/key valid,
  CORS origin benar, dan `STORAGE_BACKEND` menunjuk object storage (bukan `local`).
- `BOOTH_ALLOW_PRIVATE_URLS=true` hanya untuk development/allowlist URL private.
  Jangan aktifkan di production: ini membuka celah SSRF kalau parameter URL
  dapat dikontrol pengguna.

Setelah mengubah env, restart backend:

```bash
sudo systemctl restart booth-ai-backend.service
journalctl -u booth-ai-backend.service -n 50 --no-pager
```

---

## 5. Frontend (build + systemd)

```bash
cd /home/ubuntu/workspace/booth-ai-studio/frontend
cp .env.local.example .env.local
# Isi API_INTERNAL_URL=http://127.0.0.1:8001 dan PORT=5050.
npm ci
npm run lint
npm run build
```

`API_INTERNAL_URL` dibaca `next.config.ts` **saat build**; pastikan sudah benar
sebelum `npm run build`. `NEXT_PUBLIC_API_URL` opsional: kosongkan untuk memakai
rewrite relatif `/api` (default). `NEXT_PUBLIC_*` di-inline saat build, jadi
perubahan butuh rebuild + restart frontend.

Lalu pasang unit contoh:

```bash
sudo install -m 644 \
  /home/ubuntu/workspace/booth-ai-studio/deploy/systemd/booth-ai-frontend.service.example \
  /etc/systemd/system/booth-ai-frontend.service
sudo systemctl daemon-reload
sudo systemctl enable --now booth-ai-frontend.service
```

---

## 6. Nginx + TLS

```bash
sudo install -m 644 \
  /home/ubuntu/workspace/booth-ai-studio/deploy/nginx/booth-ai-studio.conf.example \
  /etc/nginx/sites-available/booth-ai
sudo ln -sf /etc/nginx/sites-available/booth-ai /etc/nginx/sites-enabled/booth-ai
sudo nginx -t && sudo systemctl reload nginx
```

Contoh config memakai `server_name imaging.apologets.com` dan sertifikat
Certbot. Sesuaikan nama domain/jalur sertifikat bila berbeda. Untuk SSL baru:

```bash
sudo certbot --nginx -d imaging.apologets.com
```

Pastikan firewall hanya membuka 22 (SSH), 80, dan 443; 5050/8001 harus tetap
di `127.0.0.1`.

---

## 7. Restart, health check, dan log

```bash
sudo systemctl restart booth-ai-frontend.service
sleep 3
systemctl is-active booth-ai-backend.service booth-ai-frontend.service

curl -i http://127.0.0.1:8001/api/health
curl -sS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:5050
curl -sS -o /dev/null -w "%{http_code}\n" https://imaging.apologets.com
curl -sS -o /dev/null -w "Admin auth guard (expect 401): %{http_code}\n" \
  http://127.0.0.1:8001/api/admin/system-monitor

journalctl -u booth-ai-backend.service -u booth-ai-frontend.service -n 100 --no-pager
```

Health backend mengembalikan `status: ok` bila proses hidup dan database
terjangkau. Frontend harus `200`/redirect HTTPS; admin monitor tanpa token
harus `401`.

---

## 8. Checklist keamanan sebelum publik

- [ ] `.env` dan file env systemd: `chmod 600`, owner aplikasi; tidak ada di Git.
- [ ] `ENVIRONMENT=production`, `DEBUG=false`.
- [ ] `STORAGE_BACKEND=s3` (bukan `local`) di production.
- [ ] `BOOTH_ALLOW_PRIVATE_URLS=false` kecuali memang perlu.
- [ ] `CORS_ORIGINS` hanya domain resmi (tanpa `*` bila pakai credentials).
- [ ] Kunci AI/Replicate dibatasi scope/rotation; tidak ditulis ke log.
- [ ] Nginx hanya expose 80/443; 8001/5050 bind `127.0.0.1`.
- [ ] Backup DB terjadwal + restore pernah diuji.
- [ ] `opentelemetry-api` tetap `1.39.1` (jangan tersengol upgrade lock).