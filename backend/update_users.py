import sqlite3, os, sys
# Add current directory to path to import app
sys.path.append("/home/ubuntu/workspace/booth-ai-studio/backend/")
from app.core.security import hash_password

DB_PATH = "/home/ubuntu/workspace/booth-ai-studio/backend/booth_dev.db"
NEW_ADMIN_PASSWORD = "van_handi" # From the user

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

# Hash new password
hashed_password = hash_password(NEW_ADMIN_PASSWORD)

# Update admin
cur.execute("UPDATE users SET password_hash = ? WHERE email = ?", (hashed_password, "admin@booth.ai"))

# Disable user@booth.ai (by setting role to something invalid or just not letting them login)
# Or set password to random
import secrets
import string
random_password = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(32))
cur.execute("UPDATE users SET password_hash = ? WHERE email = ?", (hash_password(random_password), "user@booth.ai"))

conn.commit()
print("Database updated.")
conn.close()
