# --- TP_IOS_EVENT_LOOP_SHIM ---
import asyncio as _tp_asyncio

def _tp_install_threadsafe_loop():
    if getattr(_tp_asyncio, "_tp_ct_patched", False):
        return
    _orig_ct = _tp_asyncio.create_task
    _orig_ensure = _tp_asyncio.ensure_future

    def _get_main_loop():
        try:
            import gc
            from telethon import TelegramClient
            for obj in gc.get_objects():
                if isinstance(obj, TelegramClient) and getattr(obj, "loop", None):
                    return obj.loop
        except Exception:
            pass
        return getattr(_tp_asyncio, "_tp_saved_loop", None)

    def _safe_create_task(coro, *, name=None, context=None):
        try:
            loop = _tp_asyncio.get_running_loop()
            _tp_asyncio._tp_saved_loop = loop
            if context is not None:
                return _orig_ct(coro, name=name, context=context)
            return _orig_ct(coro, name=name)
        except RuntimeError:
            target_loop = _get_main_loop()
            if target_loop is not None:
                return _tp_asyncio.run_coroutine_threadsafe(coro, target_loop)
            raise

    def _safe_ensure_future(coro_or_future, *, loop=None):
        if loop is None:
            try:
                loop = _tp_asyncio.get_running_loop()
                _tp_asyncio._tp_saved_loop = loop
            except RuntimeError:
                loop = _get_main_loop()
        return _orig_ensure(coro_or_future, loop=loop)

    _tp_asyncio.create_task = _safe_create_task
    _tp_asyncio.ensure_future = _safe_ensure_future
    _tp_asyncio._tp_ct_patched = True

_tp_install_threadsafe_loop()
# --- END TP_IOS_EVENT_LOOP_SHIM ---

import asyncio
import base64
import hashlib
import inspect
import json
import mimetypes
import os
import shutil
import sqlite3
import ssl
import time
import tempfile
import traceback
import urllib.error
import urllib.request
from datetime import datetime

import flet as ft
_ELEVATED_BUTTON = getattr(ft, "ElevatedButton", getattr(ft, "Button", None))
_DROPDOWN_CHANGE_EVENT = "on_change"
from tg_theme import BG_OLED, MSG_IN_BG, glass_pill, get_top_inset, ios_settings_group, ios_settings_row, render_tg_markdown, tg_chat_tile
from deepseek_client import (fetch_available_models, fetch_remote_balance_async, get_model_cost_hint, load_deepseek_config, save_deepseek_config, ask_deepseek)
from telethon import TelegramClient, events
from telethon.errors import SessionPasswordNeededError
from archive_buffer import ArchiveBufferDB
from telethon.tl.functions.account import GetWallPapersRequest
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.tl.functions.messages import (
    GetAllStickersRequest,
    GetFullChatRequest,
    GetRecentStickersRequest,
    GetStickerSetRequest,
    SaveDraftRequest,
    SendReactionRequest,
)
from telethon.tl.functions.users import GetFullUserRequest
import telethon.tl.functions.payments as tl_payments
from telethon.tl.types import (
    Channel,
    Chat,
    DocumentAttributeSticker,
    InputMessagesFilterDocument,
    InputMessagesFilterMusic,
    InputMessagesFilterPhotoVideo,
    InputMessagesFilterUrl,
    InputMessagesFilterVoice,
    InputStickerSetID,
    PhotoCachedSize,
    PhotoSize,
    PhotoSizeProgressive,
    ReactionEmoji,
    User,
    UserStatusLastMonth,
    UserStatusLastWeek,
    UserStatusOffline,
    UserStatusOnline,
    UserStatusRecently,
)

# --- Хранилище в песочнице iOS (или локальная папка при тесте на Mac) ---
DATA_DIR = os.environ.get("FLET_APP_STORAGE_DATA") or os.path.expanduser("~/TelePulseIOSData")
MEDIA_DIR = os.path.join(DATA_DIR, "saved_media")
AVATAR_DIR = os.path.join(DATA_DIR, "avatars")
CACHE_DIR = os.path.join(DATA_DIR, "media_cache")
STICKER_DIR = os.path.join(DATA_DIR, "stickers_cache")
WALLPAPER_DIR = os.path.join(DATA_DIR, "wallpapers")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
SESSION_PATH = os.path.join(DATA_DIR, "telepulse_ios_session")
DB_PATH = os.path.join(DATA_DIR, "archive_ios.db")
MAX_ARCHIVE_FILE_BYTES = 30 * 1024 * 1024
QUICK_REACTIONS = ["❤️", "🔥", "👍", "😂", "👎", "😱", "🎉", "💩", "🤡", "🫡", "🙏", "⚡"]

for _d in (DATA_DIR, MEDIA_DIR, AVATAR_DIR, CACHE_DIR, STICKER_DIR, WALLPAPER_DIR):
    os.makedirs(_d, exist_ok=True)

# --- Палитра iOS Telegram Dark Pink ---
BG_APP = "#000000"
BG_BAR = "#121214"
BG_SURFACE = "#1c1c1e"
BG_INPUT = "#252528"
BG_BUBBLE_IN = "#1c1c1e"
BG_BUBBLE_OUT = "#b82972"
ACCENT = "#ec4899"
ACCENT_SOFT = "#f472b6"
TEXT_MAIN = "#ffffff"
TEXT_SUB = "#8e8e93"
BORDER_DIM = "#2c2c2e"
AVATAR_COLORS = ["#e17076", "#faa774", "#a695e7", "#7bc862", "#6ec9cb", "#65aadd", "#ee7aae", "#ec4899"]
RU_MONTHS = {1: "янв", 2: "фев", 3: "мар", 4: "апр", 5: "май", 6: "июн", 7: "июл", 8: "авг", 9: "сен", 10: "окт", 11: "ноя", 12: "дек"}

_FIT = getattr(ft, "BoxFit", getattr(ft, "ImageFit", None))
FIT_COVER = getattr(_FIT, "COVER", None) if _FIT else None
FIT_CONTAIN = getattr(_FIT, "CONTAIN", None) if _FIT else None
CLIP_AA = getattr(getattr(ft, "ClipBehavior", None), "ANTI_ALIAS", None)
ELLIPSIS = getattr(getattr(ft, "TextOverflow", None), "ELLIPSIS", None)
_IC = getattr(ft, "Icons", None)
IC_DONE = getattr(_IC, "DONE", None) if _IC else None
IC_DONE_ALL = getattr(_IC, "DONE_ALL", None) if _IC else None


def pad(l=0, t=0, r=0, b=0):
    return ft.Padding.only(left=l, top=t, right=r, bottom=b) if hasattr(ft, "Padding") else l


def brd(w=1, c=BORDER_DIM):
    return ft.Border.all(w, c) if hasattr(ft, "Border") else None


def img(src, w=None, h=None, r=None, cover=False, contain=False):
    kw = {"src": src}
    if w is not None: kw["width"] = w
    if h is not None: kw["height"] = h
    if r is not None: kw["border_radius"] = r
    if cover and FIT_COVER is not None: kw["fit"] = FIT_COVER
    elif contain and FIT_CONTAIN is not None: kw["fit"] = FIT_CONTAIN
    return ft.Image(**kw)


def txt(val, size=13, color=TEXT_MAIN, weight=None, lines=None, sel=False):
    kw = {"value": str(val), "size": size, "color": color, "selectable": sel}
    if weight is not None: kw["weight"] = weight
    if lines is not None:
        kw["max_lines"] = lines
        if ELLIPSIS is not None: kw["overflow"] = ELLIPSIS
    return ft.Text(**kw)


def chk_icon(is_read, on_accent=False, size=14):
    col = "#FF4D8D" if is_read else ("#fbcfe8" if on_accent else TEXT_SUB)
    if is_read and IC_DONE_ALL is not None:
        return ft.Icon(IC_DONE_ALL, size=size, color=col)
    if not is_read and IC_DONE is not None:
        return ft.Icon(IC_DONE, size=size, color=col)
    return txt("✓✓" if is_read else "✓", size=11, color=col, weight=ft.FontWeight.BOLD)


def fmt_size(b):
    if not b or b <= 0: return "0 КБ"
    if b < 1024 * 1024: return f"{b / 1024:.0f} КБ"
    return f"{b / (1024 * 1024):.1f} МБ"


def fmt_dur(sec):
    s = int(sec or 0)
    return f"{s // 60:02d}:{s % 60:02d}"


def fmt_date_pill(dt):
    if not dt: return ""
    d = (dt.astimezone() if dt.tzinfo else dt).date()
    today = datetime.now().date()
    if d == today: return "Сегодня"
    if (today - d).days == 1: return "Вчера"
    return f"{d.day} {RU_MONTHS.get(d.month, '')}"


def fmt_status(ent):
    if isinstance(ent, Channel):
        n = getattr(ent, "participants_count", None)
        return f"{n} подписчиков" if (n and ent.broadcast) else (f"{n} участников" if n else ("Канал" if ent.broadcast else "Группа"))
    if isinstance(ent, Chat):
        n = getattr(ent, "participants_count", None)
        return f"{n} участников" if n else "Группа"
    st = getattr(ent, "status", None)
    if isinstance(st, UserStatusOnline): return "в сети"
    if isinstance(st, UserStatusOffline):
        was = st.was_online.astimezone()
        return f"был(а) в {was.strftime('%H:%M')}" if was.date() == datetime.now().date() else f"был(а) {was.strftime('%d.%m')}"
    if isinstance(st, UserStatusRecently): return "был(а) недавно"
    if isinstance(st, UserStatusLastWeek): return "был(а) на этой неделе"
    if isinstance(st, UserStatusLastMonth): return "был(а) в этом месяце"
    return "Telegram"


def dir_size(path):
    t = 0
    if not os.path.exists(path): return 0
    for r, _, fs in os.walk(path):
        for f in fs:
            try: t += os.path.getsize(os.path.join(r, f))
            except Exception: pass
    return t


def av_path(eid):
    return os.path.join(AVATAR_DIR, f"{eid}.jpg")


