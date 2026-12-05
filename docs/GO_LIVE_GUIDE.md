# GO LIVE GUIDE — Booth AI Studio

Urutan cepat untuk merender aplikasi ke VPS yang sama (backend 8001, frontend 5050,
Nginx 443). Panduan lengkap: `docs/DEPLOYMENT.md`.

## 1. Backend
```bash
cd /home/ubuntu/workspace/booth-ai-studio/backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
# requirements.txt mem-pin opentelemetry-api==1.39.1; jangan jalankan
# `uv lock --upgrade`/`uv sync` yang dapat menggeser pin.

cp .env.example .env
chmod 600 .env
# Isi DATABASE_URL, JWT_SECRET, S3_*, kunci AI. Jangan commit .env.

sudo systemctl stop booth-ai-backend.service
# Backup DB dulu (SQLite): cp -a booth_prod.db booth_prod.db.bak
# atau Postgres: pg_dump -Fc ... > backup.dump
.venv/bin/alembic upgrade head
sudo systemctl start booth-ai-backend.service
curl -sS http://127.0.0.1:8001/api/health
```

## 2. Frontend
```bash
cd /home/ubuntu/workspace/booth-ai-studio/frontend
cp .env.local.example .env.local   # API_INTERNAL_URL=http://127.0.0.1:8001, PORT=5050
npm ci
npm run lint
npm run build
```

## 3. Systemd
```bash
sudo install -m 644 \
  /home/ubuntu/workspace/booth-ai-studio/deploy/systemd/booth-ai-backend.service.example \
  /etc/systemd/system/booth-ai-backend.service
sudo install -m 644 \
  /home/ubuntu/workspace/booth-ai-studio/deploy/systemd/booth-ai-frontend.service.example \
  /etc/systemd/system/booth-ai-frontend.service
sudo systemctl daemon-reload
sudo systemctl enable --now booth-ai-backend.service booth-ai-frontend.service
```

## 4. Nginx + TLS
```bash
sudo install -m 644 \
  /home/ubuntu/workspace/booth-ai-studio/deploy/nginx/booth-ai-studio.conf.example \
  /etc/nginx/sites-available/booth-ai
sudo ln -sf /etc/nginx/sites-available/booth-ai /etc/nginx/sites-enabled/booth-ai
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d imaging.apologets.com
```

## 5. Verifikasi live
```bash
sudo systemctl restart booth-ai-frontend.service && sleep 3
systemctl is-active booth-ai-backend.service booth-ai-frontend.service
curl -i http://127.0.0.1:8001/api/health
curl -sS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:5050
curl -sS -o /dev/null -w "%{http_code}\n" https://imaging.apologets.com
curl -sS -o /dev/null -w "Admin auth guard (expect 401): %{http_code}\n" \
  http://127.0.0.1:8001/api/admin/system-monitor
```

Catatan: ganti `imaging.apologets.com` dan jalur sertifikat bila domain lain.
Pastikan 8001/5050 tetap bind `127.0.0.1`; firewall hanya 80/443/22.