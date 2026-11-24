import asyncio
import gc
import time
import flet as ft


_PICKER_PATCHED = False


def patch_file_picker_for_gallery():
    """Добавляет выбор 'Фото / Видео (Галерея iOS)' vs 'Документ (Файлы)' при нажатии на скрепку."""
    global _PICKER_PATCHED
    if _PICKER_PATCHED:
        return
    _PICKER_PATCHED = True

    orig_pick = ft.FilePicker.pick_files

    def _wrapped_pick_files(
        self,
        dialog_title=None,
        initial_directory=None,
        file_type=ft.FilePickerFileType.ANY,
        allowed_extensions=None,
        allow_multiple=False,
        _tp_direct=False,
    ):
        page = getattr(self, "page", None)
        if _tp_direct or page is None or file_type in (ft.FilePickerFileType.IMAGE, ft.FilePickerFileType.VIDEO, ft.FilePickerFileType.MEDIA):
            return orig_pick(
                self,
                dialog_title=dialog_title,
                initial_directory=initial_directory,
                file_type=file_type,
                allowed_extensions=allowed_extensions,
                allow_multiple=allow_multiple,
            )

        def _close_sheet(e=None):
            if sheet_backdrop in page.overlay:
                page.overlay.remove(sheet_backdrop)
            page.update()

        def _pick_gallery(e=None):
            _close_sheet()
            orig_pick(
                self,
                dialog_title=dialog_title or "Фото или видео",
                file_type=ft.FilePickerFileType.MEDIA,
                allow_multiple=allow_multiple,
            )

        def _pick_files(e=None):
            _close_sheet()
            orig_pick(
                self,
                dialog_title=dialog_title or "Выбрать файл",
                initial_directory=initial_directory,
                file_type=ft.FilePickerFileType.ANY,
                allowed_extensions=allowed_extensions,
                allow_multiple=allow_multiple,
            )

        photo_ico = getattr(ft.Icons, "PHOTO_LIBRARY_ROUNDED", getattr(ft.Icons, "PHOTO", "photo"))
        doc_ico = getattr(ft.Icons, "INSERT_DRIVE_FILE_ROUNDED", getattr(ft.Icons, "DESCRIPTION", "description"))

        card = ft.Container(
            width=300,
            bgcolor="#1C1C1E",
            border_radius=18,
            padding=ft.padding.all(16),
            content=ft.Column(
                [
                    ft.Text("Что отправить?", size=16, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                    ft.ElevatedButton(
                        "Фото или видео (Галерея)",
                        icon=photo_ico,
                        on_click=_pick_gallery,
                        width=268,
                    ),
                    ft.ElevatedButton(
                        "Файл (Файлы iOS)",
                        icon=doc_ico,
                        on_click=_pick_files,
                        width=268,
                    ),
                    ft.TextButton("Отмена", on_click=_close_sheet),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
                tight=True,
            ),
        )

        sheet_backdrop = ft.Container(
            content=card,
            bgcolor="#AA000000",
            alignment=ft.alignment.center,
            expand=True,
            on_click=_close_sheet,
        )
        page.overlay.append(sheet_backdrop)
        page.update()

    ft.FilePicker.pick_files = _wrapped_pick_files


def _iter_controls(root):
    if root is None:
        return
    if isinstance(root, (list, tuple)):
        for item in root:
            yield from _iter_controls(item)
        return
    yield root
    inner = getattr(root, "content", None)
    if inner is not None:
        yield from _iter_controls(inner)
    children = getattr(root, "controls", None)
    if children:
        yield from _iter_controls(children)


async def dismiss_ios_keyboard(page: ft.Page):
    """Принудительно сворачивает клавиатуру iOS на любом экране и в любой модалке."""
    toggled = []
    for ctrl in list(_iter_controls(page.controls)) + list(_iter_controls(page.overlay)):
        if isinstance(ctrl, ft.TextField):
            if hasattr(ctrl, "blur"):
                try:
                    ctrl.blur()
                except Exception:
                    pass
            if not getattr(ctrl, "disabled", False):
                ctrl.disabled = True
                toggled.append(ctrl)
    if toggled:
        page.update()
        await asyncio.sleep(0.06)
        for ctrl in toggled:
            ctrl.disabled = False
        page.update()


def _find_refresh_callbacks(page: ft.Page):
    """Ищет кнопки обновления списка чатов в дереве интерфейса."""
    callbacks = []
    for ctrl in _iter_controls(page.controls):
        ico = str(getattr(ctrl, "icon", "") or "").lower()
        tip = str(getattr(ctrl, "tooltip", "") or "").lower()
        cb = getattr(ctrl, "on_click", None)
        if cb and ("refresh" in ico or "sync" in ico or "обнов" in tip):
            callbacks.append((ctrl, cb))
    return callbacks


def _trigger_ui_refresh(page: ft.Page):
    for ctrl, cb in _find_refresh_callbacks(page):
        try:
            class _FakeEvt:
                control = ctrl
            res = cb(_FakeEvt())
            if asyncio.iscoroutine(res):
                page.run_task(lambda r=res: r)
            break
        except Exception:
            pass
    try:
        page.update()
    except Exception:
        pass


def _find_telethon_client():
    try:
        from telethon import TelegramClient
        for obj in gc.get_objects():
            if isinstance(obj, TelegramClient):
                return obj
    except Exception:
        pass
    return None


def attach_telepulse_fixes(page: ft.Page):
    if getattr(page, "_tp_fixes_v122_attached", False):
        return
    page._tp_fixes_v122_attached = True

    # 1. Кнопка скрытия клавиатуры в верхней панели (всегда поверх клавиатуры)
    kb_icon = getattr(ft.Icons, "KEYBOARD_HIDE_ROUNDED", getattr(ft.Icons, "KEYBOARD_HIDE", "keyboard_hide"))

    def _on_kb_tap(e=None):
        page.run_task(dismiss_ios_keyboard, page)

    kb_btn = ft.Container(
        top=52,
        left=108,
        width=36,
        height=36,
        border_radius=18,
        bgcolor="#CC2C2C2E",
        alignment=ft.alignment.center,
        tooltip="Скрыть клавиатуру",
        on_click=_on_kb_tap,
        content=ft.Icon(kb_icon, color="#FFFFFF", size=19),
    )

    # 2. Невидимая зона свайпа вниз по шапке для закрытия клавиатуры
    def _on_swipe_down(e):
        vel = getattr(e, "primary_velocity", 0) or 0
        if vel > 120:
            page.run_task(dismiss_ios_keyboard, page)

    swipe_zone = ft.Container(
        top=44,
        left=152,
        right=140,
        height=44,
        content=ft.GestureDetector(on_vertical_drag_end=_on_swipe_down),
    )

    page.overlay.append(swipe_zone)
    page.overlay.append(kb_btn)
    page.update()

    # 3. Живое автообновление чатов по событиям Telethon + возврат из фона iOS
    rt_state = {"last_refresh": 0.0, "bound_client_id": None}

    def _debounced_refresh():
        now = time.monotonic()
        if now - rt_state["last_refresh"] < 1.5:
            return
        rt_state["last_refresh"] = now
        _trigger_ui_refresh(page)

    async def _realtime_sync_loop():
        from telethon import events

        for _ in range(120):
            client = _find_telethon_client()
            if client is not None and id(client) != rt_state["bound_client_id"]:
                try:
                    if client.is_connected() and await client.is_user_authorized():
                        rt_state["bound_client_id"] = id(client)

                        @client.on(events.NewMessage())
                        async def _on_new_msg(event):
                            _debounced_refresh()

                        @client.on(events.MessageEdited())
                        async def _on_edit_msg(event):
                            _debounced_refresh()

                        @client.on(events.MessageDeleted())
                        async def _on_del_msg(event):
                            _debounced_refresh()

                        # Периодический catch_up для iOS после сворачивания
                        while True:
                            await asyncio.sleep(15)
                            try:
                                if not client.is_connected():
                                    await client.connect()
                                await client.catch_up()
                            except Exception:
                                pass
                except Exception:
                    pass
            await asyncio.sleep(1.5)

    page.run_task(_realtime_sync_loop)

    # Обновление при возврате в приложение на iPhone
    orig_lifecycle = getattr(page, "on_app_lifecycle_state_change", None)

    def _on_lifecycle(e):
        if orig_lifecycle:
            try:
                orig_lifecycle(e)
            except Exception:
                pass
        if "RESUMED" in str(getattr(e, "data", "")).upper():
            async def _resume_sync():
                cl = _find_telethon_client()
                if cl is not None:
                    try:
                        if not cl.is_connected():
                            await cl.connect()
                        await cl.catch_up()
                    except Exception:
                        pass
                _debounced_refresh()
            page.run_task(_resume_sync)

    page.on_app_lifecycle_state_change = _on_lifecycle