def make_avatar(eid, title, size=48):
    p = av_path(eid)
    init = "".join([w[0] for w in (title or "?").split()[:2]]).upper() or "?"
    col = AVATAR_COLORS[int(hashlib.md5(str(eid).encode()).hexdigest(), 16) % len(AVATAR_COLORS)]
    inner = img(p, w=size, h=size, r=size // 2, cover=True) if (os.path.exists(p) and os.path.getsize(p) > 0) else txt(init, size=max(13, size // 3), weight=ft.FontWeight.BOLD)
    kw = {"width": size, "height": size, "border_radius": size // 2, "bgcolor": col, "alignment": ft.alignment.center, "content": inner}
    if CLIP_AA is not None: kw["clip_behavior"] = CLIP_AA
    return ft.Container(**kw)


def sticker_emoji(doc):
    for a in getattr(doc, "attributes", []) or []:
        if isinstance(a, DocumentAttributeSticker) and getattr(a, "alt", None):
            return a.alt
    return "✨"


def sticker_path(doc_id):
    return os.path.join(STICKER_DIR, f"st_{doc_id}.webp")


async def dl_sticker_preview(tg, doc, traffic_cb=None):
    if not doc: return None
    out = sticker_path(doc.id)
    if os.path.exists(out) and os.path.getsize(out) > 0: return out
    mime = (getattr(doc, "mime_type", "") or "").lower()
    try:
        if mime == "image/webp":
            await tg.download_media(doc, file=out)
        else:
            thumbs = [t for t in (getattr(doc, "thumbs", None) or []) if isinstance(t, (PhotoSize, PhotoSizeProgressive, PhotoCachedSize))]
            if thumbs:
                await tg.download_media(doc, file=out, thumb=thumbs[-1])
        if os.path.exists(out) and os.path.getsize(out) > 0:
            if traffic_cb: traffic_cb("rx", os.path.getsize(out))
            return out
    except Exception:
        pass
    return None


# --- Конфиг, БД (архив при открытом приложении + кэш расшифровок) ---
def load_cfg():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"api_id": "", "api_hash": "", "gemini_key": "", "phone": ""}


def save_cfg(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS tp_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, msg_id INTEGER, chat_title TEXT, sender TEXT, text TEXT, created_at TEXT, media_path TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS tp_deleted (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, msg_id INTEGER, chat_title TEXT, sender TEXT, text TEXT, deleted_at TEXT, media_path TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS tp_media (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_title TEXT, file_path TEXT, saved_at TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS tp_transcripts (chat_id INTEGER, msg_id INTEGER, text TEXT, PRIMARY KEY (chat_id, msg_id))")
    conn.commit()
    conn.close()


def db_save_msg(cid, mid, ctitle, sender, text, mpath=None):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("INSERT INTO tp_messages (chat_id, msg_id, chat_title, sender, text, created_at, media_path) VALUES (?,?,?,?,?,?,?)", (cid, mid, ctitle, sender, text, datetime.now().strftime("%d.%m %H:%M"), mpath))
    conn.commit()
    conn.close()


def db_upd_media(cid, mid, mpath):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("UPDATE tp_messages SET media_path=? WHERE chat_id=? AND msg_id=?", (mpath, cid, mid))
    conn.commit()
    conn.close()


def db_rec_deleted(cid, mids):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    hit = False
    for mid in mids:
        q = "SELECT chat_id,msg_id,chat_title,sender,text,media_path FROM tp_messages WHERE chat_id=? AND msg_id=? ORDER BY id DESC LIMIT 1" if cid is not None else "SELECT chat_id,msg_id,chat_title,sender,text,media_path FROM tp_messages WHERE msg_id=? ORDER BY id DESC LIMIT 1"
        row = cur.execute(q, (cid, mid) if cid is not None else (mid,)).fetchone()
        if row:
            cur.execute("INSERT INTO tp_deleted (chat_id,msg_id,chat_title,sender,text,deleted_at,media_path) VALUES (?,?,?,?,?,?,?)", (*row[:5], datetime.now().strftime("%d.%m %H:%M"), row[5]))
            hit = True
    conn.commit()
    conn.close()
    return hit


def db_get_deleted(limit=60):
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute("SELECT chat_title,sender,text,deleted_at,media_path FROM tp_deleted ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return rows


def db_save_media(ctitle, fpath):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("INSERT INTO tp_media (chat_title,file_path,saved_at) VALUES (?,?,?)", (ctitle, fpath, datetime.now().strftime("%d.%m %H:%M")))
    conn.commit()
    conn.close()


def db_get_media(limit=40):
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute("SELECT chat_title,file_path,saved_at FROM tp_media ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return rows


def db_get_tr(cid, mid):
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute("SELECT text FROM tp_transcripts WHERE chat_id=? AND msg_id=?", (cid, mid)).fetchone()
    conn.close()
    return row[0] if row else None


def db_save_tr(cid, mid, text):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("INSERT OR REPLACE INTO tp_transcripts (chat_id,msg_id,text) VALUES (?,?,?)", (cid, mid, text))
    conn.commit()
    conn.close()


def prune_dir(folder, max_days, max_mb):
    if not os.path.exists(folder): return 0, 0
    now, entries, rm, freed = time.time(), [], 0, 0
    for r, _, fs in os.walk(folder):
        for f in fs:
            fp = os.path.join(r, f)
            try:
                st = os.stat(fp)
                entries.append((st.st_mtime, st.st_size, fp))
            except Exception:
                pass
    entries.sort(key=lambda x: x[0])
    if max_days > 0:
        cut = now - max_days * 86400
        kept = []
        for mt, sz, fp in entries:
            if mt < cut:
                try: os.remove(fp); rm += 1; freed += sz
                except Exception: kept.append((mt, sz, fp))
            else:
                kept.append((mt, sz, fp))
        entries = kept
    if max_mb > 0:
        lim = int(max_mb) * 1024 * 1024
        tot = sum(e[1] for e in entries)
        for mt, sz, fp in entries:
            if tot <= lim: break
            try: os.remove(fp); tot -= sz; rm += 1; freed += sz
            except Exception: pass
    return rm, freed


# --- Gemini REST API на urllib + certifi (100% iOS-совместимо без curl) ---
_MODELS_CACHE = {}


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _http_json(url, payload_bytes=None, timeout=65):
    headers = {"Content-Type": "application/json"} if payload_bytes is not None else {}
    req = urllib.request.Request(url, data=payload_bytes, headers=headers, method="POST" if payload_bytes is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
            raw = resp.read()
            return json.loads(raw.decode("utf-8", errors="ignore")), len(raw)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return json.loads(raw.decode("utf-8", errors="ignore")), len(raw)
        except Exception:
            raise RuntimeError(f"HTTP {e.code}: {raw.decode('utf-8', errors='ignore')[:180]}")


def _discover_models(key):
    now = time.time()
    c = _MODELS_CACHE.get(key)
    if c and (now - c[0]) < 600: return c[1]
    pref = ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash-lite", "gemini-3.0-flash", "gemini-2.5-flash", "gemini-2.5-pro"]
    skip = ("embedding", "imagen", "veo", "tts", "aqa", "lyria", "robotics", "computer-use")
    found = []
    try:
        data, _ = _http_json(f"https://generativelanguage.googleapis.com/v1beta/models?key={key}", None, timeout=15)
        for it in data.get("models", []):
            if "generateContent" not in it.get("supportedGenerationMethods", []): continue
            mn = it.get("name", "").replace("models/", "")
            if mn and not any(s in mn.lower() for s in skip):
                found.append(mn)
    except Exception:
        pass
    out = list(dict.fromkeys(pref + found))
    _MODELS_CACHE[key] = (now, out)
    return out


def ask_gemini_sync(api_key, prompt, media_path=None, mime_type=None, traffic_cb=None):
    keys = [k.strip() for k in str(api_key).replace("\n", ",").split(",") if k.strip()]
    if not keys:
        raise RuntimeError("Не указан Gemini API Key.")
    parts = [{"text": prompt}]
    if media_path and os.path.exists(media_path):
        if os.path.getsize(media_path) > 19 * 1024 * 1024:
            raise RuntimeError("Файл больше 19 МБ.")
        with open(media_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        parts.append({"inline_data": {"mime_type": mime_type or mimetypes.guess_type(media_path)[0] or "application/octet-stream", "data": b64}})

    payload = json.dumps({"contents": [{"parts": parts}]}).encode("utf-8")
    if traffic_cb: traffic_cb("tx", len(payload))
    errs = []
    for ki, k in enumerate(keys, 1):
        for mn in _discover_models(k):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mn}:generateContent?key={k}"
            for attempt in range(2):
                try:
                    data, rlen = _http_json(url, payload, timeout=70)
                    if traffic_cb: traffic_cb("rx", rlen)
                    cands = data.get("candidates") or []
                    if cands:
                        out = "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", [])).strip()
                        if out: return out
                    if "error" in data:
                        msg = data["error"].get("message", str(data["error"]))
                        if any(w in msg.lower() for w in ("high demand", "overloaded", "temporarily")) and attempt == 0:
                            time.sleep(2.5)
                            continue
                        errs.append(f"[Ключ {ki}] {mn}: {msg}")
                        break
                    errs.append(f"[Ключ {ki}] {mn}: пустой ответ")
                    break
                except Exception as ex:
                    errs.append(f"[Ключ {ki}] {mn}: {ex}")
                    break
    raise RuntimeError("Ошибка Gemini:\n" + "\n".join(errs[:4]))


async def main(page: ft.Page):
    init_db()
    archive_buffer = ArchiveBufferDB()
    archive_buffer.purge_expired_buffer()
    cfg = load_cfg()

    saved_styles = cfg.get("styles")
    if not isinstance(saved_styles, list) or not saved_styles:
        saved_styles = [{"id": "learned", "name": "🧠 Мой изученный", "prompt": cfg.get("style_profile", "")}]
        cfg["styles"] = saved_styles
        cfg["active_style_id"] = "learned"
        save_cfg(cfg)

    page.title = "TelePulse AI"
    page.bgcolor = BG_APP
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = 0

    state = {
        "tg": None, "me": None, "phone_hash": None,
        "dialogs_main": [], "dialogs_archived": [], "dialogs": [], "showing_archive": False,
        "sel_dlg": None, "chat": None, "cid": None, "ctitle": "", "msgs": [],
        "rendered_ids": set(), "msg_rows": {}, "chk_slots": {}, "rx_slots": {}, "tr_slots": {}, "archive_status_slots": {}, "last_date": None,
        "read_map": {}, "drafts": {}, "av_slots": {}, "ent_names": {},
        "screen": "chats",  # chats | chat | profile | ai | archive | settings
        "news_filter": "Для Вас", "news_expanded": False,
        "ai_subtab": "style",  # style | report
        "arch_subtab": "deleted",  # deleted | media
        "auto_save": bool(cfg.get("auto_save", True)),
        "arch_days": int(cfg.get("arch_days", 14)),
        "deleted_ids": set(), "edited_old": {},
        "arch_mb": int(cfg.get("arch_mb", 500)),
        "rx": int(cfg.get("rx", 0)), "tx": int(cfg.get("tx", 0)),
        "wp_path": cfg.get("wp_path", ""), "chat_wps": {},
        "ai_mode": cfg.get("ai_mode", "off"),
        "ai_scope": cfg.get("ai_scope", "selected"),
        "ai_allowed": set(cfg.get("ai_allowed", [])),
        "ai_read_mine": bool(cfg.get("ai_read_mine", True)),
        "ai_reply_media": bool(cfg.get("ai_reply_media", True)),
        "ai_max_sec": int(cfg.get("ai_max_sec", 60)),
        "ai_delay": int(cfg.get("ai_delay", 3)),
        "ai_ctx_n": int(cfg.get("ai_ctx_n", 10)),
        "afk_on": bool(cfg.get("afk_on", False)),
        "afk_min": int(cfg.get("afk_min", 5)),
        "afk_txt": cfg.get("afk_txt", "Сейчас занят, отвечу чуть позже"),
        "afk_tasks": {}, "afk_sent": {}, "pending_tasks": {},
        "styles": saved_styles, "active_style": cfg.get("active_style_id", saved_styles[0]["id"]),
        "learn_n": int(cfg.get("learn_n", 500)), "style_count": int(cfg.get("style_count", 0)),
        "chat_prompts": dict(cfg.get("chat_prompts", {})), "chat_learn_n": int(cfg.get("chat_learn_n", 300)),
        "focused": {}, "adding_style": False,
        "pending_media": None, "picker_mode": "attach",
        "sticker_open": False, "stickers_loaded": False, "st_sets": [], "st_rec": [], "st_seq": 0,
        "listeners": False, "chat_seq": 0,
    }

    def upd():
        try: page.update()
        except Exception: pass

    def add_tr(d, n):
        if n and n > 0:
            state[d] += int(n)
            cfg[d] = state[d]

    def active_style():
        for s in state["styles"]:
            if s.get("id") == state["active_style"]: return s
        return state["styles"][0]

    def persist():
        for k, ck in [
            ("ai_mode", "ai_mode"), ("ai_scope", "ai_scope"), ("ai_read_mine", "ai_read_mine"),
            ("ai_reply_media", "ai_reply_media"), ("ai_max_sec", "ai_max_sec"), ("ai_delay", "ai_delay"),
            ("ai_ctx_n", "ai_ctx_n"), ("afk_on", "afk_on"), ("afk_min", "afk_min"), ("afk_txt", "afk_txt"),
            ("styles", "styles"), ("active_style", "active_style_id"), ("learn_n", "learn_n"),
            ("style_count", "style_count"), ("chat_prompts", "chat_prompts"), ("chat_learn_n", "chat_learn_n"),
            ("auto_save", "auto_save"), ("arch_days", "arch_days"), ("arch_mb", "arch_mb"),
            ("wp_path", "wp_path"), ("rx", "rx"), ("tx", "tx"),
        ]:
            cfg[ck] = state[k]
        cfg["ai_allowed"] = list(state["ai_allowed"])
        save_cfg(cfg)

    def toast(msg, color=TEXT_SUB):
        status_bar_txt.value = msg
        status_bar_txt.color = color
        upd()

    # --- Модальный просмотрщик изображений на весь экран ---
    viewer_img_slot = ft.Container(expand=True, alignment=ft.alignment.center)
    viewer_overlay = ft.Container(
        visible=False, left=0, right=0, top=0, bottom=0, bgcolor="#f0000000",
        content=ft.Stack(expand=True, controls=[
            ft.Container(left=0, right=0, top=0, bottom=0, padding=16, content=viewer_img_slot),
            ft.Container(
                width=40, height=40, top=get_top_inset(page) + 4, right=16,
                border_radius=20, bgcolor="#991C1C1E",
                alignment=ft.alignment.center, on_click=lambda e: close_viewer(),
                content=txt("✕", size=18, color="#ffffff", weight=ft.FontWeight.BOLD),
            ),
        ]),
    )

    def open_img_viewer(path):
        if path and os.path.exists(path):
            viewer_img_slot.content = img(path, contain=True)
            viewer_overlay.visible = True
            upd()

    def close_viewer():
        viewer_overlay.visible = False
        viewer_img_slot.content = None
        upd()

    # --- FilePicker для медиа, файлов и обоев на iOS ---
    def on_pick_result(e):
        files = getattr(e, "files", None) or []
        if not files or not files[0].path: return
        p = files[0].path
        if state["picker_mode"] == "wallpaper":
            dst = os.path.join(WALLPAPER_DIR, f"wp_{int(time.time())}{os.path.splitext(p)[1]}")
            try:
                shutil.copy2(p, dst)
                state["wp_path"] = dst
                persist()
                apply_wp(dst)
                toast("🖼 Обои установлены", "#4ade80")
            except Exception as ex:
                toast(f"Ошибка обоев: {ex}", "#f87171")
        else:
            is_img = p.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".mov"))
            state["pending_media"] = {"path": p, "as_file": not is_img}
            refresh_attach_preview()

    file_picker = ft.FilePicker(on_result=on_pick_result)
    page.overlay.append(file_picker)

    async def trigger_file_pick(mode="attach"):
        state["picker_mode"] = mode
        try:
            r = file_picker.pick_files(allow_multiple=False)
            if inspect.isawaitable(r): await r
        except Exception as ex:
            toast(f"Выбор файла: {ex}", "#fbbf24")

    # --- Базовые виджеты ---
    status_bar_txt = txt("Готово", size=11, color=TEXT_SUB, lines=1)
    root_slot = ft.Container(expand=True, bgcolor=BG_APP)
    search_field = ft.TextField(hint_text="🔍 Поиск", height=38, text_size=14, bgcolor="transparent", color=TEXT_MAIN, border_color="transparent", border_radius=19, content_padding=pad(16, 6, 16, 6))
    search_pill = glass_pill(search_field, padding=pad(0, 0, 0, 0), radius=19, height=38, border=ft.border.all(0.8, "#55FFFFFF"))
    chats_col = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=2)
    chats_col.controls.append(ft.Container(height=100))

    # --- Элементы экрана чата ---
    wp_img_layer = ft.Container(left=0, right=0, top=0, bottom=0, visible=False)
    wp_scrim = ft.Container(left=0, right=0, top=0, bottom=0, bgcolor="#b8000000", visible=False)
    bottom_anchor = ft.Container(key="ios_bottom", height=2)

    def blur_chat_input():
        try:
            msg_input.blur()
        except Exception:
            pass

    chat_scroll_state = {"up": False, "unread": 0}

    def on_messages_scroll(e):
        blur_chat_input()
        try:
            pixels = float(getattr(e, "pixels", 0) or 0)
            max_extent = float(getattr(e, "max_scroll_extent", 0) or 0)
            chat_scroll_state["up"] = max_extent - pixels > 48
            jump_to_bottom_btn.visible = chat_scroll_state["up"]
            if jump_to_bottom_btn.visible:
                _set_jump_badge(chat_scroll_state["unread"])
            else:
                chat_scroll_state["unread"] = 0
                _set_jump_badge(0)
            upd()
        except Exception:
            pass

    msgs_col = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=6, on_scroll=on_messages_scroll)

    def apply_wp(path):
        if path and os.path.exists(path) and os.path.getsize(path) > 0:
            wp_img_layer.content = img(path, cover=True)
            wp_img_layer.visible = True
            wp_scrim.visible = True
        else:
            wp_img_layer.content = None
            wp_img_layer.visible = False
            wp_scrim.visible = False
        upd()

    if state["wp_path"] and os.path.exists(state["wp_path"]):
        apply_wp(state["wp_path"])

    hdr_av = ft.Container(width=36, height=36)
    hdr_title = txt("Чат", size=15, weight=ft.FontWeight.BOLD, lines=1)
    hdr_sub = txt("", size=11, color=TEXT_SUB, lines=1)
    hdr_mode_t = txt("🚫", size=12, weight=ft.FontWeight.BOLD)
    hdr_mode_btn = ft.Container(padding=pad(9, 5, 9, 5), border_radius=14, bgcolor=BG_INPUT, content=hdr_mode_t)
    hdr_tgt_t = txt("🎯", size=12, weight=ft.FontWeight.BOLD)
    hdr_tgt_btn = ft.Container(padding=pad(9, 5, 9, 5), border_radius=14, bgcolor=BG_INPUT, content=hdr_tgt_t)
    hdr_cp_t = txt("📝", size=12)
    hdr_cp_btn = ft.Container(padding=pad(9, 5, 9, 5), border_radius=14, bgcolor=BG_INPUT, content=hdr_cp_t, on_click=lambda e: open_screen("ai"))

    msg_input = ft.TextField(hint_text="Сообщение...", expand=True, height=40, text_size=14, bgcolor="transparent", color=TEXT_MAIN, border_color="transparent", border_radius=20, content_padding=pad(14, 8, 14, 8))
    ai_draft_btn = ft.Container(width=36, height=36, border_radius=18, bgcolor="#4a1936", alignment=ft.alignment.center, visible=state["ai_mode"] != "off", content=txt("✨", size=15))
    input_sparkle_btn = ft.Container(width=32, height=32, border_radius=16, bgcolor="#4a1936", alignment=ft.alignment.center, content=txt("✨", size=15))
    composer_action = ft.Container(width=40, height=40, border_radius=20, bgcolor=ACCENT_SOFT, alignment=ft.alignment.center, content=txt("🎤", size=16, color="#ffffff"))
    attach_preview = ft.Container(visible=False, padding=pad(12, 8, 12, 8), bgcolor=BG_SURFACE, border=brd())

    st_tabs_row = ft.Row(scroll=ft.ScrollMode.AUTO, spacing=6)
    st_grid_wrap = ft.Row(wrap=True, spacing=8, run_spacing=8)
    st_lbl = txt("Стикеры", size=11, color=TEXT_SUB)
    sticker_panel = ft.Container(
        visible=False, height=240, padding=pad(10, 8, 10, 8), bgcolor=BG_BAR, border=brd(),
        content=ft.Column(expand=True, spacing=6, controls=[
            ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[st_lbl, ft.Container(padding=pad(8, 2, 8, 2), border_radius=8, bgcolor=BG_INPUT, on_click=lambda e: toggle_stickers(False), content=txt("✕", size=11, color=TEXT_SUB))]),
            st_tabs_row,
            ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, controls=[st_grid_wrap]),
        ]),
    )

    # --- Отмена задач ИИ / AFK при ручном ответе ---
    def cancel_auto(cid):
        for dct in (state["pending_tasks"], state["afk_tasks"]):
            t = dct.pop(cid, None)
            if t and not t.done(): t.cancel()

    def sync_mode_pills():
        m = state["ai_mode"]
        hdr_mode_t.value = "🤖" if m == "auto" else ("✍️" if m == "manual" else "🚫")
        hdr_mode_btn.bgcolor = "#166534" if m == "auto" else ("#854d0e" if m == "manual" else BG_INPUT)
        ai_draft_btn.visible = m != "off"
        cid = state["cid"]
        if cid is not None:
            on_here = (state["ai_scope"] == "all" and isinstance(state["chat"], User)) or (cid in state["ai_allowed"])
            hdr_tgt_btn.bgcolor = "#166534" if on_here else BG_INPUT
            has_cp = bool((state["chat_prompts"].get(str(cid)) or "").strip())
            hdr_cp_btn.bgcolor = ACCENT if has_cp else BG_INPUT
        upd()

    def cycle_mode(e=None):
        order = ["off", "manual", "auto"]
        state["ai_mode"] = order[(order.index(state["ai_mode"]) + 1) % 3]
        persist()
        toast({"off": "ИИ выключен", "manual": "Режим Мануал (черновик)", "auto": "Режим Авто"}[state["ai_mode"]], ACCENT_SOFT)
        sync_mode_pills()

    def toggle_chat_target(cid, name=""):
        state["ai_scope"] = "selected"
        if cid in state["ai_allowed"]:
            state["ai_allowed"].remove(cid)
            toast(f"ИИ выкл для {name or cid}", TEXT_SUB)
        else:
            state["ai_allowed"].add(cid)
            toast(f"🎯 ИИ вкл для {name or cid}", "#4ade80")
        persist()
        sync_mode_pills()

    hdr_mode_btn.on_click = cycle_mode
    hdr_tgt_btn.on_click = lambda e: toggle_chat_target(state["cid"], state["ctitle"]) if state["cid"] is not None else None

    async def scroll_bottom():
        await asyncio.sleep(0.06)
        try:
            r = msgs_col.scroll_to(offset=-1, duration=300)
            if inspect.isawaitable(r): await r
        except Exception:
            try:
                r = msgs_col.scroll_to(key="ios_bottom", duration=0)
                if inspect.isawaitable(r): await r
            except Exception:
                pass

    # --- Расшифровка ГС / видеокружков ---
    async def transcribe_db(cid, msg, kind="voice"):
        c = db_get_tr(cid, msg.id)
        if c: return c
        key = (cfg.get("gemini_key") or "").strip()
        ext, mime = (".ogg", "audio/ogg") if kind == "voice" else (".mp4", "video/mp4")
        p = os.path.join(CACHE_DIR, f"m_{cid}_{msg.id}{ext}")
        file_type = getattr(getattr(msg, "file", None), "mime_type", None) or mime
        if not key:
            raise RuntimeError(f"Расшифровка не отправлена: нет Gemini API Key; тип={file_type}, байт=0")
        try:
            if not os.path.exists(p) or os.path.getsize(p) == 0:
                dl = await state["tg"].download_media(msg, file=p)
                if not dl: raise RuntimeError("Telegram вернул пустой путь при скачивании")
                p = dl
                add_tr("rx", os.path.getsize(p))
            size = os.path.getsize(p) if os.path.exists(p) else 0
            if not size:
                raise RuntimeError("скачанный файл пуст или отсутствует")
            file_type = getattr(getattr(msg, "file", None), "mime_type", None) or mime
            tr = await asyncio.to_thread(ask_gemini_sync, key, "Сделай точную дословную расшифровку речи без вступлений и пояснений — только текст.", p, mime, add_tr)
            tr = (tr or "").strip()
            if tr.startswith("Ошибка расшифровки:") or tr.startswith("[ИИ] Расшифровка"):
                raise RuntimeError(tr[:180])
            if not tr:
                raise RuntimeError("модель вернула пустой ответ")
            db_save_tr(cid, msg.id, tr)
            return tr
        except Exception as ex:
            try: size = os.path.getsize(p) if os.path.exists(p) else 0
            except Exception: size = 0
            raise RuntimeError(f"Расшифровка: тип={file_type}, байт={size}; {str(ex)[:180]}") from ex

    async def transcribe_ui(cid, msg, box, lbl, kind="voice"):
        box.visible = True
        lbl.value = "⏳ Расшифровываю..."
        upd()
        try:
            t = await transcribe_db(cid, msg, kind)
            lbl.value = f"📝 {t}"
            toast("Расшифровка готова", "#4ade80")
        except Exception as ex:
            lbl.value = f"❌ {str(ex)[:220]}"
        upd()

    voice_players = {}

    async def toggle_voice_playback(cid, msg, status_lbl, progress, play_btn):
        try:
            audio_cls = getattr(ft, "Audio", None)
            if audio_cls is None:
                try:
                    from flet_audio import Audio as audio_cls
                except Exception:
                    status_lbl.value = "Плеер ГС недоступен в этой сборке"
                    upd()
                    return
            path = os.path.join(CACHE_DIR, f"voice_{cid}_{msg.id}.ogg")
            player_key = (cid, msg.id)
            player_info = voice_players.get(player_key)
            if player_info:
                player = player_info["player"]
                if player_info["playing"]:
                    result = player.pause()
                    if inspect.isawaitable(result): await result
                    player_info["playing"] = False
                    play_btn.value = "▶"
                    status_lbl.value = "Пауза"
                    upd()
                    return
                result = player.play()
                if inspect.isawaitable(result): await result
                player_info["playing"] = True
                play_btn.value = "⏸"
                status_lbl.value = "Воспроизведение"
                upd()
                return
            status_lbl.value = "Загружаю голосовое…"
            upd()
            if not os.path.exists(path) or os.path.getsize(path) == 0:
                downloaded = await state["tg"].download_media(msg, file=path)
                if not downloaded or not os.path.exists(path) or os.path.getsize(path) == 0:
                    raise RuntimeError("Telegram не вернул аудиофайл")
                add_tr("rx", os.path.getsize(path))
            duration = max(1, int(getattr(getattr(msg, "file", None), "duration", 0) or 0))
            def on_audio_position(e):
                try:
                    pos = float(getattr(e, "data", 0) or 0) / 1000.0
                    progress.value = max(0.0, min(1.0, pos / duration))
                    status_lbl.value = f"{fmt_dur(pos)} / {fmt_dur(duration)}"
                    upd()
                except Exception:
                    pass
            player = audio_cls(src=path, autoplay=False)
            try: player.on_position_changed = on_audio_position
            except Exception: pass
            page.overlay.append(player)
            voice_players[player_key] = {"player": player, "playing": True}
            play_btn.value = "⏸"
            status_lbl.value = "Воспроизведение"
            result = player.play()
            if inspect.isawaitable(result): await result
            upd()
        except Exception as ex:
            status_lbl.value = f"Не удалось воспроизвести: {str(ex)[:130]}"
            play_btn.value = "▶"
            upd()

    # --- Умная генерация ответа (персональный контекст чата + общий стиль + реплай-фокус + связка) ---
    async def generate_reply(chat_ent, chat_title, cid):
        key = (cfg.get("gemini_key") or "").strip()
        if not key: raise RuntimeError("Не указан Gemini API Key")
        ctx_n = max(5, min(50, int(state["ai_ctx_n"])))
        recent = list(reversed(await state["tg"].get_messages(chat_ent, limit=ctx_n)))
        mmap = {m.id: m for m in recent}

        miss_ids = [m.reply_to_msg_id for m in recent if m.is_reply and m.reply_to_msg_id and m.reply_to_msg_id not in mmap]
        if miss_ids:
            try:
                for fm in (await state["tg"].get_messages(chat_ent, ids=list(dict.fromkeys(miss_ids))[:12])) or []:
                    if fm: mmap[fm.id] = fm
            except Exception:
                pass

        burst = []
        for m in reversed(recent):
            if m.out: break
            burst.append(m)
        burst.reverse()

        def fmt_line(m, with_rep=True):
            t = (m.text or "").strip()
            if not t:
                if m.voice: t = f"[ГС: {db_get_tr(cid, m.id) or 'аудио'}]"
                elif m.video_note: t = f"[Кружок: {db_get_tr(cid, m.id) or 'видео'}]"
                elif m.sticker: t = f"[Стикер {sticker_emoji(m.document)}]"
                elif m.photo: t = "[Фото]"
                elif m.video: t = "[Видео]"
                elif m.document: t = "[Файл]"
            if not t: return None
            ts = m.date.astimezone().strftime("%d.%m %H:%M") if m.date else ""
            who = "Я" if m.out else chat_title
            rn = ""
            if with_rep and m.is_reply and m.reply_to_msg_id in mmap:
                rm = mmap[m.reply_to_msg_id]
                rt = ((rm.text or db_get_tr(cid, rm.id) or "[медиа]").replace("\n", " "))[:140]
                rn = f' (в ответ на: "{rt}")'
            return f"[{ts}] {who}{rn}: {t[:420]}"

        ctx_lines = [l for m in recent if (not m.out or state["ai_read_mine"]) and (l := fmt_line(m))]
        burst_lines = [l for m in burst if (l := fmt_line(m))]

        spot, seen = [], set()
        for bm in burst:
            if bm.is_reply and bm.reply_to_msg_id and bm.reply_to_msg_id not in seen:
                seen.add(bm.reply_to_msg_id)
                tm = mmap.get(bm.reply_to_msg_id)
                if tm and (sl := fmt_line(tm, False)):
                    spot.append(f"• [Ответ собеседника на это сообщение]: {sl}")
        for fmid, ftxt in state["focused"].get(cid, {}).items():
            if fmid not in seen:
                spot.append(f"• [Выделено вручную]: {ftxt}")

        st = active_style()
        st_block = (st.get("prompt") or "").strip() or "Отвечай естественно, кратко и по-дружески, как в Telegram."
        cp = (state["chat_prompts"].get(str(cid)) or "").strip()
        cp_sec = f"\n\nПЕРСОНАЛЬНЫЙ СТИЛЬ ЭТОГО ЧАТА С «{chat_title}» (ГЛАВНЫЙ ПРИОРИТЕТ):\n{cp}" if cp else ""
        sp_sec = "\n\nВЫДЕЛЕННЫЕ СООБЩЕНИЯ В ФОКУСЕ (обязательно опирайся на них):\n" + "\n".join(spot) if spot else ""
        b_sec = "\n\nПОСЛЕДНЯЯ НЕОТВЕЧЕННАЯ СВЯЗКА:\n" + "\n".join(burst_lines) if burst_lines else ""

        prompt = (
            "Ты пишешь ответ в Telegram от моего лица. Выведи ТОЛЬКО текст сообщения без кавычек и пояснений.\n"
            "Изучи историю, выделенные сообщения (реплаи/точки) и ответь чётко на всю последнюю связку собеседника.\n\n"
            f"ОБЩИЙ СТИЛЬ ({st['name']}):\n{st_block}{cp_sec}{sp_sec}\n\n"
            f"ИСТОРИЯ ЧАТА «{chat_title}»:\n" + "\n".join(ctx_lines) + b_sec
        )
        ans = await asyncio.to_thread(ask_gemini_sync, key, prompt, None, None, add_tr)
        return (ans or "").strip().strip('"').strip("'")

    async def save_draft(chat_ent, cid, text):
        state["drafts"][cid] = text
        try:
            peer = await state["tg"].get_input_entity(chat_ent)
            await state["tg"](SaveDraftRequest(peer=peer, message=text))
        except Exception:
            pass
        if state["cid"] == cid:
            msg_input.value = text
        upd()

    async def make_manual_draft(e=None):
        if state["ai_mode"] == "off" or not state["chat"]: return
        toast("✨ Пишу черновик...", ACCENT_SOFT)
        try:
            d = await generate_reply(state["chat"], state["ctitle"], state["cid"])
            if d:
                await save_draft(state["chat"], state["cid"], d)
                toast("✍️ Черновик готов", "#4ade80")
        except Exception as ex:
            toast(f"❌ {ex}", "#f87171")

    ai_draft_btn.on_click = make_manual_draft
    input_sparkle_btn.on_click = make_manual_draft

    # --- Стикеры ---
    def toggle_stickers(force=None):
        state["sticker_open"] = (not state["sticker_open"]) if force is None else force
        sticker_panel.visible = state["sticker_open"]
        upd()
        if state["sticker_open"]:
            asyncio.create_task(load_stickers_once())

    async def send_sticker(doc):
        if not state["chat"]: return
        try:
            toggle_stickers(False)
            sent = await state["tg"].send_file(state["chat"], doc)
            cancel_auto(state["cid"])
            if sent: await append_msg(sent, True)
        except Exception as ex:
            toast(f"Стикер: {ex}", "#f87171")

    async def render_sticker_docs(title, docs):
        state["st_seq"] += 1
        seq = state["st_seq"]
        st_lbl.value = f"{title} ({len(docs)})"
        st_grid_wrap.controls.clear()
        pend = []
        for d in docs[:40]:
            cp = sticker_path(d.id)
            inner = img(cp, w=60, h=60, contain=True) if (os.path.exists(cp) and os.path.getsize(cp) > 0) else txt(sticker_emoji(d), size=30)
            tile = ft.Container(width=68, height=68, border_radius=10, bgcolor=BG_SURFACE, alignment=ft.alignment.center, on_click=lambda e, doc=d: asyncio.create_task(send_sticker(doc)), content=inner)
            st_grid_wrap.controls.append(tile)
            if not (os.path.exists(cp) and os.path.getsize(cp) > 0): pend.append((d, tile))
        upd()
        for d, tile in pend:
            if state["st_seq"] != seq or not state["sticker_open"]: return
            p = await dl_sticker_preview(state["tg"], d, add_tr)
            if p and state["st_seq"] == seq:
                tile.content = img(p, w=60, h=60, contain=True)
                upd()

    async def load_stickers_once():
        if state["stickers_loaded"]: return
        st_lbl.value = "⏳ Загружаю стикеры..."
        upd()
        try:
            try: state["st_rec"] = getattr(await state["tg"](GetRecentStickersRequest(hash=0)), "stickers", []) or []
            except Exception: state["st_rec"] = []
            state["st_sets"] = getattr(await state["tg"](GetAllStickersRequest(hash=0)), "sets", []) or []
            state["stickers_loaded"] = True
            st_tabs_row.controls.clear()
            st_tabs_row.controls.append(ft.Container(padding=pad(10, 5, 10, 5), border_radius=10, bgcolor=ACCENT, on_click=lambda e: asyncio.create_task(render_sticker_docs("Недавние", state["st_rec"])), content=txt("🕒 Недавние", size=11, weight=ft.FontWeight.BOLD)))
            for s in state["st_sets"][:20]:
                async def _open_set(ev, ss=s):
                    res = await state["tg"](GetStickerSetRequest(stickerset=InputStickerSetID(id=ss.id, access_hash=ss.access_hash), hash=0))
                    await render_sticker_docs(ss.title, getattr(res, "documents", []) or [])
                st_tabs_row.controls.append(ft.Container(padding=pad(10, 5, 10, 5), border_radius=10, bgcolor=BG_SURFACE, on_click=_open_set, content=txt(s.title[:14], size=11)))
            upd()
            if state["st_rec"]: await render_sticker_docs("Недавние", state["st_rec"])
            elif state["st_sets"]:
                res = await state["tg"](GetStickerSetRequest(stickerset=InputStickerSetID(id=state["st_sets"][0].id, access_hash=state["st_sets"][0].access_hash), hash=0))
                await render_sticker_docs(state["st_sets"][0].title, getattr(res, "documents", []) or [])
        except Exception as ex:
            st_lbl.value = f"Ошибка: {ex}"
            upd()

    # --- Реакции и меню сообщения ---
    def build_rx_row(m, is_out):
        pills = []
        for r in (getattr(getattr(m, "reactions", None), "results", None) or []):
            em = getattr(r.reaction, "emoticon", None) or "⭐"
            ch = getattr(r, "chosen_order", None) is not None
            pills.append(ft.Container(
                padding=pad(8, 2, 8, 2), border_radius=12,
                bgcolor=ACCENT if ch else BG_SURFACE, border=brd(1, ACCENT_SOFT if ch else BORDER_DIM),
                on_click=(lambda e, msg=m, emo=em: asyncio.create_task(do_reaction(msg, emo))) if em != "⭐" else None,
                content=txt(f"{em} {r.count}", size=11),
            ))
        return ft.Row(wrap=True, spacing=4, tight=True, alignment=ft.MainAxisAlignment.END if is_out else ft.MainAxisAlignment.START, controls=pills) if pills else None

    async def do_reaction(msg, emoji, menu=None):
        if menu: menu.visible = False
        try:
            chosen = [getattr(r.reaction, "emoticon", None) for r in (getattr(getattr(msg, "reactions", None), "results", None) or []) if getattr(r, "chosen_order", None) is not None]
            new_rx = [ReactionEmoji(emoticon=e) for e in chosen if e and e != emoji] if emoji in chosen else [ReactionEmoji(emoticon=emoji)]
            peer = await state["tg"].get_input_entity(state["chat"])
            await state["tg"](SendReactionRequest(peer=peer, msg_id=msg.id, reaction=new_rx))
            u = await state["tg"].get_messages(state["chat"], ids=[msg.id])
            if u and u[0] and msg.id in state["rx_slots"]:
                slot, io = state["rx_slots"][msg.id]
                nr = build_rx_row(u[0], io)
                slot.content, slot.visible = nr, nr is not None
            upd()
        except Exception as ex:
            toast(f"Реакция: {ex}", "#fbbf24")

    async def del_msg(msg, revoke=False, menu=None):
        if menu: menu.visible = False
        try:
            await state["tg"].delete_messages(state["chat"], [msg.id], revoke=revoke)
            row = state["msg_rows"].pop(msg.id, None)
            if row and row in msgs_col.controls: msgs_col.controls.remove(row)
            state["rendered_ids"].discard(msg.id)
            toast("🗑 Удалено", "#4ade80")
        except Exception as ex:
            toast(f"Удаление: {ex}", "#f87171")

    def build_msg_menu(m, cid, fbadge):
        box = ft.Container(visible=False, padding=pad(8, 7, 8, 7), border_radius=14, bgcolor=BG_SURFACE, border=brd(1, ACCENT))
        flbl = txt("📌 Убрать фокус" if m.id in state["focused"].get(cid, {}) else "📌 В фокус ИИ", size=11, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD)

        def tog_focus(e):
            b = state["focused"].setdefault(cid, {})
            if m.id in b:
                b.pop(m.id, None); fbadge.visible = False; flbl.value = "📌 В фокус ИИ"
            else:
                b[m.id] = (m.text or db_get_tr(cid, m.id) or "[Медиа]")[:260]
                fbadge.visible = True; flbl.value = "📌 Убрать фокус"
            box.visible = False; upd()

        async def do_copy(e):
            try:
                r = page.set_clipboard((m.text or "").strip())
                if inspect.isawaitable(r): await r
                toast("📋 Скопировано", "#4ade80")
            except Exception:
                pass
            box.visible = False; upd()

        btns = [ft.Container(padding=pad(8, 5, 8, 5), border_radius=8, bgcolor="#3b1930", on_click=tog_focus, content=flbl)]
        if (m.text or "").strip():
            btns.append(ft.Container(padding=pad(8, 5, 8, 5), border_radius=8, bgcolor=BG_INPUT, on_click=do_copy, content=txt("📋 Копировать", size=11)))
        btns.append(ft.Container(padding=pad(8, 5, 8, 5), border_radius=8, bgcolor="#3b1d28", on_click=lambda e: asyncio.create_task(del_msg(m, False, box)), content=txt("🗑 У себя", size=11, color="#fca5a5")))
        btns.append(ft.Container(padding=pad(8, 5, 8, 5), border_radius=8, bgcolor="#5c1d24", on_click=lambda e: asyncio.create_task(del_msg(m, True, box)), content=txt("🗑 У всех", size=11, color="#fecaca", weight=ft.FontWeight.BOLD)))

        box.content = ft.Column(spacing=6, tight=True, controls=[
            ft.Row(wrap=True, spacing=4, run_spacing=4, tight=True, controls=[
                ft.Container(padding=pad(5, 3, 5, 3), border_radius=8, bgcolor=BG_INPUT, on_click=lambda e, em=em: asyncio.create_task(do_reaction(m, em, box)), content=txt(em, size=15)) for em in QUICK_REACTIONS
            ]),
            ft.Row(wrap=True, spacing=5, tight=True, controls=btns),
        ])
        return box, lambda e=None: (setattr(box, "visible", not box.visible), upd())

    # --- Медиа превью и открытие ---
    async def load_previews(seq, cid, pend):
        for m, slot, kind in pend:
            if state["chat_seq"] != seq: return
            try:
                if kind == "sticker":
                    p = await dl_sticker_preview(state["tg"], m.document, add_tr)
                    if p and state["chat_seq"] == seq: slot.content = img(p, w=145, h=145, contain=True); upd()
                elif kind == "photo":
                    p = os.path.join(CACHE_DIR, f"m_{cid}_{m.id}.jpg")
                    if not os.path.exists(p): await state["tg"].download_media(m, file=p)
                    if os.path.exists(p) and state["chat_seq"] == seq:
                        add_tr("rx", os.path.getsize(p))
                        slot.content = img(p, w=235, r=12); upd()
                elif kind in ("video_note", "video"):
                    p = os.path.join(CACHE_DIR, f"t_{cid}_{m.id}.jpg")
                    if not os.path.exists(p): await state["tg"].download_media(m, file=p, thumb=-1)
                    if os.path.exists(p) and state["chat_seq"] == seq:
                        add_tr("rx", os.path.getsize(p))
                        sz = (190, 190, 95) if kind == "video_note" else (235, 155, 12)
                        if kind == "video_note" and getattr(slot, "content", None) is not None:
                            try:
                                slot.content.controls[0].content = img(p, w=sz[0], h=sz[1], r=sz[2], cover=True)
                            except Exception:
                                pass
                        else:
                            slot.content = ft.Stack(width=sz[0], height=sz[1], alignment=ft.alignment.center, controls=[
                                img(p, w=sz[0], h=sz[1], r=sz[2], cover=True),
                                ft.Container(width=42, height=42, border_radius=21, bgcolor="#80000000", alignment=ft.alignment.center, content=txt("▶", size=18)),
                            ])
                        upd()
            except Exception:
                pass

    async def open_media_msg(m):
        if m.photo:
            p = os.path.join(CACHE_DIR, f"m_{state['cid']}_{m.id}.jpg")
            if not os.path.exists(p):
                toast("⏳ Скачиваю фото...", ACCENT_SOFT)
                await state["tg"].download_media(m, file=p)
                if os.path.exists(p): add_tr("rx", os.path.getsize(p))
            open_img_viewer(p)
        elif m.video_note:
            p = os.path.join(CACHE_DIR, f"telepulse_circle_{state['cid']}_{m.id}.mp4")
            try:
                if not os.path.exists(p) or os.path.getsize(p) == 0:
                    toast("⏳ Загружаю видеосообщение...", ACCENT_SOFT)
                    await state["tg"].download_media(m, file=p)
                    if os.path.exists(p): add_tr("rx", os.path.getsize(p))
                if not os.path.exists(p) or os.path.getsize(p) == 0:
                    toast("Не удалось загрузить видеосообщение", "#FF453A")
                    return
                video_cls = getattr(ft, "Video", None)
                if video_cls is None:
                    toast("Встроенный видеоплеер недоступен в этой сборке", "#FF453A")
                    return
                try:
                    video = video_cls(src=p, autoplay=True, show_controls=True, expand=True)
                except Exception as ex:
                    toast(f"Встроенный видеоплеер недоступен: {str(ex)[:120]}", "#FF453A")
                    return
                dialog = ft.AlertDialog(
                    modal=True,
                    title=txt("Видеосообщение", size=16, weight=ft.FontWeight.BOLD),
                    content=ft.Container(width=320, height=360, alignment=ft.alignment.center, content=ft.Container(width=300, height=300, border_radius=150, clip_behavior=ft.ClipBehavior.ANTI_ALIAS, content=video)),
                    actions=[],
                )
                def close_circle_dialog(e):
                    try:
                        page.close(dialog)
                    except Exception:
                        dialog.open = False
                        upd()
                dialog.actions = [ft.TextButton("Закрыть", on_click=close_circle_dialog)]
                try:
                    page.open(dialog)
                except Exception:
                    page.dialog = dialog
                    dialog.open = True
                    upd()
            except Exception as ex:
                toast(f"Видео: {str(ex)[:160]}", "#FF453A")
        else:
            toast("Для голосовых сообщений нажми Aa для расшифровки", TEXT_SUB)

    async def fwd_label(m):
        if not m.fwd_from: return None
        if m.fwd_from.from_name: return m.fwd_from.from_name
        fw = m.forward
        if fw and getattr(fw, "chat", None): return getattr(fw.chat, "title", None) or "Канал"
        if fw and getattr(fw, "sender", None):
            s = fw.sender
            return " ".join(filter(None, [getattr(s, "first_name", None), getattr(s, "last_name", None)])) or "Пользователь"
        return "Переслано"

    async def build_msg_row(m, ent, cid, rmax, mmap, pend):
        io = bool(m.out)
        is_read = bool(io and m.id <= rmax)
        ts = m.date.astimezone().strftime("%H:%M") if m.date else ""
        views = f"👁 {m.views} " if getattr(m, "views", None) else ""
        sub_c = "#FF4D8D" if io else TEXT_SUB

        rx_r = build_rx_row(m, io)
        rx_slot = ft.Container(content=rx_r, visible=rx_r is not None)
        state["rx_slots"][m.id] = (rx_slot, io)
        fbadge = ft.Container(visible=(m.id in state["focused"].get(cid, {})), padding=pad(7, 2, 7, 2), border_radius=8, bgcolor="#4a1936", content=txt("📌 В фокусе ИИ", size=10, color=ACCENT_SOFT))
        menu, tog_menu = build_msg_menu(m, cid, fbadge)
        def _set_reply(e, _m=m, _tog=tog_menu):
            state["reply_to"] = _m
            refresh_attach_preview()
            try:
                if getattr(menu, "visible", False): _tog(None)
            except Exception: pass
        _rep_btn_v1211 = ft.Container(padding=pad(8, 4, 8, 4), border_radius=8, bgcolor="#3b1d36", on_click=_set_reply, content=txt("↩ Ответить", size=11, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD))
        try:
            if hasattr(menu, "content") and hasattr(menu.content, "controls"):
                menu.content.controls.insert(0, _rep_btn_v1211)
            elif hasattr(menu, "controls"):
                menu.controls.insert(0, _rep_btn_v1211)
        except Exception:
            pass

        archive_status = archive_buffer.get_message_status(cid, m.id)
        deleted_mark = ft.Container(visible=archive_status["deleted"], content=ft.Icon(ft.Icons.DELETE_OUTLINE, size=12, color="#FF3B30"))
        def show_old_text(e, _cid=cid, _mid=m.id):
            current = archive_buffer.get_message_status(_cid, _mid).get("edited")
            if current:
                toast(f"Было: {current[0] or '[пусто]'}", TEXT_SUB)
        edit_mark = ft.Container(visible=bool(archive_status["edited"]), on_click=show_old_text, content=txt("изм.", size=9, color=ACCENT_SOFT))
        state["archive_status_slots"][m.id] = (deleted_mark, edit_mark)

        def meta_row(pref, on_acc):
            items = [txt(pref, size=10, color=sub_c if on_acc else TEXT_SUB), deleted_mark, edit_mark]
            if io:
                check = ft.Icon(IC_DONE_ALL if is_read and IC_DONE_ALL is not None else (IC_DONE if IC_DONE is not None else None), size=13, color="#FF4D8D" if is_read else "#fbcfe8") if (IC_DONE is not None or IC_DONE_ALL is not None) else txt("✓✓" if is_read else "✓", size=11, color="#FF4D8D" if is_read else "#fbcfe8", weight=ft.FontWeight.BOLD)
                cs = ft.Container(content=check)
                state["chk_slots"][m.id] = (cs, on_acc)
                items.append(cs)
            return ft.Row(spacing=3, tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=items)

        # Стикер
        if m.sticker and m.document:
            cp = sticker_path(m.document.id)
            st_slot = ft.Container(width=150, height=150, alignment=ft.alignment.center, on_click=tog_menu, content=img(cp, w=145, h=145, contain=True) if (os.path.exists(cp) and os.path.getsize(cp) > 0) else txt(sticker_emoji(m.document), size=62))
            if not (os.path.exists(cp) and os.path.getsize(cp) > 0): pend.append((m, st_slot, "sticker"))
            return ft.Row(alignment=ft.MainAxisAlignment.END if io else ft.MainAxisAlignment.START, controls=[
                ft.Column(spacing=4, horizontal_alignment=ft.CrossAxisAlignment.END if io else ft.CrossAxisAlignment.START, controls=[
                    st_slot, ft.Container(padding=pad(7, 2, 7, 2), border_radius=9, bgcolor=BG_SURFACE, on_click=tog_menu, content=meta_row(f"{views}{ts}", io)), fbadge, rx_slot, menu
                ])
            ])

        # Видеокружок
        if m.video_note:
            dur = fmt_dur(getattr(m.file, "duration", 0))
            tp = os.path.join(CACHE_DIR, f"t_{cid}_{m.id}.jpg")
            cs = ft.Container(width=190, height=190, border_radius=95, bgcolor=BG_SURFACE, alignment=ft.alignment.center)
            if CLIP_AA is not None: cs.clip_behavior = CLIP_AA
            play_video = lambda e, _m=m: asyncio.create_task(open_media_msg(_m))
            def video_note_face(preview=None):
                base = (img(preview, w=190, h=190, r=95, cover=True) if preview else txt(f"🎥 {dur}", size=14))
                return ft.Stack(width=190, height=190, alignment=ft.alignment.center, controls=[
                    ft.Container(width=190, height=190, border_radius=95, alignment=ft.alignment.center, on_click=tog_menu, content=base),
                    ft.Container(width=48, height=48, border_radius=24, bgcolor="#80000000", alignment=ft.alignment.center, on_click=play_video, content=txt("▶", size=18)),
                ])
            if os.path.exists(tp) and os.path.getsize(tp) > 0:
                cs.content = video_note_face(tp)
            else:
                cs.content = video_note_face()
                pend.append((m, cs, "video_note"))
            ctr = db_get_tr(cid, m.id)
            trl = txt(f"📝 {ctr}" if ctr else "", size=12)
            trb = ft.Container(width=255, visible=bool(ctr), padding=pad(9, 6, 9, 6), border_radius=12, bgcolor=BG_SURFACE, on_click=tog_menu, content=trl)
            state["tr_slots"][m.id] = (trb, trl)
            return ft.Row(alignment=ft.MainAxisAlignment.END if io else ft.MainAxisAlignment.START, controls=[
                ft.Column(spacing=4, horizontal_alignment=ft.CrossAxisAlignment.END if io else ft.CrossAxisAlignment.START, controls=[
                    cs,
                    ft.Row(tight=True, spacing=6, controls=[
                        ft.Container(padding=pad(8, 3, 8, 3), border_radius=10, bgcolor="#4a1936", on_click=lambda e: asyncio.create_task(transcribe_ui(cid, m, trb, trl, "video_note")), content=txt("Aa Расшифр.", size=10, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD)),
                        ft.Container(padding=pad(8, 3, 8, 3), border_radius=10, bgcolor=BG_SURFACE, on_click=tog_menu, content=meta_row(f"{dur} • {ts}", io)),
                    ]),
                    trb, fbadge, rx_slot, menu,
                ])
            ])

        # Обычный пузырь
        parts = []
        if not io and isinstance(ent, (Chat, Channel)) and not getattr(ent, "broadcast", False):
            so = getattr(m, "sender", None)
            sn = (" ".join(filter(None, [getattr(so, "first_name", None), getattr(so, "last_name", None)])) if so else None) or getattr(so, "title", None)
            if sn: parts.append(txt(sn, size=12, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD))
        fn = await fwd_label(m)
        if fn: parts.append(txt(f"Переслано: {fn}", size=11, color="#ffffff" if io else ACCENT_SOFT, weight=ft.FontWeight.BOLD))
        if m.is_reply and m.reply_to_msg_id:
            rm = mmap.get(m.reply_to_msg_id)
            parts.append(ft.Container(padding=pad(7, 3, 7, 3), border_radius=6, bgcolor="#26ffffff" if io else "#26ec4899", content=txt(f"↩ {(rm.text or '[Медиа]')[:42] if rm else 'Ответ'}", size=11, color=sub_c, lines=1)))

        if m.voice:
            dur = fmt_dur(getattr(m.file, "duration", 0))
            ctr = db_get_tr(cid, m.id)
            trl = txt(f"📝 {ctr}" if ctr else "", size=12)
            trl.no_wrap = False
            trb = ft.Container(width=245, visible=bool(ctr), padding=pad(8, 5, 8, 5), border_radius=8, bgcolor="#26000000" if io else "#121214", content=trl)
            state["tr_slots"][m.id] = (trb, trl)
            voice_status = txt("", size=10, color=TEXT_SUB)
            voice_progress = ft.ProgressBar(value=0, width=175, bar_height=3, color=ACCENT_SOFT, bgcolor="#33444444")
            voice_play = txt("▶", size=14, color="#ffffff")
            play_button = ft.Container(width=30, height=30, border_radius=15, bgcolor="#30ffffff" if io else "#4a1936", alignment=ft.alignment.center, on_click=lambda e, _cid=cid, _m=m, _st=voice_status, _pr=voice_progress, _pb=voice_play: asyncio.create_task(toggle_voice_playback(_cid, _m, _st, _pr, _pb)), content=voice_play)
            parts.append(ft.Column(spacing=4, controls=[
                ft.Row(spacing=8, tight=True, controls=[
                    play_button,
                    ft.Container(width=34, height=34, border_radius=17, bgcolor="#ffffff" if io else ACCENT, alignment=ft.alignment.center, content=txt("🎤", size=14)),
                    ft.Column(spacing=1, controls=[txt("▁▃▆▄█▆▃▅▂▆▄", size=11, color="#ffffff" if io else ACCENT_SOFT), txt(f"Голосовое • {dur}", size=11, color=sub_c)]),
                    ft.Container(padding=pad(8, 5, 8, 5), border_radius=10, bgcolor="#30ffffff" if io else "#4a1936", on_click=lambda e, _cid=cid, _m=m, _box=trb, _lbl=trl: asyncio.create_task(transcribe_ui(_cid, _m, _box, _lbl, "voice")), content=txt("Aa", size=11, color="#ffffff" if io else ACCENT_SOFT, weight=ft.FontWeight.BOLD)),
                ]),
                voice_progress,
                voice_status,
            ]))
            parts.append(trb)
        elif m.photo:
            ip = os.path.join(CACHE_DIR, f"m_{cid}_{m.id}.jpg")
            ps = ft.Container(border_radius=12, bgcolor=BG_BAR, on_click=lambda e: asyncio.create_task(open_media_msg(m)), content=img(ip, w=235, r=12) if (os.path.exists(ip) and os.path.getsize(ip) > 0) else ft.Container(width=200, height=110, alignment=ft.alignment.center, content=txt("🖼 Фото...", size=12, color=TEXT_SUB)))
            if not (os.path.exists(ip) and os.path.getsize(ip) > 0): pend.append((m, ps, "photo"))
            parts.append(ps)
        elif m.video:
            dur, sz = fmt_dur(getattr(m.file, "duration", 0)), fmt_size(getattr(m.file, "size", 0))
            tp = os.path.join(CACHE_DIR, f"t_{cid}_{m.id}.jpg")
            vs = ft.Container(width=235, height=155, border_radius=12, bgcolor=BG_BAR, alignment=ft.alignment.center, content=txt(f"🎬 Видео {dur}", size=12))
            if os.path.exists(tp) and os.path.getsize(tp) > 0:
                vs.content = ft.Stack(width=235, height=155, alignment=ft.alignment.center, controls=[img(tp, w=235, h=155, r=12, cover=True), ft.Container(width=42, height=42, border_radius=21, bgcolor="#80000000", alignment=ft.alignment.center, content=txt("▶", size=18))])
            else:
                pend.append((m, vs, "video"))
            parts.extend([vs, txt(f"🎬 Видео • {dur} {sz}", size=11, color=sub_c)])
        elif m.document:
            parts.append(txt(f"📄 {getattr(m.file, 'name', None) or 'Документ'} ({fmt_size(getattr(m.file, 'size', 0))})", size=12, color=TEXT_MAIN))

        body = (m.text or "").strip()
        if body: parts.append(render_tg_markdown(body))
        elif not parts: parts.append(txt("[Сервисное сообщение]", size=12, color=sub_c))
        parts.append(ft.Row(alignment=ft.MainAxisAlignment.END, tight=True, controls=[meta_row(f"{views}{ts}", io)]))

        bw = 260 if (m.photo or m.video) else (285 if len(body) > 32 else None)
        bubble_color = BG_BUBBLE_OUT if io else MSG_IN_BG
        bub = ft.Container(width=bw, padding=pad(12, 8, 12, 7), border_radius=18, bgcolor=bubble_color, on_click=tog_menu, content=ft.Column(spacing=4, tight=True, controls=parts))
        return ft.Row(alignment=ft.MainAxisAlignment.END if io else ft.MainAxisAlignment.START, controls=[
            ft.Column(spacing=3, tight=True, horizontal_alignment=ft.CrossAxisAlignment.END if io else ft.CrossAxisAlignment.START, controls=[bub, fbadge, rx_slot, menu])
        ])

    def archive_ttl_minutes():
        days = int(state.get("arch_days", 14))
        return 60 * 24 * (days if days > 0 else 36500)

    async def save_archive_message(m, chat_id=None, chat_title=None, download_media=False):
        try:
            cid = int(chat_id or getattr(m, "chat_id", 0) or state.get("cid") or 0)
            if not cid:
                return
            title = chat_title or (state.get("ctitle") if state.get("cid") == cid else "") or str(cid)
            try:
                chat_ent = await state["tg"].get_entity(cid)
                title = getattr(chat_ent, "title", None) or getattr(chat_ent, "first_name", None) or title
            except Exception:
                chat_ent = None
            sender = "Я" if getattr(m, "out", False) else "Собеседник"
            sender_id = getattr(m, "sender_id", None)
            try:
                sender_ent = await state["tg"].get_entity(sender_id) if sender_id else None
                sender = " ".join(filter(None, [getattr(sender_ent, "first_name", None), getattr(sender_ent, "last_name", None)])) or getattr(sender_ent, "title", None) or sender
            except Exception:
                pass
            text = (getattr(m, "message", None) or getattr(m, "raw_text", None) or "").strip()
            media_type = "photo" if getattr(m, "photo", None) else ("video" if getattr(m, "video", None) or getattr(m, "video_note", None) else ("voice" if getattr(m, "voice", None) else ("sticker" if getattr(m, "sticker", None) else ("document" if getattr(m, "media", None) else ""))))
            old = archive_buffer.get_message_status(cid, int(m.id))
            existing = None
            try:
                with archive_buffer._conn() as con:
                    existing = con.execute("SELECT media_path, text FROM buffer_messages WHERE chat_id=? AND msg_id=?", (cid, int(m.id))).fetchone()
            except Exception:
                pass
            media_path = (existing[0] if existing else "") or ""
            if existing and text != (existing[1] or ""):
                archive_buffer.mark_edited(cid, int(m.id), text, archive_ttl_minutes())
            if download_media and getattr(m, "media", None) and not media_path:
                try:
                    size = int(getattr(getattr(m, "file", None), "size", 0) or 0)
                    if size <= MAX_ARCHIVE_FILE_BYTES:
                        downloaded = await state["tg"].download_media(m, file=CACHE_DIR)
                        if downloaded:
                            media_path = archive_buffer.store_media(downloaded, cid, int(m.id))
                            if media_path:
                                add_tr("rx", os.path.getsize(media_path))
                except Exception:
                    pass
            created = m.date.timestamp() if getattr(m, "date", None) else time.time()
            archive_buffer.push_to_buffer(cid, title, int(m.id), sender_id, sender, text, media_path,
                                          media_type, archive_ttl_minutes(), created_at=created)
        except Exception:
            pass

    async def sync_archive_all():
        for chat_id in archive_buffer.get_buffered_chat_ids():
            try:
                entity = await state["tg"].get_entity(int(chat_id))
                title = getattr(entity, "title", None) or getattr(entity, "first_name", None) or str(chat_id)
                await sync_archive_chat(entity, int(chat_id), title)
            except Exception:
                continue

    async def sync_archive_chat(chat_ent, chat_id, chat_title):
        try:
            # Backfill recent server history so messages are protected even if the app was closed.
            cutoff = time.time() - archive_ttl_minutes() * 60
            async for historical in state["tg"].iter_messages(chat_ent, limit=1200):
                if historical.date and historical.date.timestamp() < cutoff:
                    break
                await save_archive_message(historical, chat_id, chat_title)
            buffered = archive_buffer.get_buffered_messages(chat_id)
            ids = [int(mid) for mid, _ in buffered]
            server_ids = set()
            for start in range(0, len(ids), 100):
                batch = ids[start:start + 100]
                if not batch:
                    continue
                found = await state["tg"].get_messages(chat_ent, ids=batch)
                server_ids.update(int(x.id) for x in (found or []) if x)
            missing = archive_buffer.mark_missing_deleted(chat_id, server_ids, archive_ttl_minutes())
            state["deleted_ids"].update(int(r["msg_id"]) for r in missing)
            return missing
        except Exception:
            return []

    async def append_msg(m, scroll=False):
        if not state["chat"] or m.id in state["rendered_ids"]: return
        await save_archive_message(m, state.get("cid"), state.get("ctitle"), download_media=True)
        state["rendered_ids"].add(m.id)
        state["msgs"].append(m)
        if not getattr(m, "out", False) and state.get("screen") == "chat" and chat_scroll_state["up"]:
            chat_scroll_state["unread"] += 1
            _set_jump_badge(chat_scroll_state["unread"])
        cid = state["cid"]
        pend = []
        pos = len(msgs_col.controls) - 1 if (msgs_col.controls and msgs_col.controls[-1] is bottom_anchor) else len(msgs_col.controls)
        dl = fmt_date_pill(m.date)
        if dl and dl != state["last_date"]:
            state["last_date"] = dl
            msgs_col.controls.insert(pos, ft.Row(alignment=ft.MainAxisAlignment.CENTER, controls=[ft.Container(padding=pad(10, 3, 10, 3), border_radius=10, bgcolor=BG_SURFACE, content=txt(dl, size=11, color=TEXT_SUB))]))
            pos += 1
        try:
            row = await build_msg_row(m, state["chat"], cid, state["read_map"].get(cid, 0), {x.id: x for x in state["msgs"]}, pend)
        except Exception as e:
            row = txt(str(e)[:160], size=12, color="#f87171")
        state["msg_rows"][m.id] = row
        msgs_col.controls.insert(pos, row)
        upd()
        if scroll: await scroll_bottom()
        if pend: asyncio.create_task(load_previews(state["chat_seq"], cid, pend))

    def refresh_attach_preview():
        pm = state["pending_media"]
        rep = state.get("reply_to")
        if not pm and not rep:
            attach_preview.visible = False; attach_preview.content = None; upd(); return
        rows_ap = []
        if rep:
            rtxt = (getattr(rep, "text", None) or "[Медиа]").replace("\n", " ")[:40]
            rows_ap.append(ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                txt(f"↩ Ответ: {rtxt}", size=12, color="#f9a8d4", lines=1),
                ft.Container(padding=pad(8, 4, 8, 4), border_radius=8, bgcolor="#4c1d24", on_click=lambda e: (state.__setitem__("reply_to", None), refresh_attach_preview()), content=txt("✕", size=11, color="#fca5a5")),
            ]))
        if pm:
            fn = os.path.basename(pm["path"])
            modes = ("media", "file", "voice", "video_note")
            labels = {"media": "Медиа", "file": "Файл", "voice": "🎤 ГС", "video_note": "⭕ Кружок"}
            cur_md = pm.get("mode") or ("file" if pm.get("as_file") else "media")
            def _cycle_mode(e, _pm=pm, _cur=cur_md):
                nxt = modes[(modes.index(_cur) + 1) % len(modes)]
                _pm["mode"] = nxt
                _pm["as_file"] = (nxt == "file")
                refresh_attach_preview()
            rows_ap.append(ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                txt(f"📎 {fn[:20]} ({labels.get(cur_md, 'Медиа')})", size=12, color=ACCENT_SOFT),
                ft.Row(spacing=6, controls=[
                    ft.Container(padding=pad(8, 4, 8, 4), border_radius=8, bgcolor=BG_INPUT, on_click=_cycle_mode, content=txt("⇄ Тип", size=11)),
                    ft.Container(padding=pad(8, 4, 8, 4), border_radius=8, bgcolor="#4c1d24", on_click=lambda e: (state.__setitem__("pending_media", None), refresh_attach_preview()), content=txt("✕", size=11, color="#fca5a5")),
                ]),
            ]))
        attach_preview.content = ft.Column(spacing=4, controls=rows_ap)
        attach_preview.visible = True
        upd()

    async def send_msg(e=None):
        if not state["chat"]: return
        t, pm = (msg_input.value or "").strip(), state["pending_media"]
        if not t and not pm: return
        cid = state["cid"]
        cancel_auto(cid)
        rep = state.get("reply_to")
        rep_id = getattr(rep, "id", None) if rep else None
        msg_input.value = ""
        state["pending_media"] = None
        state["reply_to"] = None
        refresh_attach_preview()
        try:
            if pm:
                toast("⏳ Отправляю...", ACCENT_SOFT)
                md = pm.get("mode") or ("file" if pm.get("as_file") else "media")
                sent = await state["tg"].send_file(
                    state["chat"],
                    pm["path"],
                    caption=t or None,
                    force_document=(md == "file"),
                    voice_note=(md == "voice"),
                    video_note=(md == "video_note"),
                    reply_to=rep_id,
                )
                add_tr("tx", os.path.getsize(pm["path"]) if os.path.exists(pm["path"]) else 0)
            else:
                sent = await state["tg"].send_message(state["chat"], t, reply_to=rep_id)
                add_tr("tx", len(t.encode()))
            if cid in state["drafts"]:
                state["drafts"].pop(cid, None)
                try: await state["tg"](SaveDraftRequest(peer=await state["tg"].get_input_entity(state["chat"]), message=""))
                except Exception: pass
            if sent: await append_msg(sent, True)
            toast("Отправлено", "#4ade80")
        except Exception as ex:
            toast(f"❌ {ex}", "#f87171")

    msg_input.on_submit = send_msg

    def update_composer_action(e=None):
        has_text = bool((msg_input.value or "").strip() or state.get("pending_media"))
        composer_action.content = txt("➤" if has_text else "🎤", size=16, color="#ffffff")
        composer_action.on_click = send_msg if has_text else lambda e: toast("Запись голосового сообщения недоступна", TEXT_SUB)
        upd()

    msg_input.on_change = update_composer_action
    composer_action.on_click = lambda e: toast("Запись голосового сообщения недоступна", TEXT_SUB)

    # --- Открытие чата (полноэкранный режим iOS) ---
    async def _mark_chat_read(target, max_id=0, dlg=None):
        try:
            tg_c = state.get("tg")
            if tg_c is None:
                return
            mid = int(max_id or 0)
            if mid <= 0 and dlg is not None:
                mid = int(
                    getattr(getattr(dlg, "message", None), "id", 0)
                    or getattr(getattr(dlg, "dialog", None), "top_message", 0)
                    or 0
                )
            if mid <= 0:
                try:
                    last_m = await tg_c.get_messages(target, limit=1)
                    if last_m:
                        mid = int(last_m[0].id or 0)
                except Exception:
                    pass
            if mid > 0:
                await tg_c.send_read_acknowledge(target, max_id=mid, clear_mentions=True)
            else:
                await tg_c.send_read_acknowledge(target, clear_mentions=True)
            if dlg is not None and getattr(dlg, "dialog", None) is not None:
                dlg.dialog.unread_count = 0
                try:
                    render_dialogs(search_field.value or "")
                except Exception:
                    pass
        except Exception as ex:
            toast(f"⚠️ Прочтение: {ex}", "#fbbf24")

    async def open_chat(dialog):
        chat_scroll_state["up"] = False
        chat_scroll_state["unread"] = 0
        jump_to_bottom_btn.visible = False
        _set_jump_badge(0)
        state["chat_seq"] += 1
        seq = state["chat_seq"]
        state["sel_dlg"], state["chat"], state["cid"], state["ctitle"] = dialog, dialog.entity, dialog.id, dialog.name or "Чат"
        dialog.unread_count = 0
        if getattr(dialog, "dialog", None) is not None:
            try: dialog.dialog.unread_count = 0
            except Exception: pass
        try: render_dialogs(search_field.value or "")
        except Exception: pass
        try:
            tg_c = state.get("tg")
            if tg_c is not None:
                asyncio.create_task(_mark_chat_read(dialog.entity, 0, dialog))
        except Exception as ex:
            toast(f"⚠️ Прочтение: {ex}", "#fbbf24")
        for k in ("rendered_ids", "msg_rows", "chk_slots", "rx_slots", "tr_slots", "archive_status_slots"): state[k].clear()
        state["last_date"] = None
        state["reply_to"] = None
        refresh_attach_preview()
        toggle_stickers(False)

        cd = getattr(getattr(dialog, "draft", None), "text", "") or ""
        msg_input.value = state["drafts"].get(dialog.id, cd)
        hdr_av.content = make_avatar(dialog.id, state["ctitle"], 36)
        hdr_title.value, hdr_sub.value = state["ctitle"], fmt_status(dialog.entity)
        apply_wp(state["chat_wps"].get(dialog.id) or state["wp_path"])
        sync_mode_pills()
        open_screen("chat")

        msgs_col.controls.clear()
        loading_msg = txt("⏳ Загружаю сообщения...", size=13, color=TEXT_SUB)
        loading_indicator = ft.Container(content=loading_msg)
        msgs_col.controls.append(loading_indicator)
        upd()
        try:
            msgs = list(reversed(await asyncio.wait_for(state["tg"].get_messages(dialog.entity, limit=35), timeout=25)))
            if state["chat_seq"] != seq: return
            state["msgs"] = msgs
            rmax = state["read_map"].get(dialog.id, getattr(getattr(dialog, "dialog", None), "read_outbox_max_id", 0) or 0)
            mmap = {m.id: m for m in msgs}
            pend = []
            msgs_col.controls.clear()
            state["oldest_msg_id"] = min((m.id for m in msgs if getattr(m, "id", None)), default=None)
            state["has_more_history"] = len(msgs) >= 35

            async def _load_older_history(e=None, _seq=seq, _dlg=dialog, _cid=dialog.id, _ent=dialog.entity):
                if state.get("chat_seq") != _seq or not state.get("has_more_history"):
                    return
                cur_oldest = state.get("oldest_msg_id")
                if not cur_oldest:
                    return
                if load_older_btn:
                    load_older_btn.content = txt("⏳ Загружаю историю...", size=12, color=ACCENT_SOFT)
                    upd()
                try:
                    older = list(reversed(await asyncio.wait_for(
                        state["tg"].get_messages(_ent, limit=40, offset_id=cur_oldest),
                        timeout=25,
                    )))
                except Exception as ex:
                    toast(f"⚠️ История: {ex}", "#fbbf24")
                    if load_older_btn:
                        load_older_btn.content = txt("↑ Загрузить ещё 40 сообщений", size=12, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD)
                        upd()
                    return
                if state.get("chat_seq") != _seq:
                    return
                existing_ids = {x.id for x in state.get("msgs", [])}
                fresh_older = [x for x in older if x.id not in existing_ids]
                if not fresh_older:
                    state["has_more_history"] = False
                    if load_older_btn and load_older_btn.parent is msgs_col:
                        msgs_col.controls.remove(load_older_btn)
                    upd()
                    return
                state["msgs"] = fresh_older + state.get("msgs", [])
                state["oldest_msg_id"] = min((x.id for x in fresh_older if getattr(x, "id", None)), default=cur_oldest)
                if len(fresh_older) < 35:
                    state["has_more_history"] = False
                full_mmap = {x.id: x for x in state["msgs"]}
                cur_rmax = state["read_map"].get(_cid, getattr(getattr(_dlg, "dialog", None), "read_outbox_max_id", 0) or 0)
                sub_pend = []
                ins_widgets = []
                prev_dt = None
                for om in fresh_older:
                    odl = fmt_date_pill(om.date)
                    if odl and odl != prev_dt:
                        prev_dt = odl
                        ins_widgets.append(ft.Row(alignment=ft.MainAxisAlignment.CENTER, controls=[ft.Container(padding=pad(10, 3, 10, 3), border_radius=10, bgcolor=BG_SURFACE, content=txt(odl, size=11, color=TEXT_SUB))]))
                    try:
                        orow = await build_msg_row(om, _ent, _cid, cur_rmax, full_mmap, sub_pend)
                    except Exception as e:
                        orow = txt(str(e)[:160], size=12, color="#f87171")
                    state["msg_rows"][om.id] = orow
                    ins_widgets.append(orow)
                insert_at = 1 if (load_older_btn and msgs_col.controls and msgs_col.controls[0] is load_older_btn) else 0
                for w in reversed(ins_widgets):
                    msgs_col.controls.insert(insert_at, w)
                if not state["has_more_history"] and load_older_btn and load_older_btn.parent is msgs_col:
                    msgs_col.controls.remove(load_older_btn)
                elif load_older_btn:
                    load_older_btn.content = txt("↑ Загрузить ещё 40 сообщений", size=12, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD)
                upd()
                if sub_pend:
                    asyncio.create_task(load_previews(_seq, _cid, sub_pend))

            load_older_btn = None
            if state["has_more_history"] and state["oldest_msg_id"]:
                load_older_btn = ft.Container(
                    alignment=ft.alignment.center,
                    padding=pad(10, 8, 10, 8),
                    margin=pad(0, 4, 0, 6),
                    border_radius=12,
                    bgcolor=BG_SURFACE,
                    on_click=lambda e: asyncio.create_task(_load_older_history(e)),
                    content=txt("↑ Загрузить ещё 40 сообщений", size=12, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD),
                )
                msgs_col.controls.append(load_older_btn)

            for m in msgs:
                dl = fmt_date_pill(m.date)
                if dl and dl != state["last_date"]:
                    state["last_date"] = dl
                    msgs_col.controls.append(ft.Row(alignment=ft.MainAxisAlignment.CENTER, controls=[ft.Container(padding=pad(10, 3, 10, 3), border_radius=10, bgcolor=BG_SURFACE, content=txt(dl, size=11, color=TEXT_SUB))]))
                try:
                    row = await build_msg_row(m, dialog.entity, dialog.id, rmax, mmap, pend)
                except Exception as e:
                    row = txt(str(e)[:160], size=12, color="#f87171")
                state["rendered_ids"].add(m.id)
                state["msg_rows"][m.id] = row
                msgs_col.controls.append(row)
            upd()
            async def _sync_archive_after_render():
                try:
                    await asyncio.wait_for(sync_archive_chat(dialog.entity, dialog.id, state["ctitle"]), timeout=4.0)
                except Exception:
                    pass
            asyncio.create_task(_sync_archive_after_render())
            deleted_rows = [r for r in archive_buffer.list_deleted_archive(500) if int(r.get("chat_id") or 0) == int(dialog.id)]
            known_deleted = set()
            for archived in deleted_rows:
                mid = int(archived["msg_id"])
                if mid in known_deleted or mid in state["rendered_ids"]:
                    continue
                known_deleted.add(mid)
                stamp = datetime.fromtimestamp(archived.get("original_at") or time.time()).astimezone().strftime("%H:%M")
                content = [txt(f"{archived.get('sender_name') or 'Собеседник'} • удалено", size=10, color="#FF3B30", weight=ft.FontWeight.BOLD), txt(archived.get("text") or "[Медиа]", size=13, color=TEXT_SUB, sel=True)]
                media = archived.get("media_path")
                if media and os.path.exists(media):
                    if media.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                        content.insert(1, ft.Container(on_click=lambda e, p=media: open_img_viewer(p), content=img(media, w=210, r=10)))
                    else:
                        content.insert(1, txt(f"📎 {os.path.basename(media)}", size=11, color=TEXT_SUB))
                content.append(ft.Row(spacing=4, tight=True, controls=[ft.Icon(ft.Icons.DELETE_OUTLINE, size=12, color="#FF3B30"), txt(stamp, size=10, color=TEXT_SUB)]))
                msgs_col.controls.append(ft.Row(alignment=ft.MainAxisAlignment.START, controls=[ft.Container(width=270, padding=pad(10, 7, 10, 7), border_radius=16, bgcolor=BG_BUBBLE_IN, opacity=0.8, content=ft.Column(spacing=4, tight=True, controls=content))]))
            msgs_col.controls.append(bottom_anchor)
            upd()
            await scroll_bottom()
            if pend: asyncio.create_task(load_previews(seq, dialog.id, pend))
        except Exception as ex:
            msgs_col.controls.clear()
            msgs_col.controls.append(txt(f"❌ {ex}", color="#f87171"))
            upd()
        finally:
            try:
                if loading_indicator in msgs_col.controls:
                    msgs_col.controls.remove(loading_indicator)
                page.update()
            except Exception:
                pass

    # --- Экран профиля ---
    prof_col = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=12)
    prof_tab_body = ft.Column(spacing=8)

    async def load_prof_tab(ent, key):
        prof_tab_body.controls.clear()
        prof_tab_body.controls.append(txt("⏳ Загружаю...", size=13, color=TEXT_SUB))
        upd()
        try:
            if key == "gifts":
                prof_tab_body.controls.clear()
                rc = getattr(tl_payments, "GetSavedStarGiftsRequest", None) or getattr(tl_payments, "GetUserStarGiftsRequest", None)
                if rc and isinstance(ent, User):
                    peer = await state["tg"].get_input_entity(ent)
                    try: res = await state["tg"](rc(peer=peer, offset="", limit=18))
                    except TypeError: res = await state["tg"](rc(user_id=peer, offset="", limit=18))
                    gs = getattr(res, "gifts", []) or []
                    if not gs: prof_tab_body.controls.append(txt("Подарков нет.", size=13, color=TEXT_SUB))
                    else:
                        screen_width = getattr(page, "width", None) or 390
                        gift_width = max(88, (screen_width - 48) / 3)
                        g = ft.Row(wrap=True, spacing=8, run_spacing=8, alignment=ft.MainAxisAlignment.START)
                        for x in gs:
                            ig = getattr(x, "gift", x)
                            slug = getattr(ig, "slug", None) or getattr(x, "slug", None) or "без slug"
                            title = getattr(ig, "title", None) or slug
                            price = getattr(ig, "stars", None) or getattr(ig, "stars_amount", None) or getattr(ig, "price", "—")
                            sender = getattr(x, "from_id", None) or getattr(x, "sender", None) or "Не указан"
                            g.controls.append(ft.Container(width=gift_width, padding=10, border_radius=12, bgcolor=BG_SURFACE, content=ft.Column(horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=4, controls=[ft.Icon(ft.Icons.CARD_GIFTCARD, size=25, color=ACCENT_SOFT), txt(title, size=11, lines=1), txt(slug, size=9, color=TEXT_SUB, lines=1), txt(f"⭐ {price}", size=10, color=ACCENT_SOFT), txt(f"От: {sender}", size=9, color=TEXT_SUB, lines=1)])))
                        prof_tab_body.controls.append(ft.Container(expand=True, content=g))
                else:
                    prof_tab_body.controls.append(txt("Подарки доступны только для профилей пользователей.", size=12, color=TEXT_SUB))
            else:
                flt = {"media": InputMessagesFilterPhotoVideo(), "files": InputMessagesFilterDocument(), "links": InputMessagesFilterUrl(), "music": InputMessagesFilterMusic(), "voice": InputMessagesFilterVoice()}[key]
                ms = await asyncio.wait_for(state["tg"].get_messages(ent, limit=20, filter=flt), timeout=20)
                prof_tab_body.controls.clear()
                if not ms: prof_tab_body.controls.append(txt("Пусто.", size=13, color=TEXT_SUB))
                elif key == "media":
                    g = ft.Row(wrap=True, spacing=6, run_spacing=6)
                    for m in ms:
                        tp = os.path.join(CACHE_DIR, f"pt_{ent.id}_{m.id}.jpg")
                        if not os.path.exists(tp):
                            try: await state["tg"].download_media(m, file=tp, thumb=-1)
                            except Exception: pass
                        g.controls.append(ft.Container(width=105, height=105, border_radius=8, bgcolor=BG_SURFACE, alignment=ft.alignment.center, on_click=lambda e, msg=m: asyncio.create_task(open_media_msg(msg)), content=img(tp, w=105, h=105, r=8, cover=True) if (os.path.exists(tp) and os.path.getsize(tp) > 0) else txt("🖼", size=22)))
                    prof_tab_body.controls.append(g)
                elif key == "links":
                    for m in ms:
                        t = (m.text or "").strip()
                        u = next((w for w in t.split() if w.startswith(("http://", "https://", "t.me/"))), None)
                        async def _go(ev, url=u):
                            if url:
                                r = page.launch_url(url if url.startswith("http") else "https://" + url)
                                if inspect.isawaitable(r): await r
                        prof_tab_body.controls.append(ft.Container(padding=10, border_radius=10, bgcolor=BG_SURFACE, on_click=_go, content=ft.Column(spacing=2, controls=[txt(u or "Ссылка", size=12, color=ACCENT_SOFT, lines=1), txt(t[:110], size=12, lines=2)])))
                else:
                    for m in ms:
                        ttl = getattr(getattr(m, "file", None), "title", None) or getattr(getattr(m, "file", None), "name", None) or ("Голосовое" if key == "voice" else "Файл")
                        prof_tab_body.controls.append(ft.Container(padding=10, border_radius=10, bgcolor=BG_SURFACE, content=ft.Row(spacing=8, controls=[txt("🎵" if key == "music" else ("🎤" if key == "voice" else "📄"), size=18), ft.Column(expand=True, spacing=1, controls=[txt(ttl, size=13, lines=1), txt(fmt_dur(getattr(getattr(m, "file", None), "duration", 0)), size=11, color=TEXT_SUB)])])))
        except Exception as ex:
            prof_tab_body.controls.clear()
            prof_tab_body.controls.append(txt(f"Ошибка: {ex}", size=12, color="#f87171"))
        upd()

    async def open_profile(e=None, ent_override=None, return_screen="chat"):
        ent = ent_override or state["chat"]
        if not ent: return
        open_screen("profile")
        profile_title = " ".join(filter(None, [getattr(ent, "first_name", ""), getattr(ent, "last_name", "")])) or state.get("ctitle") or "Профиль"
        if ent is not state.get("me"):
            profile_title = state.get("ctitle") or profile_title
        profile_width = getattr(page, "width", None) or 390
        info_slot = ft.Column(spacing=8)
        about_slot = ft.Container(visible=False, width=profile_width, padding=14, border_radius=14, bgcolor=BG_SURFACE)
        prof_col.controls.clear()
        prof_col.controls.extend([
            ft.Container(height=get_top_inset(page)),
            ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                glass_pill(ft.Row(spacing=5, controls=[ft.Icon(ft.Icons.ARROW_BACK, size=17), txt("Назад", size=14)]), padding=pad(10, 5, 12, 5), on_click=lambda e: open_screen(return_screen), radius=20),
                txt("Профиль", size=15, weight=ft.FontWeight.BOLD),
                ft.Container(width=60),
            ]),
            ft.Container(width=profile_width, alignment=ft.alignment.center, content=ft.Column(horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=8, controls=[make_avatar(ent.id, profile_title, 92), txt(profile_title, size=22, weight=ft.FontWeight.BOLD, text_align=ft.TextAlign.CENTER), txt(fmt_status(ent), size=13, color=TEXT_SUB, text_align=ft.TextAlign.CENTER)])),
        ])
        info_rows = []
        if getattr(ent, "username", None): info_rows.append(ios_settings_row("Имя пользователя", ft.Icons.ALTERNATE_EMAIL, "#007AFF", value=f"@{ent.username}"))
        if getattr(ent, "phone", None): info_rows.append(ios_settings_row("Телефон", ft.Icons.PHONE, "#34C759", value=f"+{ent.phone}"))
        if info_rows: prof_col.controls.append(ft.Container(width=profile_width, content=ios_settings_group(info_rows)))
        prof_col.controls.extend([info_slot, about_slot])
        prof_tab_body.controls.clear()
        prof_col.controls.append(ft.Row(scroll=ft.ScrollMode.AUTO, spacing=6, controls=[
            ft.Container(padding=pad(14, 8, 14, 8), border_radius=18, bgcolor="#2C2C2E", on_click=lambda e, k=k: asyncio.create_task(load_prof_tab(ent, k)), content=txt(lbl, size=12, weight=ft.FontWeight.BOLD))
            for lbl, k in [("🎁 Подарки", "gifts"), ("🖼 Медиа", "media"), ("📄 Файлы", "files"), ("🔗 Ссылки", "links")]
        ]))
        prof_col.controls.append(ft.Container(width=profile_width, content=prof_tab_body))
        upd()

        async def _load_profile_details():
            try:
                about, bday_s = "", ""
                client = state.get("tg")
                if client:
                    if isinstance(ent, User):
                        try:
                            fu = getattr(await asyncio.wait_for(client(GetFullUserRequest(ent)), timeout=12), "full_user", None)
                        except Exception:
                            fu = None
                        if fu:
                            about = getattr(fu, "about", "") or ""
                            emoji_status = getattr(fu, "emoji_status", None)
                            if emoji_status:
                                info_slot.controls.append(txt(f"Emoji status: {emoji_status}", size=13, color=TEXT_SUB))
                            bd = getattr(fu, "birthday", None)
                            if bd: bday_s = f"{getattr(bd, 'day', '')} {RU_MONTHS.get(getattr(bd, 'month', 0), '')}"
                    elif isinstance(ent, Channel):
                        fc = getattr(await asyncio.wait_for(client(GetFullChannelRequest(ent)), timeout=12), "full_chat", None)
                        if fc: about = getattr(fc, "about", "") or ""
                    elif isinstance(ent, Chat):
                        fc = getattr(await asyncio.wait_for(client(GetFullChatRequest(ent.id)), timeout=12), "full_chat", None)
                        if fc: about = getattr(fc, "about", "") or ""
                if bday_s:
                    info_slot.controls.append(txt(f"🎂 {bday_s}", size=13, color=TEXT_SUB))
                if about:
                    about_slot.content = txt(about, size=14, sel=True)
                    about_slot.visible = True
                if state.get("screen") == "profile": upd()
            except Exception:
                pass

        async def _load_avatar():
            try:
                avatar_file = av_path(getattr(ent, "id", 0))
                if state.get("tg") and getattr(ent, "photo", None) and (not os.path.exists(avatar_file) or os.path.getsize(avatar_file) == 0):
                    await state["tg"].download_profile_photo(ent, file=avatar_file, download_big=False)
                    if state.get("screen") == "profile": upd()
            except Exception:
                pass

        asyncio.create_task(_load_profile_details())
        asyncio.create_task(_load_avatar())
        asyncio.create_task(load_prof_tab(ent, "gifts" if isinstance(ent, User) else "media"))

    # --- Список чатов и Архив чатов ---
    async def fetch_avatars(dlgs):
        for d in dlgs[:30]:
            p = av_path(d.id)
            if os.path.exists(p) and os.path.getsize(p) > 0: continue
            try:
                if await state["tg"].download_profile_photo(d.entity, file=p, download_big=False) and os.path.exists(p):
                    add_tr("rx", os.path.getsize(p))
                    slot = state["av_slots"].get(d.id)
                    if slot: slot.content = img(p, w=50, h=50, r=25, cover=True); upd()
            except Exception:
                pass
            await asyncio.sleep(0.05)

    def render_dialogs(q=""):
        chats_col.controls.clear()
        chats_col.controls.append(ft.Container(height=get_top_inset(page) + 48))
        chats_col.controls.append(ft.Container(padding=pad(14, 2, 14, 8), content=search_pill))
        state["av_slots"].clear()
        q = q.strip().lower()
        if q:
            src = state["dialogs_main"] + state["dialogs_archived"]
        elif state["showing_archive"]:
            src = state["dialogs_archived"]
            chats_col.controls.append(ft.Container(padding=pad(12, 10, 12, 10), border_radius=14, bgcolor=BG_SURFACE, on_click=lambda e: (state.__setitem__("showing_archive", False), render_dialogs(search_field.value or "")), content=txt(f"← Архив чатов ({len(src)})", size=14, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD)))
        else:
            src = state["dialogs_main"]
            archive_preview = [d for d in state["dialogs_archived"] if getattr(d, "archived", False) or getattr(getattr(d, "dialog", None), "folder_id", None) == 1]
            if not archive_preview:
                archive_preview = state["dialogs_archived"]
            names = ", ".join((d.name or "Чат") for d in archive_preview[:4])
            def archive_notifications_available(dialog):
                settings = getattr(dialog, "notify_settings", None) or getattr(getattr(dialog, "dialog", None), "notify_settings", None)
                mute_until = getattr(settings, "mute_until", None)
                if mute_until in (None, 0):
                    return True
                try:
                    return mute_until <= datetime.now(mute_until.tzinfo) if getattr(mute_until, "tzinfo", None) else mute_until <= datetime.now()
                except Exception:
                    return True
            cnt = sum(1 for d in state["dialogs_archived"] if archive_notifications_available(d))
            archive_avatar = ft.Container(width=50, height=50, border_radius=14, bgcolor="#3478F6", alignment=ft.alignment.center, content=txt("📦", size=22))
            chats_col.controls.append(tg_chat_tile(
                archive_avatar, "Архив чатов", names or "Сохранённые чаты", "", unread=cnt, muted=True,
                on_click=lambda e: (state.__setitem__("showing_archive", True), render_dialogs("")),
            ))

        for d in src:
            name = d.name or "Без названия"
            if q and q not in name.lower(): continue
            prev, tstr = "", ""
            dr = state["drafts"].get(d.id) or getattr(getattr(d, "draft", None), "text", "")
            if dr: prev = f"Черновик: {dr.replace(chr(10), ' ')[:32]}"
            if d.message:
                if d.message.date:
                    dt = d.message.date.astimezone()
                    tstr = dt.strftime("%H:%M") if dt.date() == datetime.now().date() else dt.strftime("%d.%m")
                if not prev:
                    if d.message.message: prev = d.message.message.replace("\n", " ")[:44]
                    elif d.message.sticker: prev = f"{sticker_emoji(d.message.document)} Стикер"
                    elif d.message.voice: prev = "Голосовое сообщение"
                    elif d.message.video_note: prev = "Видеосообщение"
                    elif d.message.photo: prev = "📷 Фотография"
                    elif d.message.video: prev = "🎬 Видео"
                    elif d.message.media: prev = "📎 Вложение"
            av = make_avatar(d.id, name, 50)
            state["av_slots"][d.id] = av
            mark = " 🎯" if (state["ai_scope"] == "selected" and d.id in state["ai_allowed"]) else ""
            if mark:
                name = f"{name}{mark}"
            chats_col.controls.append(tg_chat_tile(
                av, name, prev or " ", tstr, unread=d.unread_count,
                pinned=bool(getattr(d, "pinned", False)),
                muted=bool(getattr(d, "is_channel", False)),
                on_click=lambda e, dlg=d: asyncio.create_task(open_chat(dlg)),
            ))
        upd()

    search_field.on_change = lambda e: render_dialogs(search_field.value or "")

    async def load_dialogs(e=None):
        toast("⏳ Обновляю чаты...", ACCENT_SOFT)
        try:
            m_dlgs = list(await asyncio.wait_for(state["tg"].get_dialogs(limit=60, archived=False), timeout=25))
            try:
                archived_rows = list(await asyncio.wait_for(state["tg"].get_dialogs(limit=40, archived=True), timeout=20))
                a_dlgs = [d for d in archived_rows if getattr(d, "archived", False) or getattr(d, "folder_id", None) == 1 or getattr(getattr(d, "dialog", None), "folder_id", None) == 1]
            except Exception:
                a_dlgs = []
            state["dialogs_main"], state["dialogs_archived"] = m_dlgs, a_dlgs
            state["archived_ids"] = {d.id for d in a_dlgs}
            state["channel_ids"] = {d.id for d in m_dlgs if getattr(d.entity, "broadcast", False)}
            state["archived_titles"] = {d.name for d in a_dlgs if d.name}
            state["channel_titles"] = {d.name for d in m_dlgs if getattr(d.entity, "broadcast", False) and d.name}
            try:
                from realtime_engine import sync_dialog_categories
                sync_dialog_categories(state["archived_ids"], state["channel_ids"])
            except Exception:
                pass
            state["dialogs"] = m_dlgs + a_dlgs
            for d in state["dialogs"]:
                state["read_map"][d.id] = getattr(getattr(d, "dialog", None), "read_outbox_max_id", 0) or 0
                cd = getattr(getattr(d, "draft", None), "text", "")
                if cd: state["drafts"][d.id] = cd
            render_dialogs(search_field.value or "")
            toast(f"Чатов: {len(m_dlgs)} • Архив: {len(a_dlgs)}", "#4ade80")
            asyncio.create_task(fetch_avatars(m_dlgs))
        except Exception as ex:
            toast(f"❌ Чаты: {ex}", "#f87171")

    # --- Экран ИИ, Стили, Персональный контекст чата, AFK и Отчёты ---
    ai_report_prompt = ft.TextField(hint_text="Вопрос к Gemini по чату (пусто = выжимка)", multiline=True, min_lines=2, max_lines=3, text_size=13, bgcolor=BG_INPUT, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=12)
    ai_report_out = txt("Выбери чат и нажми «Сделать ИИ-отчёт».", size=13, sel=True)

    def build_ai_screen():
        def sub_pill(k, label):
            act = state["ai_subtab"] == k
            return ft.Container(expand=True, padding=pad(8, 8, 8, 8), border_radius=12, bgcolor=ACCENT if act else BG_SURFACE, alignment=ft.alignment.center, on_click=lambda e: (state.__setitem__("ai_subtab", k), open_screen("ai")), content=txt(label, size=12, weight=ft.FontWeight.BOLD))

        if state["ai_subtab"] == "report":
            async def run_rep(e):
                if not state["msgs"]: ai_report_out.value = "Сначала открой чат."; upd(); return
                key = (cfg.get("gemini_key") or "").strip()
                if not key: ai_report_out.value = "❌ Укажи Gemini API Key в Настройках."; upd(); return
                ai_report_out.value = "⏳ Анализирую..."
                upd()
                lines = [f"{'Я' if m.out else state['ctitle']}: {(m.text or db_get_tr(state['cid'], m.id) or '').strip()}" for m in state["msgs"] if (m.text or db_get_tr(state["cid"], m.id))]
                q = (ai_report_prompt.value or "").strip() or "Сделай краткую структурированную выжимку диалога на русском."
                try:
                    ai_report_out.value = await asyncio.to_thread(ask_gemini_sync, key, f"{q}\n\nЧат «{state['ctitle']}»:\n" + "\n".join(lines[-50:]), None, None, add_tr)
                except Exception as ex:
                    ai_report_out.value = f"❌ {ex}"
                upd()

            body = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=10, controls=[
                txt(f"Чат: {state['ctitle'] or 'не выбран'}", size=13, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD),
                ai_report_prompt,
                ft.Container(padding=pad(12, 10, 12, 10), border_radius=12, bgcolor=ACCENT, alignment=ft.alignment.center, on_click=run_rep, content=txt("✨ Сделать ИИ-отчёт", size=13, weight=ft.FontWeight.BOLD)),
                ft.Container(padding=12, border_radius=12, bgcolor=BG_SURFACE, content=ai_report_out),
            ])
        else:
            cid, ctitle = state["cid"], state["ctitle"] or "Чат не выбран"
            cur_cp = state["chat_prompts"].get(str(cid), "") if cid is not None else ""
            cl_lbl = txt(f"Сообщений этого чата для анализа: {state['chat_learn_n']}", size=12)
            cl_st = txt("✅ Персональный стиль чата активен" if cur_cp else "ИИ прочитает только этот чат и создаст стиль.", size=11, color="#4ade80" if cur_cp else TEXT_SUB)
            cp_field = ft.TextField(label=f"Промпт чата «{ctitle}»", value=cur_cp, multiline=True, min_lines=3, max_lines=6, text_size=12, bgcolor=BG_APP, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=10, disabled=(cid is None))

            async def learn_chat(e):
                if cid is None or not state["chat"]: return
                key = (cfg.get("gemini_key") or "").strip()
                if not key: cl_st.value = "❌ Укажи Gemini API Key в Настройках"; upd(); return
                cl_st.value, cl_st.color = f"⏳ Читаю до {state['chat_learn_n']} сообщ. из чата...", ACCENT_SOFT
                upd()
                try:
                    raw = []
                    async for m in state["tg"].iter_messages(state["chat"], limit=state["chat_learn_n"]):
                        t = (m.text or db_get_tr(cid, m.id) or "").strip().replace("\n", " ")
                        if t: raw.append(f"{'Я' if m.out else ctitle}: {t[:280]}")
                    if len(raw) < 5: cl_st.value = "⚠️ Мало сообщений"; upd(); return
                    raw.reverse()
                    cl_st.value = f"🧠 Gemini анализирует {len(raw)} сообщ..."
                    upd()
                    pr = f"Изучи переписку между «Я» и «{ctitle}». Составь подробный персональный промпт, чтобы ИИ отвечал этому человеку точно так же, как Я ранее (отношения, тон, сленг, юмор, длина фраз, 12 примеров моих фраз).\n\n" + "\n".join(raw[-800:])[:85000]
                    res = (await asyncio.to_thread(ask_gemini_sync, key, pr, None, None, add_tr)).strip()
                    state["chat_prompts"][str(cid)] = res
                    persist(); sync_mode_pills()
                    toast(f"🧠 Стиль «{ctitle}» изучен!", "#4ade80")
                    open_screen("ai")
                except Exception as ex:
                    cl_st.value, cl_st.color = f"❌ {ex}", "#f87171"; upd()

            # Свои стили и глобальное обучение
            st_obj = active_style()
            st_field = ft.TextField(label=f"Промпт: {st_obj['name']}", value=st_obj.get("prompt", ""), multiline=True, min_lines=4, max_lines=7, text_size=12, bgcolor=BG_APP, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=10)
            gl_lbl = txt(f"Изучать сообщений (общий стиль): {state['learn_n']}", size=12)
            gl_st = txt(f"Изучено: {state['style_count']}" if state["styles"][0].get("prompt") else "Общий стиль не изучен", size=11, color="#4ade80" if state["styles"][0].get("prompt") else TEXT_SUB)
            ns_name = ft.TextField(hint_text="Название нового стиля", height=38, text_size=12, bgcolor=BG_APP, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=10)
            ns_prompt = ft.TextField(hint_text="Как ИИ должен отвечать...", multiline=True, min_lines=2, max_lines=4, text_size=12, bgcolor=BG_APP, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=10)

            async def learn_global(e):
                key = (cfg.get("gemini_key") or "").strip()
                if not key: gl_st.value = "❌ Нет Gemini API Key"; upd(); return
                gl_st.value, gl_st.color = f"⏳ Собираю до {state['learn_n']} моих сообщений...", ACCENT_SOFT
                upd()
                try:
                    dlgs = [d for d in state["dialogs"] if not (isinstance(d.entity, Channel) and getattr(d.entity, "broadcast", False)) and not (isinstance(d.entity, User) and getattr(d.entity, "bot", False))]
                    col, seen = [], set()
                    per = max(120, state["learn_n"] // 3)
                    for d in dlgs[:60]:
                        if len(col) >= state["learn_n"]: break
                        try:
                            async for m in state["tg"].iter_messages(d.entity, from_user="me", limit=per):
                                t = (m.text or "").strip().replace("\n", " ")
                                if t and not t.startswith("http") and t not in seen:
                                    seen.add(t); col.append(t[:240])
                                    if len(col) >= state["learn_n"]: break
                        except Exception: continue
                    gl_st.value = f"🧠 Анализирую {len(col)} сообщ. в Gemini..."; upd()
                    pr = "Составь чёткий паспорт стиля автора по его сообщениям (тон, длина, пунктуация, сленг, эмодзи, 15 примеров):\n\n" + "\n".join(f"- {x}" for x in col)[:85000]
                    res = (await asyncio.to_thread(ask_gemini_sync, key, pr, None, None, add_tr)).strip()
                    state["styles"][0]["prompt"] = res
                    state["active_style"] = "learned"
                    state["style_count"] = len(col)
                    persist()
                    toast(f"✅ Общий стиль изучен ({len(col)})", "#4ade80")
                    open_screen("ai")
                except Exception as ex:
                    gl_st.value, gl_st.color = f"❌ {ex}", "#f87171"; upd()

            # Слайдеры параметров и AFK
            ms_lbl = txt(f"Макс. длина ГС/кружка: {state['ai_max_sec']} сек", size=12)
            dl_lbl = txt(f"Задержка «печатает...»: {state['ai_delay']} сек", size=12)
            cx_lbl = txt(f"Контекст диалога: {state['ai_ctx_n']} сообщ.", size=12)
            af_lbl = txt(f"AFK-таймер: {state['afk_min']} мин", size=12)
            af_field = ft.TextField(label="Текст AFK-ответа", value=state["afk_txt"], multiline=True, min_lines=2, text_size=12, bgcolor=BG_APP, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=10)

            def m_btn(k, lbl, col):
                return ft.Container(expand=True, padding=pad(6, 9, 6, 9), border_radius=10, bgcolor=col if state["ai_mode"] == k else BG_SURFACE, alignment=ft.alignment.center, on_click=lambda e: (state.__setitem__("ai_mode", k), persist(), sync_mode_pills(), open_screen("ai")), content=txt(lbl, size=12, weight=ft.FontWeight.BOLD))

            def sc_btn(k, lbl):
                return ft.Container(expand=True, padding=pad(6, 8, 6, 8), border_radius=10, bgcolor=ACCENT if state["ai_scope"] == k else BG_SURFACE, alignment=ft.alignment.center, on_click=lambda e: (state.__setitem__("ai_scope", k), persist(), sync_mode_pills(), open_screen("ai")), content=txt(lbl, size=11, weight=ft.FontWeight.BOLD))

            tgt_rows = []
            if state["ai_scope"] == "selected":
                for d in state["dialogs"][:35]:
                    if (isinstance(d.entity, Channel) and getattr(d.entity, "broadcast", False)) or (isinstance(d.entity, User) and getattr(d.entity, "bot", False)): continue
                    chk = d.id in state["ai_allowed"]
                    tgt_rows.append(ft.Container(padding=pad(10, 7, 10, 7), border_radius=10, bgcolor="#1b3326" if chk else BG_APP, on_click=lambda e, i=d.id, n=d.name: (toggle_chat_target(i, n), open_screen("ai")), content=ft.Row(spacing=8, controls=[txt("✅" if chk else "⬜", size=14), txt(d.name or "Чат", size=12, lines=1)])))

            st_chips = [
                ft.Container(padding=pad(10, 6, 10, 6), border_radius=12, bgcolor=ACCENT if s["id"] == state["active_style"] else BG_INPUT, on_click=lambda e, sid=s["id"]: (state.__setitem__("active_style", sid), persist(), open_screen("ai")), content=txt(s["name"], size=11, weight=ft.FontWeight.BOLD))
                for s in state["styles"]
            ] + [ft.Container(padding=pad(10, 6, 10, 6), border_radius=12, bgcolor="#3b1930", border=brd(1, ACCENT), on_click=lambda e: (state.__setitem__("adding_style", not state["adding_style"]), open_screen("ai")), content=txt("＋ Новый", size=11, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD))]

            items = [
                # Персональный стиль текущего чата
                ft.Container(padding=12, border_radius=14, bgcolor=BG_SURFACE, border=brd(1, ACCENT if cur_cp else BORDER_DIM), content=ft.Column(spacing=7, controls=[
                    txt(f"💬 Стиль чата: «{ctitle}»", size=13, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD),
                    *([
                        cl_lbl,
                        ft.Slider(min=50, max=1000, divisions=19, value=state["chat_learn_n"], active_color=ACCENT, on_change=lambda e: (state.__setitem__("chat_learn_n", int(round(e.control.value / 50) * 50)), setattr(cl_lbl, "value", f"Сообщений этого чата для анализа: {state['chat_learn_n']}"), persist(), upd())),
                        ft.Container(padding=pad(10, 9, 10, 9), border_radius=10, bgcolor=ACCENT, alignment=ft.alignment.center, on_click=learn_chat, content=txt("🔍 Изучить общение только в этом чате", size=12, weight=ft.FontWeight.BOLD)),
                        cl_st, cp_field,
                        ft.Row(spacing=6, controls=[
                            ft.Container(expand=True, padding=pad(8, 7, 8, 7), border_radius=10, bgcolor=BG_INPUT, alignment=ft.alignment.center, on_click=lambda e: (state["chat_prompts"].__setitem__(str(cid), (cp_field.value or "").strip()), persist(), sync_mode_pills(), toast("Сохранено", "#4ade80")), content=txt("💾 Сохранить", size=12)),
                            ft.Container(padding=pad(10, 7, 10, 7), border_radius=10, bgcolor="#4c1d24", on_click=lambda e: (state["chat_prompts"].pop(str(cid), None), persist(), sync_mode_pills(), open_screen("ai")), content=txt("🗑", size=12)),
                        ]),
                    ] if cid is not None else [txt("Открой любой чат во вкладке Чаты, чтобы изучить его.", size=12, color=TEXT_SUB)]),
                ])),
                txt("Режим помощи ИИ:", size=12, color=TEXT_SUB),
                ft.Row(spacing=6, controls=[m_btn("off", "🚫 Выкл", "#3a3a3c"), m_btn("manual", "✍️ Мануал", "#854d0e"), m_btn("auto", "🤖 Авто", "#166534")]),
                ft.Row(spacing=6, controls=[sc_btn("selected", f"🎯 Выбранным ({len(state['ai_allowed'])})"), sc_btn("all", "👥 Всем в ЛС")]),
                *([ft.Container(height=150, padding=6, border_radius=12, bgcolor=BG_SURFACE, content=ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=4, controls=tgt_rows))] if tgt_rows else []),
                # Умный контекст и ГС
                ft.Container(padding=12, border_radius=14, bgcolor=BG_SURFACE, content=ft.Column(spacing=6, controls=[
                    ft.Container(padding=pad(10, 7, 10, 7), border_radius=10, bgcolor="#1b3326" if state["ai_read_mine"] else BG_INPUT, on_click=lambda e: (state.__setitem__("ai_read_mine", not state["ai_read_mine"]), persist(), open_screen("ai")), content=txt(f"👁 Чтение моих сообщений: {'ВКЛ' if state['ai_read_mine'] else 'ВЫКЛ'}", size=12, weight=ft.FontWeight.BOLD)),
                    ft.Container(padding=pad(10, 7, 10, 7), border_radius=10, bgcolor="#1b3326" if state["ai_reply_media"] else BG_INPUT, on_click=lambda e: (state.__setitem__("ai_reply_media", not state["ai_reply_media"]), persist(), open_screen("ai")), content=txt(f"🎤 Отвечать на ГС и кружки: {'ВКЛ' if state['ai_reply_media'] else 'ВЫКЛ'}", size=12, weight=ft.FontWeight.BOLD)),
                    ms_lbl, ft.Slider(min=10, max=300, divisions=29, value=state["ai_max_sec"], active_color=ACCENT, on_change=lambda e: (state.__setitem__("ai_max_sec", int(round(e.control.value / 10) * 10)), setattr(ms_lbl, "value", f"Макс. длина ГС/кружка: {state['ai_max_sec']} сек"), persist(), upd())),
                    dl_lbl, ft.Slider(min=0, max=15, divisions=15, value=state["ai_delay"], active_color=ACCENT, on_change=lambda e: (state.__setitem__("ai_delay", int(round(e.control.value))), setattr(dl_lbl, "value", f"Задержка «печатает...»: {state['ai_delay']} сек"), persist(), upd())),
                    cx_lbl, ft.Slider(min=5, max=50, divisions=9, value=state["ai_ctx_n"], active_color=ACCENT, on_change=lambda e: (state.__setitem__("ai_ctx_n", int(round(e.control.value / 5) * 5)), setattr(cx_lbl, "value", f"Контекст диалога: {state['ai_ctx_n']} сообщ."), persist(), upd())),
                ])),
                # AFK
                ft.Container(padding=12, border_radius=14, bgcolor=BG_SURFACE, content=ft.Column(spacing=6, controls=[
                    ft.Container(padding=pad(10, 7, 10, 7), border_radius=10, bgcolor="#523611" if state["afk_on"] else BG_INPUT, on_click=lambda e: (state.__setitem__("afk_on", not state["afk_on"]), persist(), open_screen("ai")), content=txt(f"⏰ Автоответ при молчании (AFK): {'ВКЛ' if state['afk_on'] else 'ВЫКЛ'}", size=12, weight=ft.FontWeight.BOLD)),
                    af_lbl, ft.Slider(min=1, max=60, divisions=59, value=state["afk_min"], active_color="#d97706", on_change=lambda e: (state.__setitem__("afk_min", int(round(e.control.value))), setattr(af_lbl, "value", f"AFK-таймер: {state['afk_min']} мин"), persist(), upd())),
                    af_field,
                    ft.Container(padding=pad(10, 7, 10, 7), border_radius=10, bgcolor=BG_INPUT, alignment=ft.alignment.center, on_click=lambda e: (state.__setitem__("afk_txt", (af_field.value or "").strip()), persist(), toast("AFK текст сохранён", "#4ade80")), content=txt("💾 Сохранить AFK", size=12)),
                ])),
                # Общие стили
                ft.Container(padding=12, border_radius=14, bgcolor=BG_SURFACE, content=ft.Column(spacing=7, controls=[
                    txt("Стили общения:", size=13, weight=ft.FontWeight.BOLD),
                    ft.Row(wrap=True, spacing=6, run_spacing=6, controls=st_chips),
                    *([ns_name, ns_prompt, ft.Container(padding=pad(10, 8, 10, 8), border_radius=10, bgcolor=ACCENT, alignment=ft.alignment.center, on_click=lambda e: (state["styles"].append({"id": f"c_{int(time.time())}", "name": (ns_name.value or "Стиль").strip(), "prompt": (ns_prompt.value or "").strip()}), state.__setitem__("active_style", state["styles"][-1]["id"]), state.__setitem__("adding_style", False), persist(), open_screen("ai")), content=txt("Создать стиль", size=12, weight=ft.FontWeight.BOLD))] if state["adding_style"] else []),
                    gl_lbl, ft.Slider(min=100, max=2000, divisions=19, value=state["learn_n"], active_color=ACCENT, on_change=lambda e: (state.__setitem__("learn_n", int(round(e.control.value / 100) * 100)), setattr(gl_lbl, "value", f"Изучать сообщений (общий стиль): {state['learn_n']}"), persist(), upd())),
                    ft.Container(padding=pad(10, 9, 10, 9), border_radius=10, bgcolor=ACCENT, alignment=ft.alignment.center, on_click=learn_global, content=txt("🔍 Изучить мой общий стиль", size=12, weight=ft.FontWeight.BOLD)),
                    gl_st, st_field,
                    ft.Row(spacing=6, controls=[
                        ft.Container(expand=True, padding=pad(8, 7, 8, 7), border_radius=10, bgcolor=BG_INPUT, alignment=ft.alignment.center, on_click=lambda e: (st_obj.__setitem__("prompt", (st_field.value or "").strip()), persist(), toast("Стиль сохранён", "#4ade80")), content=txt("💾 Сохранить стиль", size=12)),
                        *([ft.Container(padding=pad(10, 7, 10, 7), border_radius=10, bgcolor="#4c1d24", on_click=lambda e: (state.__setitem__("styles", [x for x in state["styles"] if x["id"] != state["active_style"]]), state.__setitem__("active_style", "learned"), persist(), open_screen("ai")), content=txt("🗑", size=12))] if state["active_style"] != "learned" else []),
                    ]),
                ])),
            ]
            body = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=10, controls=items)

        return ft.Column(expand=True, spacing=10, controls=[
            ft.Container(padding=pad(14, 54, 14, 4), content=ft.Row(spacing=10, controls=[glass_pill(txt("‹ Назад", size=15, color="#0A84FF"), padding=pad(10, 5, 10, 5), on_click=lambda e: open_screen("settings"), radius=20), txt("✨ ИИ и Стили", size=20, weight=ft.FontWeight.BOLD), txt(f"Режим: {state['ai_mode'].upper()}", size=11, color=ACCENT_SOFT)])), 
            ft.Container(padding=pad(14, 0, 14, 0), content=ft.Row(spacing=8, controls=[sub_pill("style", "🧠 Стили и Авто"), sub_pill("report", "✨ Отчёт по чату")])),
            ft.Container(expand=True, padding=pad(14, 0, 14, 6), content=body),
        ])

    # --- Архив перехваченных удалённых и изменённых сообщений ---
    def build_message_archive_screen():
        tab = state.get("msg_archive_tab", "deleted")
        rows = archive_buffer.list_deleted_archive(250) if tab == "deleted" else archive_buffer.list_edited_archive(250)
        cards = []
        if not rows:
            cards.append(txt("Здесь пока пусто.", size=13, color=TEXT_SUB))
        for item in rows:
            title = item.get("chat_title") or str(item.get("chat_id", "Чат"))
            author = item.get("sender_name") or "Собеседник"
            original = item.get("original_at") or item.get("edited_at") or item.get("deleted_at") or time.time()
            stamp = datetime.fromtimestamp(original).astimezone().strftime("%d.%m.%Y %H:%M")
            heading = txt(f"{title} • {author} • {stamp}", size=11, color=ACCENT_SOFT if tab == "edited" else "#FF3B30", weight=ft.FontWeight.BOLD)
            content = [heading]
            if tab == "edited":
                content.extend([txt("Было", size=10, color=TEXT_SUB), txt(item.get("old_text") or "[пусто]", size=13, sel=True), txt("Стало", size=10, color=TEXT_SUB), txt(item.get("new_text") or "[пусто]", size=13, sel=True)])
            else:
                content.append(txt(item.get("text") or "[Медиа]", size=13, sel=True))
            media = item.get("media_path")
            if media and os.path.exists(media):
                if media.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                    content.append(ft.Container(on_click=lambda e, p=media: open_img_viewer(p), content=img(media, w=245, r=10)))
                else:
                    content.append(txt(f"📎 {os.path.basename(media)}", size=11, color=TEXT_SUB))
            cards.append(ft.Container(padding=12, border_radius=14, bgcolor=BG_SURFACE, content=ft.Column(spacing=5, controls=content)))

        def tab_pill(key, label):
            active = key == tab
            return ft.Container(expand=True, padding=pad(10, 8, 10, 8), border_radius=12, bgcolor=ACCENT if active else BG_SURFACE, alignment=ft.alignment.center, on_click=lambda e, k=key: (state.__setitem__("msg_archive_tab", k), open_screen("msg_archive")), content=txt(label, size=13, weight=ft.FontWeight.BOLD))

        back_to = state.get("archive_return_screen", "tp_settings")
        return ft.Column(expand=True, spacing=10, controls=[
            ft.Container(height=get_top_inset(page) + 4),
            ft.Container(padding=pad(14, 0, 14, 2), content=ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                glass_pill(ft.Row(spacing=5, controls=[ft.Icon(ft.Icons.ARROW_BACK, size=16), txt("Назад", size=13)]), padding=pad(10, 5, 12, 5), on_click=lambda e: open_screen(back_to), radius=20),
                txt("Архив сообщений", size=17, weight=ft.FontWeight.BOLD), ft.Container(width=64),
            ])),
            ft.Container(padding=pad(14, 0, 14, 0), content=ft.Row(spacing=8, controls=[tab_pill("deleted", "Удалено"), tab_pill("edited", "Изменено")])),
            ft.Container(expand=True, padding=pad(14, 0, 14, 6), content=ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=8, controls=cards)),
        ])

    # --- Экран Настроек (Память, Трафик, Автоочистка, Обои из облака Telegram, Ключи Gemini) ---
    wp_picker_col = ft.Column(spacing=6)

    async def load_cloud_wps(e=None):
        wp_picker_col.controls.clear()
        wp_picker_col.controls.append(txt("⏳ Загружаю обои из облака Telegram...", size=12, color=ACCENT_SOFT))
        upd()
        try:
            res = await asyncio.wait_for(state["tg"](GetWallPapersRequest(hash=0)), timeout=20)
            wps = [w for w in (getattr(res, "wallpapers", []) or []) if getattr(getattr(w, "document", None), "mime_type", "").startswith("image/")]
            wp_picker_col.controls.clear()
            if not wps: wp_picker_col.controls.append(txt("Нет фото-обоев в облаке. Выбери из Медиатеки.", size=12, color=TEXT_SUB)); upd(); return
            g = ft.Row(wrap=True, spacing=6, run_spacing=6)
            for w in wps[:10]:
                doc = w.document
                tp, fp = os.path.join(WALLPAPER_DIR, f"wt_{doc.id}.jpg"), os.path.join(WALLPAPER_DIR, f"wf_{doc.id}.jpg")
                if not os.path.exists(tp):
                    try: await state["tg"].download_media(doc, file=tp, thumb=-1)
                    except Exception: pass
                async def _set(ev, d=doc, full=fp, th=tp):
                    toast("⏳ Скачиваю обои...", ACCENT_SOFT)
                    if not os.path.exists(full): await state["tg"].download_media(d, file=full)
                    ch = full if os.path.exists(full) else th
                    state["wp_path"] = ch; persist(); apply_wp(ch); toast("🖼 Обои применены", "#4ade80")
                g.controls.append(ft.Container(width=76, height=76, border_radius=8, bgcolor=BG_INPUT, alignment=ft.alignment.center, on_click=_set, content=img(tp, w=76, h=76, r=8, cover=True) if os.path.exists(tp) else txt("🖼", size=22)))
            wp_picker_col.controls.append(g); upd()
        except Exception as ex:
            wp_picker_col.controls.clear(); wp_picker_col.controls.append(txt(f"❌ {ex}", size=11, color="#f87171")); upd()

    def show_settings_notice(title, message):
        overlay = ft.Container(
            expand=True,
            alignment=ft.alignment.center,
            bgcolor="#99000000",
            content=ft.Container(
                width=320,
                padding=18,
                border_radius=18,
                bgcolor=BG_SURFACE,
                content=ft.Column(
                    tight=True,
                    spacing=12,
                    controls=[
                        txt(title, size=17, weight=ft.FontWeight.BOLD),
                        txt(message, size=13, color=TEXT_SUB),
                        ft.TextButton("Понятно", on_click=lambda e: close_notice()),
                    ],
                ),
            ),
        )

        def close_notice():
            if overlay in page.overlay:
                page.overlay.remove(overlay)
            upd()

        page.overlay.append(overlay)
        upd()

    def open_favorites(e=None):
        async def _open_saved():
            try:
                client = state.get("tg")
                me = state.get("me")
                if not client or not me:
                    toast("Аккаунт ещё загружается", "#fbbf24")
                    return
                peer = await client.get_input_entity("me")
                entity = await client.get_entity(peer)
                dialog = next((d for d in state.get("dialogs", []) if getattr(d, "id", None) == getattr(me, "id", None)), None)
                if dialog is None:
                    dialog = type("SavedDialog", (), {})()
                    dialog.id, dialog.entity, dialog.name = me.id, entity, "Избранное"
                    dialog.draft, dialog.dialog, dialog.message, dialog.unread_count = None, None, None, 0
                await open_chat(dialog)
            except Exception as ex:
                toast(f"Избранное: {ex}", "#f87171")
        asyncio.create_task(_open_saved())

    async def open_chat_folders(e=None):
        try:
            from telethon.tl.functions.messages import GetDialogFiltersRequest
            result = await state["tg"](GetDialogFiltersRequest())
            filters = [x for x in (getattr(result, "filters", None) or result or []) if getattr(x, "id", 0) > 0]
            if not filters:
                show_settings_notice("Папки с чатами", "В аккаунте нет пользовательских папок.")
                return
            actions = []
            for folder in filters:
                title = getattr(folder, "title", None) or f"Папка {folder.id}"
                actions.append(ft.TextButton(title, on_click=lambda ev, f=folder: (close_folder_overlay(), asyncio.create_task(show_folder(f)))))
            folder_overlay = ft.Container(expand=True, alignment=ft.alignment.center, bgcolor="#99000000", content=ft.Container(width=320, padding=18, border_radius=18, bgcolor=BG_SURFACE, content=ft.Column(tight=True, spacing=8, controls=[txt("Папки с чатами", size=17, weight=ft.FontWeight.BOLD), *actions, ft.TextButton("Закрыть", on_click=lambda ev: close_folder_overlay())])))
            def close_folder_overlay():
                if folder_overlay in page.overlay: page.overlay.remove(folder_overlay)
                upd()
            async def show_folder(folder):
                try:
                    from telethon.tl.functions.messages import GetDialogsRequest
                    from telethon.tl.types import InputPeerEmpty
                    from telethon.utils import get_peer_id
                    result = await state["tg"](GetDialogsRequest(offset_date=None, offset_id=0, offset_peer=InputPeerEmpty(), limit=100, hash=0, folder_id=getattr(folder, "folder_id", folder.id)))
                    entities = {get_peer_id(x): x for x in (getattr(result, "users", []) or []) + (getattr(result, "chats", []) or [])}
                    folder_rows = []
                    for item in getattr(result, "dialogs", []) or []:
                        entity = entities.get(get_peer_id(item.peer))
                        if entity is None: continue
                        title = getattr(entity, "title", None) or " ".join(filter(None, [getattr(entity, "first_name", ""), getattr(entity, "last_name", "")])) or "Чат"
                        wrapper = type("FolderDialog", (), {})()
                        wrapper.id, wrapper.entity, wrapper.name = get_peer_id(item.peer), entity, title
                        wrapper.draft, wrapper.dialog, wrapper.message = None, item, None
                        wrapper.unread_count = getattr(item, "unread_count", 0)
                        folder_rows.append(ft.Container(padding=pad(10, 8, 10, 8), on_click=lambda ev, d=wrapper: (close_folder_overlay(), asyncio.create_task(open_chat(d))), content=ft.Row(spacing=10, controls=[make_avatar(wrapper.id, title, 38), txt(title, size=14, weight=ft.FontWeight.BOLD)])))
                    folder_overlay.content = ft.Container(width=340, height=500, padding=18, border_radius=18, bgcolor=BG_SURFACE, content=ft.Column(scroll=ft.ScrollMode.AUTO, spacing=6, controls=[txt(getattr(folder, "title", "Папка"), size=17, weight=ft.FontWeight.BOLD), *folder_rows, ft.TextButton("Назад к папкам", on_click=lambda ev: open_chat_folders())]))
                    upd()
                except Exception as ex:
                    show_settings_notice("Папки с чатами", str(ex))
            page.overlay.append(folder_overlay)
            upd()
        except Exception as ex:
            show_settings_notice("Папки с чатами", f"Не удалось загрузить папки: {ex}")

    def settings_action(title, message):
        return lambda e: show_settings_notice(title, message)

    def build_settings_screen():
        me = state.get("me")
        mname = " ".join(filter(None, [getattr(me, "first_name", ""), getattr(me, "last_name", "")])) if me else "Профиль"
        phone = f"+{getattr(me, 'phone', '')}" if me and getattr(me, "phone", None) else ""
        uname = f"@{getattr(me, 'username', '')}" if me and getattr(me, "username", None) else ""
        msub = "  ·  ".join(filter(None, [phone, uname]))

        def section(title):
            return ft.Container(padding=pad(16, 18, 16, 7), content=txt(title.upper(), size=12, color=TEXT_SUB))

        me_header = ft.Container(padding=pad(16, 10, 16, 18), content=ft.Column(spacing=10, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                glass_pill(txt("⌗", size=20), padding=pad(12, 6, 12, 6), on_click=lambda e: toast("QR-профиль", ACCENT_SOFT), radius=22),
                txt("Настройки", size=17, weight=ft.FontWeight.BOLD),
                ft.Row(spacing=7, controls=[
                    glass_pill(txt("⌕", size=20), padding=pad(12, 6, 12, 6), on_click=lambda e: toast("Поиск настроек", ACCENT_SOFT), radius=22),
                    glass_pill(txt("Изм.", size=13), padding=pad(12, 8, 12, 8), on_click=lambda e: toast("Редактирование профиля", ACCENT_SOFT), radius=22),
                ]),
            ]),
            ft.Container(width=84, height=84, border_radius=42, clip_behavior=ft.ClipBehavior.ANTI_ALIAS, alignment=ft.alignment.center, content=make_avatar(getattr(me, "id", 0), mname, 84), on_click=lambda e: asyncio.create_task(open_profile(ent_override=me, return_screen="settings")) if me else toast("Профиль ещё загружается")), 
            txt(mname, size=20, weight=ft.FontWeight.BOLD),
            txt(msub or "Telegram", size=13, color=TEXT_SUB),
        ]))

        pink = "#FF2D55"

        async def _load_my_profile():
            try:
                from telethon.tl.functions.users import GetFullUserRequest
                if not me or not state.get("tg"):
                    return ["Аккаунт ещё загружается."]
                full = await state["tg"](GetFullUserRequest(me))
                details = getattr(full, "full_user", None)
                emoji_status = getattr(details, "emoji_status", None)
                return [f"Имя: {mname}", f"Телефон: {phone or 'не указан'}", f"Username: {uname or 'не указан'}", f"О себе: {getattr(details, 'about', '') or 'не указано'}", f"Emoji status: {emoji_status or 'не установлен'}"]
            except Exception as ex:
                return [f"Профиль Telegram временно недоступен: {ex}"]

        open_my_profile = lambda e: asyncio.create_task(open_profile(ent_override=me, return_screen="settings")) if me else toast("Аккаунт ещё загружается", "#fbbf24")
        profile_actions = ios_settings_group([
            ios_settings_row("Сменить эмодзи-статус", ft.Icons.EMOJI_EMOTIONS, pink, on_click=lambda e: open_settings_subscreen("Сменить эмодзи-статус", ft.Icons.EMOJI_EMOTIONS, _load_my_profile)),
            ios_settings_row("Изменить цвет профиля", ft.Icons.PALETTE, "#FF375F", on_click=lambda e: open_settings_subscreen("Изменить цвет профиля", ft.Icons.PALETTE, _load_my_profile)),
            ios_settings_row("Изменить фотографию", ft.Icons.CAMERA_ALT, "#FF453A", on_click=lambda e: open_settings_subscreen("Изменить фотографию", ft.Icons.CAMERA_ALT, _load_my_profile)),
        ])
        own_profile = ios_settings_group([ios_settings_row("Мой профиль", ft.Icons.PERSON, "#007AFF", on_click=lambda e: asyncio.create_task(open_profile(ent_override=me, return_screen="settings")) if me else toast("Профиль ещё загружается"))])
        def _close_ota_dialog(dialog):
            try:
                if callable(getattr(page, "close", None)):
                    page.close(dialog)
                else:
                    dialog.open = False
                    upd()
            except Exception:
                dialog.open = False
                upd()

        async def _install_ota_update(update, dialog):
            try:
                from ota_updater import download_update, install_staged_update
                dialog.content = txt("Загружаю и устанавливаю обновление…", size=14, color=TEXT_SUB)
                dialog.actions = []
                upd()
                downloaded = await download_update(update)
                if not downloaded.get("ok"):
                    dialog.content = txt(downloaded.get("error", "Не удалось загрузить обновление"), size=14, color="#FF453A")
                    dialog.actions = [ft.TextButton("Закрыть", on_click=lambda ev: _close_ota_dialog(dialog))]
                    upd()
                    return
                installed = install_staged_update()
                if not installed.get("ok"):
                    dialog.content = txt(installed.get("error", "Не удалось установить обновление"), size=14, color="#FF453A")
                    dialog.actions = [ft.TextButton("Закрыть", on_click=lambda ev: _close_ota_dialog(dialog))]
                    upd()
                    return
                dialog.content = txt("Обновление установлено. Перезапустите приложение.", size=14, color="#34C759")
                dialog.actions = [ft.TextButton("Готово", on_click=lambda ev: _close_ota_dialog(dialog))]
                upd()
            except Exception as ex:
                dialog.content = txt(f"Установка OTA: {ex}", size=14, color="#FF453A")
                dialog.actions = [ft.TextButton("Закрыть", on_click=lambda ev: _close_ota_dialog(dialog))]
                upd()

        async def _check_ota_updates(dialog):
            try:
                from ota_updater import check_for_updates
                update = await check_for_updates()
                if not update.get("ok"):
                    dialog.content = txt(update.get("error", "Не удалось проверить обновления"), size=14, color="#FF453A")
                    dialog.actions = [ft.TextButton("Закрыть", on_click=lambda ev: _close_ota_dialog(dialog))]
                elif update.get("has_update"):
                    remote = update.get("remote_version", "новая версия")
                    dialog.title = txt(f"Доступна версия {remote}", size=17, weight=ft.FontWeight.BOLD)
                    dialog.content = txt(update.get("notes", "Обновление TelePulse"), size=13, color=TEXT_SUB)
                    dialog.actions = [
                        ft.TextButton("Позже", on_click=lambda ev: _close_ota_dialog(dialog)),
                        ft.TextButton("Загрузить и установить", on_click=lambda ev: asyncio.create_task(_install_ota_update(update, dialog))),
                    ]
                else:
                    dialog.content = txt("Установлена последняя версия", size=14, color="#34C759")
                    dialog.actions = [ft.TextButton("Готово", on_click=lambda ev: _close_ota_dialog(dialog))]
                upd()
            except Exception as ex:
                dialog.content = txt(f"Ошибка проверки OTA: {ex}", size=14, color="#FF453A")
                dialog.actions = [ft.TextButton("Закрыть", on_click=lambda ev: _close_ota_dialog(dialog))]
                upd()

        def _start_ota_check(e=None):
            dialog = ft.AlertDialog(
                modal=True,
                title=txt("Обновления TelePulse", size=17, weight=ft.FontWeight.BOLD),
                content=ft.Row(spacing=10, controls=[ft.ProgressRing(width=18, height=18), txt("Проверяю обновления...", size=14)]),
                actions=[],
            )
            try:
                if callable(getattr(page, "open", None)):
                    page.open(dialog)
                else:
                    page.dialog = dialog
                    dialog.open = True
                    upd()
            except Exception:
                page.dialog = dialog
                dialog.open = True
                upd()
            try:
                page.run_task(_check_ota_updates, dialog)
            except Exception:
                asyncio.create_task(_check_ota_updates(dialog))

        custom = ios_settings_group([
            ios_settings_row("TelePulse AI и Стили", ft.Icons.AUTO_AWESOME, "#AF52DE", on_click=lambda e: open_screen("ai")),
            ios_settings_row("Настройки TelePulse", ft.Icons.SETTINGS, "#FF9500", on_click=lambda e: open_screen("tp_settings")),
            ios_settings_row("Проверить обновления (OTA)", ft.Icons.SYSTEM_UPDATE, "#34C759", on_click=_start_ota_check),
        ])
        def show_account_data(title, rows):
            message = "\\n".join(f"{label}: {value}" for label, value in rows if value not in (None, "")) or "Нет доступных данных."
            show_settings_notice(title, message)

        def open_settings_subscreen(title, icon=ft.Icons.SETTINGS, loader=None):
            state["settings_detail_title"] = title
            state["settings_detail_kind"] = "info"
            body = ft.Column(expand=True, spacing=10, controls=[txt("Загрузка данных…" if loader else "Настройки этого раздела доступны в Telegram.", size=13, color=TEXT_SUB)])
            back = glass_pill(ft.Row(spacing=5, controls=[ft.Icon(ft.Icons.ARROW_BACK, size=17), txt("Назад", size=14)]), padding=pad(10, 6, 12, 6), on_click=lambda e: open_screen("settings"), radius=22)
            view = ft.Column(expand=True, spacing=0, controls=[ft.Container(padding=pad(14, get_top_inset(page), 14, 12), content=ft.Row(spacing=12, controls=[back, ft.Icon(icon, size=20, color=ACCENT_SOFT), txt(title, size=17, weight=ft.FontWeight.BOLD)])), ft.Container(expand=True, padding=pad(16, 8, 16, 100), content=body)])
            root_slot.content = ft.Stack(expand=True, controls=[ft.Container(expand=True, content=view)])
            upd()
            if loader:
                async def load_data():
                    try:
                        rows = await loader()
                        body.controls = [ft.Container(padding=10, border_radius=12, bgcolor=BG_SURFACE, content=ft.Text(str(row), size=13, color=TEXT_MAIN, selectable=True)) for row in (rows or ["Нет доступных данных."])]
                    except Exception as ex:
                        body.controls = [txt(f"Не удалось загрузить данные: {ex}", size=13, color=TEXT_SUB)]
                    upd()
                asyncio.create_task(load_data())

        async def _load_sessions():
            from telethon.tl.functions.account import GetAuthorizationsRequest
            result = await state["tg"](GetAuthorizationsRequest())
            auths = getattr(result, "authorizations", []) or []
            return [f"{getattr(a, 'device_model', 'Устройство')} · {getattr(a, 'platform', '')} · {getattr(a, 'app_name', '')}\n{getattr(a, 'ip', '')} · {getattr(a, 'country', '')} · {'Текущая сессия' if getattr(a, 'current', False) else getattr(a, 'date_active', '')}" for a in auths]

        def show_sessions(e=None):
            open_settings_subscreen("Устройства", ft.Icons.DEVICES, _load_sessions)

        async def _load_notify_settings():
            from telethon.tl.functions.account import GetNotifySettingsRequest
            from telethon.tl.types import InputNotifyUsers
            result = await state["tg"](GetNotifySettingsRequest(InputNotifyUsers()))
            return [f"Настройки уведомлений Telegram для пользователей: {result}"]

        def show_notifications(e=None):
            open_settings_subscreen("Уведомления и звуки", ft.Icons.NOTIFICATIONS, _load_notify_settings)

        def show_folders(e=None):
            async def _load_folders():
                from telethon.tl.functions.messages import GetDialogFiltersRequest
                result = await state["tg"](GetDialogFiltersRequest())
                return [getattr(f, "title", f"Папка {getattr(f, 'id', '')}") for f in (getattr(result, "filters", None) or result or []) if getattr(f, "id", 0) > 0]
            open_settings_subscreen("Папки с чатами", ft.Icons.FOLDER, _load_folders)

        def show_privacy(e=None):
            open_settings_subscreen("Конфиденциальность", ft.Icons.LOCK)

        def show_data_storage(e=None):
            open_settings_subscreen("Данные и память", ft.Icons.DATA_USAGE)

        def show_setting_info(title, icon):
            return lambda e: open_settings_subscreen(title, icon)

        def show_recent_calls(e=None):
            open_screen("calls")

        def build_calls_screen():
            call_rows = []
            for dialog in state.get("dialogs_main", []):
                message = getattr(dialog, "message", None)
                action = getattr(message, "action", None)
                if action and "PhoneCall" in type(action).__name__:
                    name = dialog.name or "Звонок"
                    call_rows.append(ft.Container(padding=pad(14, 10, 14, 10), on_click=lambda ev, d=dialog: asyncio.create_task(open_chat(d)), content=ft.Row(spacing=10, controls=[make_avatar(dialog.id, name, 40), ft.Column(expand=True, spacing=2, controls=[txt(name, size=14, weight=ft.FontWeight.BOLD), txt(str(getattr(message, "date", "")), size=11, color=TEXT_SUB)]), txt("☎", size=18, color="#34C759")])))
            if not call_rows:
                call_rows.append(ft.Container(expand=True, alignment=ft.alignment.center, padding=20, content=txt("В загруженных диалогах нет записей о звонках.", size=13, color=TEXT_SUB, lines=3)))
            return ft.Column(expand=True, controls=[ft.Container(padding=pad(16, 48, 16, 12), content=txt("Недавние звонки", size=20, weight=ft.FontWeight.BOLD)), ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, controls=call_rows)])

        telegram_rows = [
            ("Избранное", ft.Icons.STAR, "#007AFF", show_setting_info("Избранное", ft.Icons.STAR)),
            ("Недавние звонки", ft.Icons.PHONE, "#34C759", show_setting_info("Недавние звонки", ft.Icons.PHONE)),
            ("Контакты", ft.Icons.PERSON, "#007AFF", show_setting_info("Контакты", ft.Icons.PERSON)),
            ("Устройства", ft.Icons.DEVICES, "#8E8E93", show_sessions),
            ("Папки с чатами", ft.Icons.FOLDER, "#007AFF", show_folders),
            ("Уведомления и звуки", ft.Icons.NOTIFICATIONS, "#FF3B30", show_notifications),
            ("Конфиденциальность", ft.Icons.LOCK, "#34C759", show_privacy),
            ("Данные и память", ft.Icons.DATA_USAGE, "#007AFF", show_data_storage),
        ]
        rows = [ios_settings_row(title, icon, color, on_click=handler) for title, icon, color, handler in telegram_rows]
        return ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=0, controls=[
            ft.Container(height=54), me_header,
            ft.Container(padding=pad(16, 0, 16, 0), content=profile_actions),
            ft.Container(padding=pad(16, 12, 16, 0), content=own_profile),
            section("TelePulse"), ft.Container(padding=pad(16, 0, 16, 0), content=custom),
            section("Telegram"), ft.Container(padding=pad(16, 0, 16, 24), content=ios_settings_group(rows)),
        ])

    def build_telepulse_settings_screen():
        arch_b = dir_size(MEDIA_DIR) + (os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else 0)
        cache_b = dir_size(CACHE_DIR) + dir_size(AVATAR_DIR) + dir_size(STICKER_DIR) + dir_size(WALLPAPER_DIR)
        d_lbl = txt(f"Очищать архив старше: {state['arch_days']} дн." if state["arch_days"] else "Очищать старше: Никогда", size=12)
        m_lbl = txt(f"Лимит папки архива: {state['arch_mb']} МБ", size=12)
        gem_f = ft.TextField(label="Gemini API Key (можно несколько через запятую)", value=str(cfg.get("gemini_key", "")), password=True, can_reveal_password=True, text_size=13, bgcolor=BG_APP, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=10)
        ds_cfg = load_deepseek_config()
        ds_url = ft.TextField(label="API Base URL", value=ds_cfg.get("base_url", "https://api.voidluv.com/v1"), text_size=13, bgcolor=BG_APP, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=10)
        ds_key = ft.TextField(label="Voidluv API-ключ", value=ds_cfg.get("api_key", ""), password=True, can_reveal_password=True, text_size=13, bgcolor=BG_APP, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=10)
        ds_model = ft.TextField(label="Модель Voidluv", value=ds_cfg.get("model", "deepseek-v4.1-flash"), text_size=13, bgcolor=BG_APP, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=10)
        tr_model = ft.TextField(label="Модель расшифровки ГС/кружков", value=ds_cfg.get("transcribe_model", "gemini-2.5-flash"), text_size=13, bgcolor=BG_APP, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=10)
        bal_url = ft.TextField(label="Ссылка на баланс (необязательно)", value=ds_cfg.get("balance_url", ""), text_size=13, bgcolor=BG_APP, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=10)
        ds_status = txt("", size=12, color=TEXT_SUB)
        ds_balance = txt(f"Токены: {int(ds_cfg.get('tokens_spent') or 0):,} из {int(ds_cfg.get('token_budget') or 2000000):,}".replace(",", " "), size=12, color="#7BC862")
        read_receipts = ft.Switch(label="Отчёт о прочтении", value=bool(ds_cfg.get("read_receipts", True)))
        ds_models = ft.Dropdown(label="Доступные модели", value=ds_cfg.get("model", "deepseek-v4.1-flash"), options=[ft.dropdown.Option(x) for x in ["deepseek-v4.1-flash", "deepseek-v4-pro", "deepseek-v4-flash"]], text_size=13, **{_DROPDOWN_CHANGE_EVENT: lambda e: setattr(ds_model, "value", ds_models.value)})
        ds_model.value = ds_models.value

        def reset_ds_counter():
            current = load_deepseek_config()
            current["tokens_spent"] = 0
            current["last_request_tokens"] = 0
            save_deepseek_config(current)
            ds_balance.value = "Счётчик расхода сброшен"
            upd()

        def save_ds(e=None):
            current = load_deepseek_config()
            current.update({"base_url": (ds_url.value or "https://api.voidluv.com/v1").strip(), "api_key": (ds_key.value or "").strip(), "model": (ds_model.value or ds_models.value or "deepseek-v4.1-flash").strip(), "transcribe_model": (tr_model.value or "gemini-2.5-flash").strip(), "balance_url": (bal_url.value or "").strip(), "read_receipts": bool(read_receipts.value), "enabled": True})
            save_deepseek_config(current)
            ds_status.value = "Настройки API сохранены"
            upd()

        async def refresh_models(e=None):
            save_ds()
            result = await fetch_available_models(load_deepseek_config())
            if result.get("ok"):
                opts = [ft.dropdown.Option(m["id"], f"{m['id']} · {m['hint']}") for m in result.get("models", [])]
                if opts:
                    ds_models.options = opts
                    ds_models.value = opts[0].key
                    ds_model.value = ds_models.value
                ds_status.value = f"Загружено моделей: {len(opts)}"
            else:
                ds_status.value = f"Ошибка загрузки моделей: {result.get('error', 'неизвестная ошибка')}"
            upd()

        async def refresh_balance(e=None):
            save_ds()
            result = await fetch_remote_balance_async(load_deepseek_config())
            ds_status.value = f"Баланс обновлён: {result.get('text')}" if result.get("ok") else f"Баланс: {result.get('error', 'не настроен')}"
            ds_balance.value = f"Токенов потрачено: {int(load_deepseek_config().get('tokens_spent') or 0):,}".replace(",", " ")
            upd()

        async def test_ds(e=None):
            save_ds()
            result = await ask_deepseek("Ответь одним словом: ОК", max_tokens=16)
            if result.get("ok"):
                ds_status.value = f"API работает · ответ: {result.get('text', '').strip()}"
                ds_balance.value = f"Списано токенов: {result.get('spent_now', '?')}"
            else:
                ds_status.value = f"Ошибка API: {result.get('error', 'неизвестная ошибка')}"
            upd()

        async def do_clean(e):
            r1, f1 = await asyncio.to_thread(prune_dir, MEDIA_DIR, state["arch_days"], state["arch_mb"])
            r2, f2 = await asyncio.to_thread(prune_dir, CACHE_DIR, 7, 250)
            toast(f"🧹 Удалено {r1 + r2} файлов ({fmt_size(f1 + f2)})", "#4ade80")
            open_screen("tp_settings")

        return ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=8, controls=[
            ft.Container(height=54),
            ft.Container(padding=pad(16, 6, 16, 8), content=ft.Row(spacing=8, controls=[glass_pill(txt("‹ Назад", size=15, color="#0A84FF"), padding=pad(10, 5, 10, 5), on_click=lambda e: open_screen("settings"), radius=20), txt("Настройки TelePulse", size=17, weight=ft.FontWeight.BOLD)])),
            ft.Container(padding=pad(16, 10, 16, 6), content=txt("API И ИИ", size=12, color=TEXT_SUB)),
            ft.Container(padding=pad(16, 0, 16, 0), content=ios_settings_group([
                ios_settings_row("Gemini API Key", ft.Icons.AUTO_AWESOME, "#AF52DE"),
            ])), 
            ft.Container(padding=pad(16, 8, 16, 0), content=ft.Column(spacing=9, controls=[gem_f, ft.Container(padding=pad(12, 9, 12, 9), border_radius=10, bgcolor="#0A84FF", alignment=ft.alignment.center, on_click=lambda e: (cfg.__setitem__("gemini_key", (gem_f.value or "").strip()), save_cfg(cfg), toast("Ключ Gemini сохранён", "#34C759")), content=txt("Сохранить Gemini", size=13, weight=ft.FontWeight.BOLD))])),
            ft.Container(padding=pad(16, 10, 16, 0), content=ft.Column(spacing=9, controls=[ds_url, ds_key, ds_models, ds_model, tr_model, bal_url,
                ft.Row(spacing=8, controls=[ft.OutlinedButton("Модели", on_click=lambda e: asyncio.create_task(refresh_models(e)), expand=True), ft.OutlinedButton("Баланс", on_click=lambda e: asyncio.create_task(refresh_balance(e)), expand=True), ft.OutlinedButton("Тест", on_click=lambda e: asyncio.create_task(test_ds(e)), expand=True)]),
                ft.Row(spacing=8, controls=[ft.Container(expand=True, padding=pad(10, 8, 10, 8), border_radius=10, bgcolor="#0A84FF", alignment=ft.alignment.center, on_click=save_ds, content=txt("Сохранить API", size=13, weight=ft.FontWeight.BOLD)), ft.Container(padding=pad(12, 8, 12, 8), border_radius=10, bgcolor=BG_SURFACE, on_click=lambda e: reset_ds_counter(), content=txt("Сбросить", size=12))]), read_receipts, ds_balance, ds_status])), 
            ft.Container(padding=pad(16, 18, 16, 6), content=txt("ПАМЯТЬ, ТРАФИК И АРХИВ", size=12, color=TEXT_SUB)),
            ft.Container(padding=pad(16, 0, 16, 0), content=ft.Column(spacing=5, controls=[ios_settings_group([
                ios_settings_row("Входящий / исходящий трафик", ft.Icons.SWAP_VERT, "#34C759", value=f"↓ {fmt_size(state['rx'])}  ↑ {fmt_size(state['tx'])}"),
                ios_settings_row("Размер архива", ft.Icons.ARCHIVE, "#FF9500", value=fmt_size(arch_b), on_click=lambda e: (state.__setitem__("archive_return_screen", "tp_settings"), open_screen("msg_archive"))),
                ios_settings_row("Размер кэша", ft.Icons.CACHED, "#007AFF", value=fmt_size(cache_b)),
            ]), ft.Container(padding=pad(10, 8, 10, 8), border_radius=12, bgcolor=BG_SURFACE, alignment=ft.alignment.center, on_click=lambda e: (state.__setitem__("archive_return_screen", "tp_settings"), open_screen("msg_archive")), content=txt("Открыть архив удалённых и изменённых", size=12, color=ACCENT_SOFT, weight=ft.FontWeight.BOLD)), ft.Container(padding=12, border_radius=14, bgcolor="#1C1C1E", content=ft.Column(spacing=6, controls=[
                ft.Container(padding=pad(10, 7, 10, 7), border_radius=10, bgcolor="#1b3326" if state["auto_save"] else BG_INPUT, on_click=lambda e: (state.__setitem__("auto_save", not state["auto_save"]), persist(), open_screen("tp_settings")), content=txt(f"Сохранять все медиа: {'ВКЛ' if state['auto_save'] else 'ВЫКЛ'}", size=12, weight=ft.FontWeight.BOLD)),
                d_lbl, ft.Slider(min=0, max=60, divisions=12, value=state["arch_days"], active_color=ACCENT, on_change=lambda e: (state.__setitem__("arch_days", int(round(e.control.value))), setattr(d_lbl, "value", f"Очищать архив старше: {state['arch_days']} дн." if state["arch_days"] else "Очищать старше: Никогда"), persist(), upd())), 
                m_lbl, ft.Slider(min=100, max=3000, divisions=29, value=state["arch_mb"], active_color=ACCENT, on_change=lambda e: (state.__setitem__("arch_mb", int(round(e.control.value / 100) * 100)), setattr(m_lbl, "value", f"Лимит папки архива: {state['arch_mb']} МБ"), persist(), upd())),
                ft.Row(spacing=8, controls=[ft.OutlinedButton("Очистить сейчас", on_click=do_clean, expand=True), ft.OutlinedButton("Сбросить трафик", on_click=lambda e: (state.__setitem__("rx", 0), state.__setitem__("tx", 0), persist(), open_screen("tp_settings")), expand=True)]),
            ]))])),
            ft.Container(padding=pad(16, 18, 16, 6), content=txt("ОБОИ ЧАТА", size=12, color=TEXT_SUB)),
            ft.Container(padding=pad(16, 0, 16, 20), content=ft.Container(padding=12, border_radius=14, bgcolor=BG_SURFACE, content=ft.Column(spacing=8, controls=[
                ft.Row(spacing=6, controls=[ft.OutlinedButton("Из Telegram", on_click=load_cloud_wps, expand=True), ft.OutlinedButton("Выбрать фото", on_click=lambda e: asyncio.create_task(trigger_file_pick("wallpaper")), expand=True), ft.OutlinedButton("Убрать", on_click=lambda e: (state.__setitem__("wp_path", ""), persist(), apply_wp(""), toast("Обои убраны")))]), wp_picker_col,
            ]))),
        ])

    def build_dialogs_feed(screen, title):
        rows = []
        channels = []
        for dialog in state["dialogs_main"]:
            entity = getattr(dialog, "entity", None)
            is_channel = bool(getattr(entity, "broadcast", False))
            is_contact = bool(getattr(dialog, "is_user", hasattr(entity, "first_name"))) and not bool(getattr(entity, "bot", False))
            if screen == "news" and is_channel:
                message = getattr(dialog, "message", None)
                if state.get("news_filter") == "Для Вас" and message is None:
                    continue
                channels.append(dialog)
                name = dialog.name or "Без названия"
                body = (getattr(message, "message", None) or ("Медиа" if getattr(message, "media", None) else "Нет публикаций"))
                body = body.replace("\\n", " ").strip()
                preview = render_tg_markdown(body[:220])
                stamp = ""
                if getattr(message, "date", None):
                    dt = message.date.astimezone()
                    stamp = dt.strftime("%H:%M" if dt.date() == datetime.now().date() else "%d.%m")
                thumb_path = os.path.join(CACHE_DIR, f"m_{dialog.id}_{getattr(message, 'id', 0)}.jpg") if message else ""
                if message and (getattr(message, "video", None) or getattr(message, "document", None)):
                    thumb_path = os.path.join(CACHE_DIR, f"t_{dialog.id}_{message.id}.jpg")
                thumb = None
                if message and getattr(message, "media", None):
                    if thumb_path and not (os.path.exists(thumb_path) and os.path.getsize(thumb_path)):
                        async def _fetch_news_thumb(msg=message, dest=thumb_path, slot_id=dialog.id):
                            try:
                                if getattr(msg, "photo", None): await state["tg"].download_media(msg, file=dest)
                                else: await state["tg"].download_media(msg, file=dest, thumb=-1)
                                if os.path.exists(dest) and os.path.getsize(dest) and state.get("screen") == "news": open_screen("news")
                            except Exception:
                                pass
                        asyncio.create_task(_fetch_news_thumb())
                    thumb = img(thumb_path, w=68, h=68, r=10, cover=True) if thumb_path and os.path.exists(thumb_path) and os.path.getsize(thumb_path) else ft.Container(width=68, height=68, border_radius=10, bgcolor=BG_INPUT, alignment=ft.alignment.center, content=txt("▶" if getattr(message, "video", None) else "🖼", size=20))
                content_row = ft.Row(spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                    make_avatar(dialog.id, name, 42),
                    ft.Column(expand=True, spacing=3, controls=[
                        ft.Row(spacing=6, controls=[txt(name, size=14, weight=ft.FontWeight.BOLD, lines=1), txt(stamp, size=11, color=TEXT_SUB)]),
                        ft.Container(height=42, clip_behavior=ft.ClipBehavior.HARD_EDGE, content=preview),
                    ]),
                    *([thumb] if thumb is not None else []),
                ])
                rows.append(ft.Container(padding=pad(14, 10, 14, 10), border=ft.border.only(bottom=ft.BorderSide(0.5, BORDER_DIM)), on_click=lambda e, dlg=dialog: asyncio.create_task(open_chat(dlg)), content=content_row))
            elif screen == "contacts" and is_contact:
                name = dialog.name or "Без названия"
                preview = (getattr(getattr(dialog, "message", None), "message", None) or " ").replace("\\n", " ")[:44]
                rows.append(tg_chat_tile(make_avatar(dialog.id, name, 50), name, preview, "", unread=getattr(dialog, "unread_count", 0), on_click=lambda e, dlg=dialog: asyncio.create_task(open_chat(dlg))))
        if not rows:
            rows.append(ft.Container(padding=pad(20, 24, 20, 24), alignment=ft.alignment.center, content=txt("Нет данных. Обновите диалоги Telegram.", size=13, color=TEXT_SUB)))
        if screen == "news":
            active = state.get("news_filter", "Для Вас")
            switch = glass_pill(ft.Row(spacing=0, controls=[
                ft.Container(padding=pad(12, 7, 12, 7), border_radius=18, bgcolor="#35FFFFFF" if active == label else "#00000000", on_click=lambda e, v=label: (state.__setitem__("news_filter", v), open_screen("news")), content=txt(label, size=12, weight=ft.FontWeight.BOLD))
                for label in ("Для Вас", "Добавлены")
            ]), padding=pad(3, 3, 3, 3), radius=22)
            header = ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                glass_pill(txt("⚙", size=18), padding=pad(11, 6, 11, 6), on_click=lambda e: open_screen("settings"), radius=22),
                switch,
                glass_pill(txt("⛶" if not state.get("news_expanded") else "↙", size=18), padding=pad(11, 6, 11, 6), on_click=lambda e: (state.__setitem__("news_expanded", not state.get("news_expanded")), open_screen("news")), radius=22),
            ])
            return ft.Column(expand=True, spacing=8, controls=[
                ft.Container(padding=pad(16, 48, 16, 4), content=header),
                ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, controls=rows),
            ])
        return ft.Column(expand=True, spacing=0, controls=[
            ft.Container(padding=pad(16, 48, 16, 12), content=txt(title, size=20, weight=ft.FontWeight.BOLD)),
            ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, controls=rows),
        ])

    # --- Нижняя плавающая панель навигации (iOS Liquid Glass) ---
    nav_tab_slots = {}

    def build_bottom_nav():
        unread_total = sum(int(getattr(d, "unread_count", 0) or 0) for d in state["dialogs_main"] if d.id not in state.get("archived_ids", set()))
        me = state.get("me")
        me_name = " ".join(filter(None, [getattr(me, "first_name", ""), getattr(me, "last_name", "")])) or "Я"
        mini_avatar = make_avatar(getattr(me, "id", 0), me_name, 26)
        if me and getattr(me, "photo", None) and state.get("tg"):
            avatar_path = av_path(getattr(me, "id", 0))
            if not os.path.exists(avatar_path) or os.path.getsize(avatar_path) == 0:
                async def fetch_my_avatar():
                    try:
                        await state["tg"].download_profile_photo(me, file=avatar_path, download_big=False)
                        if state.get("screen") in ("settings", "tp_settings", "profile"):
                            open_screen(state.get("screen", "settings"))
                    except Exception:
                        pass
                asyncio.create_task(fetch_my_avatar())
        current = state["screen"]
        active_tab = current if current in ("calls", "news", "chats") else ("settings" if current in ("settings", "tp_settings", "profile") else "chats")

        nav_tab_slots.clear()

        def item(sc, ic, lbl, badge=0, avatar=None):
            act = active_tab == sc
            col = "#FF4D8D" if act else "#E5E5EA"
            icon = avatar if avatar is not None else ft.Icon(ic, size=21, color=col)
            if avatar is not None:
                icon.width = 22
                icon.height = 22
            label = txt(lbl, size=10, color=col, weight=ft.FontWeight.BOLD if act else None)
            icon_slot = ft.Stack(width=26, height=24, controls=[
                ft.Container(width=26, height=24, alignment=ft.alignment.center, content=icon),
                ft.Container(visible=bool(badge), right=-7, top=-3, width=17, height=17, alignment=ft.alignment.center, border_radius=9, bgcolor="#FF3B3B", content=txt(str(badge) if badge < 100 else "99+", size=8, color="#ffffff", weight=ft.FontWeight.BOLD)),
            ])
            slot = ft.Container(
                padding=pad(9, 4, 9, 4), border_radius=28,
                bgcolor="#B80A0A0C" if act else "#00000000",
                on_click=lambda e: open_screen(sc),
                content=ft.Column(tight=True, spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[icon_slot, label]),
            )
            nav_tab_slots[sc] = (slot, label, icon if avatar is None else None)
            return slot

        return ft.Container(
            content=glass_pill(ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_AROUND,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=0,
                controls=[
                    item("calls", ft.Icons.PHONE, "Звонки"),
                    item("news", ft.Icons.NEWSPAPER, "Новости"),
                    item("chats", ft.Icons.CHAT_BUBBLE, "Чаты", badge=unread_total),
                    item("settings", ft.Icons.SETTINGS, "Настройки", avatar=ft.Container(width=22, height=22, border_radius=11, clip_behavior=ft.ClipBehavior.ANTI_ALIAS, content=mini_avatar)),
                ],
            ), padding=pad(8, 4, 8, 4), radius=32, height=60),
        )

    # --- Постоянные макеты экранов ---
    chats_screen_view = ft.Stack(expand=True, controls=[
        ft.Container(expand=True, content=chats_col),
        ft.Container(left=0, right=0, top=0, bgcolor=None, content=ft.Stack(controls=[
            ft.Container(padding=pad(16, get_top_inset(page), 16, 2), content=ft.Row(alignment=ft.MainAxisAlignment.CENTER, controls=[
                ft.Row(spacing=6, vertical_alignment=ft.CrossAxisAlignment.END, controls=[txt("Чаты", size=17, weight=ft.FontWeight.BOLD), txt("1.2.32", size=10, color="#6E6E73")]),
            ])),
            ft.Container(padding=pad(16, get_top_inset(page), 16, 2), content=ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, controls=[
                glass_pill(txt("Изм.", size=13, color=TEXT_MAIN), padding=pad(14, 8, 14, 8), on_click=lambda e: asyncio.create_task(load_dialogs()), radius=22),
                ft.Row(spacing=8, controls=[
                    ft.Container(width=36, height=36, border_radius=18, bgcolor=ACCENT_SOFT, alignment=ft.alignment.center, on_click=lambda e: search_field.focus(), content=ft.Icon(ft.Icons.SEARCH, size=18, color="#ffffff")),
                    ft.Container(width=36, height=36, border_radius=18, bgcolor=ACCENT_SOFT, alignment=ft.alignment.center, on_click=lambda e: open_screen("ai"), content=txt("＋", size=20, color="#ffffff")),
                ]),
            ])),
        ])),
    ])

    jump_badge = ft.Container(
        right=0, top=0, width=16, height=16, visible=False,
        border_radius=8, bgcolor="#FF3B3B", alignment=ft.alignment.center,
        content=txt("0", size=8, color="#ffffff", weight=ft.FontWeight.BOLD),
    )

    def _set_jump_badge(count):
        jump_badge.visible = count > 0
        if count > 0:
            jump_badge.content.value = str(count) if count < 100 else "99+"

    jump_to_bottom_btn = ft.Container(
        right=14, bottom=82, width=42, height=42, visible=False,
        border_radius=21, bgcolor="#B8202024", alignment=ft.alignment.center,
        on_click=lambda e: asyncio.create_task(scroll_bottom()),
        content=ft.Stack(width=42, height=42, alignment=ft.alignment.center, controls=[
            ft.Icon(ft.Icons.KEYBOARD_ARROW_DOWN, size=24, color=TEXT_MAIN),
            jump_badge,
        ]),
    )

    chat_screen_view = ft.GestureDetector(on_horizontal_drag_end=lambda e: open_screen("chats") if (getattr(e, "primary_velocity", 0) or 0) > 250 else None, content=ft.Column(expand=True, spacing=0, controls=[
        ft.Container(expand=True, bgcolor=BG_OLED, content=ft.Stack(expand=True, controls=[
            ft.Container(left=0, right=0, top=0, bottom=0, padding=pad(10, 8, 10, 8), bgcolor=BG_OLED, content=msgs_col),
            ft.Container(left=12, right=12, top=get_top_inset(page), bgcolor=None, padding=pad(0, 0, 0, 8), content=ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
                glass_pill(ft.Row(spacing=3, tight=True, controls=[txt("‹", size=27, color=TEXT_MAIN), *([ft.Container(padding=pad(5, 2, 5, 2), border_radius=9, bgcolor=ACCENT_SOFT, content=txt(str(sum(int(getattr(d, "unread_count", 0) or 0) for d in state["dialogs_main"])), size=9, color="#ffffff"))] if any(getattr(d, "unread_count", 0) for d in state["dialogs_main"]) else [])]), padding=pad(10, 3, 10, 3), on_click=lambda e: open_screen("chats"), radius=24),
                ft.Container(expand=True, alignment=ft.alignment.center, content=glass_pill(ft.Container(on_click=open_profile, content=ft.Column(spacing=1, horizontal_alignment=ft.CrossAxisAlignment.CENTER, controls=[hdr_title, hdr_sub])), padding=pad(12, 7, 12, 7), radius=24)),
                ft.Row(spacing=5, tight=True, controls=[glass_pill(hdr_av, padding=pad(5, 5, 5, 5), on_click=open_profile, radius=24), hdr_cp_btn, hdr_tgt_btn, hdr_mode_btn]),
            ])),
            jump_to_bottom_btn,
        ])), 

        sticker_panel,
        attach_preview,
        ft.Container(padding=pad(10, 6, 10, 12), bgcolor=BG_OLED, content=ft.Row(spacing=8, controls=[
            glass_pill(ft.Container(width=34, height=34, alignment=ft.alignment.center, on_click=lambda e: asyncio.create_task(trigger_file_pick("attach")), content=txt("📎", size=16)), padding=pad(3, 3, 3, 3), radius=22),
            glass_pill(ft.Row(spacing=4, controls=[
                msg_input,
                input_sparkle_btn,
            ]), padding=pad(8, 2, 6, 2), radius=24, expand=True),
            composer_action,
        ])),
    ]))

    def show_settings_detail(title, kind="info"):
        state["settings_detail_title"] = title
        state["settings_detail_kind"] = kind
        open_screen("settings_detail")

    def build_settings_detail_screen():
        title = state.get("settings_detail_title", "Настройки")
        kind = state.get("settings_detail_kind", "info")
        body = ft.Column(expand=True, spacing=10, controls=[txt("Загружаю данные Telegram…", size=13, color=TEXT_SUB)])
        back = glass_pill(ft.Row(spacing=5, controls=[ft.Icon(ft.Icons.ARROW_BACK, size=17), txt("Назад", size=14)]), padding=pad(10, 6, 12, 6), on_click=lambda e: open_screen("settings"), radius=22)
        view = ft.Column(expand=True, spacing=0, controls=[
            ft.Container(padding=pad(14, get_top_inset(page), 14, 12), content=ft.Row(spacing=12, controls=[back, txt(title, size=17, weight=ft.FontWeight.BOLD)])),
            ft.Container(expand=True, padding=pad(16, 8, 16, 100), content=body),
        ])

        async def load_details():
            try:
                client = state.get("tg")
                if not client:
                    body.controls = [txt("Подключение к Telegram ещё не готово.", size=13, color=TEXT_SUB)]
                elif kind == "sessions":
                    from telethon.tl.functions.account import GetAuthorizationsRequest
                    result = await client(GetAuthorizationsRequest())
                    auths = getattr(result, "authorizations", []) or []
                    body.controls = [ft.Container(padding=12, border_radius=12, bgcolor=BG_SURFACE, content=txt(f"{getattr(a, 'device_model', 'Устройство')} · {getattr(a, 'platform', '')} · {getattr(a, 'app_name', '')}\\n{getattr(a, 'ip', '')} · {getattr(a, 'country', '')} · {'Текущая сессия' if getattr(a, 'current', False) else getattr(a, 'date_active', '')}", size=13)) for a in auths] or [txt("Активных сессий не найдено.", size=13, color=TEXT_SUB)]
                elif kind == "folders":
                    from telethon.tl.functions.messages import GetDialogFiltersRequest
                    result = await client(GetDialogFiltersRequest())
                    folders = [f for f in (getattr(result, "filters", None) or result or []) if getattr(f, "id", 0) > 0]
                    body.controls = [ft.Container(padding=12, border_radius=12, bgcolor=BG_SURFACE, content=txt(getattr(f, "title", f"Папка {getattr(f, 'id', '')}"), size=14)) for f in folders] or [txt("Пользовательских папок нет.", size=13, color=TEXT_SUB)]
                elif kind == "notifications":
                    from telethon.tl.functions.account import GetNotifySettingsRequest
                    from telethon.tl.types import InputNotifyUsers
                    result = await client(GetNotifySettingsRequest(InputNotifyUsers()))
                    body.controls = [ft.Container(padding=12, border_radius=12, bgcolor=BG_SURFACE, content=txt(str(result), size=13, selectable=True))]
                elif kind == "gifts":
                    client_user = state.get("me")
                    rc = getattr(tl_payments, "GetSavedStarGiftsRequest", None) or getattr(tl_payments, "GetUserStarGiftsRequest", None)
                    if not client_user or not rc:
                        body.controls = [txt("Облачные подарки недоступны в этой версии Telethon.", size=13, color=TEXT_SUB)]
                    else:
                        peer = await client.get_input_entity(client_user)
                        try:
                            result = await client(rc(peer=peer, offset="", limit=18))
                        except TypeError:
                            result = await client(rc(user_id=peer, offset="", limit=18))
                        gifts = getattr(result, "gifts", []) or []
                        gift_grid = ft.Row(wrap=True, spacing=8, run_spacing=8)
                        width = max(88, ((getattr(page, "width", None) or 390) - 48) / 3)
                        for saved in gifts:
                            gift = getattr(saved, "gift", saved)
                            sender = getattr(saved, "from_id", None) or getattr(saved, "sender", None) or "Не указан"
                            slug = getattr(gift, "slug", None) or getattr(saved, "slug", None) or "без slug"
                            name = getattr(gift, "title", None) or slug
                            price = getattr(gift, "stars", None) or getattr(gift, "stars_amount", None) or getattr(gift, "price", "—")
                            gift_grid.controls.append(ft.Container(width=width, padding=10, border_radius=12, bgcolor=BG_SURFACE, content=ft.Column(horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=4, controls=[ft.Icon(ft.Icons.CARD_GIFTCARD, size=25, color=ACCENT_SOFT), txt(name, size=11, lines=1), txt(slug, size=9, color=TEXT_SUB, lines=1), txt(f"⭐ {price}", size=10), txt(f"От: {sender}", size=9, color=TEXT_SUB, lines=1)])))
                        body.controls = [gift_grid] if gifts else [txt("Подарков нет.", size=13, color=TEXT_SUB)]
                else:
                    body.controls = [txt("Этот раздел открыт. Изменение параметров выполняется в Telegram.", size=13, color=TEXT_SUB)]
            except Exception as ex:
                body.controls = [txt(f"Данные временно недоступны: {ex}", size=13, color=TEXT_SUB)]
            upd()

        asyncio.create_task(load_details())
        return view

    def open_screen(sc):
        state["screen"] = sc
        if sc == "chat":
            root_slot.content = chat_screen_view
        elif sc == "profile":
            root_slot.content = ft.Container(expand=True, padding=0, bgcolor=BG_OLED, content=prof_col)
        else:
            if sc == "chats":
                top = chats_screen_view
            elif sc == "contacts":
                top = build_dialogs_feed("contacts", "Контакты")
            elif sc == "calls":
                call_rows = []
                for call_dialog in state.get("dialogs_main", []):
                    call_message = getattr(call_dialog, "message", None)
                    call_action = getattr(call_message, "action", None)
                    if call_action and "PhoneCall" in type(call_action).__name__:
                        call_name = call_dialog.name or "Звонок"
                        call_rows.append(ft.Container(padding=pad(14, 10, 14, 10), on_click=lambda ev, d=call_dialog: asyncio.create_task(open_chat(d)), content=ft.Row(spacing=10, controls=[make_avatar(call_dialog.id, call_name, 40), ft.Column(expand=True, spacing=2, controls=[txt(call_name, size=14, weight=ft.FontWeight.BOLD), txt(str(getattr(call_message, "date", "")), size=11, color=TEXT_SUB)]), txt("☎", size=18, color="#34C759")])))
                if not call_rows:
                    call_rows.append(ft.Container(expand=True, alignment=ft.alignment.center, padding=20, content=txt("В загруженных диалогах нет записей о звонках.", size=13, color=TEXT_SUB, lines=3)))
                top = ft.Column(expand=True, controls=[ft.Container(padding=pad(16, 48, 16, 12), content=txt("Недавние звонки", size=20, weight=ft.FontWeight.BOLD)), ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, controls=call_rows)])
            elif sc == "news":
                top = build_dialogs_feed("news", "Новости")
            elif sc == "ai":
                top = build_ai_screen()
            elif sc == "archive":
                top = build_archive_screen()
            elif sc == "msg_archive":
                top = build_message_archive_screen()
            elif sc == "tp_settings":
                top = build_telepulse_settings_screen()
            elif sc == "settings_detail":
                top = build_settings_detail_screen()
            else:
                top = build_settings_screen()
            nav_visible = sc in ("calls", "news", "chats", "settings") and not (sc == "news" and state.get("news_expanded"))
            root_slot.content = ft.Stack(expand=True, controls=[
                ft.Container(expand=True, content=top),
                ft.Container(
                    left=14, right=14, bottom=18, height=68, visible=nav_visible,
                    content=build_bottom_nav() if nav_visible else ft.Container(),
                ),
            ])
        upd()

    def open_message_archive():
        state["archive_return_screen"] = state.get("screen") if state.get("screen") in ("tp_settings", "settings", "chat", "chats") else "tp_settings"
        state["msg_archive_tab"] = state.get("msg_archive_tab", "deleted")
        open_screen("msg_archive")

    # --- Слушатели Telethon (реалтайм при открытом приложении) ---
    def attach_listeners():
        if state["listeners"] or not state["tg"]: return
        state["listeners"] = True
        client = state["tg"]

        @client.on(events.NewMessage)
        async def on_new(event):
            try:
                ev_chat = await event.get_chat()
                ev_title = getattr(ev_chat, "title", None) or getattr(ev_chat, "first_name", None) or str(event.chat_id)
                await save_archive_message(event.message, event.chat_id, ev_title, download_media=True)
                if state["cid"] == event.chat_id and state["screen"] == "chat" and event.id not in state["rendered_ids"]:
                    await append_msg(event.message, not chat_scroll_state["up"])
                    if not event.out:
                        asyncio.create_task(_mark_chat_read(event.chat_id, event.id, state.get("sel_dlg")))

                # Keep cached dialog previews and ordering live while the chat list is open.
                dialog_lists = (state.get("dialogs_main", []), state.get("dialogs_archived", []))
                known_dialog = next((d for rows in dialog_lists for d in rows if d.id == event.chat_id), None)
                if known_dialog is not None:
                    known_dialog.message = event.message
                    dialog_obj = getattr(known_dialog, "dialog", None)
                    if dialog_obj is not None:
                        try: dialog_obj.top_message = event.id
                        except Exception: pass
                        if not event.out and not (state.get("cid") == event.chat_id and state.get("screen") == "chat"):
                            try: known_dialog.unread_count = int(getattr(known_dialog, "unread_count", 0) or 0) + 1
                            except Exception: pass
                    for rows in dialog_lists:
                        rows.sort(key=lambda d: (not bool(getattr(d, "pinned", False)), -(getattr(getattr(d, "message", None), "date", None).timestamp() if getattr(getattr(d, "message", None), "date", None) else 0)))
                    if state.get("screen") == "chats":
                        try: render_dialogs(search_field.value or "")
                        except Exception: upd()
                is_arch_chat = event.chat_id in state.get("archived_ids", set())
                chat = await event.get_chat()
                ct = getattr(chat, "title", None) or getattr(chat, "first_name", None) or str(event.chat_id)
                so = await event.get_sender()
                snd = "Я" if event.out else (getattr(so, "first_name", None) or getattr(so, "title", None) or "Собеседник")
                if not is_arch_chat:
                    db_save_msg(event.chat_id, event.id, ct, snd, event.raw_text or ("[Медиа]" if event.media else ""))

                if not is_arch_chat and state["auto_save"] and event.media and not event.sticker:
                    async def _bg(ev=event, c_t=ct):
                        try:
                            if (getattr(getattr(ev.message, "file", None), "size", 0) or 0) <= MAX_ARCHIVE_FILE_BYTES:
                                p = await ev.download_media(file=MEDIA_DIR)
                                if p and os.path.exists(p):
                                    add_tr("rx", os.path.getsize(p))
                                    db_upd_media(ev.chat_id, ev.id, p)
                                    db_save_media(c_t, p)
                                    archived_path = archive_buffer.store_media(p, ev.chat_id, ev.id)
                                    if archived_path:
                                        archive_buffer.update_buffer_media(ev.chat_id, ev.id, archived_path, "media")
                        except Exception:
                            pass
                    asyncio.create_task(_bg())


                if event.out:
                    cancel_auto(event.chat_id)
                    return
                if getattr(so, "bot", False): return
                if not (bool(event.is_private) if state["ai_scope"] == "all" else (event.chat_id in state["ai_allowed"])): return

                cid = event.chat_id
                # AFK
                if state["afk_on"] and (state["afk_txt"] or "").strip():
                    old = state["afk_tasks"].get(cid)
                    if old and not old.done(): old.cancel()
                    async def _afk(tc=chat, ts=snd, tcid=cid, mid=event.id):
                        try:
                            await asyncio.sleep(max(1, int(state["afk_min"])) * 60)
                            if not state["afk_on"]: return
                            lt = await client.get_messages(tc, limit=1)
                            if (lt and lt[0].out) or state["afk_sent"].get(tcid) == mid: return
                            sent = await client.send_message(tc, state["afk_txt"].strip())
                            state["afk_sent"][tcid] = mid
                            if sent and state["cid"] == tcid and state["screen"] == "chat": await append_msg(sent, False)
                            toast(f"⏰ AFK → {ts}", "#fbbf24")
                        except asyncio.CancelledError: pass
                    state["afk_tasks"][cid] = asyncio.create_task(_afk())

                # Авто / Мануал ИИ
                if state["ai_mode"] in ("manual", "auto"):
                    ok = bool((event.raw_text or "").strip())
                    if not ok and (event.voice or event.video_note) and state["ai_reply_media"]:
                        dur = getattr(getattr(event.message, "file", None), "duration", 0) or 0
                        if dur <= state["ai_max_sec"]:
                            tr = await transcribe_db(cid, event.message, "voice" if event.voice else "video_note")
                            if event.id in state["tr_slots"]:
                                tb, tl = state["tr_slots"][event.id]
                                tb.visible, tl.value = True, f"📝 {tr}"; upd()
                            ok = True
                    if ok and (cfg.get("gemini_key") or "").strip():
                        old = state["pending_tasks"].get(cid)
                        if old and not old.done(): old.cancel()
                        async def _deb(tc=chat, ts=snd, tcid=cid):
                            try:
                                await asyncio.sleep(2.5)
                                if state["ai_mode"] not in ("manual", "auto"): return
                                lt = await client.get_messages(tc, limit=1)
                                if lt and lt[0].out: return
                                rep = await generate_reply(tc, ts, tcid)
                                if not rep: return
                                lt2 = await client.get_messages(tc, limit=1)
                                if lt2 and lt2[0].out: return
                                if state["ai_mode"] == "auto":
                                    if state["ai_delay"] > 0:
                                        try:
                                            async with client.action(tcid, "typing"): await asyncio.sleep(state["ai_delay"])
                                        except Exception:
                                            await asyncio.sleep(state["ai_delay"])
                                    lt3 = await client.get_messages(tc, limit=1)
                                    if lt3 and lt3[0].out: return
                                    sent = await client.send_message(tc, rep)
                                    at = state["afk_tasks"].pop(tcid, None)
                                    if at and not at.done(): at.cancel()
                                    if sent and state["cid"] == tcid and state["screen"] == "chat": await append_msg(sent, False)
                                    toast(f"🤖 Автоответ → {ts}", "#4ade80")
                                else:
                                    await save_draft(tc, tcid, rep)
                                    toast(f"✍️ Черновик → {ts}", "#fbbf24")
                            except asyncio.CancelledError: pass
                            except Exception: traceback.print_exc()
                        state["pending_tasks"][cid] = asyncio.create_task(_deb())
            except Exception:
                traceback.print_exc()

        @client.on(events.MessageRead)
        async def on_read(event):
            if event.outbox and event.chat_id:
                nm = max(state["read_map"].get(event.chat_id, 0), event.max_id or 0)
                state["read_map"][event.chat_id] = nm
                if state["cid"] == event.chat_id and state["screen"] == "chat":
                    for mid, (sl, oa) in list(state["chk_slots"].items()):
                        if mid <= nm: sl.content = chk_icon(True, oa, 13)
                    upd()

        @client.on(events.MessageDeleted)
        async def on_del(event):
            try:
                moved = archive_buffer.move_deleted_to_archive(event.chat_id, event.deleted_ids, archive_ttl_minutes())
                state["deleted_ids"].update(int(r["msg_id"]) for r in moved)
                db_rec_deleted(event.chat_id, event.deleted_ids)
                if state.get("screen") == "chat":
                    deleted_here = [int(r["msg_id"]) for r in moved if int(r.get("chat_id") or 0) == int(state.get("cid") or 0)]
                    if event.chat_id == state.get("cid"):
                        deleted_here.extend(int(mid) for mid in event.deleted_ids)
                    for mid in set(deleted_here):
                        slots = state.get("archive_status_slots", {}).get(int(mid))
                        if slots:
                            slots[0].visible = True
                    if deleted_here:
                        upd()
                if state.get("screen") == "msg_archive":
                    open_screen("msg_archive")
            except Exception:
                pass

        @client.on(events.MessageEdited)
        async def on_edit(event):
            try:
                msg = event.message
                cid = int(event.chat_id or 0)
                existing = None
                with archive_buffer._conn() as con:
                    existing = con.execute("SELECT text FROM buffer_messages WHERE chat_id=? AND msg_id=?", (cid, int(msg.id))).fetchone()
                old_text = existing[0] if existing else ""
                if existing and old_text != (msg.message or ""):
                    archive_buffer.mark_edited(cid, int(msg.id), msg.message or "", archive_ttl_minutes())
                await save_archive_message(msg, cid, state.get("ctitle") if state.get("cid") == cid else None)
                slots = state.get("archive_status_slots", {}).get(int(msg.id)) if state.get("cid") == cid else None
                if slots:
                    status = archive_buffer.get_message_status(cid, int(msg.id))
                    slots[1].visible = bool(status.get("edited"))
                    state["edited_old"][int(msg.id)] = status.get("edited")
                    upd()
                    if state.get("sel_dlg"):
                        asyncio.create_task(open_chat(state["sel_dlg"]))
                if state.get("screen") == "msg_archive":
                    open_screen("msg_archive")
            except Exception:
                pass

    async def start_workspace():
        try:
            state["me"] = await state["tg"].get_me()
            me = state["me"]
            me_avatar = av_path(getattr(me, "id", 0))
            if getattr(me, "photo", None) and (not os.path.exists(me_avatar) or os.path.getsize(me_avatar) == 0):
                await state["tg"].download_profile_photo(me, file=me_avatar, download_big=False)
        except Exception:
            pass
        attach_listeners()
        open_screen("chats")
        asyncio.create_task(load_dialogs())
        asyncio.create_task(sync_archive_all())
        asyncio.create_task(asyncio.to_thread(prune_dir, MEDIA_DIR, state["arch_days"], state["arch_mb"]))

    # --- Экран входа (Номер телефона + Код + 2FA — удобно на iPhone) ---
    f_aid = ft.TextField(label="Telegram API ID", value=str(cfg.get("api_id", "")), bgcolor=BG_INPUT, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=12)
    f_ahs = ft.TextField(label="Telegram API Hash", value=str(cfg.get("api_hash", "")), bgcolor=BG_INPUT, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=12)
    f_gem = ft.TextField(label="Gemini API Key", value=str(cfg.get("gemini_key", "")), password=True, can_reveal_password=True, bgcolor=BG_INPUT, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=12)
    f_phn = ft.TextField(label="Номер телефона (+7...)", value=str(cfg.get("phone", "")), bgcolor=BG_INPUT, color=TEXT_MAIN, border_color=BORDER_DIM, border_radius=12)
    f_cod = ft.TextField(label="Код из Telegram", visible=False, bgcolor=BG_INPUT, color=TEXT_MAIN, border_color=ACCENT, border_radius=12)
    f_pwd = ft.TextField(label="Облачный пароль (2FA)", password=True, can_reveal_password=True, visible=False, bgcolor=BG_INPUT, color=TEXT_MAIN, border_color=ACCENT, border_radius=12)
    auth_st = txt("Включи VPN на iPhone (Happ), заполни поля и нажми «Войти»", size=12, color=TEXT_SUB)

    async def do_auth(e=None):
        aid, ahs, gem, phn = (f_aid.value or "").strip(), (f_ahs.value or "").strip(), (f_gem.value or "").strip(), (f_phn.value or "").strip()
        if not aid or not ahs: auth_st.value = "❌ Введи API ID и API Hash"; upd(); return
        cfg["api_id"], cfg["api_hash"], cfg["gemini_key"], cfg["phone"] = int(aid), ahs, gem, phn
        save_cfg(cfg)
        auth_st.value = "⏳ Подключаюсь к Telegram..."
        upd()
        try:
            if state["tg"] is None:
                state["tg"] = TelegramClient(SESSION_PATH, cfg["api_id"], cfg["api_hash"])
                await asyncio.wait_for(state["tg"].connect(), timeout=20)
            if await state["tg"].is_user_authorized():
                await start_workspace()
                return
            if f_pwd.visible and (f_pwd.value or "").strip():
                await state["tg"].sign_in(password=f_pwd.value.strip())
                await start_workspace()
                return
            if f_cod.visible and (f_cod.value or "").strip():
                try:
                    await state["tg"].sign_in(phone=phn, code=f_cod.value.strip(), phone_code_hash=state["phone_hash"])
                    await start_workspace()
                    return
                except SessionPasswordNeededError:
                    f_pwd.visible = True
                    auth_st.value = "🔐 Введи облачный пароль (2FA) и нажми «Войти»"
                    upd()
                    return
            if not phn:
                auth_st.value = "❌ Введи номер телефона в формате +7..."
                upd()
                return
            sent = await state["tg"].send_code_request(phn)
            state["phone_hash"] = sent.phone_code_hash
            f_cod.visible = True
            auth_st.value = "📩 Код отправлен в Telegram! Введи его выше и нажми «Войти»."
            upd()
        except Exception as ex:
            auth_st.value = f"❌ {ex}"
            upd()

    login_view = ft.Container(
        expand=True, padding=20, bgcolor=BG_APP, alignment=ft.alignment.center,
        content=ft.Column(scroll=ft.ScrollMode.AUTO, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=10, controls=[
            txt("✨ TelePulse AI", size=26, weight=ft.FontWeight.BOLD, color=ACCENT_SOFT),
            txt("iOS Telegram + Gemini", size=13, color=TEXT_SUB),
            f_aid, f_ahs, f_gem, f_phn, f_cod, f_pwd, auth_st,
            ft.Container(width=320, padding=pad(16, 12, 16, 12), border_radius=16, bgcolor=ACCENT, alignment=ft.alignment.center, on_click=do_auth, content=txt("Войти", size=15, weight=ft.FontWeight.BOLD)),
        ]),
    )

    page.padding = 0
    page.add(ft.Stack(expand=True, controls=[
        ft.Container(expand=True, content=root_slot),
        viewer_overlay,
    ]))

    if os.path.exists(SESSION_PATH + ".session") and cfg.get("api_id") and cfg.get("api_hash"):
        root_slot.content = ft.Container(expand=True, alignment=ft.alignment.center, content=ft.Column(tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=12, controls=[ft.ProgressRing(color=ACCENT), txt("Подключаюсь к Telegram...", color=TEXT_SUB)]))
        upd()
        await do_auth(None)
    else:
        root_slot.content = login_view
        upd()


