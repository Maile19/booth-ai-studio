### [05] AI_PIPELINE — External GPU Orchestration, Prompt Engine & LoRA Training

#### 1. Prinsip Arsitektur (Strict VPS 2 vCPU)
- **DILARANG** menginstal atau menjalankan library inference lokal (`torch`, `diffusers`, `transformers`, `onnxruntime`, `rembg`, `opencv-python` berat) di VPS.
- Seluruh proses AI berjalan secara **asinkron via HTTP API eksternal** dengan pola **Provider Adapter (`ABC`)** agar mudah diganti antara ComfyUI Serverless (RunPod), fal.ai, Replicate, atau endpoint kustom hanya lewat `.env`.
- **Graceful Dev/Mock Mode:** Jika kredensial API eksternal (`AI_RENDER_API_URL`, `LLM_API_URL`, `LORA_TRAIN_API_URL`, `BG_REMOVAL_API_URL`) belum diisi di `.env`, backend **tidak boleh crash**. Jalankan `MockAdapter` deterministik (misal: menyalin `composite.png` dengan simulasi *lighting filter* ringan via `Pillow` untuk render, dan *template prompt expansion* untuk Hermes Enhancer) serta tandai `mode: "mock"` pada respons agar seluruh alur UI tetap bisa diuji end-to-end di browser nyata.

#### 2. Alur Render Terkunci Koordinat (Coordinate-Locked Synthesis)
1. Frontend mengekspor 3 PNG dari kanvas (`1024 × 768`): `composite.png`, `protection_mask.png`, dan `layout_guide.png`, lalu mengunggahnya via `StorageBackend` dan memicu `POST /api/projects/{project_id}/render`.
2. Backend membuat record `render_jobs` dengan status `queued`, mengurangi kredit user (jika mode produksi), dan melempar pekerjaan ke *background worker* (`FastAPI BackgroundTasks` atau `ARQ/Redis` ringan).
3. **Langkah A — Hermes Prompt Enhancer:**
   - Menggabungkan `prompt_raw` user + dimensi booth (`booth_width_cm × booth_length_cm × booth_height_cm`) + `booth_type` + `lighting_preset` + `trigger_word` dari LoRA aktif.
   - Menghasilkan `prompt_hermes_enhanced` (bahasa Inggris teknis fotografi arsitektur/pameran) + `negative_prompt` standar (`blurry, distorted furniture, floating objects, watermark, text artifacts, bad perspective`).
4. **Langkah B — Dispatch ke External GPU Worker (ComfyUI API / Serverless):**
   - Payload JSON memuat:
     - `prompt`: `prompt_hermes_enhanced`
     - `negative_prompt`: standar
     - `composite_image_url`: URL absolut/signed URL `composite.png`
     - `protection_mask_url`: URL `protection_mask.png`
     - `layout_guide_url`: URL `layout_guide.png`
     - `strictness_level`: `0.0` – `1.0` (default `0.85`; memetakan bobot ControlNet Depth/Canny & kekuatan inpainting agar piksel aset dalam mask tetap utuh dan hanya tepi + bayangan + pencahayaan yang disatukan via relighting/IC-Light)
     - `lora_weights_url` & `lora_strength` (jika `lora_id` dipilih)
     - `output_format`: `"png"`, resolusi target `2048 × 1536` (upscale 2x).
5. **Langkah C — Penyelesaian Job:**
   - Worker menyimpan hasil PNG ke `StorageBackend`, memperbarui `render_jobs` (`status = "done"`, `output_png_url`, `render_time_ms`), atau mencatat `error_message` jika gagal (`status = "failed"`).
   - Frontend memantau progres via polling ringan (`GET /api/render-jobs/{job_id}` tiap 2 detik) atau SSE, lalu menampilkan hasil akhir + tombol unduh **PNG High-Res**.

#### 3. Pipeline Kurasi Referensi & Auto-Captioning
- Admin mengunggah gambar referensi (upload massal/ZIP atau import URL terkendali dengan validasi SSRF — tolak IP lokal/private `127.0.0.1`, `169.254.x.x`, `10.x.x.x`).
- Validasi resolusi minimum (`>= 600×400 px`) menggunakan `Pillow` ringan dan deteksi duplikat via SHA-256 hash.
- Auto-captioning (opsional saat `LLM_VISION_API_URL` aktif; jika tidak, admin bisa isi manual/batch tag) mengisi `style_tags`, `color_palette` (ekstraksi 5 warna dominan via Pillow), dan `caption_text`.

#### 4. Pipeline LoRA Fine-Tuning (Admin AI Trainer Studio)
- Admin memilih kategori (`category_slug`) dan menyeleksi minimal 15 gambar `curated_references` berstatus `approved`.
- Backend mengemas manifest JSON / ZIP dataset melalui `StorageBackend`, membuat record `ai_models_lora` (`training_status = "training"`), lalu mengirim request ke `LORA_TRAIN_API_URL` (RunPod / fal.ai Flux LoRA trainer / Replicate).
- Webhook `POST /api/webhooks/lora-training` (diverifikasi dengan `HMAC-SHA256` header `X-Webhook-Signature`) memperbarui `weights_url` dan mengubah status menjadi `ready` atau `failed`.
