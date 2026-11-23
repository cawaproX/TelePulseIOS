import json
import os
import sqlite3
import time

DEFAULT_NOTIFY_SETTINGS = {
    "enabled": True,
    "in_app_banner": True,
    "show_preview": True,
    "notify_deleted": True,
    "buffer_ttl_minutes": 60,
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
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS buffer_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER,
                    chat_title TEXT,
                    msg_id INTEGER NOT NULL,
                    sender_id INTEGER,
                    sender_name TEXT,
                    text TEXT,
                    media_path TEXT,
                    media_type TEXT,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    UNIQUE(chat_id, msg_id)
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS deleted_archive (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER,
                    chat_title TEXT,
                    msg_id INTEGER NOT NULL,
                    sender_id INTEGER,
                    sender_name TEXT,
                    text TEXT,
                    media_path TEXT,
                    media_type TEXT,
                    media_deleted INTEGER DEFAULT 0,
                    original_at REAL,
                    deleted_at REAL NOT NULL
                )
                """
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS idx_buf_msg ON buffer_messages(msg_id)"
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS idx_buf_exp ON buffer_messages(expires_at)"
            )

    def push_to_buffer(
        self,
        chat_id: int,
        chat_title: str,
        msg_id: int,
        sender_id: int | None,
        sender_name: str,
        text: str,
        media_path: str = "",
        media_type: str = "",
        ttl_minutes: int = 60,
    ):
        now = time.time()
        expires = now + max(1, int(ttl_minutes)) * 60
        with self._conn() as con:
            con.execute(
                """
                INSERT OR REPLACE INTO buffer_messages
                (chat_id, chat_title, msg_id, sender_id, sender_name, text, media_path, media_type, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(chat_id or 0),
                    chat_title or "",
                    int(msg_id),
                    int(sender_id or 0),
                    sender_name or "",
                    text or "",
                    media_path or "",
                    media_type or "",
                    now,
                    expires,
                ),
            )

    def update_buffer_text(self, chat_id: int, msg_id: int, new_text: str):
        with self._conn() as con:
            con.execute(
                "UPDATE buffer_messages SET text = ? WHERE chat_id = ? AND msg_id = ?",
                (new_text or "", int(chat_id or 0), int(msg_id)),
            )

    def move_deleted_to_archive(self, chat_id: int | None, deleted_ids: list[int]) -> list[dict]:
        if not deleted_ids:
            return []
        moved = []
        now = time.time()
        placeholders = ",".join("?" for _ in deleted_ids)
        with self._conn() as con:
            if chat_id:
                rows = con.execute(
                    f"""
                    SELECT id, chat_id, chat_title, msg_id, sender_id, sender_name, text, media_path, media_type, created_at
                    FROM buffer_messages
                    WHERE chat_id = ? AND msg_id IN ({placeholders})
                    """,
                    [int(chat_id)] + [int(x) for x in deleted_ids],
                ).fetchall()
            else:
                # В личных чатах Telegram часто не передаёт chat_id в UpdateDeleteMessages
                rows = con.execute(
                    f"""
                    SELECT id, chat_id, chat_title, msg_id, sender_id, sender_name, text, media_path, media_type, created_at
                    FROM buffer_messages
                    WHERE msg_id IN ({placeholders})
                    """,
                    [int(x) for x in deleted_ids],
                ).fetchall()

            for r in rows:
                buf_id, c_id, c_title, m_id, s_id, s_name, txt, m_path, m_type, c_at = r
                con.execute(
                    """
                    INSERT INTO deleted_archive
                    (chat_id, chat_title, msg_id, sender_id, sender_name, text, media_path, media_type, media_deleted, original_at, deleted_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (c_id, c_title, m_id, s_id, s_name, txt, m_path, m_type, c_at, now),
                )
                con.execute("DELETE FROM buffer_messages WHERE id = ?", (buf_id,))
                moved.append(
                    {
                        "chat_id": c_id,
                        "chat_title": c_title,
                        "msg_id": m_id,
                        "sender_name": s_name,
                        "text": txt,
                        "media_path": m_path,
                        "media_type": m_type,
                    }
                )
        return moved

    def purge_expired_buffer(self) -> int:
        now = time.time()
        removed = 0
        with self._conn() as con:
            rows = con.execute(
                "SELECT id, media_path FROM buffer_messages WHERE expires_at <= ?",
                (now,),
            ).fetchall()
            for buf_id, m_path in rows:
                if m_path and os.path.exists(m_path):
                    try:
                        os.remove(m_path)
                    except Exception:
                        pass
                con.execute("DELETE FROM buffer_messages WHERE id = ?", (buf_id,))
                removed += 1
        return removed

    def list_deleted_archive(self, limit: int = 100) -> list[dict]:
        with self._conn() as con:
            rows = con.execute(
                """
                SELECT id, chat_id, chat_title, msg_id, sender_name, text, media_path, media_type, media_deleted, original_at, deleted_at
                FROM deleted_archive
                ORDER BY deleted_at DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        out = []
        for r in rows:
            out.append(
                {
                    "id": r[0],
                    "chat_id": r[1],
                    "chat_title": r[2],
                    "msg_id": r[3],
                    "sender_name": r[4],
                    "text": r[5],
                    "media_path": r[6],
                    "media_type": r[7],
                    "media_deleted": bool(r[8]),
                    "original_at": r[9],
                    "deleted_at": r[10],
                }
            )
        return out

    def delete_media_only(self, archive_id: int) -> bool:
        """Удаляет ТОЛЬКО медиафайл из архива, сохраняя текст и запись об удалённом сообщении."""
        with self._conn() as con:
            row = con.execute(
                "SELECT media_path FROM deleted_archive WHERE id = ?",
                (int(archive_id),),
            ).fetchone()
            if not row:
                return False
            m_path = row[0]
            if m_path and os.path.exists(m_path):
                try:
                    os.remove(m_path)
                except Exception:
                    pass
            con.execute(
                "UPDATE deleted_archive SET media_path = '', media_deleted = 1 WHERE id = ?",
                (int(archive_id),),
            )
        return True

    def stats(self) -> dict:
        with self._conn() as con:
            buf_cnt = con.execute("SELECT COUNT(*) FROM buffer_messages").fetchone()[0]
            del_cnt = con.execute("SELECT COUNT(*) FROM deleted_archive").fetchone()[0]
            med_cnt = con.execute(
                "SELECT COUNT(*) FROM deleted_archive WHERE media_path != '' AND media_deleted = 0"
            ).fetchone()[0]
        return {"buffer": buf_cnt, "deleted": del_cnt, "media": med_cnt}
