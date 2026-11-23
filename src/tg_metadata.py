import asyncio
import base64
import datetime
import os
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.types import (
    User,
    UserStatusEmpty,
    UserStatusLastMonth,
    UserStatusLastWeek,
    UserStatusOffline,
    UserStatusOnline,
    UserStatusRecently,
)

# Оригинальная палитра цветов аватарок Telegram по peer_color / ID
TG_PEER_COLORS = [
    "#E17076",  # 0 red
    "#FAA774",  # 1 orange
    "#A695E7",  # 2 violet
    "#7BC862",  # 3 green
    "#6EC9CB",  # 4 cyan
    "#65AADD",  # 5 blue
    "#EE7AAE",  # 6 pink
]

_AVATAR_SEM = asyncio.Semaphore(4)
_LIVE_STATUS_CACHE: dict[int, object] = {}


def _avatars_dir() -> str:
    base = os.getenv("FLET_APP_STORAGE_DATA") or os.path.expanduser("~/Documents")
    d = os.path.join(base, "avatars_cache")
    os.makedirs(d, exist_ok=True)
    return d


def update_live_status(user_id: int, status_obj) -> None:
    if user_id and status_obj is not None:
        _LIVE_STATUS_CACHE[int(user_id)] = status_obj


def get_peer_color(entity) -> str:
    color_obj = getattr(entity, "color", None)
    idx = getattr(color_obj, "color", None)
    if isinstance(idx, int):
        return TG_PEER_COLORS[idx % len(TG_PEER_COLORS)]
    eid = abs(int(getattr(entity, "id", 0) or 0))
    return TG_PEER_COLORS[eid % len(TG_PEER_COLORS)]


def get_entity_initials(entity) -> str:
    title = getattr(entity, "title", None)
    if title:
        parts = title.strip().split()
        return "".join(p[0].upper() for p in parts[:2]) or "?"
    fn = (getattr(entity, "first_name", None) or "").strip()
    ln = (getattr(entity, "last_name", None) or "").strip()
    res = (fn[:1] + ln[:1]).upper()
    return res or "?"


def format_user_status(user_or_status, user_id: int | None = None) -> tuple[str, bool]:
    """Возвращает (текст статуса в локальном времени, is_online)."""
    uid = user_id or getattr(user_or_status, "id", None)
    status = _LIVE_STATUS_CACHE.get(int(uid)) if uid else None
    if status is None:
        status = getattr(user_or_status, "status", user_or_status)

    if getattr(user_or_status, "bot", False):
        return ("бот", False)

    if isinstance(status, UserStatusOnline):
        exp = getattr(status, "expires", None)
        if exp is not None:
            now_utc = datetime.datetime.now(datetime.timezone.utc)
            if exp > now_utc:
                return ("в сети", True)
            return (_format_last_seen_dt(exp), False)
        return ("в сети", True)

    if isinstance(status, UserStatusOffline):
        was = getattr(status, "was_online", None)
        if was is not None:
            return (_format_last_seen_dt(was), False)
        return ("был(а) недавно", False)

    if isinstance(status, UserStatusRecently):
        return ("был(а) недавно", False)
    if isinstance(status, UserStatusLastWeek):
        return ("был(а) на этой неделе", False)
    if isinstance(status, UserStatusLastMonth):
        return ("был(а) в этом месяце", False)
    if isinstance(status, UserStatusEmpty) or status is None:
        return ("был(а) давно", False)
    return ("не в сети", False)


def _format_last_seen_dt(dt_utc: datetime.datetime) -> str:
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=datetime.timezone.utc)
    local_dt = dt_utc.astimezone()
    now_local = datetime.datetime.now().astimezone()
    delta = (now_local - local_dt).total_seconds()

    if delta < 60:
        return "был(а) только что"
    if delta < 3600:
        mins = max(1, int(delta // 60))
        return f"был(а) {mins} мин. назад"
    if local_dt.date() == now_local.date():
        return f"был(а) сегодня в {local_dt.strftime('%H:%M')}"
    if local_dt.date() == (now_local.date() - datetime.timedelta(days=1)):
        return f"был(а) вчера в {local_dt.strftime('%H:%M')}"
    return f"был(а) {local_dt.strftime('%d.%m.%Y в %H:%M')}"


async def get_cached_avatar_base64(client, entity) -> str:
    if client is None or entity is None:
        return ""
    photo = getattr(entity, "photo", None)
    photo_id = getattr(photo, "photo_id", None)
    if not photo_id:
        return ""

    cache_file = os.path.join(_avatars_dir(), f"{entity.id}_{photo_id}.jpg")
    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 0:
        try:
            with open(cache_file, "rb") as f:
                return base64.b64encode(f.read()).decode("ascii")
        except Exception:
            pass

    async with _AVATAR_SEM:
        try:
            res = await client.download_profile_photo(entity, file=cache_file, download_big=False)
            if res and os.path.exists(cache_file) and os.path.getsize(cache_file) > 0:
                with open(cache_file, "rb") as f:
                    return base64.b64encode(f.read()).decode("ascii")
        except Exception:
            pass
    return ""


async def extract_full_metadata(client, entity) -> dict:
    """Извлекает все доступные метаданные Telegram из оригинального протокола MTProto."""
    status_text, is_online = format_user_status(entity)
    usernames = []
    if getattr(entity, "username", None):
        usernames.append(f"@{entity.username}")
    for u in (getattr(entity, "usernames", None) or []):
        uname = getattr(u, "username", None)
        if uname and f"@{uname}" not in usernames:
            usernames.append(f"@{uname}")

    badges = []
    if getattr(entity, "premium", False):
        badges.append("Premium")
    if getattr(entity, "verified", False):
        badges.append("Verified")
    if getattr(entity, "bot", False):
        badges.append("Bot")
    if getattr(entity, "scam", False):
        badges.append("SCAM")
    if getattr(entity, "fake", False):
        badges.append("FAKE")

    meta = {
        "id": getattr(entity, "id", 0),
        "title": getattr(entity, "title", None)
        or " ".join(x for x in [getattr(entity, "first_name", ""), getattr(entity, "last_name", "")] if x).strip(),
        "usernames": usernames,
        "phone": f"+{entity.phone}" if getattr(entity, "phone", None) else "",
        "status_text": status_text,
        "is_online": is_online,
        "badges": badges,
        "peer_color": get_peer_color(entity),
        "initials": get_entity_initials(entity),
        "emoji_status_id": getattr(getattr(entity, "emoji_status", None), "document_id", None),
        "about": "",
        "birthday": "",
        "common_chats_count": 0,
    }

    if isinstance(entity, User) and client is not None:
        try:
            full = await client(GetFullUserRequest(entity))
            fu = getattr(full, "full_user", None)
            if fu is not None:
                meta["about"] = getattr(fu, "about", "") or ""
                meta["common_chats_count"] = getattr(fu, "common_chats_count", 0) or 0
                bday = getattr(fu, "birthday", None)
                if bday is not None:
                    d = getattr(bday, "day", "")
                    m = getattr(bday, "month", "")
                    y = getattr(bday, "year", "")
                    meta["birthday"] = f"{d:02d}.{m:02d}.{y}" if y else f"{d:02d}.{m:02d}"
        except Exception:
            pass
    return meta