if __name__ == "__main__":
    if hasattr(ft, "run"):
        ft.run(main)
    else:
        ft.app(target=main)

# === TP_APP_CORE_INTEGRATION_V1 ===
import time as _tp_time
import base64 as _tp_b64

try:
    from deepseek_client import (
        load_deepseek_config as _tp_load_ds,
        save_deepseek_config as _tp_save_ds,
        _sync_request as _tp_ds_sync,
        fetch_available_models as _tp_fetch_models,
        get_model_cost_hint as _tp_model_hint,
        ask_deepseek as _tp_ask_ds,
    )
except Exception:
    _tp_load_ds = None
    _tp_save_ds = None
    _tp_ds_sync = None
    _tp_fetch_models = None
    _tp_model_hint = lambda m: ""
    _tp_ask_ds = None

try:
    from tg_metadata import format_user_status as _tp_fmt_user_status, _avatars_dir as _tp_avatars_dir
except Exception:
    _tp_fmt_user_status = None
    _tp_avatars_dir = None

try:
    from realtime_engine import (
        register_realtime_ui_hook as _tp_reg_hook,
        open_tg_attachment_menu as _tp_open_attach_menu,
        open_deleted_archive_modal as _tp_open_archive_modal,
        open_notify_settings_modal as _tp_open_notify_modal,
        show_in_app_banner as _tp_banner,
    )
