import asyncio
import base64
import inspect
import io
import os
import flet as ft
import qrcode
from qrcode.image.pure import PyPNGImage
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

SESSION_STATE = {
    "session_path": None,
    "client": None,
}

_orig_exists = os.path.exists


def _tracked_exists(path):
    try:
        if isinstance(path, str) and path.endswith(".session"):
            SESSION_STATE["session_path"] = path
    except Exception:
        pass
    return _orig_exists(path)


def install_session_tracker():
    if os.path.exists is not _tracked_exists:
        os.path.exists = _tracked_exists


def _make_qr_base64(url: str) -> str:
    buf = io.BytesIO()
    img = qrcode.make(url, image_factory=PyPNGImage, box_size=8, border=2)
    img.save(buf)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _collect_text_fields(control, out: list):
    if control is None:
        return
    if isinstance(control, ft.TextField):
        out.append(control)
    for attr in ("content", "leading", "trailing", "title", "subtitle"):
        child = getattr(control, attr, None)
        if child is not None:
            _collect_text_fields(child, out)
    for list_attr in ("controls", "actions", "tabs"):
        children = getattr(control, list_attr, None)
        if isinstance(children, list):
            for ch in children:
                _collect_text_fields(ch, out)


def _guess_api_creds(page: ft.Page):
    fields = []
    for c in page.controls:
        _collect_text_fields(c, fields)
    api_id = ""
    api_hash = ""
    for tf in fields:
        val = (tf.value or "").strip()
        lbl = f"{tf.label or ''} {tf.hint_text or ''}".lower()
        if not api_id and (val.isdigit() and 5 <= len(val) <= 12 or "api_id" in lbl or "api id" in lbl):
            if val.isdigit():
                api_id = val
        if not api_hash and (len(val) == 32 and all(ch in "0123456789abcdefABCDEF" for ch in val) or "hash" in lbl):
            if len(val) == 32:
                api_hash = val
    return api_id, api_hash


def _resolve_session_path() -> str:
    path = SESSION_STATE.get("session_path")
    if path:
        return path[:-8] if path.endswith(".session") else path
    base_dir = os.getenv("FLET_APP_STORAGE_DATA") or os.path.expanduser("~/Documents")
    os.makedirs(base_dir, exist_ok=True)
    return os.path.join(base_dir, "telepulse")


