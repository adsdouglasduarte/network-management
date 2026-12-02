"""Persistent monitoring controls shared by the local pilot and its agent."""

import sqlite3
from contextlib import closing


def device_controls(path, device_id=None, action=None):
    with closing(sqlite3.connect(path)) as database, database:
        database.execute("""
            CREATE TABLE IF NOT EXISTS device_controls (
                id TEXT PRIMARY KEY, action TEXT NOT NULL CHECK (action IN ('paused', 'archived'))
            )
        """)
        if action == "active":
            database.execute("DELETE FROM device_controls WHERE id=?", (str(device_id),))
        elif action is not None:
            database.execute("""
                INSERT INTO device_controls VALUES (?, ?) ON CONFLICT(id)
                DO UPDATE SET action=excluded.action
            """, (str(device_id), action))
        return dict(database.execute("SELECT id, action FROM device_controls"))
