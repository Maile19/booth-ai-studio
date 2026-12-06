# BOOTH AI STUDIO — KNOWLEDGE BASE (`imaging.apologets.com`)

Dokumen teknis dan operasional lengkap hasil audit langsung terhadap `frontend/` (termasuk `frontend/public/guide.html`) dan `backend/` Booth AI Studio. Dirancang sebagai **Knowledge File** untuk **Google Gemini Gems** dan **ChatGPT Custom GPT**.

---

## 1. Arsitektur Sistem & Alur Data

Booth AI Studio (`imaging.apologets.com`) memadukan **Kanvas 2D Skala Nyata (`react-konva`)** dengan **Spatial Prompt Compiler (`spatial_prompt_compiler.py`)** serta pipeline **External AI Rendering** (Replicate Predictions API seperti Flux 1.1 Pro atau endpoint GPU HTTP kustom, dengan `MockRenderAdapter` berbasis Pillow sebagai fallback deterministik).

```text
[1. Setup Proyek] (Dimensi cm + Tipe Bukaan)
        │
        ▼
[2. Curated Reference] ──► Style DNA (taksonomi 5 dimensi + prompt_blueprint + Brand-Clean Invariant)
        │
        ▼
[3. Upload Aset] ────────► Validasi JPG/PNG/WEBP (≤10 MB, ≤40 MP)
        │                   ├─► ✨ Deteksi AI (Vision Gateway → fallback Keyword DB)
        │                   └─► External BG Removal (bria/remove-background / BiRefNet/RMBG → nobg_png_url)
        ▼
[4. Kanvas 2D 1024×768] ─► Penempatan aset (cm → px) + z_index + rotasi + flip + lock
        │                   └─► Live Lighting & Ambience (Preset + Intensity, Warmth, Ambience)
        ▼
[5. Ekspor 3 Peta + Spatial Prompt Compiler]
        ├─► composite.png        (BackgroundLayer + AssetsLayer, tanpa grid/HUD)
        ├─► protection_mask.png  (Latar #000000 + siluet alfa #FFFFFF dengan feather ~2%)
        ├─► layout_guide.png     (Batas booth #8fd3ff + bbox grayscale ber-z-index untuk ControlNet)
        └─► Spatial Prompt       (Reference DNA + Spatial Manifest + Lighting + Strict Preservation + User Prompt)
        ▼
[6. AI Render Studio] ───► ⚡ Enhance Prompt (Hermes) ─► 🖼️ Generate Final PNG ─► Download PNG / Export PDF Layout
```

### Komponen Kunci Arsitektur
1. **Reference Style DNA**: Referensi kurasi (`CuratedReference`) menyuplai gaya arsitektur, material, struktur rangka, profil cahaya, dan `prompt_blueprint` ke `BackgroundLayer` (opacity `0.6` di kanvas) serta ke compiler prompt.
2. **2D Spatial Canvas (`1024 × 768 px`)**: Lebar area kerja efektif booth selalu **`860 px`** (margin kiri-kanan **`82 px`**). Koordinat disimpan konsisten di database tanpa terpengaruh ukuran layar perangkat.
3. **6 Physical Placement Zones**: Setiap aset terhubung ke salah satu dari 6 zona fisik (`floor`, `wall`, `ceiling`, `tabletop`, `structural`, `flexible`) yang dikompilasi menjadi instruksi fisika 3D.
4. **Lighting & Mood**: Preset atmosfer + 3 slider (`Intensity`, `Warmth`, `Ambience`) yang memengaruhi pratinjau kanvas secara langsung dan diterjemahkan ke parameter temperatur warna (Kelvin) serta rasio key/fill light oleh compiler.
5. **Strict Object Preservation (`0–100%`)**: Mengontrol seberapa ketat model AI mempertahankan siluet, proporsi, posisi, warna, dan material objek dari `protection_mask.png` dan direktif teks.
6. **Indikator Status Spatial Grounding (`✨ AI Render Studio`)**:
   - `Reference Style DNA + Spatial Zones aktif` (referensi dipilih & ≥ 1 aset terpasang di kanvas)
   - `Reference Style DNA aktif` (referensi dipilih, belum ada aset di kanvas)
   - `Spatial Zones aktif × N` (aset terpasang pada `N` zona, tanpa referensi)
   - `Tanpa spatial grounding` (belum ada referensi maupun aset terpasang di kanvas)

---

## 2. SOP Produksi A-to-Z (Layar, Label UI & Aksi Berurutan)

### Langkah 1 — Login (`/login`)
1. Buka `https://imaging.apologets.com/login`.
2. Isi kolom **`Email`** dan **`Password`**, lalu klik **`Login`**.
3. Sesi token disimpan di browser. Akun admin diarahkan ke `/admin`; akun pengguna standar diarahkan ke Dashboard `/` (jika mengakses `/admin` sebagai non-admin akan muncul `"Access Denied: Admin only"` lalu dialihkan ke `/`).