except Exception:
    _tp_reg_hook = None
    _tp_open_attach_menu = None
    _tp_open_archive_modal = None
    _tp_open_notify_modal = None
    _tp_banner = None

if "ask_gemini_sync" in globals() and _tp_ds_sync is not None:
    _tp_orig_ask_gemini = ask_gemini_sync

    def ask_gemini_sync(api_key, prompt, media_path=None, mime_type=None, traffic_cb=None):
        ds_cfg = _tp_load_ds() if _tp_load_ds else {}
        ds_key = (ds_cfg.get("api_key") or "").strip()
        raw_key = (api_key or "").strip()
        active_ds_key = raw_key if raw_key.startswith(("sk-", "gw_sk_")) else ds_key
        if active_ds_key:
            if media_path and not prompt:
                return "[ИИ] Расшифровка аудио/видео напрямую не поддерживается текстовой моделью."
            sys_p = "Ты встроенный ИИ-ассистент в мессенджере TelePulse AI. Отвечай чётко, естественно и строго по задаче пользователя на русском языке."
            eff_cfg = dict(ds_cfg)
            eff_cfg["api_key"] = active_ds_key
            res = _tp_ds_sync([{"role": "system", "content": sys_p}, {"role": "user", "content": str(prompt)}], eff_cfg, max_tokens=1024)
            if res.get("ok"):
                if traffic_cb:
                    try:
                        tok = (res.get("usage") or {}).get("total_tokens", 0)
                        traffic_cb(len(str(prompt)), len(res.get("text", "")) + int(tok or 0))
                    except Exception:
                        pass
                return res.get("text", "")
            return f"Ошибка ИИ: {res.get('error')}"
        return _tp_orig_ask_gemini(api_key, prompt, media_path=media_path, mime_type=mime_type, traffic_cb=traffic_cb)

