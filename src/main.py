import ast
import inspect
import os
import traceback
import flet as ft


def _install_flet_028_compat():
    # 1. Мост для Padding, Margin, BorderRadius, Border (Flet 1.0 -> Flet 0.28.3)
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

    # 2. Мост для ft.Alignment.CENTER / TOP_LEFT / ... -> ft.alignment.center / top_left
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

    # 0. Алиас ft.run -> ft.app для Flet 0.28.3
    if not hasattr(ft, "run"):
        setattr(ft, "run", ft.app)

    # 3. Переименованные классы/перечисления между Flet 0.28.3 и Flet 1.0
    aliases = [
        ("BoxFit", "ImageFit"),
        ("ControlState", "MaterialState"),
        ("Icons", "icons"),
        ("Colors", "colors"),
    ]
    for new_name, old_name in aliases:
        if not hasattr(ft, new_name) and hasattr(ft, old_name):
            try:
                setattr(ft, new_name, getattr(ft, old_name))
            except Exception:
                pass


def _audit_all_flet_calls(app_path: str) -> list[str]:
    with open(app_path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=app_path)

    errors = []
    seen = set()

    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        chain = []
        cur = node
        while isinstance(cur, ast.Attribute):
            chain.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name) and cur.id == "ft":
            chain.reverse()
            obj = ft
            for idx, part in enumerate(chain):
                if not hasattr(obj, part):
                    path_str = "ft." + ".".join(chain[: idx + 1])
                    key = (node.lineno, path_str)
                    if key not in seen:
                        seen.add(key)
                        errors.append(f"Строка {node.lineno}: нет {path_str}")
                    break
                obj = getattr(obj, part)

    errors.sort(key=lambda s: int(s.split()[1].rstrip(":")))
    return errors


async def _boot(page: ft.Page):
    _install_flet_028_compat()

    app_core_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_core.py")
    if os.path.exists(app_core_path):
        issues = _audit_all_flet_calls(app_core_path)
        if issues:
            page.bgcolor = "#111111"
            page.scroll = ft.ScrollMode.AUTO
            page.clean()
            page.add(
                ft.SafeArea(
                    ft.Column([
                        ft.Text(
                            f"Найдено несовместимостей с Flet 0.28.3: {len(issues)}",
                            color="orange",
                            size=18,
                            weight=ft.FontWeight.BOLD,
                        ),
                        ft.Text("\n".join(issues), color="white", size=13, selectable=True),
                    ])
                )
            )
            page.update()
            return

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
