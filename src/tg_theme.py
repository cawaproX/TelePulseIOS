import re
import flet as ft

BG_OLED = "#000000"
CARD_BG = "#1C1C1E"
GLASS_BG = "#CC1C1C1E"
GLASS_BORDER = "#38383A"
ACCENT_PINK = "#FF4D8D"
MSG_OUT_GRADIENT = ["#8E244D", "#C85A53"]
MSG_IN_BG = "#1E1E20"


def _padding_method(name):
    padding_cls = getattr(ft, "Padding", None)
    method = getattr(padding_cls, name, None) if padding_cls else None
    return method or getattr(ft.padding, name)


def _alignment_center():
    alignment_cls = getattr(ft, "Alignment", None)
    center = getattr(alignment_cls, "CENTER", None) if alignment_cls else None
    if center is not None:
        return center
    alignment_module = getattr(ft, "alignment", None)
    center = getattr(alignment_module, "center", None) if alignment_module else None
    return center if center is not None else alignment_cls(0, 0)


def _padding_only(**kwargs):
    return _padding_method("only")(**kwargs)


def _padding_symmetric(**kwargs):
    return _padding_method("symmetric")(**kwargs)


def _padding_all(value):
    return _padding_method("all")(value)


def _border_all(*args):
    border_cls = getattr(ft, "Border", None)
    method = getattr(border_cls, "all", None) if border_cls else None
    return method(*args) if method else ft.border.all(*args)


def glass_pill(content, padding=None, on_click=None, radius=30, expand=None, **kwargs):
    border = kwargs.pop("border", ft.border.all(0.8, "#6EFFFFFF"))
    bgcolor = kwargs.pop("bgcolor", None)
    gradient = kwargs.pop(
        "gradient",
        ft.LinearGradient(
            colors=["#26FFFFFF", "#0F1C1C1E", "#1AFFFFFF"],
            begin=ft.alignment.top_left,
            end=ft.alignment.bottom_right,
        ),
    )
    return ft.Container(
        content=content,
        padding=padding,
        on_click=on_click,
        expand=expand,
        bgcolor=bgcolor,
        gradient=gradient,
        border=border,
        border_radius=radius,
        **kwargs,
    )


def get_top_inset(page):
    ratio = float(page.height or 0) / max(float(page.width or 0), 1)
    if ratio >= 2.12:
        return 60
    if ratio >= 1.95:
        return 48
    return 24


def ios_settings_row(title, icon, icon_bg, value="", on_click=None):
    return ft.Container(
        content=ft.Row(
            controls=[
                ft.Container(
                    content=ft.Icon(icon, color=ft.Colors.WHITE, size=17),
                    width=28,
                    height=28,
                    alignment=_alignment_center(),
                    bgcolor=icon_bg,
                    border_radius=7,
                ),
                ft.Text(title, color=ft.Colors.WHITE, expand=True),
                ft.Text(value, color="#8E8E93") if value else ft.Container(),
                ft.Text(">", color="#636366", size=20),
            ],
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        padding=_padding_symmetric(horizontal=14, vertical=10),
        on_click=on_click,
    )


def ios_settings_group(rows):
    controls = []
    for index, row in enumerate(rows):
        if index:
            controls.append(
                ft.Container(
                    content=ft.Divider(height=1, thickness=0.5, color="#38383A"),
                    padding=_padding_only(left=54),
                )
            )
        controls.append(row)
    return ft.Container(
        content=ft.Column(controls=controls, spacing=0),
        bgcolor=CARD_BG,
        border_radius=14,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
    )


def tg_chat_tile(avatar, title, subtitle, time_str, unread=0, pinned=False, muted=False, on_click=None):
    badge_bg = "#3A3A3C" if muted else "#FF3B6B"
    trailing = [ft.Text(time_str, size=12, color="#8E8E93")]
    if pinned:
        trailing.append(ft.Icon(ft.Icons.PUSH_PIN, size=14, color="#8E8E93"))
    if unread:
        trailing.append(
            ft.Container(
                content=ft.Text(str(unread), size=11, color=ft.Colors.WHITE, weight=ft.FontWeight.BOLD),
                bgcolor=badge_bg,
                border_radius=12,
                padding=_padding_method("symmetric")(horizontal=7, vertical=3),
            )
        )
    return ft.Container(
        content=ft.Column(
            controls=[
                ft.Row(
                    controls=[
                        ft.Container(
                            content=avatar,
                            width=54,
                            height=54,
                            border_radius=27,
                            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                            alignment=_alignment_center(),
                        ),
                        ft.Column(
                            controls=[
                                ft.Row(
                                    controls=[
                                        ft.Text(title, color=ft.Colors.WHITE, weight=ft.FontWeight.W_600, expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                                        ft.Row(controls=trailing, spacing=6, tight=True),
                                    ],
                                    spacing=8,
                                ),
                                ft.Text(subtitle, color="#8E8E93", size=14, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                            ],
                            spacing=4,
                            expand=True,
                        ),
                    ],
                    spacing=12,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Container(
                    content=ft.Divider(height=1, thickness=0.5, color="#242428" if pinned else "#38383A"),
                    padding=_padding_only(left=66),
                ),
            ],
            spacing=0,
        ),
        padding=_padding_only(left=12, top=7, right=12),
        bgcolor="#121214" if pinned else "#00000000",
        border=None,
        on_click=on_click,
    )


def render_tg_markdown(text):
    pattern = re.compile(r"\*\*(.+?)\*\*|\[([^\]]+)\]\((https?://[^\s)]+)\)")
    spans = []
    position = 0
    for match in pattern.finditer(text or ""):
        if match.start() > position:
            spans.append(ft.TextSpan((text or "")[position:match.start()]))
        if match.group(1) is not None:
            spans.append(
                ft.TextSpan(
                    match.group(1),
                    style=ft.TextStyle(weight=ft.FontWeight.BOLD),
                )
            )
        else:
            spans.append(
                ft.TextSpan(
                    match.group(2),
                    url=match.group(3),
                    style=ft.TextStyle(color=ACCENT_PINK, decoration=ft.TextDecoration.UNDERLINE),
                )
            )
        position = match.end()
    if position < len(text or ""):
        spans.append(ft.TextSpan((text or "")[position:]))
    return ft.Text(spans=spans)