if "fmt_status" in globals() and _tp_fmt_user_status is not None:
    _tp_orig_fmt_status = fmt_status

    def fmt_status(ent):
        try:
            txt, _is_on = _tp_fmt_user_status(ent)
            if txt:
                return txt
        except Exception:
            pass
        return _tp_orig_fmt_status(ent)

if "make_avatar" in globals():
    _tp_orig_make_avatar = make_avatar

    def make_avatar(eid, title, size=48):
        try:
            if _tp_avatars_dir is not None and eid:
                adir = _tp_avatars_dir()
                prefix = f"{eid}_"
                for fn in os.listdir(adir):
                    if fn.startswith(prefix) and fn.endswith(".jpg"):
                        fp = os.path.join(adir, fn)
                        if os.path.getsize(fp) > 0:
                            with open(fp, "rb") as _af:
                                b64 = _tp_b64.b64encode(_af.read()).decode("ascii")
                            return ft.Container(
                                width=size, height=size, border_radius=size // 2,
                                clip_behavior=ft.ClipBehavior.HARD_EDGE,
                                content=ft.Image(src_base64=b64, width=size, height=size, fit=ft.ImageFit.COVER),
                            )
            if "av_path" in globals():
                ap = av_path(eid)
                if ap and os.path.exists(ap) and os.path.getsize(ap) > 0:
                    with open(ap, "rb") as _af:
                        b64 = _tp_b64.b64encode(_af.read()).decode("ascii")
                    return ft.Container(
                        width=size, height=size, border_radius=size // 2,
                        clip_behavior=ft.ClipBehavior.HARD_EDGE,
                        content=ft.Image(src_base64=b64, width=size, height=size, fit=ft.ImageFit.COVER),
                    )
        except Exception:
            pass
        try:
            palette = ["#E17076", "#FAA774", "#A695E7", "#7BC862", "#6EC9CB", "#65AADD", "#EE7AAE"]
            bg = palette[abs(int(eid or 0)) % len(palette)]
            parts = (str(title or "?").strip()).split()
            initials = "".join(p[0].upper() for p in parts[:2]) or "?"
            return ft.Container(
                width=size, height=size, border_radius=size // 2, bgcolor=bg, alignment=ft.alignment.center,
                content=ft.Text(initials, color="#FFFFFF", size=max(12, int(size * 0.38)), weight=ft.FontWeight.BOLD),
            )
        except Exception:
            return _tp_orig_make_avatar(eid, title, size=size)

