import asyncio
import datetime
import os
import ssl
import time
import urllib.request
import flet as ft
from telethon import events
from archive_buffer import ArchiveBufferDB, load_notify_settings, save_notify_settings
from tg_metadata import format_user_status, update_live_status

_ENGINE_STATE = {
    "client_id": None,
    "db": None,
    "ui_hooks": [],
    "cleanup_started": False,
}


def get_archive_db() -> ArchiveBufferDB:
    if _ENGINE_STATE["db"] is None:
        _ENGINE_STATE["db"] = ArchiveBufferDB()
    return _ENGINE_STATE["db"]



EXCLUDED_ARCHIVED_IDS: set[int] = set()
CHANNEL_CHAT_IDS: set[int] = set()

def _cats_path() -> str:
    return os.path.join(os.path.dirname(get_archive_db().media_dir), "chat_cats.json")

def _load_chat_cats():
    try:
        d = json.load(open(_cats_path(), encoding="utf-8"))
        EXCLUDED_ARCHIVED_IDS.update(int(x) for x in d.get("archived", []))
        CHANNEL_CHAT_IDS.update(int(x) for x in d.get("channels", []))
    except Exception:
        pass

def sync_dialog_categories(archived_ids=None, channel_ids=None):
    if archived_ids is not None:
        EXCLUDED_ARCHIVED_IDS.clear()
        EXCLUDED_ARCHIVED_IDS.update(int(x) for x in archived_ids)
    if channel_ids is not None:
        CHANNEL_CHAT_IDS.update(int(x) for x in channel_ids)
    try:
        json.dump(
            {"archived": sorted(EXCLUDED_ARCHIVED_IDS), "channels": sorted(CHANNEL_CHAT_IDS)},
            open(_cats_path(), "w", encoding="utf-8"),
        )
    except Exception:
        pass

_load_chat_cats()

def register_realtime_ui_hook(callback):
    """Позволяет app_core.py подписаться на мгновенные события ('new_message', 'edited', 'deleted', 'user_status')."""
    if callback not in _ENGINE_STATE["ui_hooks"]:
        _ENGINE_STATE["ui_hooks"].append(callback)


async def _emit_ui_hooks(event_type: str, payload: dict):
    for cb in list(_ENGINE_STATE["ui_hooks"]):
        try:
            res = cb(event_type, payload)
            if asyncio.iscoroutine(res):
                await res
        except Exception:
            pass


