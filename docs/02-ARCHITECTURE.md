[02] ARCHITECTURE.md — ARSITEKTUR VPS-LITE (2 vCPU)
Dirancang agar hemat RAM dan CPU di VPS utama:
Frontend: Next.js (App Router, TypeScript, Tailwind CSS)
Interactive Canvas: react-konva (Konva.js) untuk performa tinggi, drag-and-drop, micro-nudge, dan ekspor layer/mask.
AR Preview: <model-viewer> / WebXR berbasis browser.
Backend API: FastAPI (Python 3.11+) — ringan, asinkron, cocok untuk orkestrasi API AI.
Database: PostgreSQL (atau SQLite dengan mode WAL untuk tahap MVP ultra-ringan).
Queue / Background Jobs: Redis + ARQ / Celery (atau FastAPI BackgroundTasks + Webhook untuk menghemat RAM).
File & Image Storage: Cloudflare R2 / S3 Compatible Storage (zero egress fee).
External AI Services:
Background Removal: API BiRefNet / RMBG.
Image Generation & Relighting: Serverless ComfyUI (RunPod / fal.ai) menjalankan Flux.1/SDXL + ControlNet + IC-Light + Custom LoRA.
LoRA Training: API Training eksternal (Replicate / fal.ai / RunPod Kohya_ss).
Web Server & Process Manager: Nginx (Reverse Proxy + SSL Certbot) + PM2 / Systemd (lebih hemat RAM dibanding menjalankan banyak container Docker berat di 2 vCPU).