if "load_cfg" in globals() and _tp_load_ds is not None:
    _tp_orig_load_cfg = load_cfg

    def load_cfg():
        c = _tp_orig_load_cfg()
        ds_k = (_tp_load_ds().get("api_key") or "").strip()
        if ds_k and not (c.get("gemini_key") or "").strip().startswith(("sk-", "gw_sk_")):
            c["gemini_key"] = ds_k
        return c

if "save_cfg" in globals() and _tp_save_ds is not None:
    _tp_orig_save_cfg = save_cfg

    def save_cfg(c):
        _tp_orig_save_cfg(c)
        gk = (c.get("gemini_key") or "").strip()
        if gk.startswith(("sk-", "gw_sk_")) and _tp_load_ds is not None:
            cur = _tp_load_ds()
            if cur.get("api_key") != gk:
                cur["api_key"] = gk
                _tp_save_ds(cur)

def _tp_open_ai_control_center(page: ft.Page):
    if _tp_load_ds is None:
        return
    cfg = _tp_load_ds()
    url_tf = ft.TextField(
        label="API Base URL",
        value=cfg.get("base_url", "https://api.voidluv.com/v1"),
        border_radius=12,
        text_size=12,
    )
    key_tf = ft.TextField(
        label="API Token (gw_sk_... / sk-...)",
        value=cfg.get("api_key", ""),
        password=True,
        can_reveal_password=True,
        border_radius=12,
        text_size=13,
    )
    init_m = cfg.get("model", "deepseek-v4.1-flash")
    model_tf = ft.TextField(
        label="Выбранная модель",
        value=init_m,
        border_radius=12,
        text_size=13,
    )
    cost_lbl = ft.Text(f"Тариф: {_tp_model_hint(init_m)}", size=11, color="#7BC862")

    def _on_dd(e):
        if models_dd.value:
            model_tf.value = models_dd.value
            cost_lbl.value = f"Тариф: {_tp_model_hint(models_dd.value)}"
            page.update()

    def _on_mtf(e):
        cost_lbl.value = f"Тариф: {_tp_model_hint(model_tf.value)}"
        page.update()

    model_tf.on_change = _on_mtf
    models_dd = ft.Dropdown(
        label="Все модели сервера (нажми «Загрузить все»)",
        value=init_m,
        border_radius=12,
        **{_DROPDOWN_CHANGE_EVENT: _on_dd},
        options=[
            ft.dropdown.Option("deepseek-v4.1-flash", f"deepseek-v4.1-flash • {_tp_model_hint('deepseek-v4.1-flash')}"),
            ft.dropdown.Option("deepseek-v4-pro", f"deepseek-v4-pro • {_tp_model_hint('deepseek-v4-pro')}"),
            ft.dropdown.Option("deepseek-v4-flash", f"deepseek-v4-flash • {_tp_model_hint('deepseek-v4-flash')}"),
        ],
    )

    def _bal_str():
        c = _tp_load_ds()
        budget = int(c.get("token_budget") or 2000000)
        spent = int(c.get("tokens_spent") or 0)
        left = max(0, budget - spent)
        last_t = int(c.get("last_request_tokens") or 0)
        return f"Расход: {spent:,} / Остаток из 2М: {left:,} (посл.: {last_t})".replace(",", " ")

    bal_lbl = ft.Text(_bal_str(), size=11, color="#CCCCCC")
    st_lbl = ft.Text("", size=12, color="#AAAAAA")

    def _close(e=None):
        if backdrop in page.overlay:
            page.overlay.remove(backdrop)
        page.update()

    def _save(e=None):
        cur = _tp_load_ds()
        cur.update({
            "base_url": (url_tf.value or "https://api.voidluv.com/v1").strip(),
            "api_key": (key_tf.value or "").strip(),
            "model": (model_tf.value or "deepseek-v4.1-flash").strip(),
            "enabled": True,
        })
        _tp_save_ds(cur)
        bal_lbl.value = _bal_str()
        st_lbl.value = "Настройки и ключ сохранены!"
        st_lbl.color = "#06D6A0"
        page.update()

    def _reset_bal(e=None):
        cur = _tp_load_ds()
        cur["tokens_spent"] = 0
        cur["last_request_tokens"] = 0
        _tp_save_ds(cur)
        bal_lbl.value = _bal_str()
        st_lbl.value = "Счётчик расхода сброшен."
        st_lbl.color = "#AAAAAA"
        page.update()

    async def _load_models():
        _save()
        if _tp_fetch_models is None:
            return
        st_lbl.value = "Загрузка списка всех моделей с сервера..."
        st_lbl.color = "#FFD166"
        page.update()
        res = await _tp_fetch_models()
        if res.get("ok"):
            ms = res.get("models") or []
            models_dd.options = [ft.dropdown.Option(m["id"], f"{m['id']} • {m['hint']}") for m in ms]
            if ms:
                cur_m = (model_tf.value or "").strip()
                models_dd.value = cur_m if any(m["id"] == cur_m for m in ms) else ms[0]["id"]
            st_lbl.value = f"Загружено моделей: {len(ms)}! Выбери любую из списка."
            st_lbl.color = "#06D6A0"
        else:
            st_lbl.value = f"Ошибка: {res.get('error')}"
            st_lbl.color = "#FF6B6B"
        page.update()

    async def _test_ai():
        _save()
        if _tp_ask_ds is None:
            return
        st_lbl.value = "Проверка токена и модели..."
        st_lbl.color = "#FFD166"
        page.update()
        res = await _tp_ask_ds("Ответь одним словом: ОК", max_tokens=16)
        if res.get("ok"):
            bal_lbl.value = _bal_str()
            st_lbl.value = f"Работает! Ответ: {res['text'].strip()} (списано ~{res.get('spent_now', '?')} ток.)"
            st_lbl.color = "#06D6A0"
        else:
            st_lbl.value = f"Ошибка: {res.get('error')}"
            st_lbl.color = "#FF6B6B"
        page.update()

    card = ft.Container(
        width=350,
        height=590,
        bgcolor="#1C1C1E",
        border_radius=20,
        padding=ft.padding.all(16),
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("Центр ИИ, Уведомлений и Архива", size=15, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                        ft.IconButton(icon=ft.Icons.CLOSE, icon_color="#AAAAAA", on_click=_close),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                url_tf,
                key_tf,
                models_dd,
                model_tf,
                cost_lbl,
                bal_lbl,
                ft.Row(
                    [
                        _ELEVATED_BUTTON("Загрузить все", on_click=lambda e: page.run_task(_load_models), expand=True),
                        _ELEVATED_BUTTON("Сохранить", on_click=_save, expand=True),
                        _ELEVATED_BUTTON("Тест", on_click=lambda e: page.run_task(_test_ai), expand=True),
                    ],
                    spacing=6,
                ),
                ft.TextButton("Сбросить счётчик токенов", on_click=_reset_bal),
                st_lbl,
                ft.Divider(color="#333336"),
                ft.Row(
                    [
                        _ELEVATED_BUTTON(
                            "Уведомления и Буфер",
                            on_click=lambda e: (_close(), _tp_open_notify_modal(page) if _tp_open_notify_modal else None),
                            expand=True,
                        ),
                        _ELEVATED_BUTTON(
                            "Удалённые (Архив)",
                            on_click=lambda e: (_close(), _tp_open_archive_modal(page) if _tp_open_archive_modal else None),
                            expand=True,
                        ),
                    ],
                    spacing=8,
                ),
            ],
            spacing=8,
            scroll=ft.ScrollMode.AUTO,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        ),
    )
    backdrop = ft.Container(content=card, bgcolor="#CC000000", alignment=ft.alignment.center, expand=True)
    page.overlay.append(backdrop)
    page.update()

