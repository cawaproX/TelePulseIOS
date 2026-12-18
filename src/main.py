import ast
import asyncio
import importlib
import inspect
import logging
import os
import shutil
import sys
import traceback
import flet as ft


def _ota_dir() -> str:
    base = os.getenv("FLET_APP_STORAGE_DATA") or os.path.expanduser("~/Documents")
    return os.path.join(base, "ota_current")


def _activate_ota_path():
    od = _ota_dir()
    if os.path.isdir(od):
        if od in sys.path:
            sys.path.remove(od)
        sys.path.insert(0, od)


def _purge_hot_modules():
    for name in ("app_core", "qr_auth", "deepseek_client", "profile_panel", "ota_updater"):
        sys.modules.pop(name, None)
    importlib.invalidate_caches()


def _install_flet_028_compat():
    pairs = [
        ("Padding", "padding", ["only", "all", "symmetric"]),
        ("Margin", "margin", ["only", "all", "symmetric"]),
        ("BorderRadius", "border_radius", ["all", "only", "horizontal", "vertical"]),
        ("Border", "border", ["all", "only", "symmetric"]),
    ]
    for cls_name, mod_name, methods in pairs:
        cls = getattr(ft, cls_name, None)
        mod = getattr(ft, mod_name, None)
        if cls is not None and mod is not None:
            for m in methods:
                if not hasattr(cls, m) and hasattr(mod, m):
                    try:
                        setattr(cls, m, staticmethod(getattr(mod, m)))
                    except Exception:
                        pass
            if not hasattr(cls, "zero") and hasattr(mod, "all"):
                try:
                    setattr(cls, "zero", staticmethod(lambda fn=mod.all: fn(0)))
                except Exception:
                    pass

    align_cls = getattr(ft, "Alignment", None)
    align_mod = getattr(ft, "alignment", None)
    if align_cls is not None and align_mod is not None:
        for attr in dir(align_mod):
            if attr.startswith("_"):
                continue
            val = getattr(align_mod, attr)
            for target_name in (attr, attr.upper()):
                if not hasattr(align_cls, target_name):
                    try:
                        setattr(align_cls, target_name, val)
                    except Exception:
                        pass

    if not hasattr(ft, "run"):
        setattr(ft, "run", ft.app)

    aliases = [
        ("Button", "ElevatedButton"),
        ("BoxFit", "ImageFit"),
        ("ControlState", "MaterialState"),
        ("Icons", "icons"),
        ("icons", "Icons"),
        ("Colors", "colors"),
        ("colors", "Colors"),
    ]
    for new_name, old_name in aliases:
        if not hasattr(ft, new_name) and hasattr(ft, old_name):
            try:
                setattr(ft, new_name, getattr(ft, old_name))
            except Exception:
                pass


def _install_page_compat(page: ft.Page):
    if not hasattr(page, "show_dialog") and hasattr(page, "open"):
        page.show_dialog = page.open
    if not hasattr(page, "pop_dialog") and hasattr(page, "close"):
        page.pop_dialog = page.close


def _install_runtime_error_popup(page: ft.Page):
    shown = {"active": False}

    def _show_error(title: str, details: str):
        if shown["active"]:
            return
        shown["active"] = True

        def _dismiss(e=None):
            shown["active"] = False
            if err_box in page.overlay:
                page.overlay.remove(err_box)
            page.update()

        err_box = ft.Container(
            content=ft.Container(
                width=340,
                bgcolor="#2B1111",
                border_radius=16,
                padding=ft.padding.all(14),
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text(title, color="#FF6B6B", size=15, weight=ft.FontWeight.BOLD),
                                ft.IconButton(icon=ft.Icons.CLOSE, icon_color="#FFFFFF", on_click=_dismiss),
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        ),
                        ft.Container(
                            height=260,
                            content=ft.Column(
                                [ft.Text(details, color="#FFFFFF", size=11, selectable=True)],
                                scroll=ft.ScrollMode.AUTO,
                            ),
                        ),
                    ],
                    tight=True,
                    spacing=6,
                ),
            ),
            bgcolor="#AA000000",
            alignment=ft.alignment.center,
            expand=True,
        )
        page.overlay.append(err_box)
        page.update()

    try:
        loop = asyncio.get_running_loop()

        def _loop_err_handler(_loop, context):
            exc = context.get("exception")
            if exc is not None:
                tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
                _show_error("Ошибка при действии:", tb)

        loop.set_exception_handler(_loop_err_handler)
    except Exception:
        pass

    class _LogErrHandler(logging.Handler):
        def emit(self, record):
            if record.levelno >= logging.ERROR and record.exc_info:
                tb = "".join(traceback.format_exception(*record.exc_info))
                _show_error("Ошибка интерфейса:", tb)

    root_logger = logging.getLogger()
    if not any(isinstance(h, _LogErrHandler) for h in root_logger.handlers):
        root_logger.addHandler(_LogErrHandler())


