[00] AGENTS.md — INSTRUKSI & ATURAN WAJIB UNTUK HERMES
Halo Hermes. Dokumen ini adalah Single Source of Truth (gabungan dari AGENTS.md, PRD.md, ARCHITECTURE.md, DATABASE_SCHEMA.md, CANVAS_SPEC.md, AI_PIPELINE.md, API_CONTRACT.md, UI_UX_FLOW.md, DEPLOYMENT_VPS.md, dan TASKS.md).
Aturan Eksekusi Wajib:
1. Opsi Unpack: Jika kamu bekerja di dalam repositori proyek, kamu boleh memecah bagian [01] hingga [09] di bawah ini ke dalam folder /docs/*.md agar struktur repo rapi, atau langsung menggunakannya sebagai referensi utama.
2. Batasan Hardware VPS (KRUSIAL): Aplikasi ini akan dijalankan di VPS 2 vCPU.
DILARANG menjalankan model AI (Stable Diffusion, Flux, ControlNet, LoRA Training, atau Background Removal berat) secara lokal di VPS.
Semua pemrosesan AI WAJIB menggunakan panggilan API eksternal (Serverless GPU seperti RunPod / fal.ai / Replicate / ComfyUI API eksternal).
Semua aset gambar, dataset kurasi, dan hasil render PNG WAJIB disimpan di Object Storage eksternal (Cloudflare R2 / AWS S3 / MinIO eksternal), bukan memenuhi hard disk VPS.
3. Eksekusi Bertahap: Jangan membangun seluruh fase sekaligus dalam satu kali jalan. Mulai dari Fase 1 di bagian [09] TASKS.md, pastikan kode berjalan tanpa error, lalu minta konfirmasi pengguna sebelum lanjut ke Fase 2.
4. Kualitas Kode: Gunakan TypeScript untuk Frontend, Python (FastAPI) untuk Backend, validasi input yang ketat, dan pisahkan environment variables di .env.