### Langkah 2 — Dashboard & Setup Proyek Baru (`/`, `/projects/new`)
1. Di halaman utama Dashboard (`/`), klik **`Buat project booth`** (atau klik kartu proyek yang sudah ada).
2. Di halaman **Setup Dimensi Booth** (`/projects/new`):
   - Isi **`Nama project`** (maks `120` karakter; jika dikosongkan otomatis menjadi `"Booth Tanpa Judul"`).
   - Pilih **`Ukuran booth`**:
     | Preset / Mode | `Panjang (P)` (`booth_width_cm`) | `Lebar (L)` (`booth_length_cm`) | `Tinggi (T)` (`booth_height_cm`) | Luas Lantai |
     | :--- | :--- | :--- | :--- | :--- |
     | **`3 × 3 m`** (default) | `300 cm` | `300 cm` | `250 cm` | `9.0 m²` |
     | **`3 × 6 m`** | `300 cm` | `600 cm` | `250 cm` | `18.0 m²` |
     | **`6 × 6 m`** | `600 cm` | `600 cm` | `300 cm` | `36.0 m²` |
     | **`Custom`** | `50 – 3000 cm` | `50 – 3000 cm` | `100 – 800 cm` | Otomatis |
   - Pilih **`Tipe bukaan`** (menentukan sisi terbuka tanpa dinding penuh):
     - **`Inline`**: Terbuka di satu sisi depan (`bottom`).
     - **`Corner`**: Dua sisi terbuka (sudut: `bottom` + `right`).
     - **`Peninsula`**: Tiga sisi terbuka (`bottom` + `left` + `right`).
     - **`Island`**: Empat sisi terbuka (`top`, `bottom`, `left`, `right`).
   - Cek ringkasan real-time: `luas lantai (m²) · volume (m³) · keliling bukaan (m)`.
3. Klik **`Buat project`** untuk masuk ke workspace proyek (`/projects/[id]`).

### Langkah 3 — Memilih Referensi & Style DNA (Modal `Pilih Referensi`)
1. Di bar referensi bawah kanvas, klik **`Pilih Referensi`** (jika sudah terpasang, tersedia tombol **`Ganti`** dan **`Hapus`**).
2. Di dalam modal **`Pilih Referensi`**:
   - Pilih tab pill **Style** (`Semua` atau 9 gaya kurasi beserta jumlah item disetujui).
   - Saring dengan dropdown **`Layout`**, **`Struktur`**, **`Industri`**, **`Ukuran`**, dan **`Pencahayaan`**.
   - Atau ketik kata kunci di kotak **`Cari caption, tag, atau blueprint… (300 ms)`**. Klik **`Reset Filter`** untuk mengulang filter.
3. Klik kartu referensi (atau tombol **`Terapkan Referensi`**) untuk memasangnya ke `BackgroundLayer` kanvas.
4. Jika referensi memiliki `lighting_profile` yang terpetakan ke salah satu preset kanvas (`expo_daylight`, `warm_boutique`, `dramatic_spotlight`, `neon_futuristic`), tombol **`Sinkron Cahaya`** akan muncul — klik untuk menyamakan preset pencahayaan secara otomatis.

### Langkah 4 — Upload Aset & Penentuan Zona (Panel `Upload aset item` di `/projects/[id]`)
1. Di bagian bawah workspace (sebelah kanan **`Denah skala`**), temukan panel **`Upload aset item`**.
2. Pada **`Foto barang *`**, klik **`Pilih file atau tarik ke sini`** (mendukung **`JPG / PNG / WEBP`**, maks **`10 MB`**, maks **`40 MP`**).
3. Saat file dipilih, **`✨ Deteksi AI`** berjalan otomatis (timeout `15 detik`; dapat dipicu ulang lewat tombol **`✨ Deteksi AI`**). Jika gagal/timeout, muncul catatan `"Auto-detect gagal — lanjutkan manual."` atau `"Auto-detect timeout — lanjutkan manual."`.
4. Periksa dan koreksi seluruh field:
   - **`Nama barang`** (maks `120` karakter, placeholder `"Kursi Futura"`).
   - **`Kategori`** (8 kategori kanonik; mengganti kategori otomatis mengisi zona default-nya).
   - **`Zona Penempatan`** (6 zona fisik; dapat diubah manual).
   - **`Dimensi fisik asli *`**: **`Panjang`**, **`Lebar`**, **`Tinggi`** dalam `cm` (semua wajib `> 0`).
   - **`Harga satuan (opsional)`** dalam `Rp` (kelipatan `1000`, dipakai untuk perhitungan RAB di `Export PDF Layout`).
5. Klik **`Upload aset`** (menjadi **`Mengunggah…`** saat diproses).
   - Backend memvalidasi isi gambar lewat Pillow (`sniff_image`), menyimpan file asli, dan memanggil API eksternal background removal (`bria/remove-background` / BiRefNet/RMBG).
   - Kartu aset muncul di grid **`Aset`** dengan label kategori · zona, badge **`AI`** (jika auto-classified), status **`bg dihapus`** atau **`bg asli`**, persentase luas lantai, serta tombol **`Edit`** (mengubah `Kategori` & `Zona Penempatan` lewat `Simpan`/`Batal`) dan **`hapus`**.
   - Filter grid aset tersedia lewat pill **`Semua`** atau pill per kategori.

### Langkah 5 — Menyusun Kanvas 2D (`CanvasWorkspace`)
1. Di tray **`Aset siap ditempatkan`**, klik **`+ Kanvas`** (menaruh aset di tengah booth) atau **seret (drag & drop)** kartu ke titik target di kanvas.
2. Toolbar atas kanvas:
   - **`↶ Undo`** (`Ctrl+Z`) / **`Redo ↷`** (`Ctrl+Shift+Z` / `Ctrl+Y`) — hingga `30` langkah riwayat.
   - Centang **`Grid`** (grid minor `10 cm`, grid mayor `100 cm` + penggaris metrik `0m`, `1m`, ...) dan **`Snap`** (snap posisi ke kelipatan `10 cm`).
   - Indikator autosave (debounce `400 ms`): `Idle`, `Belum tersimpan`, `Menyimpan…`, `Tersimpan`, `Gagal menyimpan`, dan tombol manual **`Simpan`**.
   - **`Export PDF Layout`**: mengunduh `booth-layout-<project_id>.pdf` berisi denah, daftar aset terpasang, dan estimasi RAB.
   - **`Preview 3 Peta`**: membuka modal untuk meninjau, mengunduh, atau menyalin ke clipboard **`composite.png`**, **`protection_mask.png`**, dan **`layout_guide.png`**.
