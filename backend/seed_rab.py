
import sqlite3
conn = sqlite3.connect("/home/ubuntu/workspace/booth-ai-studio/backend/booth_dev.db")
cur = conn.cursor()
data = [
    ("floor_carpet_m2", "Karpet Standar", "m2", 50000),
    ("floor_vinyl_m2", "Vinyl/Parket", "m2", 150000),
    ("wall_m2", "Dinding", "m2", 200000),
    ("lighting_expo_bright", "Expo Bright", "set", 100000),
    ("lighting_warm_gallery", "Warm Gallery", "set", 150000),
    ("lighting_tech_neon", "Tech Neon", "set", 250000),
    ("lighting_daylight_atrium", "Daylight Atrium", "set", 120000),
]
for d in data:
    cur.execute("INSERT OR REPLACE INTO rab_pricing_config (item_key, label, unit, price_per_unit) VALUES (?,?,?,?)", d)
conn.commit()
conn.close()
print("Seeded RAB pricing.")