def _ssl_ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _send_ntfy_sync(topic: str, server: str, title: str, body: str):
    topic = (topic or "").strip().strip("/")
    if not topic:
        return
    base = (server or "https://ntfy.sh").rstrip("/")
    url = f"{base}/{topic}"
    req = urllib.request.Request(
        url,
        data=(body or "Новое событие").encode("utf-8"),
        headers={
            "Title": (title or "TelePulse AI").encode("utf-8").decode("latin-1", errors="ignore") or "TelePulse AI",
            "Priority": "default",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8, context=_ssl_ctx()):
            pass
    except Exception:
        pass


def show_in_app_banner(page: ft.Page, title: str, subtitle: str, accent: str = "#2481CC"):
    banner_ref = {"ctrl": None}

    def _dismiss(e=None):
        c = banner_ref.get("ctrl")
        if c is not None and c in page.overlay:
            page.overlay.remove(c)
            page.update()

    banner = ft.Container(
        top=52,
        left=14,
        right=14,
        bgcolor="#1F1F23",
        border=ft.border.all(1, accent),
        border_radius=16,
        padding=ft.padding.symmetric(horizontal=14, vertical=10),
        content=ft.Row(
            [
                ft.Icon(ft.Icons.NOTIFICATIONS_ACTIVE, color=accent, size=20),
                ft.Column(
                    [
                        ft.Text(title, color="#FFFFFF", size=13, weight=ft.FontWeight.BOLD, max_lines=1),
                        ft.Text(subtitle, color="#CCCCCC", size=12, max_lines=2),
                    ],
                    spacing=2,
                    expand=True,
                ),
                ft.IconButton(icon=ft.Icons.CLOSE, icon_color="#999999", icon_size=16, on_click=_dismiss),
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
    )
    banner_ref["ctrl"] = banner
    page.overlay.append(banner)
    page.update()

    async def _auto_hide():
        await asyncio.sleep(4.0)
        _dismiss()

    page.run_task(_auto_hide)


def start_realtime_engine(page: ft.Page, client):
    if client is None:
        return
    if _ENGINE_STATE["client_id"] == id(client):
        return
    _ENGINE_STATE["client_id"] = id(client)
    db = get_archive_db()

    @client.on(events.NewMessage)
    async def _on_new_message(event):
        try:
            msg = event.message
            chat = await event.get_chat()
            sender = await event.get_sender()
            chat_id = int(event.chat_id or getattr(chat, "id", 0) or 0)
            await _emit_ui_hooks("new_message", {"event": event, "chat_id": chat_id, "msg": msg})
            if chat_id in EXCLUDED_ARCHIVED_IDS:
                return
            if getattr(chat, "broadcast", False):
                CHANNEL_CHAT_IDS.add(chat_id)
            chat_title = getattr(chat, "title", None) or " ".join(
                x for x in [getattr(chat, "first_name", ""), getattr(chat, "last_name", "")] if x
            ).strip() or str(chat_id)
            sender_name = " ".join(
                x for x in [getattr(sender, "first_name", ""), getattr(sender, "last_name", "")] if x
            ).strip() or getattr(sender, "title", "") or "Пользователь"

            text = msg.message or ""
            media_path = ""
            media_type = type(msg.media).__name__ if msg.media is not None else ""
            async def _bg_save():
                mp = ""
                if msg.media is not None:
                    sz = getattr(getattr(msg, "file", None), "size", 0) or 0
                    if sz == 0 or sz <= 15 * 1024 * 1024:
                        try:
                            fn = f"{abs(chat_id)}_{msg.id}_{int(time.time())}"
                            s = await client.download_media(msg, file=os.path.join(db.media_dir, fn))
                            if s:
                                mp = s
                        except Exception:
                            pass
                c_cfg = load_notify_settings()

            # Уведомление только для входящих и не замьюченных чатов
            if not event.out and cfg.get("enabled", True):
                muted = set(cfg.get("muted_chat_ids") or [])
                if int(chat_id or 0) not in muted:
                    preview = text if cfg.get("show_preview", True) else "Новое сообщение"
                    if not preview and media_type:
                        preview = f"[Медиа: {media_type}]"
                    if cfg.get("in_app_banner", True):
                        show_in_app_banner(page, chat_title, f"{sender_name}: {preview}")
                    if cfg.get("ntfy_topic"):
                        await asyncio.to_thread(
                            _send_ntfy_sync,
                            cfg.get("ntfy_topic", ""),
                            cfg.get("ntfy_server", "https://ntfy.sh"),
                            chat_title,
                            f"{sender_name}: {preview}",
                        )

        except Exception:
            pass

    @client.on(events.MessageEdited)
    async def _on_edited(event):
        try:
            db.update_buffer_text(event.chat_id or 0, event.id, event.message.message or "")
            await _emit_ui_hooks("edited", {"event": event, "chat_id": event.chat_id})
        except Exception:
            pass

    @client.on(events.MessageDeleted)
    async def _on_deleted(event):
        try:
            moved = db.move_deleted_to_archive(event.chat_id, list(event.deleted_ids or []))
            if moved:
                cfg = load_notify_settings()
                if cfg.get("enabled", True) and cfg.get("notify_deleted", True):
                    first = moved[0]
                    title = f"Удалено в «{first['chat_title']}»"
                    body = first["text"] or f"[Медиа: {first['media_type']}]"
                    if cfg.get("in_app_banner", True):
                        show_in_app_banner(page, title, f"{first['sender_name']}: {body}", accent="#FF5C8A")
                    if cfg.get("ntfy_topic"):
                        await asyncio.to_thread(
                            _send_ntfy_sync,
                            cfg.get("ntfy_topic", ""),
                            cfg.get("ntfy_server", "https://ntfy.sh"),
                            title,
                            f"{first['sender_name']}: {body}",
                        )
            await _emit_ui_hooks("deleted", {"event": event, "moved": moved})
        except Exception:
            pass

    @client.on(events.UserUpdate)
    async def _on_user_update(event):
        try:
            uid = getattr(event, "user_id", None)
            st = getattr(event, "status", None)
            if uid and st is not None:
                update_live_status(uid, st)
                txt, is_on = format_user_status(st, user_id=uid)
                await _emit_ui_hooks(
                    "user_status",
                    {"user_id": uid, "status_text": txt, "is_online": is_on},
                )
        except Exception:
            pass

    if not _ENGINE_STATE["cleanup_started"]:
        _ENGINE_STATE["cleanup_started"] = True

        async def _buffer_cleaner_loop():
            while True:
                try:
                    await asyncio.to_thread(db.purge_expired_buffer)
                except Exception:
                    pass
                await asyncio.sleep(60)

        page.run_task(_buffer_cleaner_loop)


def open_deleted_archive_modal(page: ft.Page):
    """Окно архива удалённых сообщений: удалять можно ТОЛЬКО медиа, сам текст защищён."""
    db = get_archive_db()
    items_col = ft.Column(spacing=8, scroll=ft.ScrollMode.AUTO)
    stats_lbl = ft.Text("", size=12, color="#AAAAAA")
    tab_state = {"tab": "chats"}

    def _set_tab(t):
        tab_state["tab"] = t
        _render()

    def _render():
        items_col.controls.clear()
        st = db.stats()
        stats_lbl.value = f"Буфер: {st['buffer']} • Удалённых: {st['deleted']} • Медиа: {st['media']}"
        tabs_row = ft.Row([
            ft.ElevatedButton(
                "💬 Чаты",
                bgcolor="#2481CC" if tab_state["tab"] == "chats" else "#2A2A2E",
                color="#FFFFFF",
                on_click=lambda e: _set_tab("chats"),
                expand=True,
            ),
            ft.ElevatedButton(
                "📢 Посты ТГК",
                bgcolor="#2481CC" if tab_state["tab"] == "channels" else "#2A2A2E",
                color="#FFFFFF",
                on_click=lambda e: _set_tab("channels"),
                expand=True,
            ),
        ], spacing=8)
        items_col.controls.append(tabs_row)
        all_rows = db.list_deleted_archive(limit=120)
        rows = []
        for r in all_rows:
            cid_r = int(r.get("chat_id") or 0)
            if cid_r in EXCLUDED_ARCHIVED_IDS:
                continue
            is_ch = cid_r in CHANNEL_CHAT_IDS
            if (tab_state["tab"] == "channels") == is_ch:
                rows.append(r)
        if not rows:
            lbl_empty = "Нет удалённых постов из ТГК." if tab_state["tab"] == "channels" else "Нет удалённых сообщений в чатах."
            items_col.controls.append(ft.Text(lbl_empty, color="#888888", size=13))
        for row in rows:
            dt_str = datetime.datetime.fromtimestamp(row["deleted_at"]).strftime("%d.%m %H:%M")
            body_controls = [
                ft.Row(
                    [
                        ft.Text(row["chat_title"] or "Чат", color="#FFFFFF", size=13, weight=ft.FontWeight.BOLD, expand=True),
                        ft.Text(dt_str, color="#888888", size=11),
                    ]
                ),
                ft.Text(f"От: {row['sender_name']}", color="#FF7AA2", size=11),
            ]
            if row["text"]:
                body_controls.append(ft.Text(row["text"], color="#EAEAEA", size=13, selectable=True))
            if row["media_path"]:
                def _rm_media(e, aid=row["id"]):
                    db.delete_media_only(aid)
                    _render()

                body_controls.append(
                    ft.Row(
                        [
                            ft.Text(f"Файл: {os.path.basename(row['media_path'])}", color="#7BC862", size=11, expand=True),
                            ft.TextButton("Удалить медиа", on_click=_rm_media),
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    )
                )
            elif row["media_deleted"]:
                body_controls.append(ft.Text("Медиа удалено (текст и запись сохранены)", color="#777777", size=11))

            items_col.controls.append(
                ft.Container(
                    bgcolor="#262629",
                    border_radius=12,
                    padding=ft.padding.all(10),
                    content=ft.Column(body_controls, spacing=4),
                )
            )
        page.update()

    def _close(e=None):
        if backdrop in page.overlay:
            page.overlay.remove(backdrop)
        page.update()

    card = ft.Container(
        width=350,
        height=520,
        bgcolor="#1C1C1E",
        border_radius=20,
        padding=ft.padding.all(16),
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("Архив удалённых", size=16, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                        ft.IconButton(icon=ft.Icons.CLOSE, icon_color="#AAAAAA", on_click=_close),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                stats_lbl,
                ft.Divider(color="#333336"),
                ft.Container(content=items_col, expand=True),
            ],
            spacing=8,
        ),
    )
    backdrop = ft.Container(content=card, bgcolor="#CC000000", alignment=ft.alignment.center, expand=True)
    page.overlay.append(backdrop)
    _render()


def open_notify_settings_modal(page: ft.Page):
    """Окно настроек уведомлений и времени жизни буфера."""
    cfg = load_notify_settings()
    sw_enabled = ft.Switch(label="Уведомления включены", value=cfg.get("enabled", True))
    sw_banner = ft.Switch(label="Баннер внутри приложения", value=cfg.get("in_app_banner", True))
    sw_preview = ft.Switch(label="Показывать текст сообщения", value=cfg.get("show_preview", True))
    sw_deleted = ft.Switch(label="Уведомлять об удалении", value=cfg.get("notify_deleted", True))
    ttl_field = ft.TextField(
        label="Время жизни буфера (минут)",
        value=str(cfg.get("buffer_ttl_minutes", 60)),
        keyboard_type=ft.KeyboardType.NUMBER,
        border_radius=12,
        text_size=13,
    )
    ntfy_field = ft.TextField(
        label="ntfy-топик (для пушей на экран блокировки)",
        hint_text="например: tp_secret_1234",
        value=cfg.get("ntfy_topic", ""),
        border_radius=12,
        text_size=13,
    )
    status_lbl = ft.Text("", size=12, color="#06D6A0")

    def _close(e=None):
        if backdrop in page.overlay:
            page.overlay.remove(backdrop)
        page.update()

    def _save(e=None):
        try:
            ttl_val = max(1, int((ttl_field.value or "60").strip()))
        except Exception:
            ttl_val = 60
        save_notify_settings(
            {
                "enabled": bool(sw_enabled.value),
                "in_app_banner": bool(sw_banner.value),
                "show_preview": bool(sw_preview.value),
                "notify_deleted": bool(sw_deleted.value),
                "buffer_ttl_minutes": ttl_val,
                "ntfy_topic": (ntfy_field.value or "").strip(),
            }
        )
        status_lbl.value = "Настройки уведомлений и буфера сохранены."
        page.update()

    def _test_push(e=None):
        _save()
        show_in_app_banner(page, "TelePulse AI", "Тестовое уведомление работает!")
        topic = (ntfy_field.value or "").strip()
        if topic:
            page.run_task(
                lambda: asyncio.to_thread(
                    _send_ntfy_sync, topic, cfg.get("ntfy_server", "https://ntfy.sh"), "TelePulse AI", "Тестовый пуш работает!"
                )
            )

    card = ft.Container(
        width=340,
        bgcolor="#1C1C1E",
        border_radius=20,
        padding=ft.padding.all(16),
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("Уведомления и Буфер", size=16, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                        ft.IconButton(icon=ft.Icons.CLOSE, icon_color="#AAAAAA", on_click=_close),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                sw_enabled,
                sw_banner,
                sw_preview,
                sw_deleted,
                ttl_field,
                ntfy_field,
                ft.Row(
                    [
                        ft.ElevatedButton("Сохранить", on_click=_save, expand=True),
                        ft.ElevatedButton("Тест", on_click=_test_push, expand=True),
                    ],
                    spacing=8,
                ),
                status_lbl,
            ],
            spacing=8,
            scroll=ft.ScrollMode.AUTO,
            tight=True,
        ),
    )
    backdrop = ft.Container(content=card, bgcolor="#CC000000", alignment=ft.alignment.center, expand=True)
    page.overlay.append(backdrop)
    page.update()


def open_tg_attachment_menu(page: ft.Page, client, target_chat_id):
    """Меню вложений в стиле Telegram: Галерея (фото/видео) + Файлы (Finder / Файлы iOS)."""
    mode_state = {"as_document": False}

    def _on_picked(e: ft.FilePickerResultEvent):
        if not e.files or client is None or not target_chat_id:
            return
        paths = [f.path for f in e.files if getattr(f, "path", None)]
        if not paths:
            return

        async def _send_files():
            show_in_app_banner(page, "Отправка медиа", f"Отправляю файлов: {len(paths)}...")
            try:
                for p in paths:
                    await client.send_file(target_chat_id, p, force_document=mode_state["as_document"])
                show_in_app_banner(page, "Готово", "Медиа успешно отправлено!", accent="#06D6A0")
            except Exception as ex:
                show_in_app_banner(page, "Ошибка отправки", str(ex), accent="#FF6B6B")

        page.run_task(_send_files)

    picker = ft.FilePicker(on_result=_on_picked)
    page.overlay.append(picker)

    def _close(e=None):
        if backdrop in page.overlay:
            page.overlay.remove(backdrop)
        page.update()

    def _pick_gallery(e):
        mode_state["as_document"] = False
        _close()
        picker.pick_files(allow_multiple=True, file_type=ft.FilePickerFileType.MEDIA)

    def _pick_files(e):
        mode_state["as_document"] = True
        _close()
        picker.pick_files(allow_multiple=True, file_type=ft.FilePickerFileType.ANY)

    sheet = ft.Container(
        width=340,
        bgcolor="#1C1C1E",
        border_radius=20,
        padding=ft.padding.all(16),
        content=ft.Column(
            [
                ft.Text("Прикрепить к сообщению", size=15, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                ft.ListTile(
                    leading=ft.Icon(ft.Icons.PHOTO_LIBRARY, color="#65AADD"),
                    title=ft.Text("Фото или видео (Галерея)", color="#FFFFFF", size=14),
                    subtitle=ft.Text("Отправить со сжатием как в Telegram", color="#999999", size=11),
                    on_click=_pick_gallery,
                ),
                ft.ListTile(
                    leading=ft.Icon(ft.Icons.FOLDER_OPEN, color="#FAA774"),
                    title=ft.Text("Файл (Файлы / Finder)", color="#FFFFFF", size=14),
                    subtitle=ft.Text("Отправить документом без потери качества", color="#999999", size=11),
                    on_click=_pick_files,
                ),
                ft.TextButton("Отмена", on_click=_close),
            ],
            spacing=4,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        ),
    )
    backdrop = ft.Container(
        content=sheet,
        bgcolor="#BB000000",
        alignment=ft.alignment.bottom_center,
        padding=ft.padding.only(bottom=28),
        expand=True,
    )
    page.overlay.append(backdrop)
    page.update()
