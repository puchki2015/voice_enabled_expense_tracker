"""Tiny SQLite schema inspection helper used during local debugging."""

import os
import sqlite3

for name in ["local_dev.db", "voice_expenses.db"]:
    # Check both filenames that have appeared during development so schema
    # differences are easy to spot.
    print("FILE", name, "exists=", os.path.exists(name))
    if os.path.exists(name):
        conn = sqlite3.connect(name)
        cur = conn.cursor()
        cur.execute("PRAGMA table_info('voice_call_logs')")
        print(cur.fetchall())
        conn.close()
