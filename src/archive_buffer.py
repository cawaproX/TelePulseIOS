import json
import os
import shutil
import sqlite3
import time

DEFAULT_NOTIFY_SETTINGS = {
    "enabled": True,
    "in_app_banner": True,
    "show_preview": True,
    "notify_deleted": True,
    "buffer_ttl_minutes": 60 * 24 * 15,
    "muted_chat_ids": [],
    "ntfy_topic": "",
    "ntfy_server": "https://ntfy.sh",
}


def _storage_dir() -> str:
    base = os.getenv("FLET_APP_STORAGE_DATA") or os.path.expanduser("~/Documents")
    os.makedirs(base, exist_ok=True)
    return base


def _media_dir() -> str:
    d = os.path.join(_storage_dir(), "archive_media")
    os.makedirs(d, exist_ok=True)
    return d


def _db_path() -> str:
    return os.path.join(_storage_dir(), "telepulse_archive.db")


def _settings_path() -> str:
    return os.path.join(_storage_dir(), "notify_settings.json")


def load_notify_settings() -> dict:
    cfg = dict(DEFAULT_NOTIFY_SETTINGS)
    p = _settings_path()
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    return cfg


def save_notify_settings(cfg: dict) -> None:
    merged = dict(DEFAULT_NOTIFY_SETTINGS)
    merged.update(cfg)
    with open(_settings_path(), "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)


class ArchiveBufferDB:
    def __init__(self):
        self.db_path = _db_path()
        self.media_dir = _media_dir()
        self._init_db()

    def _conn(self):
        return sqlite3.connect(self.db_path)

    def _init_db(self):
        with self._conn() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS buffer_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, chat_title TEXT,
                msg_id INTEGER NOT NULL, sender_id INTEGER, sender_name TEXT, text TEXT,
                media_path TEXT, media_type TEXT, created_at REAL NOT NULL, expires_at REAL NOT NULL,
                UNIQUE(chat_id, msg_id))""")
            con.execute("""CREATE TABLE IF NOT EXISTS deleted_archive (
                id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, chat_title TEXT,
                msg_id INTEGER NOT NULL, sender_id INTEGER, sender_name TEXT, text TEXT,
                media_path TEXT, media_type TEXT, media_deleted INTEGER DEFAULT 0,
                original_at REAL, deleted_at REAL NOT NULL, expires_at REAL)""")
            con.execute("""CREATE TABLE IF NOT EXISTS edited_archive (
                id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, chat_title TEXT,
                msg_id INTEGER NOT NULL, sender_id INTEGER, sender_name TEXT, old_text TEXT,
                new_text TEXT, media_path TEXT, media_type TEXT, original_at REAL,
                edited_at REAL NOT NULL, expires_at REAL, UNIQUE(chat_id, msg_id))""")
            for table in ("buffer_messages", "deleted_archive"):
                cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
                if "expires_at" not in cols:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN expires_at REAL")
            con.execute("CREATE INDEX IF NOT EXISTS idx_buf_msg ON buffer_messages(msg_id)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_buf_exp ON buffer_messages(expires_at)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_del_exp ON deleted_archive(expires_at)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_edit_exp ON edited_archive(expires_at)")

    def store_media(self, source_path: str, chat_id: int, msg_id: int) -> str:
        if not source_path or not os.path.isfile(source_path):
            return ""
        ext = os.path.splitext(source_path)[1] or ".bin"
        target = os.path.join(self.media_dir, f"{int(chat_id or 0)}_{int(msg_id)}{ext}")
        if os.path.abspath(source_path) != os.path.abspath(target):
            try:
                shutil.copy2(source_path, target)
            except Exception:
                return ""
        return target

    def push_to_buffer(self, chat_id, chat_title, msg_id, sender_id, sender_name,
                       text, media_path="", media_type="", ttl_minutes=60 * 24 * 15,
                       created_at=None):
        now = float(created_at or time.time())
        expires = now + max(1, int(ttl_minutes)) * 60
        with self._conn() as con:
            con.execute("""INSERT INTO buffer_messages
                (chat_id, chat_title, msg_id, sender_id, sender_name, text, media_path,
                 media_type, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id, msg_id) DO UPDATE SET
                  chat_title=excluded.chat_title, sender_id=excluded.sender_id,
                  sender_name=excluded.sender_name, text=excluded.text,
                  media_path=CASE WHEN excluded.media_path != '' THEN excluded.media_path ELSE buffer_messages.media_path END,
                  media_type=CASE WHEN excluded.media_type != '' THEN excluded.media_type ELSE buffer_messages.media_type END,
                  expires_at=excluded.expires_at""",
                (int(chat_id or 0), chat_title or "", int(msg_id), int(sender_id or 0),
                 sender_name or "", text or "", media_path or "", media_type or "", now, expires))

    def update_buffer_media(self, chat_id: int, msg_id: int, media_path: str, media_type: str = ""):
        with self._conn() as con:
            con.execute("UPDATE buffer_messages SET media_path=?, media_type=CASE WHEN ? != '' THEN ? ELSE media_type END WHERE chat_id=? AND msg_id=?",
                        (media_path or "", media_type or "", media_type or "", int(chat_id or 0), int(msg_id)))

    def update_buffer_text(self, chat_id: int, msg_id: int, new_text: str):
        with self._conn() as con:
            con.execute("UPDATE buffer_messages SET text = ? WHERE chat_id = ? AND msg_id = ?",
                        (new_text or "", int(chat_id or 0), int(msg_id)))

    def mark_edited(self, chat_id: int, msg_id: int, new_text: str, ttl_minutes=60 * 24 * 15):
        now = time.time()
        expires = now + max(1, int(ttl_minutes)) * 60
        with self._conn() as con:
            row = con.execute("SELECT chat_id, chat_title, msg_id, sender_id, sender_name, text, media_path, media_type, created_at FROM buffer_messages WHERE chat_id=? AND msg_id=?",
                              (int(chat_id or 0), int(msg_id))).fetchone()
            if not row:
                return None
            c_id, title, mid, sid, sender, old, media, media_type, created = row
            con.execute("""INSERT INTO edited_archive
                (chat_id, chat_title, msg_id, sender_id, sender_name, old_text, new_text,
                 media_path, media_type, original_at, edited_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id, msg_id) DO UPDATE SET
                  new_text=excluded.new_text, edited_at=excluded.edited_at, expires_at=excluded.expires_at""",
                (c_id, title, mid, sid, sender, old or "", new_text or "", media or "", media_type or "", created, now, expires))
            con.execute("UPDATE buffer_messages SET text=?, expires_at=? WHERE chat_id=? AND msg_id=?",
                        (new_text or "", expires, int(chat_id or 0), int(msg_id)))
            return {"chat_id": c_id, "chat_title": title, "msg_id": mid, "sender_name": sender,
                    "old_text": old or "", "new_text": new_text or "", "media_path": media or "",
                    "media_type": media_type or "", "original_at": created, "edited_at": now}

    def get_buffered_chat_ids(self):
        with self._conn() as con:
            return [r[0] for r in con.execute("SELECT DISTINCT chat_id FROM buffer_messages WHERE expires_at > ?", (time.time(),)).fetchall()]

    def get_buffered_messages(self, chat_id: int):
        with self._conn() as con:
            rows = con.execute("SELECT msg_id, created_at FROM buffer_messages WHERE chat_id=? AND expires_at>?",
                               (int(chat_id), time.time())).fetchall()
        return rows

    def mark_missing_deleted(self, chat_id: int, server_ids: set[int], ttl_minutes=60 * 24 * 15):
        rows = self.get_buffered_messages(chat_id)
        missing = [mid for mid, _ in rows if int(mid) not in server_ids]
        return self.move_deleted_to_archive(chat_id, missing, ttl_minutes=ttl_minutes)

    def move_deleted_to_archive(self, chat_id, deleted_ids: list[int], ttl_minutes=60 * 24 * 15) -> list[dict]:
        if not deleted_ids:
            return []
        moved, now = [], time.time()
        expires = now + max(1, int(ttl_minutes)) * 60
        placeholders = ",".join("?" for _ in deleted_ids)
        with self._conn() as con:
            args = [int(chat_id)] + [int(x) for x in deleted_ids] if chat_id is not None else [int(x) for x in deleted_ids]
            query = f"SELECT id, chat_id, chat_title, msg_id, sender_id, sender_name, text, media_path, media_type, created_at FROM buffer_messages WHERE {'chat_id = ? AND ' if chat_id is not None else ''}msg_id IN ({placeholders})"
            rows = con.execute(query, args).fetchall()
            for r in rows:
                buf_id, c_id, c_title, m_id, s_id, s_name, txt, m_path, m_type, c_at = r
                con.execute("""INSERT INTO deleted_archive
                    (chat_id, chat_title, msg_id, sender_id, sender_name, text, media_path,
                     media_type, media_deleted, original_at, deleted_at, expires_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                    ON CONFLICT DO NOTHING""",
                    (c_id, c_title, m_id, s_id, s_name, txt, m_path, m_type, c_at, now, expires))
                con.execute("DELETE FROM buffer_messages WHERE id = ?", (buf_id,))
                moved.append({"chat_id": c_id, "chat_title": c_title, "msg_id": m_id,
                              "sender_name": s_name, "text": txt, "media_path": m_path,
                              "media_type": m_type, "original_at": c_at, "deleted_at": now})
        return moved

    def purge_expired_buffer(self) -> int:
        now = time.time()
        removed = 0
        with self._conn() as con:
            rows = con.execute("SELECT id, media_path FROM buffer_messages WHERE expires_at <= ?", (now,)).fetchall()
            for buf_id, m_path in rows:
                if m_path and os.path.exists(m_path):
                    try: os.remove(m_path)
                    except Exception: pass
                con.execute("DELETE FROM buffer_messages WHERE id = ?", (buf_id,))
                removed += 1
            for table in ("deleted_archive", "edited_archive"):
                con.execute(f"DELETE FROM {table} WHERE expires_at IS NOT NULL AND expires_at <= ?", (now,))
        return removed

    def list_deleted_archive(self, limit: int = 100) -> list[dict]:
        with self._conn() as con:
            rows = con.execute("""SELECT id, chat_id, chat_title, msg_id, sender_id, sender_name,
                text, media_path, media_type, media_deleted, original_at, deleted_at
                FROM deleted_archive ORDER BY deleted_at DESC LIMIT ?""", (int(limit),)).fetchall()
        keys = ("id", "chat_id", "chat_title", "msg_id", "sender_id", "sender_name", "text", "media_path", "media_type", "media_deleted", "original_at", "deleted_at")
        return [dict(zip(keys, r), media_deleted=bool(r[9])) for r in rows]

    def list_edited_archive(self, limit: int = 100) -> list[dict]:
        with self._conn() as con:
            rows = con.execute("""SELECT id, chat_id, chat_title, msg_id, sender_id, sender_name,
                old_text, new_text, media_path, media_type, original_at, edited_at
                FROM edited_archive ORDER BY edited_at DESC LIMIT ?""", (int(limit),)).fetchall()
        keys = ("id", "chat_id", "chat_title", "msg_id", "sender_id", "sender_name", "old_text", "new_text", "media_path", "media_type", "original_at", "edited_at")
        return [dict(zip(keys, r)) for r in rows]

    def get_message_status(self, chat_id: int, msg_id: int):
        with self._conn() as con:
            deleted = con.execute("SELECT 1 FROM deleted_archive WHERE chat_id=? AND msg_id=?", (int(chat_id or 0), int(msg_id))).fetchone()
            edited = con.execute("SELECT old_text, new_text FROM edited_archive WHERE chat_id=? AND msg_id=?", (int(chat_id or 0), int(msg_id))).fetchone()
        return {"deleted": bool(deleted), "edited": edited}

    def delete_media_only(self, archive_id: int) -> bool:
        with self._conn() as con:
            row = con.execute("SELECT media_path FROM deleted_archive WHERE id = ?", (int(archive_id),)).fetchone()
            if not row: return False
            m_path = row[0]
            if m_path and os.path.exists(m_path):
                try: os.remove(m_path)
                except Exception: pass
            con.execute("UPDATE deleted_archive SET media_path = '', media_deleted = 1 WHERE id = ?", (int(archive_id),))
        return True

    def stats(self) -> dict:
        with self._conn() as con:
            buf_cnt = con.execute("SELECT COUNT(*) FROM buffer_messages").fetchone()[0]
            del_cnt = con.execute("SELECT COUNT(*) FROM deleted_archive").fetchone()[0]
            edit_cnt = con.execute("SELECT COUNT(*) FROM edited_archive").fetchone()[0]
            med_cnt = con.execute("SELECT COUNT(*) FROM deleted_archive WHERE media_path != '' AND media_deleted = 0").fetchone()[0]
        return {"buffer": buf_cnt, "deleted": del_cnt, "edited": edit_cnt, "media": med_cnt}
