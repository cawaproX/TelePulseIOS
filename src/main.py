import inspect
import traceback
import flet as ft

async def _boot(page: ft.Page):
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

        target = captured.get("target") or getattr(app_core, "main", None)
        if not target:
            raise RuntimeError("Функция main(page) не найдена в app_core.py")

        if inspect.iscoroutinefunction(target):
            await target(page)
        else:
            res = target(page)
            if inspect.isawaitable(res):
                await res
    except Exception:
        page.bgcolor = "#111111"
        page.scroll = ft.ScrollMode.AUTO
        page.clean()
        page.add(
            ft.SafeArea(
                ft.Column([
                    ft.Text("Ошибка запуска на iOS:", color="red", size=18, weight=ft.FontWeight.BOLD),
                    ft.Text(traceback.format_exc(), color="white", size=12, selectable=True),
                ])
            )
        )
        page.update()
    finally:
        ft.app = orig_app
        if orig_run is not None:
            ft.run = orig_run

if __name__ == "__main__":
    ft.app(target=_boot)