3. Klik aset di kanvas untuk mengedit via **`Inspector`** (kolom kanan):
   - Input angka: **`X (px)`**, **`Y (px)`**, **`Width (px)`**, **`Height (px)`**, **`Scale`**, **`Rotation (°)`**.
   - **`Micro-nudge`**: pilih pijakan **`1px`**, **`2px`**, atau **`10px`** dan klik panah `↑ ← ↓ →` (shortcut: `Arrow` = 1px, `Alt+Arrow` = 2px, `Shift+Arrow` = 10px, `Esc` = batal pilih, `Delete`/`Backspace` = hapus).
   - Urutan layer (`z_index`): **`Bring to Front`**, **`Bring Forward`**, **`Send Backward`**, **`Send to Back`**.
   - Kontrol item: **`Flip Horizontal`** / **`Unflip`**, **`Lock Position`** / **`🔒 Terkunci`**, **`Duplikat`**, **`Hapus`**.
   - *Catatan Penting*: Saat item berstatus **`🔒 Terkunci`**, drag, edit angka Inspector, micro-nudge, dan tombol **`Hapus`** dikunci/dinonaktifkan — buka kuncinya terlebih dahulu jika ingin memindahkan atau menghapus.

### Langkah 6 — Lighting & Mood
1. Pada panel **`Live Lighting & Ambience`** (tepat di bawah kanvas):
   - Pilih preset: **`Expo Daylight`**, **`Warm Boutique`**, **`Dramatic Spotlight`**, atau **`Neon Futuristic`**.
   - Atur 3 slider: **`Intensity`** (`0.00 – 2.00`), **`Warmth`** (`0.00 – 1.00`), **`Ambience`** (`0.00 – 1.00`).
   - Status penyimpanan di pojok kanan panel menampilkan `Siap`, `Menyimpan…`, `Tersimpan`, atau `Gagal menyimpan`.
2. Pada panel **`✨ AI Render Studio`**, dropdown **`Lighting Preset`** (`Expo Bright (5500K Studio)`, `Warm Gallery (3200K Tungsten)`, `Tech Neon (Cyber Blue/Magenta)`, `Daylight Atrium (Natural Rays)`) terhubung ke field `lighting_preset` proyek yang sama.
   - *Catatan*: Mengklik preset tidak mereset posisi ketiga slider. Atur preset di satu panel saja agar tidak saling menimpa.

### Langkah 7 — Strict Object Preservation & Enhance Prompt
1. Tulis deskripsi konsep booth di **`Prompt Desain Booth`**.
2. Atur slider **`Strict Object Preservation`** (`0% – 100%`, default **`85%`**).
3. Klik **`⚡ Enhance Prompt (Hermes)`**.
   - Sistem mengompilasi blok ground truth spasial (Reference DNA + Spatial Layout + Lighting + Strict Preservation + Finish Directive) dan menggabungkannya dengan teks pengguna tanpa menghapus kata-kata pengguna.
   - Hasil tampil di textarea editable **`Hasil Enhanced Prompt (Hermes):`** dan teks **`Negative Prompt:`**.

### Langkah 8 — Generate Final PNG & Unduh Hasil
1. Klik **`🖼️ Generate Final PNG`**.
2. Frontend mengekspor `composite.png`, `protection_mask.png`, dan `layout_guide.png` di browser lalu mengirimkannya ke `/projects/{id}/render`.
3. Polling berjalan setiap `1.5 detik` hingga maks `120` kali (± `3 menit`) dengan indikator `Mengolah composite kanvas & pencahayaan...`.
4. Setelah selesai (`completed`/`done`), panel **`Hasil Preview Before – After`** menampilkan:
   - **`Kanvas Composite (Before)`** vs **`Hasil AI Render (After)`**
   - Badge **`Provider`** (`replicate` / `external-http` / `mock`), **`Waktu Render`** (`ms`), dan **`Fallback`** (jika terjadi fallback ke `MockRenderAdapter`).
   - Klik **`📥 Download PNG (Render Result)`** untuk menyimpan file `render_<job_id>.png`.
   - Daftar **`Riwayat Render Proyek`** (hingga `20` job terbaru) memungkinkan pengguna meninjau ulang hasil sebelumnya.

---

## 3. Taksonomi Referensi Lengkap & Brand-Clean Invariant