def _install_asyncio_threadsafe_shim(loop):
    if getattr(asyncio, "_tp_create_task_patched", False):
        return
    orig_create_task = asyncio.create_task

    def _safe_create_task(coro, *, name=None, context=None):
        try:
            asyncio.get_running_loop()
            if context is not None:
                return orig_create_task(coro, name=name, context=context)
            return orig_create_task(coro, name=name)
        except RuntimeError:
            return asyncio.run_coroutine_threadsafe(coro, loop)

    asyncio.create_task = _safe_create_task
    asyncio._tp_create_task_patched = True


async def _boot(page: ft.Page):
    _install_flet_028_compat()
    _install_page_compat(page)
    _install_runtime_error_popup(page)
    _install_asyncio_threadsafe_shim(asyncio.get_running_loop())

    async def _launch_core():
        # Закрываем старый клиент перед горячей перезагрузкой, чтобы не заблокировать .session
        old_qr = sys.modules.get("qr_auth")
        if old_qr is not None:
            old_cl = old_qr.SESSION_STATE.get("client")
            if old_cl is not None:
                try:
                    await old_cl.disconnect()
                except Exception:
                    pass

        _purge_hot_modules()
        _activate_ota_path()

        import qr_auth
        import profile_panel
        import ota_updater

        ota_updater.attach_ota_startup_check(page, _launch_core)
        qr_auth.install_session_tracker()

        try:
            from telethon import TelegramClient
            if not getattr(TelegramClient, "_tp_patched", False):
                orig_init = TelegramClient.__init__

                def _wrapped_init(self, session, *args, **kwargs):
                    if isinstance(session, str):
                        qr_auth.SESSION_STATE["session_path"] = session
                    qr_auth.SESSION_STATE["client"] = self
                    return orig_init(self, session, *args, **kwargs)

                TelegramClient.__init__ = _wrapped_init
                TelegramClient._tp_patched = True
        except Exception:
            pass

        captured = {}
        orig_app = ft.app
        orig_run = getattr(ft, "run", None)

        def _fake_app(*args, **kwargs):
            target = kwargs.get("target") or (args[0] if args else None)
            captured["target"] = target

        ft.app = _fake_app
        if orig_run is not None:
            ft.run = _fake_app

        try:
            import app_core
            app_core._TP_OTA_RELOAD = _launch_core

            target = captured.get("target") or getattr(app_core, "main", None)
            if not target:
                raise RuntimeError("Функция main(page) не найдена в app_core.py")

            page.clean()
            page.overlay.clear()
            if inspect.iscoroutinefunction(target):
                await target(page)
            else:
                res = target(page)
                if inspect.isawaitable(res):
                    await res

            ota_updater.attach_ota_startup_check(page, _launch_core)
            if getattr(page, "_tp_ui_build_failed", False):
                return
            page._tp_ui_build_failed = False
            hide_qr = qr_auth.attach_qr_login_overlay(page, _launch_core)
            profile_panel.attach_profile_and_ai_overlay(
                page,
                on_authorized_callback=hide_qr,
                reload_callback=_launch_core,
            )
        finally:
            ft.app = orig_app
            if orig_run is not None:
                ft.run = orig_run

    async def _retry_ota():
        try:
            import ota_updater
            result = await ota_updater.check_for_updates()
            if not result.get("ok"):
                raise RuntimeError(result.get("error", "Не удалось проверить OTA"))
            if not result.get("has_update"):
                page.add(ft.Text(f"Установлена последняя версия v{result.get('local_version', '?')}.", color="white", size=12))
                page.update()
                return
            downloaded = await ota_updater.download_update(result)
            if not downloaded.get("ok"):
                raise RuntimeError(downloaded.get("error", "Не удалось загрузить OTA"))
            installed = ota_updater.install_staged_update()
            if not installed.get("ok"):
                raise RuntimeError(installed.get("error", "Не удалось установить OTA"))
            await _launch_core()
        except Exception:
            page.add(ft.Text(traceback.format_exc(), color="white", size=12, selectable=True))
            page.update()

    try:
        await _launch_core()
    except Exception:
        # Автооткат, если упало именно OTA-обновление
        od = _ota_dir()
        if os.path.isdir(od):
            shutil.rmtree(od, ignore_errors=True)
            try:
                await _launch_core()
                return
            except Exception:
                pass

        error_details = traceback.format_exc()
        page.bgcolor = "#111111"
        page.scroll = ft.ScrollMode.AUTO
        page.clean()

        def _check_ota_from_error(e=None):
            page.run_task(_retry_ota)

        try:
            error_content = ft.Column(
                expand=True,
                scroll=ft.ScrollMode.AUTO,
                controls=[
                    ft.Text("Ошибка запуска на iOS:", color="red", size=18, weight=ft.FontWeight.BOLD),
                    ft.Text(error_details, color="white", size=12, selectable=True),
                    (getattr(ft, "ElevatedButton", None) or getattr(ft, "Button"))("Обновить OTA", on_click=_check_ota_from_error),
                ],
            )
            page.add(ft.SafeArea(expand=True, content=error_content))
        except Exception:
            page.add(ft.Text(error_details, color="white", size=12, selectable=True))
        page.update()


if __name__ == "__main__":
    ft.app(target=_boot)
