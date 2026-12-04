import sqlite3, uuid, json

conn = sqlite3.connect("booth_dev.db")
cur = conn.cursor()

cur.execute("SELECT COUNT(*) FROM curated_references")
print("current:", cur.fetchone()[0])

categories = ["tech-minimalist", "fnb-industrial", "luxury-cosmetic", "automotive"]
sql = "INSERT INTO curated_references (id, source_url, image_url, thumbnail_url, category_slug, style_tags, color_palette, resolution, caption_text, status, used_for_training, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)"

for i in range(60):
    cat = categories[i % 4]
    if i < 44: status = "pending"
    elif i < 52: status = "approved"
    else: status = "rejected"
    rid = str(uuid.uuid4())
    img = "https://picsum.photos/seed/" + rid + "/800/600"
    stags = json.dumps([cat, "booth", "interior"])
    hexchs = "0123456789ABCDEF"
    cols = "".join([hexchs[j % 16] for j in range(6)])
    cp_list = ["#" + cols[j*2:(j+1)*2] for j in range(6)]
    cp = json.dumps(cp_list)
    
    r = (rid, "https://example.com/booth/" + rid + ".jpg", img, "https://example.com/thumbs/" + rid + ".jpg", cat, stags, cp, "1920x1080", "Reference booth sample " + rid[:8], status, i % 5 == 0, "2026-12-04")
    cur.execute(sql, r)

conn.commit()
cur.execute("SELECT COUNT(*) FROM curated_references")
print("total after insert:", cur.fetchone()[0])
cur.execute("SELECT category_slug, status, COUNT(*) FROM curated_references GROUP BY category_slug, status")
print("by cat+status:", cur.fetchall())
conn.close()