### 5 Dimensi Taksonomi Referensi (`reference_categories`) — 33 Kategori Resmi
| Dimensi | Slug | Nama Inggris (`name`) | Label UI Indonesia (`name_id`) |
| :--- | :--- | :--- | :--- |
| **Style** | `eco_wood` | Eco-Wood / Natural | **Eco-Wood / Natural** |
| **Style** | `modern_geometric` | Modern Geometric / Corporate | **Modern Geometris / Korporat** |
| **Style** | `tech_futuristic` | Tech & Futuristic | **Teknologi & Futuristik** |
| **Style** | `minimalist_scandi` | Minimalist / Scandinavian | **Minimalis / Skandinavia** |
| **Style** | `luxury_boutique` | Luxury / VIP Boutique | **Luxury / Butik VIP** |
| **Style** | `industrial_raw` | Industrial / Urban | **Industrial / Urban** |
| **Style** | `playful_pop` | Pop-Art / Playful & Creative | **Pop-Art / Kreatif** |
| **Style** | `cultural_ethnic` | Traditional / Cultural | **Tradisional / Kultural** |
| **Style** | `modular_r8` | Standard Modular R8 | **Standar Modular R8** |
| **Layout** | `inline_row` | Inline / Row (1 Side Open) | **Inline / Lorong** |
| **Layout** | `corner` | Corner (2 Sides Open) | **Sudut / Corner** |
| **Layout** | `peninsula` | Peninsula / End-Cap (3 Sides Open) | **Peninsula / 3 Sisi** |
| **Layout** | `island` | Island (4 Sides Open) | **Island / 4 Sisi** |
| **Layout** | `double_decker` | Double-Decker (2-Story) | **Bertingkat / Double-Decker** |
| **Layout** | `mall_kiosk` | Pop-Up Kiosk / Mall Island | **Kios Pop-Up / Mal** |
| **Layout** | `outdoor_pavilion` | Outdoor / Pavilion | **Outdoor / Paviliun** |
| **Structure** | `full_canopy` | Full Canopy / Fascia | **Berkanopi Penuh / Fascia** |
| **Structure** | `open_backdrop` | Open Backdrop / No Roof | **Open Backdrop / Tanpa Atap** |
| **Structure** | `hanging_rigging` | Hanging Rigging / Ceiling Banner | **Hanging Rigging / Gantung** |
| **Structure** | `curved_organic` | Curved / Organic Architecture | **Lengkung / Organik** |
| **Structure** | `container_modular` | Container / Box Modular | **Kontainer / Modular** |
| **Industry** | `government_soe` | Government & SOE | **Pemerintahan & BUMN** |
| **Industry** | `tech_startup` | Technology & Startup | **Teknologi & Startup** |
| **Industry** | `fnb_culinary` | F&B / Cafe & Culinary | **F&B / Kafe & Kuliner** |
| **Industry** | `automotive_heavy` | Automotive & Machinery | **Otomotif & Alat Berat** |
| **Industry** | `property_construction` | Property & Construction | **Properti & Konstruksi** |
| **Industry** | `fashion_beauty` | Fashion & Cosmetics | **Fashion & Kosmetik** |
| **Industry** | `health_pharma` | Healthcare & Pharma | **Kesehatan & Farmasi** |
| **Industry** | `retail_sme` | Retail & SME | **UMKM & Retail** |
| **Size** | `size_mini` | Mini (2x2m – 3x3m) | **Mini 4–9 m²** |
| **Size** | `size_medium` | Medium (3x6m – 4x4m) | **Medium 12–24 m²** |
| **Size** | `size_large` | Large (6x6m – 6x9m) | **Besar 36–54 m²** |
| **Size** | `size_pavilion` | Pavilion (>54 m²) | **Paviliun >54 m²** |

### Brand-Clean Invariant
Ketika referensi aktif, `spatial_prompt_compiler.py` wajib menyertakan instruksi `BRAND_CLEAN_INVARIANT`:
> *"Adopt ONLY the booth architecture, materials, structural framing, lighting accents, and camera perspective from the reference style — NEVER copy third-party logos, URLs, or signage text from the reference."*

Artinya, referensi hanya meminjam struktur, material, tata cahaya, dan sudut pandang kamera—bukan teks, URL, atau merek pihak ketiga. Identitas brand pengguna sendiri harus diunggah sebagai aset **`Branding & Grafis`** (`wall`) atau ditulis eksplisit di **`Prompt Desain Booth`**.

### Mekanik `Sinkron Cahaya`
Tombol **`Sinkron Cahaya`** hanya muncul jika `lighting_profile` referensi tepat cocok dengan salah satu dari 4 preset kanvas: `expo_daylight`, `warm_boutique`, `dramatic_spotlight`, atau `neon_futuristic`.

---

## 4. Kategori Aset & Matriks 6 Zona Penempatan Fisik

### 8 Kategori Aset Kanonik (`asset_categories`)
| Slug | Label UI Indonesia (`name_id`) | Zona Default | Dimensi Default (P × L × T cm) | Kata Kunci (`keywords`) |
| :--- | :--- | :--- | :--- | :--- |
| `furniture_seating` | **Furnitur & Tempat Duduk** | `floor` (`Lantai`) | `60 × 60 × 85 cm` | chair, stool, bar stool, sofa, pouf, lounge chair, round table, coffee table, bangku, kursi, meja |
| `counters_displays` | **Meja Layanan & Pajangan** | `floor` (`Lantai`) | `120 × 60 × 100 cm` | reception desk, display counter, shelving rack, glass showcase, pedestal, plinth, brochure stand, rak pajang, etalase |
| `electronics_av` | **Elektronik & Audio-Visual** | `wall` (`Dinding`) | `120 × 15 × 75 cm` | LED wall, videotron, smart TV, monitor, standing digital signage, touchscreen kiosk, speaker, laptop, layar |
| `lighting_fixtures` | **Pencahayaan / Lampu** | `ceiling` (`Plafon`) | `40 × 40 × 50 cm` | pendant lamp, track spotlight, standing lamp, LED strip, neon flex, lightbox, lampu gantung, lampu sorot |
| `structural_arch` | **Struktur & Arsitektur** | `structural` (`Struktural`) | `300 × 30 × 250 cm` | canopy, fascia, partition wall, wood slat wall, pillar, raised floor, carpet, parquet, kanopi, partisi, tiang |
| `branding_graphics` | **Branding & Grafis** | `wall` (`Dinding`) | `150 × 10 × 100 cm` | 3D logo, backdrop wall, X-banner, roll-up banner, poster frame, hanging sign, signage, spanduk |
| `decor_props` | **Dekorasi & Properti** | `flexible` (`Fleksibel`) | `60 × 60 × 120 cm` | painting, artwork, potted plant, hanging greenery, vertical garden, rug, mascot, statue, coffee machine, lukisan, tanaman |
| `hero_products` | **Produk Utama & Merch** | `tabletop` (`Di Atas Meja/Rak`) | `30 × 30 × 40 cm` | product packaging, bottle, pouch, box, prototype, mannequin, material sample, merchandise, kemasan, barang pameran |