if "main" in globals():
    _tp_orig_main = main

    async def main(page: ft.Page):
        await _tp_orig_main(page)

        if _tp_reg_hook is not None:
            _debounce = {"last_dialogs": 0.0, "last_chat": 0.0, "av_bg_started": False}

            async def _on_rt_event(ev_type: str, payload: dict):
                now = _tp_time.time()
                if ev_type in ("new_message", "edited", "deleted", "user_status"):
                    if "load_dialogs" in globals() and (now - _debounce["last_dialogs"]) > 0.5:
                        _debounce["last_dialogs"] = now
                        try:
                            await load_dialogs()
                        except Exception:
                            pass

                if ev_type in ("new_message", "edited", "deleted", "user_status"):
                    if "open_chat" in globals() and "state" in globals():
                        cur_dlg = state.get("chat")
                        if cur_dlg is not None and (now - _debounce["last_chat"]) > 0.4:
                            _debounce["last_chat"] = now
                            try:
                                await open_chat(cur_dlg)
                            except Exception:
                                pass

                if not _debounce["av_bg_started"] and "state" in globals() and "av_path" in globals():
                    tg = state.get("tg")
                    dialogs = state.get("dialogs") or []
                    if tg is not None and dialogs:
                        _debounce["av_bg_started"] = True

                        async def _bg_fetch_avatars():
                            updated_any = False
                            for d in list(dialogs)[:50]:
                                ent = getattr(d, "entity", None)
                                if ent is None or getattr(ent, "photo", None) is None:
                                    continue
                                p = av_path(ent.id)
                                if not os.path.exists(p) or os.path.getsize(p) == 0:
                                    try:
                                        res = await tg.download_profile_photo(ent, file=p, download_big=False)
                                        if res and os.path.exists(p):
                                            updated_any = True
                                        await asyncio.sleep(0.15)
                                    except Exception:
                                        pass
                            if updated_any and "load_dialogs" in globals():
                                try:
                                    await load_dialogs()
                                except Exception:
                                    pass

                        page.run_task(_bg_fetch_avatars)

            _tp_reg_hook(_on_rt_event)

        if _tp_open_attach_menu is not None and "state" in globals():
            def _open_media_sheet(e):
                tg = state.get("tg")
                cur_chat = state.get("chat")
                if tg is None or cur_chat is None:
                    if _tp_banner:
                        _tp_banner(page, "Сначала открой чат", "Выбери диалог, чтобы прикрепить фото или файл.", accent="#FAA774")
                    return
                target_id = getattr(cur_chat, "id", None) or getattr(getattr(cur_chat, "entity", None), "id", None)
                _tp_open_attach_menu(page, tg, target_id)

            attach_fab = ft.Container(
                bottom=76,
                right=14,
                bgcolor="#2C2C2E",
                border=ft.border.all(1, "#444448"),
                border_radius=20,
                padding=ft.padding.symmetric(horizontal=11, vertical=7),
                content=ft.GestureDetector(
                    on_tap=_open_media_sheet,
                    content=ft.Row(
                        [
                            ft.Icon(ft.Icons.ATTACH_FILE, color="#FFFFFF", size=17),
                            ft.Text("Медиа / Файл", color="#FFFFFF", size=12, weight=ft.FontWeight.BOLD),
                        ],
                        spacing=4,
                        tight=True,
                    ),
                ),
            )
            page.overlay.append(attach_fab)

        page.update()

