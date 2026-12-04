### [04] CANVAS_SPEC — Precision Interactive Canvas Editor

#### 1. Library & Aturan Build (Wajib untuk VPS 2 vCPU)
- Gunakan **`konva` + `react-konva`** sepenuhnya di sisi browser (*client-side*).
- **WAJIB** load komponen kanvas menggunakan `next/dynamic(..., { ssr: false })` agar `npm run build` tidak memanggil native `node-canvas` di server VPS.
- Pastikan seluruh kalkulasi render kanvas dan ekspor 3 peta berjalan di browser (0 beban CPU/RAM tambahan pada server).

#### 2. Sistem Koordinat & Skala Metrik (Deterministic Stage)
- Gunakan **Virtual Stage Resolution** tetap agar koordinat piksel (`pos_x_px`, `pos_y_px`) selalu konsisten di semua ukuran layar monitor:
  - Lebar virtual stage default: `1024 px`, tinggi virtual stage: `768 px` (tampilan rasio 4:3, di-scale secara visual agar pas dengan container layar memakai CSS/Konva Stage scale).
- **Area Ruang Booth & Auto-Scaling:**
  - Definisikan area kerja booth di dalam virtual stage (misal lebar kerja efektif `860 px` di tengah stage untuk merepresentasikan `booth_width_cm`).
  - Rumus skala: `pxPerCm = effectiveBoothWidthPx / project.booth_width_cm`.
  - Contoh untuk booth $300\text{ cm}$: `pxPerCm = 860 / 300 ≈ 2.867 px/cm`.
  - Saat user menambahkan/menyeret aset dari sidebar ke kanvas, hitung ukuran awal otomatis berdasarkan dimensi fisik aset:
    - `initialWidthPx = Math.max(24, asset.dim_length_cm * pxPerCm)`
    - `initialHeightPx` dihitung mempertahankan rasio asli gambar (atau mengacu `asset.dim_height_cm * pxPerCm` dengan toggle *Keep Aspect Ratio*).
- **Grid & Penggaris Metrik:**
  - Tampilkan penggaris/grid dalam satuan **cm / meter** (garis mayor tiap `50 cm` atau `100 cm`, garis minor tiap `10 cm`).
  - Sediakan toggle **Show/Hide Grid** dan **Snap to Grid** (default off saat micro-nudge agar tidak mengganggu pergeseran 1px).

#### 3. Struktur Layer Konva (Urutan dari Bawah ke Atas)
1. **`BackgroundLayer`**:
   - Warna/backdrop netral studio pameran atau gambar referensi booth jika sudah dipilih (`reference_id`), dilengkapi garis batas lantai/dinding sesuai ukuran booth.
2. **`AssetsLayer`**:
   - Seluruh aset milik user yang sudah ditempatkan (`canvas_placements`), diurutkan berdasarkan `z_index` menaik.
   - Menggunakan gambar `asset.nobg_png_url || asset.original_url` dengan `crossOrigin="anonymous"` agar aman saat ekspor `toDataURL` (tidak kena tainted canvas CORS).
3. **`OverlayUILayer` (Non-Exportable)**:
   - Grid metrik, penggaris, label ukuran cm, indikator gembok (*lock badge*), dan Konva `Transformer` untuk resize/rotate.
   - Layer ini **wajib disembunyikan otomatis** saat melakukan ekspor gambar.

#### 4. Interaksi Kanvas & Micro-Nudge Presisi
- **Drag & Drop dari Sidebar Aset:** User bisa klik tombol "+ Tambah ke Kanvas" atau drag aset dari daftar aset kiri langsung ke kanvas.
- **Select / Deselect:** Klik aset untuk memilih, klik area kosong atau tekan `Esc` untuk batal pilih.
- **Keyboard Micro-Nudge** (aktif jika aset terpilih, `is_locked === false`, dan fokus tidak sedang di `<input>` / `<textarea>`):
  - `ArrowUp / Down / Left / Right` → geser **`1 px`**
  - `Alt + Arrow` → geser **`2 px`** (WAJIB `e.preventDefault()` agar `Alt+Left/Right` tidak memicu tombol Back/Forward browser)
  - `Shift + Arrow` → geser **`10 px`**
  - `Delete / Backspace` → hapus penempatan aset dari kanvas (dengan konfirmasi atau bisa di-Undo).
- **On-Screen Micro-Nudge D-Pad (di Panel Inspector):**
  - Sediakan pilihan step (`1px` | `2px` | `10px`) + tombol panah Atas/Bawah/Kiri/Kanan langsung di UI untuk pengguna mouse/tablet atau jika shortcut OS bentrok.