### Matriks 6 Zona Penempatan Fisik (`ZONE_DIRECTIVES`)
| Zona (`placement_zone`) | Label UI | Direktif Fisika 3D di `spatial_prompt_compiler.py` | Panduan Penempatan Kanvas 2D |
| :--- | :--- | :--- | :--- |
| **`floor`** | **Lantai** | *"Grounded firmly on the booth flooring with natural contact shadows and no floating."* | Area tengah hingga depan (`mid depth` / `near foreground`); `z_index` di bawah objek `tabletop`. |
| **`wall`** | **Dinding** | *"Mounted flush against the booth backdrop or partition wall at eye/display height."* | Area belakang (`far depth (back)`, `y_ratio < 0.33`) menempel pada dinding tertutup booth. |
| **`ceiling`** | **Plafon** | *"Suspended securely from the overhead canopy, rigging, or ceiling truss with downward illumination and drop shadows."* | Area tengah/atas booth (`z_index` tinggi); cocok dengan struktur `Full Canopy / Fascia` atau `Hanging Rigging`. |
| **`tabletop`** | **Di Atas Meja/Rak** | *"Resting stably on top of a display counter, pedestal, shelf, or table surface."* | Posisikan bbox di atas/tumpang tindih dengan counter/rak (`counters_displays`) dan set **`z_index` lebih tinggi** (`Bring to Front`). |
| **`structural`** | **Struktural** | *"Integrated as primary booth architecture (canopy, fascia, partition, slat wall, or raised floor)."* | Set `z_index` paling bawah (`Send to Back`) sebagai rangka atau partisi booth. |
| **`flexible`** | **Fleksibel** | *"Positioned naturally per the canvas layout and surrounding booth elements."* | Sudut lantai, samping meja, atau area transisi tanpa menghalangi jalur pengunjung. |

### Spesifikasi Upload & Best Practice Foto Mentah (Background Removal)
- **Format Valid**: `JPG` (`image/jpeg`), `PNG` (`image/png`), `WEBP` (`image/webp`) — divalidasi lewat Pillow `sniff_image`.
- **Batas Upload**: Maks **`10 MB`** (`10 * 1024 * 1024` bytes) dan **`40 MP`** (`40,000,000` piksel).
- **Mekanisme Background Removal (`bg_removal.py`)**: Mengirim gambar multipart ke API eksternal (mendukung slug Replicate seperti `bria/remove-background` atau endpoint BiRefNet/RMBG), mengharapkan output PNG valid (`\x89PNG\r\n\x1a\n`, ≤ `30 MB`). Jika API belum dikonfigurasi (`skipped`) atau gagal (`failed`), aset tetap tersimpan dengan foto asli (`bg asli`).
- **Best Practice Foto**:
  1. Gunakan latar belakang **polos dan kontras tinggi** terhadap objek (hindari objek putih di latar putih tanpa garis tepi jelas).
  2. Foto dari sudut **frontal atau 3/4 sejajar mata**, satu objek penuh per foto, resolusi tajam (disarankan sisi terpanjang ≥ `1500–2000 px`).
  3. Untuk objek **`Di Atas Meja/Rak`** (`tabletop`), foto **produk saja tanpa meja** agar di kanvas bisa diletakkan rapi di atas aset counter pilihan Anda.
  4. Selalu periksa dan perbaiki **`Dimensi fisik asli *`** (`Panjang`, `Lebar`, `Tinggi` dalam `cm`) sebelum klik **`Upload aset`**.

---

## 5. Panduan Pemetaan Spasial Kanvas 2D ke 3D

### Geometri Kanvas Virtual (`frontend/lib/canvas.ts`)
- **Stage Virtual**: `1024 × 768 px` (konstan di semua layar).
- **Lebar Efektif Booth**: `860 px` (margin kiri & kanan `82 px`).
- **Rumus Skala**: `pxPerCm = 860 / booth_width_cm`. Contoh: booth `300 cm` → `1 cm = 2.87 px`; booth `600 cm` → `1 cm = 1.43 px`.
- **Ukuran Awal Aset**: `width = max(24, dim_length_cm * pxPerCm)` dan `height = max(24, dim_height_cm * pxPerCm)` (minimum `24 px`).
- **Grid**: Minor `10 cm`, Major `100 cm` (`1 m`). Mengaktifkan **`Snap`** mengunci drag ke kelipatan `10 cm`.