# === TP_FIXES_V122 ===
import os as _tp_os_v122

if "ask_gemini_sync" in globals() and callable(ask_gemini_sync):
    _orig_ask_gemini_v122 = ask_gemini_sync

    def ask_gemini_sync(api_key, prompt, media_path=None, mime_type=None, traffic_cb=None):
        if media_path and _tp_os_v122.path.exists(str(media_path)):
            try:
                from deepseek_client import load_deepseek_config as _v_load, _sync_transcribe_media as _v_tr
                cfg = _v_load()
                ds_key = (cfg.get("api_key") or "").strip()
                raw_key = (api_key or "").strip()
                active_key = raw_key if raw_key.startswith(("sk-", "gw_sk_")) else ds_key
                if active_key:
                    eff = dict(cfg)
                    eff["api_key"] = active_key
                    tr = _v_tr(str(media_path), eff, prompt=str(prompt or ""))
                    if tr.get("ok"):
                        if traffic_cb:
                            try:
                                traffic_cb(1024, len(tr.get("text", "")))
                            except Exception:
                                pass
                        return tr.get("text", "")
                    return f"Ошибка расшифровки: {tr.get('error')}"
            except Exception as _vex:
                return f"Ошибка расшифровки: {_vex}"
        return _orig_ask_gemini_v122(api_key, prompt, media_path=media_path, mime_type=mime_type, traffic_cb=traffic_cb)

if "main" in globals() and callable(main):
    _orig_main_v122 = main

    async def main(page):
        try:
            from telepulse_fixes import patch_file_picker_for_gallery
            patch_file_picker_for_gallery()
        except Exception as _ex1:
            print("telepulse_fixes pre-init:", _ex1)
        res = await _orig_main_v122(page)
        try:
            from telepulse_fixes import attach_telepulse_fixes
            attach_telepulse_fixes(page)
        except Exception as _ex2:
            print("telepulse_fixes post-init:", _ex2)
        return res

if "main" in globals() and callable(main):
    _tp_main_before_ui_error_handler = main

    async def main(page):
        try:
            return await _tp_main_before_ui_error_handler(page)
        except Exception:
            error_details = traceback.format_exc()
            page._tp_ui_build_failed = True
            page.clean()

            async def _run_ota_update():
                from ota_updater import check_for_updates, download_update, install_staged_update
                update = await check_for_updates()
                if not update.get("ok"):
                    raise RuntimeError(update.get("error", "Не удалось проверить OTA"))
                if not update.get("has_update"):
                    return
                downloaded = await download_update(update)
                if not downloaded.get("ok"):
                    raise RuntimeError(downloaded.get("error", "Не удалось загрузить OTA"))
                installed = install_staged_update()
                if not installed.get("ok"):
                    raise RuntimeError(installed.get("error", "Не удалось установить OTA"))
                reload_app = globals().get("_TP_OTA_RELOAD")
                if reload_app:
                    await reload_app()

            def _start_ota_update(e=None):
                page.run_task(_run_ota_update)

            button_cls = getattr(ft, "ElevatedButton", None) or getattr(ft, "Button", None)
            error_controls = [
                ft.Text("Ошибка сборки интерфейса:", color="red", size=18, weight=ft.FontWeight.BOLD),
                ft.Text(error_details, color="white", size=12, selectable=True),
            ]
            if button_cls is not None:
                error_controls.append(button_cls("Обновить OTA", on_click=_start_ota_update))
            page.add(ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, controls=error_controls))
            page.update()