- **Undo / Redo:**
  - Riwayat state klien minimal 30 langkah (`Ctrl+Z` / `Ctrl+Shift+Z` / `Ctrl+Y`) + tombol Undo/Redo di toolbar atas.

#### 5. Panel Inspector (Sidebar Kanan)
Saat sebuah item di kanvas dipilih, tampilkan kontrol dua arah (*two-way binding*):
- Nama aset + dimensi fisik asli (`P × L × T cm`).
- Input numerik presisi: `X (px)`, `Y (px)`, `Width (px)`, `Height (px)`, `Scale`, `Rotation (°)`.
- Kontrol Layer (`z_index`): *Bring to Front*, *Bring Forward*, *Send Backward*, *Send to Back*.
- Tombol **Flip Horizontal** (`flip_x`).
- Tombol **Lock Position** (`is_locked`):
  - Jika terkunci: `draggable={false}`, `Transformer` lepas/tidak muncul, keyboard nudge & tombol hapus dinonaktifkan, input numerik disabled, tampilkan ikon gembok di daftar layer & sudut item.
- Tombol **Duplikat** & **Hapus dari Kanvas**.

#### 6. Ekspor 3 Peta Kanvas (Persiapan Pipeline AI Tahap 4)
Buat modul utilitas `exportCanvasMaps(stageRef, placements)` yang berjalan di browser pada resolusi virtual `1024 × 768` (menyembunyikan `OverlayUILayer` sementara) untuk menghasilkan 3 file PNG:
1. **`composite.png`**: Gabungan `BackgroundLayer` + `AssetsLayer`.
2. **`protection_mask.png`**: Latar hitam pekat (`#000000`) dengan siluet putih pekat (`#FFFFFF`) tepat di area piksel aset yang ditempatkan (gunakan offscreen canvas dengan `globalCompositeOperation = 'source-in'` untuk mengisi piksel non-transparan aset menjadi putih murni agar presisi mengikuti kontur PNG transparan).
3. **`layout_guide.png`**: Peta panduan tata letak (latar abu-abu gelap, batas dimensi booth, dan bounding box tiap item yang diarsir tingkat terang berdasarkan `z_index` / posisi kedalaman Y) untuk referensi ControlNet.

Sertakan tombol **"Preview 3 Peta Ekspor"** di toolbar kanvas (membuka modal menampilkan `composite.png`, `protection_mask.png`, `layout_guide.png` + tombol unduh PNG langsung) agar bisa diverifikasi nyata di browser sekarang.

#### 7. Endpoint Backend untuk Tahap 3 (Sinkron dengan `DATABASE_SCHEMA.md`)
Implementasikan endpoint CRUD berikut pada FastAPI (`port 8001`) dengan validasi ketat (Pydantic `extra="forbid"`):
- `GET /api/projects/{project_id}/placements` → daftar penempatan aset proyek beserta metadata aset terkait.
- `POST /api/projects/{project_id}/placements` → simpan penempatan aset baru di kanvas.
- `PATCH /api/projects/{project_id}/placements/{placement_id}` → update posisi (`pos_x_px`, `pos_y_px`), `width_px`, `height_px`, `scale_ratio`, `rotation_deg`, `z_index`, `flip_x`, `is_locked`.
- `DELETE /api/projects/{project_id}/placements/{placement_id}` → hapus penempatan aset.
- `PUT /api/projects/{project_id}/canvas-state` → simpan `canvas_json_state` & `lighting_preset`.
- Gunakan **debounced auto-save (400 ms)** setelah drag/nudge selesai + tombol **Simpan Manual** dengan indikator status (*Menyimpan... / Tersimpan*).

---

### Kriteria Selesai Tahap 3 (Wajib Verifikasi di Browser Nyata)
1. Di halaman `/projects/{id}`, kanvas editor `react-konva` terbuka tanpa error SSR maupun console error, terintegrasi dengan daftar aset yang sudah diupload.
2. Tambah minimal 2 aset ke kanvas → cek auto-scaling proporsional → uji drag, rotate, flip, z-index.
3. Uji micro-nudge `1px`, `2px`, `10px` (via keyboard dan D-Pad) → koordinat X/Y berubah tepat sesuai angka dan tersimpan setelah halaman di-refresh (`F5`).
4. Uji **Lock Position** → item benar-benar tidak bisa digeser atau dihapus saat terkunci.
5. Uji modal **"Preview 3 Peta Ekspor"** → ketiga gambar (`composite`, `protection_mask`, `layout_guide`) ter-render sempurna (`naturalWidth > 0`, bukan blank/hitam semua) dan PNG bisa diunduh.
6. `npm run lint` dan `npm run build` sukses exit 0, laporkan hasilnya.