### Pemetaan Koordinat ke Bahasa Spasial (`spatial_prompt_compiler.py`)
Compiler memproses hingga **`120`** aset terpasang pertama (diurutkan `z_index` naik, lalu nama/id) berdasarkan pusat bounding box ternormalisasi `(x_ratio, y_ratio)`:
1. **Sumbu Horizontal (`x_ratio = center_x / 1024`)**:
   - `< 0.12` → `far-left`
   - `0.12 <= x_ratio < 0.32` → `left`
   - `0.32 <= x_ratio <= 0.68` → `center`
   - `0.68 < x_ratio < 0.88` → `right`
   - `>= 0.88` → `far-right`
2. **Sumbu Kedalaman (`y_ratio = center_y / 768`)**:
   - `< 0.33` → `far depth (back)` (area dinding/backdrop belakang)
   - `0.33 <= y_ratio < 0.66` → `mid depth` (area tengah booth)
   - `>= 0.66` → `near foreground` (area depan/bukaan booth)
3. **Layering Kedalaman (`z_index`)**:
   - Item diberi label `base layer` (`min_z`), `mid layer`, `top layer` (`max_z`), atau `only layer`.
   - Di **`layout_guide.png`**, bbox setiap item digambar dengan skala abu-abu `90..230` (makin tinggi `z_index`/makin depan makin terang) disertai nomor `z_index` dan label ukuran booth (`booth W x L cm`).

### 3 Peta Ekspor (`Preview 3 Peta`)
1. **`composite.png`**: Gabungan `BackgroundLayer` (warna preset + foto referensi opacity `0.6`) dan `AssetsLayer` tanpa grid/HUD.
2. **`protection_mask.png`**: Latar hitam `#000000` dengan siluet putih `#FFFFFF` mengikuti kontur alpha PNG aset + feather `max(2px, ~2%)`.
3. **`layout_guide.png`**: Latar `#2b2b2b`, batas booth `#8fd3ff`, dan kotak posisi ber-`z_index` untuk ControlNet.

### Shortcut Keyboard Kanvas
- `Arrow` = `1 px` | `Alt + Arrow` = `2 px` | `Shift + Arrow` = `10 px`
- `Ctrl/Cmd + Z` = Undo | `Ctrl/Cmd + Shift + Z` / `Ctrl/Cmd + Y` = Redo
- `Delete` / `Backspace` = Hapus item terpilih (bila tidak terkunci) | `Esc` = Batal pilih

---

## 6. Matriks Lighting, Mood & Strict Object Preservation

### Preset Pencahayaan di UI vs. `spatial_prompt_compiler.py`
| Panel UI | Nilai (`value`) | Label UI | Karakteristik & Rentang Kelvin di Compiler |
| :--- | :--- | :--- | :--- |
| **`Live Lighting & Ambience`** | `expo_daylight` | **Expo Daylight** | Netral, terang merata, soft key light, crisp white balance (`4500K–5600K`, tanpa gel warna). |
| **`Live Lighting & Ambience`** | `warm_boutique` | **Warm Boutique** | Hangat golden glow, tekstur kayu & kain, mood intim (`2200K–3200K`, fill amber). |
| **`Live Lighting & Ambience`** | `dramatic_spotlight` | **Dramatic Spotlight** | Kontras tinggi, backdrop gelap, berkas sorotan hangat terfokus, bayangan dalam (`2200K–4300K`). |
| **`Live Lighting & Ambience`** | `neon_futuristic` | **Neon Futuristic** | Aksen LED cyan & magenta, tepi glowing, atmosfer tech malam (`6500K` cyber base). |
| **`AI Render Studio` (`Lighting Preset`)** | `expo_bright` | **Expo Bright (5500K Studio)** | Studio exhibition lighting bersih, LED overhead `5500K`, pantulan tajam (`4500K–5600K`). |
| **`AI Render Studio` (`Lighting Preset`)** | `warm_gallery` | **Warm Gallery (3200K Tungsten)** | Spotlight tungsten `3200K`, aksen kayu hangat, bayangan emas lembut (`2200K–3200K`). |
| **`AI Render Studio` (`Lighting Preset`)** | `tech_neon` | **Tech Neon (Cyber Blue/Magenta)** | Neon biru/magenta cybernetic, latar slate gelap, metalik matte (`6500K` cyber base). |
| **`AI Render Studio` (`Lighting Preset`)** | `daylight_atrium` | **Daylight Atrium (Natural Rays)** | Sinar matahari menembus atap kaca atrium, volumetric rays lembut (`4500K–5600K`). |

*(Catatan: Kedua kontrol ini mengubah field `lighting_preset` proyek yang sama. Memilih preset di `AI Render Studio` juga mengganti preset aktif pada kanvas.)*

### Mekanik 3 Slider (`Live Lighting & Ambience`)
1. **`Intensity`** (`0.00 – 2.00`, step `0.05`, default `1.00`):
   - Di preview kanvas: mengatur filter CSS `brightness(0.6 + clamp(intensity/2, 0, 1) * 0.8)` (`0.6x – 1.4x`).
   - Di compiler render: di-clamp ke `0.0 – 1.0` (`0–100/100`):
     - `>= 0.85` (`85–100/100`): *strong key light with a clear focal pool*
     - `0.45 – 0.84` (`45–84/100`): *moderate key light with soft falloff*
     - `0.01 – 0.44` (`1–44/100`): *low, heavily diffused ambient light*
     - `0.00` (`0/100`): *minimal practical light (near-dark exposure)*
2. **`Warmth`** (`0.00 – 1.00`, step `0.05`, default `0.50`):
   - Menginterpolasi temperatur Kelvin antara `cool_k` dan `warm_k` (`cool_k + (warm_k - cool_k) * warmth`). Mendekati `1.00` makin hangat/amber; mendekati `0.00` makin sejuk/putih netral.
