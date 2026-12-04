import sqlite3, uuid, json, sys
rid = str(uuid.uuid4())
src = "https://example.com/booth/" + rid + ".jpg"
img = "https://picsum.photos/seed/" + rid + "/800/600"
thumb = "https://example.com/thumbs/" + rid + ".jpg"
cat = "tech-minimalist"
stags = json.dumps([cat, "booth", "interior"])
hexchs = "0123456789ABCDEF"
cols = "".join([hexchs[j % 16] for j in range(6)])
cp_list = ["#" + cols[j*2:(j+1)*2] for j in range(6)]
cp = json.dumps(cp_list)
conn = sqlite3.connect("booth_dev.db")
cur = conn.cursor()
cur.execute("INSERT INTO curated_references (id, source_url, image_url, thumbnail_url, category_slug, style_tags, color_palette, resolution, caption_text, status, used_for_training, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)", 
    (rid, src, img, thumb, cat, stags, cp, "1920x1080", "Ref " + rid[:8], "pending", 0, "2026-12-04"))
conn.commit()
conn.close()
print("OK " + rid)