def attach_qr_login_overlay(page: ft.Page, restart_callback):
    active_task = {"task": None, "client": None}

    api_id_input = ft.TextField(
        label="API ID",
        hint_text="Например: 12345678",
        keyboard_type=ft.KeyboardType.NUMBER,
        border_radius=12,
        text_size=14,
    )
    api_hash_input = ft.TextField(
        label="API Hash",
        hint_text="32 символа с my.telegram.org",
        border_radius=12,
        text_size=14,
    )
    password_input = ft.TextField(
        label="Облачный пароль (2FA)",
        password=True,
        can_reveal_password=True,
        border_radius=12,
        visible=False,
    )
    status_text = ft.Text(
        "Введи API ID и API Hash (если не подставились) и нажми кнопку ниже.",
        size=13,
        color="#CCCCCC",
        text_align=ft.TextAlign.CENTER,
    )
    qr_image = ft.Image(
        src_base64="",
        width=220,
        height=220,
        visible=False,
    )
    qr_frame = ft.Container(
        content=qr_image,
        bgcolor="#FFFFFF",
        padding=ft.padding.all(10),
        border_radius=16,
        alignment=ft.alignment.center,
        visible=False,
    )

    async def _cleanup_client():
        cl = active_task.get("client")
        active_task["client"] = None
        if cl is not None:
            try:
                await cl.disconnect()
            except Exception:
                pass

    def _close_modal(e=None):
        t = active_task.get("task")
        if t is not None and not t.done():
            t.cancel()
        page.run_task(_cleanup_client)
        modal_backdrop.visible = False
        page.update()

    async def _qr_worker():
        raw_id = (api_id_input.value or "").strip()
        raw_hash = (api_hash_input.value or "").strip()
        if not raw_id.isdigit() or len(raw_hash) < 16:
            status_text.value = "Укажи корректные числовой API ID и API Hash."
            status_text.color = "#FF6B6B"
            page.update()
            return

        await _cleanup_client()
        prev_client = SESSION_STATE.get("client")
        if prev_client is not None:
            try:
                await prev_client.disconnect()
            except Exception:
                pass

        session_base = _resolve_session_path()
        os.makedirs(os.path.dirname(os.path.abspath(session_base)), exist_ok=True)

        status_text.value = "Подключение к Telegram..."
        status_text.color = "#FFD166"
        password_input.visible = False
        submit_2fa_btn.visible = False
        page.update()

        client = TelegramClient(session_base, int(raw_id), raw_hash)
        active_task["client"] = client

        try:
            await client.connect()
            if await client.is_user_authorized():
                await client.disconnect()
                modal_backdrop.visible = False
                floating_pill.visible = False
                await restart_callback()
                return

            qr = await client.qr_login()
            while True:
                qr_image.src_base64 = _make_qr_base64(qr.url)
                qr_image.visible = True
                qr_frame.visible = True
                status_text.value = (
                    "Отсканируй QR в Telegram:\n"
                    "Настройки → Устройства → Подключить устройство\n"
                    "(код обновляется автоматически)"
                )
                status_text.color = "#A8E6CF"
                page.update()

                try:
                    await qr.wait(timeout=25)
                    break
                except asyncio.TimeoutError:
                    await qr.recreate()
                except SessionPasswordNeededError:
                    qr_frame.visible = False
                    password_input.visible = True
                    submit_2fa_btn.visible = True
                    status_text.value = "Включена двухэтапная аутентификация. Введи облачный пароль:"
                    status_text.color = "#FFD166"
                    page.update()
                    return

            status_text.value = "Вход выполнен! Открываем чаты..."
            status_text.color = "#06D6A0"
            page.update()
            await client.disconnect()
            active_task["client"] = None
            modal_backdrop.visible = False
            floating_pill.visible = False
            await restart_callback()
        except asyncio.CancelledError:
            pass
        except Exception as ex:
            status_text.value = f"Ошибка QR-входа: {ex}"
            status_text.color = "#FF6B6B"
            page.update()

    async def _submit_2fa():
        cl = active_task.get("client")
        pwd = password_input.value or ""
        if cl is None or not pwd:
            return
        try:
            status_text.value = "Проверка пароля..."
            status_text.color = "#FFD166"
            page.update()
            await cl.sign_in(password=pwd)
            await cl.disconnect()
            active_task["client"] = None
            modal_backdrop.visible = False
            floating_pill.visible = False
            await restart_callback()
        except Exception as ex:
            status_text.value = f"Неверный пароль или ошибка: {ex}"
            status_text.color = "#FF6B6B"
            page.update()

    def _start_qr(e=None):
        t = active_task.get("task")
        if t is not None and not t.done():
            t.cancel()
        active_task["task"] = page.run_task(_qr_worker)

    submit_2fa_btn = ft.ElevatedButton(
        "Подтвердить пароль",
        on_click=lambda e: page.run_task(_submit_2fa),
        visible=False,
    )

    modal_card = ft.Container(
        width=340,
        bgcolor="#1C1C1E",
        border_radius=20,
        padding=ft.padding.all(18),
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("Вход в Telegram по QR", size=17, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                        ft.IconButton(icon=ft.Icons.CLOSE, icon_color="#AAAAAA", on_click=_close_modal),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                api_id_input,
                api_hash_input,
                qr_frame,
                password_input,
                submit_2fa_btn,
                status_text,
                ft.ElevatedButton(
                    "Сгенерировать QR-код",
                    icon=ft.Icons.QR_CODE_2,
                    on_click=_start_qr,
                    width=300,
                ),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
            tight=True,
        ),
    )

    modal_backdrop = ft.Container(
        content=modal_card,
        bgcolor="#CC000000",
        alignment=ft.alignment.center,
        expand=True,
        visible=False,
    )

    def _open_modal(e):
        guessed_id, guessed_hash = _guess_api_creds(page)
        if guessed_id and not api_id_input.value:
            api_id_input.value = guessed_id
        if guessed_hash and not api_hash_input.value:
            api_hash_input.value = guessed_hash
        modal_backdrop.visible = True
        page.update()
        if api_id_input.value and api_hash_input.value:
            _start_qr()

    def _hide_pill(e):
        floating_pill.visible = False
        page.update()

    floating_pill = ft.Container(
        top=52,
        right=14,
        bgcolor="#2481CC",
        border_radius=20,
        padding=ft.padding.symmetric(horizontal=12, vertical=6),
        content=ft.Row(
            [
                ft.GestureDetector(
                    on_tap=_open_modal,
                    content=ft.Row(
                        [
                            ft.Icon(ft.Icons.QR_CODE_2, color="#FFFFFF", size=18),
                            ft.Text("QR-вход", color="#FFFFFF", size=13, weight=ft.FontWeight.BOLD),
                        ],
                        spacing=6,
                        tight=True,
                    ),
                ),
                ft.GestureDetector(
                    on_tap=_hide_pill,
                    content=ft.Icon(ft.Icons.CLOSE, color="#D0E8FF", size=16),
                ),
            ],
            spacing=8,
            tight=True,
        ),
    )

    page.overlay.extend([floating_pill, modal_backdrop])
    page.update()