3. **`Ambience`** (`0.00 – 1.00`, step `0.05`, default `0.50`):
   - `>= 0.70` (`70–100%`): *soft and low-contrast shadows* (bayangan lembut, terang merata).
   - `0.30 – 0.69` (`30–69%`): *balanced contrast*.
   - `< 0.30` (`0–29%`): *deeper shadows and more contrast* (kontras dramatis).
   - Pada preset neon (`neon_futuristic` / `tech_neon`), intensitas aksen LED = `max(10, ambience_pct)%`.

### Matriks Ambang Batas `Strict Object Preservation` (`0 – 100%`, default `85%`)
| Rentang | Mode Compiler | Perilaku Engine pada Objek & Tata Letak | Kapan Dipakai? |
| :--- | :--- | :--- | :--- |
| **`0 – 39`** | **LOOSE** | Mengutamakan perspektif 3D alami dan integrasi properti; pergeseran kecil serta interpretasi material diizinkan selama subjek tetap dikenali dan tidak dihapus. | Eksplorasi konsep awal atau saat aset mentah masih kasar dan ingin penataan perspektif lebih bebas. |
| **`40 – 74`** | **MODERATE** | Menjaga setiap item dikenali di zona/area yang benar; membolehkan blending material & penyesuaian perspektif alami, tanpa menghapus atau memindahkan item kunci. | Foto aset diambil dari sudut agak berbeda dari referensi sehingga perlu integrasi cahaya & perspektif lebih luwes (disarankan `65–74` bila ingin lebih natural). |
| **`75 – 100`** | **STRICT** *(Default: `85`)* | Mengunci siluet, geometri, proporsi, warna, material, dan posisi spasial dari layout 2D. Dilarang memindahkan, mengubah skala, menambah, atau menghapus objek. | **Standar produksi** agar produk fisik, furnitur, dan branding klien tampil akurat sesuai denah kanvas. |

---

## 7. Formula Prompt & 5 Template Prompt Industri

### Formula Prompt Desain Booth
`Spatial Prompt Compiler` secara otomatis menyuntikkan **Reference Style DNA**, **Spatial Layout** (item, dimensi cm, zona, koordinat), **Lighting & Mood**, **Strict Preservation**, dan **Finish Directive** (`35-50mm equivalent at f/8`), serta menjaga teks pengguna (`CLIENT SUBJECT`) verbatim lewat `merge_enhanced_prompt`. Oleh karena itu, isi **`Prompt Desain Booth`** cukup berfokus pada formula 4 unsur berikut:

```text
[1. Jenis & Konsep Booth] + [2. Material Utama & Warna Brand] + [3. Detail Signage / Teks Merek Spesifik] + [4. Atmosfer & Pencahayaan Pendukung]
```

### 5 Template Prompt Siap Pakai per Industri

#### 1. Technology & Startup (`tech_startup` · `tech_futuristic`)
```text
Sleek futuristic technology exhibition booth with matte charcoal aluminum framing, brushed dark titanium fascia, seamless curved LED videotron backdrop, interactive touchscreen demo counter in glossy white acrylic, bold "NOVATECH" illuminated wordmark on upper fascia, subtle cyan recessed LED strip accents along floor plinth and canopy, crisp modern tech trade-show atmosphere
```

#### 2. F&B / Cafe & Culinary (`fnb_culinary` · `eco_wood` / `industrial_raw`)
```text
Inviting artisan coffee and culinary exhibition booth featuring warm natural oak wood slat walls, matte black steel framing, terrazzo stone service bar counter, open display shelving for packaged snacks and beverage bottles, clear "CAFE ARTISAN" menu signage on back wall, lush potted indoor greenery accents, warm pendant spotlights, cozy specialty cafe expo vibe
```

#### 3. Beauty / Luxury Cosmetics (`fashion_beauty` · `luxury_boutique`)
```text
High-end luxury skincare and cosmetics boutique exhibition booth with champagne brushed brass trims, fluted ivory plaster backdrop wall, cream travertine marble display plinths, backlit recessed glass shelving niches, elegant "LUMIERE" serif signage centered on backdrop, plush boucle consultation seating, soft warm museum gallery lighting, refined flagship retail elegance
```

#### 4. Government & BUMN / Corporate (`government_soe` · `modern_geometric`)
```text
Authoritative modern corporate and state-enterprise exhibition pavilion with clean geometric white and deep navy architectural portals, illuminated 3D dimensional brand fascia with clear "INDONESIA BERKARYA" header signage, wide welcoming reception counter, integrated digital information totems, bright evenly lit exhibition hall ceiling wash, trustworthy institutional presentation
```

#### 5. Eco-Wood / Minimalist (`minimalist_scandi` · `eco_wood`)
```text
Minimalist Scandinavian eco-friendly exhibition booth built from light birch plywood and vertical timber louvers, matte off-white modular panels, clean low-profile display pedestals, linen-upholstered lounge chairs, subtle green sustainability accents, abundant potted monstera and olive trees, airy natural daylight atrium feel, sustainable architectural craft
```

---

## 8. Matriks Troubleshooting Komprehensif

