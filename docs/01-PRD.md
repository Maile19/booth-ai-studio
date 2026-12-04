[01] PRD.md — PRODUCT REQUIREMENTS DOCUMENT
1.1 Visi Produk
Platform web berbasis VPS untuk merancang exhibition booth secara interaktif. Pengguna mendapatkan kontrol presisi tingkat piksel atas tata letak item milik mereka dengan skala dimensi nyata, sementara AI bertugas menyatukan pencahayaan, bayangan, material, dan estetika pameran profesional menjadi gambar render akhir berformat PNG.
1.2 Alur Kerja Utama Pengguna (End-to-End)
1. Setup Ruang Booth: Pilih ukuran standar (3 m x 3 m sebagai default, 3 m x 6 m, 6 m x 6 m) atau input dimensi custom (P x L x T dalam cm) serta tipe bukaan (Inline, Corner, Peninsula, Island).
2. Eksplorasi Referensi (50-100 Gambar): Pilih kategori/genre booth (misal: Tech Minimalist, F&B Industrial, Luxury Cosmetic, Automotive). Sistem menampilkan 50-100 gambar booth profesional hasil kurasi internet sebagai basis inspirasi atau empty background base.
3. Upload & Kalibrasi Aset: Pengguna mengunggah foto barang miliknya (misal: bangku, meja, rak display) dan wajib mengisi dimensi fisik asli (P x L x T dalam cm). Sistem otomatis menghapus background foto via API dan menskalakan ukuran barang sesuai proporsi kanvas 3 m x 3 m.
4. Penempatan Presisi di Kanvas: Drag-and-drop, rotasi, pengaturan layer (z-index), dan pergeseran mikro (1 px, 2 px, 10 px). Posisi akhir dikunci (Lock Position).
5. AI Synthesis & Blending: Pengguna memasukkan prompt tambahan (diperkuat oleh Prompt Enhancer). AI merender visual akhir dengan mempertahankan posisi dan bentuk aset pengguna, lalu menambahkan pencahayaan, bayangan jatuh (contact shadow), dan refleksi realistis.
6. Review, Estimasi & Ekspor: Simulasi preset pencahayaan, kalkulator estimasi anggaran/RAB real-time, pratinjau WebAR skala 1:1, dan ekspor final ke PNG resolusi tinggi.
1.3 Fitur Admin & AI Trainer Dashboard
Internet Curation & Dataset Pipeline: Import URL/upload massal gambar referensi berdasarkan kategori, moderasi (Approve/Reject), pemberian tag gaya, dan auto-captioning.
LoRA Fine-Tuning Studio: Memilih subset dataset yang disetujui untuk memicu job training LoRA di GPU eksternal, memantau status training, dan mengelola versi model aktif per kategori.
System & Cost Monitor: Pantau antrean render, status API GPU, dan konfigurasi harga satuan material untuk kalkulator RAB.
