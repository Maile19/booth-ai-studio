# [03] DATABASE_SCHEMA.md — SKEMA DATABASE INTI

Status: DITERIMA dari user (Meil) 2026-12-04.
Keputusan implementasi: **SQLite + WAL mode** untuk MVP di VPS 2 vCPU, ditulis lewat
**SQLAlchemy 2.x ORM** agar migrasi ke PostgreSQL hanya soal mengubah `DATABASE_URL`.
Sumber kebenaran skema: dokumen ini. Perubahan skema wajib lewat migrasi Alembic.

Konvensi:
- `id` = UUID (disimpan sebagai TEXT(36) di SQLite, native UUID di PostgreSQL).
- Semua timestamp = UTC, `CURRENT_TIMESTAMP`.
- Field bertipe JSON-array disimpan sebagai TEXT (JSON string) sesuai spesifikasi.
- Semua foreign key memakai `ON DELETE CASCADE` kecuali disebut lain.
- SQLite: `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `PRAGMA synchronous=NORMAL`.

---

## Tabel 1: `users`
| Kolom | Tipe | Aturan |
|---|---|---|
| id | TEXT (UUID) | PRIMARY KEY |
| email | TEXT | UNIQUE NOT NULL |
| password_hash | TEXT | NOT NULL |
| name | TEXT | NOT NULL |
| role | TEXT | DEFAULT 'user' (`user` \| `admin`) |
| credits | INTEGER | DEFAULT 20 |
| created_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

## Tabel 2: `projects`
| Kolom | Tipe | Aturan |
|---|---|---|
| id | TEXT (UUID) | PRIMARY KEY |
| user_id | TEXT | FK → `users(id)` ON DELETE CASCADE |
| title | TEXT | NOT NULL |
| booth_width_cm | INTEGER | DEFAULT 300 |
| booth_length_cm | INTEGER | DEFAULT 300 |
| booth_height_cm | INTEGER | DEFAULT 250 |
| booth_type | TEXT | DEFAULT 'inline' (`inline` \| `corner` \| `peninsula` \| `island`) |
| reference_id | TEXT | NULLABLE, FK → `curated_references(id)` |
| lighting_preset | TEXT | DEFAULT 'expo_bright' |
| canvas_json_state | TEXT | state JSON kanvas (Konva/Fabric) |
| estimated_budget | INTEGER | DEFAULT 0 |
| created_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |
| updated_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

## Tabel 3: `user_assets`
| Kolom | Tipe | Aturan |
|---|---|---|
| id | TEXT (UUID) | PRIMARY KEY |
| user_id | TEXT | FK → `users(id)` ON DELETE CASCADE |
| name | TEXT | NOT NULL |
| category | TEXT | NOT NULL (`chair` \| `table` \| `backdrop` \| `display` \| `led` \| `other`) |
| original_url | TEXT | NOT NULL |
| nobg_png_url | TEXT | NULLABLE |
| dim_length_cm | REAL | NOT NULL |
| dim_width_cm | REAL | NOT NULL |
| dim_height_cm | REAL | NOT NULL |
| estimated_unit_price | INTEGER | DEFAULT 0 |
| created_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

## Tabel 4: `canvas_placements`
| Kolom | Tipe | Aturan |
|---|---|---|
| id | TEXT (UUID) | PRIMARY KEY |
| project_id | TEXT | FK → `projects(id)` ON DELETE CASCADE |
| asset_id | TEXT | FK → `user_assets(id)` ON DELETE CASCADE |
| pos_x_px | REAL | NOT NULL DEFAULT 0 |
| pos_y_px | REAL | NOT NULL DEFAULT 0 |
| width_px | REAL | NOT NULL |
| height_px | REAL | NOT NULL |
| scale_ratio | REAL | NOT NULL DEFAULT 1.0 |
| rotation_deg | REAL | NOT NULL DEFAULT 0 |
| z_index | INTEGER | NOT NULL DEFAULT 1 |
| flip_x | BOOLEAN | DEFAULT FALSE |
| is_locked | BOOLEAN | DEFAULT FALSE |
| updated_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

## Tabel 5: `curated_references`
| Kolom | Tipe | Aturan |
|---|---|---|
| id | TEXT (UUID) | PRIMARY KEY |
| source_url | TEXT | NULLABLE |
| image_url | TEXT | NOT NULL |
| thumbnail_url | TEXT | NULLABLE |
| category_slug | TEXT | NOT NULL (`tech-minimalist` \| `fnb-industrial` \| `luxury-cosmetic` \| `automotive` \| …) |
| style_tags | TEXT | JSON array string |
| color_palette | TEXT | JSON array hex color |
| resolution | TEXT | NULLABLE |
| caption_text | TEXT | NULLABLE |
| status | TEXT | DEFAULT 'approved' (`pending` \| `approved` \| `rejected`) |
| used_for_training | BOOLEAN | DEFAULT FALSE |
| created_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

## Tabel 6: `ai_models_lora`
| Kolom | Tipe | Aturan |
|---|---|---|
| id | TEXT (UUID) | PRIMARY KEY |
| name | TEXT | NOT NULL |
| category_slug | TEXT | NOT NULL |
| base_model | TEXT | DEFAULT 'flux-dev' |
| trigger_word | TEXT | NOT NULL |
| weights_url | TEXT | NULLABLE |
| dataset_count | INTEGER | DEFAULT 0 |
| training_status | TEXT | DEFAULT 'idle' (`idle` \| `training` \| `ready` \| `failed`) |
| is_active | BOOLEAN | DEFAULT FALSE |
| created_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

## Tabel 7: `render_jobs`
| Kolom | Tipe | Aturan |
|---|---|---|
| id | TEXT (UUID) | PRIMARY KEY |
| project_id | TEXT | FK → `projects(id)` ON DELETE CASCADE |
| prompt_raw | TEXT | NOT NULL |
| prompt_hermes_enhanced | TEXT | NULLABLE |
| lora_id | TEXT | NULLABLE, FK → `ai_models_lora(id)` |
| strictness_level | REAL | DEFAULT 0.85 |
| composite_url | TEXT | NULLABLE |
| mask_url | TEXT | NULLABLE |
| depth_url | TEXT | NULLABLE |
| status | TEXT | DEFAULT 'queued' (`queued` \| `processing` \| `done` \| `failed`) |
| output_png_url | TEXT | NULLABLE |
| error_message | TEXT | NULLABLE |
| render_time_ms | INTEGER | NULLABLE |
| created_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

## Tabel 8: `rab_pricing_config`
| Kolom | Tipe | Aturan |
|---|---|---|
| id | INTEGER | PRIMARY KEY AUTOINCREMENT |
| item_key | TEXT | UNIQUE NOT NULL (`wall_m2` \| `floor_carpet_m2` \| `floor_vinyl_m2` \| `lighting_spot` \| …) |
| label | TEXT | NOT NULL |
| unit | TEXT | NOT NULL |
| price_per_unit | INTEGER | NOT NULL |
| updated_at | TIMESTAMP | DEFAULT CURRENT_TIMESTAMP |

---

## Indeks wajib
- `users(email)` unique
- `projects(user_id)`, `projects(reference_id)`
- `user_assets(user_id)`, `user_assets(category)`
- `canvas_placements(project_id)`, `canvas_placements(asset_id)`
- `curated_references(category_slug, status)`, `curated_references(used_for_training)`
- `ai_models_lora(category_slug, is_active)`
- `render_jobs(project_id, status)`
- `rab_pricing_config(item_key)` unique