| Gejala (Symptom) | Akar Masalah (Root Cause) | Perbaikan Eksak di UI (`imaging.apologets.com`) |
| :--- | :--- | :--- |
| **Barang / produk tampak melayang di udara** | Aset `tabletop` diletakkan di area kosong tanpa counter di bawahnya, aset furnitur salah zona (`ceiling`/`wall`), atau `z_index` produk di bawah meja. | 1. Gulir ke daftar **`Aset`** → klik **`Edit`** → pastikan kursi/meja berada di zona **`Lantai`**, lampu gantung di **`Plafon`**, dan produk kecil di **`Di Atas Meja/Rak`**.<br>2. Untuk item `tabletop`, geser posisinya tepat di atas aset meja/counter di kanvas lalu klik **`Bring to Front`** di **`Inspector`**. |
| **Skala barang tampak raksasa atau terlalu mungil** | Nilai **`Dimensi fisik asli *`** (`Panjang`, `Lebar`, `Tinggi` cm) saat upload salah, `Panjang (P)` booth tidak sesuai, atau **`Scale`** di `Inspector` diubah ekstrem. | 1. Cek ukuran `cm` pada kartu aset (contoh: kursi ± `60×60×85 cm`). Jika keliru, hapus dan **`Upload aset`** ulang dengan dimensi `cm` akurat.<br>2. Di **`Inspector`**, kembalikan **`Scale`** ke `1` dan aktifkan **`Grid`** (`10 cm` / `100 cm`) untuk mengecek proporsi terhadap luas booth. |
| **Logo atau tulisan dari foto referensi bocor ke hasil render** | Referensi terlalu ramai teks/logo, `Strict Object Preservation` rendah, atau prompt tidak menegaskan teks merek milik pengguna secara eksplisit. | 1. Naikkan **`Strict Object Preservation`** ke **`80–90%`**.<br>2. Ganti referensi ke foto yang lebih bersih lewat tombol **`Ganti`**.<br>3. Unggah logo brand sendiri sebagai aset **`Branding & Grafis`** (zona **`Dinding`**) di kanvas, tulis nama brand secara eksplisit di **`Prompt Desain Booth`**, lalu klik **`⚡ Enhance Prompt (Hermes)`**. |
| **Bentuk produk atau furnitur terdistorsi / berubah** | `Strict Object Preservation` di bawah `75%` (`LOOSE`/`MODERATE`), atau foto aset buram/terpotong/kontras buruk. | 1. Naikkan **`Strict Object Preservation`** ke **`85–95%`** (`STRICT`).<br>2. Klik **`Preview 3 Peta`** dan cek **`protection_mask.png`** untuk memastikan siluet putih objek utuh.<br>3. Jika foto asli buram atau terpotong, unggah ulang foto beresolusi tajam. |
| **Hasil render kaku seperti tempelan kolase 2D** | `Strict Object Preservation` terlalu tinggi (`95–100%`) sehingga perspektif 3D dan bayangan kontak kurang menyatu. | Turunkan **`Strict Object Preservation`** bertahap ke kisaran **`65–75%`** (atau `40–74%` *MODERATE* jika sudut foto aset agak berbeda), lalu klik **`⚡ Enhance Prompt (Hermes)`** dan render ulang. |
| **Cahaya render terlalu gelap, silau, atau terlalu kuning/oranye** | Slider `Intensity` / `Warmth` / `Ambience` ekstrem, atau preset di `Live Lighting & Ambience` dan `AI Render Studio` saling bertentangan. | 1. Pilih satu preset di **`Live Lighting & Ambience`** (atau klik **`Sinkron Cahaya`** bila cocok).<br>2. Set nilai awal seimbang: **`Intensity: 1.00`**, **`Warmth: 0.50`** (netral) atau **`0.75`** (hangat), **`Ambience: 0.55–0.70`**.<br>3. Pastikan status **`Tersimpan`** sebelum klik **`⚡ Enhance Prompt (Hermes)`** & **`🖼️ Generate Final PNG`**. |
| **Background foto barang tidak terpotong (status `bg asli`)** | API eksternal background removal (`BG_REMOVAL_API_URL`) tidak terkonfigurasi (`skipped`), gagal (`failed`), atau foto latar kurang kontras. | 1. Unggah file **`PNG` transparan** yang sudah dihapus background-nya secara manual.<br>2. Atau foto ulang barang dengan latar belakang polos kontras tinggi (`JPG`/`PNG`/`WEBP`, `≤ 10 MB`). |
| **Render menampilkan watermark `[MOCK · ...]` / `MOCK MODE` / `Fallback`** | Kredensial GPU/Replicate (`GPU_RENDER_API_URL` / `GPU_RENDER_API_KEY`) kosong, `AI_RENDER_FORCE_MOCK=true`, atau terjadi error koneksi ke provider eksternal. | Ini kondisi server/infrastruktur, bukan kesalahan kanvas Anda. Periksa pesan **`Fallback:`** di kartu hasil render dan hubungi admin infrastruktur `imaging.apologets.com`. |
| **Item kanvas tidak bisa digeser atau tombol `Hapus` nonaktif** | Status **`🔒 Terkunci`** (`is_locked`) pada placement aktif. | Klik item di kanvas → pada panel **`Inspector`** klik tombol **`🔒 Terkunci`** untuk membuka kunci kembali menjadi `Lock Position`, lalu geser atau klik **`Hapus`**. |
| **Tombol `Upload aset` tidak bisa diklik (disabled)** | Foto belum dipilih, daftar kategori gagal/belum termuat, atau salah satu kolom **`Dimensi fisik asli *`** (`Panjang`, `Lebar`, `Tinggi`) kosong / `≤ 0`. | Pastikan foto **`JPG / PNG / WEBP`** (`≤ 10 MB`) sudah dipilih, **`Kategori`** terisi, dan ketiga dimensi `cm` bernilai `> 0`. |
