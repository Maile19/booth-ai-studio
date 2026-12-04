# Rencana Eksekusi: 8 Tahap (sumber: 01-stages/00-one-by-one-instructions.md)

| Tahap | Pekerjaan | Dokumen acuan | Dapat mulai? |
|---|---|---|---|
| 0 | Struktur repo + split /docs | [00] | ✅ SELESAI |
| 1 | Fase 1.1–1.2 DB + .env + abstraksi storage | [03],[09] | ❌ tunggu [03] |
| 2 | Fase 1.3 Setup booth + upload aset + BGRemoval eksternal | [03],[01] | ⚠️ sebagian (UI bisa, persistensi tidak) |
| 3 | Fase 1.4 Canvas editor react-konva | [04] | ❌ tunggu [04] |
| 4 | Fase 2.1 Galeri referensi 50–100 | [03],[07] | ❌ tunggu [03]/[07] |
| 5 | Fase 2.2–2.4 Ekspor 3 peta + pipeline AI eksternal | [05],[06] | ❌ tunggu [05],[06] |
| 6 | Fase 3 Admin + LoRA trainer | [03],[05] | ❌ tunggu [03],[05] |
| 7 | Fase 4 Preset cahaya, RAB, WebAR, deployment | [08] | ❌ tunggu [08] |

Pola multiagent per tahap: 1 subagent implementer + 1 subagent verifikator independen,
hasil digabung setelah verifikasi lulus. Konfirmasi user di akhir tiap tahap (aturan [00] poin 3).
