import asyncio
import base64
import gc
import importlib
import io
import sys
import flet as ft

_IMAGE_FIT = getattr(ft, "BoxFit", getattr(ft, "ImageFit", None))
_IMAGE_FIT_COVER = getattr(_IMAGE_FIT, "COVER", None) if _IMAGE_FIT else None
_ELEVATED_BUTTON = getattr(ft, "ElevatedButton", getattr(ft, "Button", None))


def _dropdown_change_kwargs(handler):
    return {"on_change": handler}


def _padding_all(value):
    padding_cls = getattr(ft, "Padding", None)
    method = getattr(padding_cls, "all", None) if padding_cls else None
    if method:
        return method(value)
    return ft.padding.all(value)


def _alignment_center():
    alignment_cls = getattr(ft, "Alignment", None)
    center = getattr(alignment_cls, "CENTER", None) if alignment_cls else None
    if center is not None:
        return center
    alignment_module = getattr(ft, "alignment", None)
    center = getattr(alignment_module, "center", None) if alignment_module else None
    return center if center is not None else alignment_cls(0, 0)


for _mod_name in ("archive_buffer", "tg_metadata", "realtime_engine", "deepseek_client"):
    if _mod_name in sys.modules:
        try:
            importlib.reload(sys.modules[_mod_name])
        except Exception:
            pass

from deepseek_client import (
    ask_deepseek,
    fetch_available_models,
    fetch_remote_balance_async,
    get_model_cost_hint,
    load_deepseek_config,
    save_deepseek_config,
)
from ota_updater import (
    check_for_updates,
    download_update,
    get_local_version,
    install_staged_update,
)
from qr_auth import SESSION_STATE
from realtime_engine import (
    open_deleted_archive_modal,
    open_notify_settings_modal,
    start_realtime_engine,
)


def _find_active_client():
    cl = SESSION_STATE.get("client")
    if cl is not None:
        return cl
    try:
        from telethon import TelegramClient
        for obj in gc.get_objects():
            if isinstance(obj, TelegramClient):
                SESSION_STATE["client"] = obj
                return obj
    except Exception:
        pass
    return None


def attach_profile_and_ai_overlay(page: ft.Page, on_authorized_callback=None, reload_callback=None):
    state = {
        "me": None,
        "manifest": None,
    }

    big_avatar_slot = ft.Container(
        width=70,
        height=70,
        border_radius=35,
        bgcolor="#2C2C2E",
        alignment=_alignment_center(),
        content=ft.Icon(ft.Icons.PERSON, color="#FFFFFF", size=34),
    )

    name_text = ft.Text("Профиль Telegram", size=17, weight=ft.FontWeight.BOLD, color="#FFFFFF")
    meta_text = ft.Text("Загружаю дополнительные данные…", size=12, color="#AAAAAA", text_align=ft.TextAlign.CENTER)
    profile_tabs = ft.Row(alignment=ft.MainAxisAlignment.CENTER, spacing=6, controls=[ft.Text(label, size=10, color="#AAAAAA") for label in ("Подарки", "Медиа", "Файлы", "Ссылки")])

    # --- Блок AI / DeepSeek (VoidLuv / OpenAI-совместимый шлюз) ---
    cfg = load_deepseek_config()
    ds_url_input = ft.TextField(
        label="API Base URL",
        hint_text="https://api.voidluv.com/v1",
        value=cfg.get("base_url", "https://api.voidluv.com/v1"),
        border_radius=12,
        text_size=12,
    )
    ds_key_input = ft.TextField(
        label="API Token (gw_sk_... / sk-...)",
        hint_text="Вставь ключ от продавца",
        value=cfg.get("api_key", ""),
        password=True,
        can_reveal_password=True,
        border_radius=12,
        text_size=13,
    )

    initial_model = cfg.get("model", "deepseek-v4.1-flash")
    initial_tr_model = cfg.get("transcribe_model", "gemini-2.5-flash")
    tr_model_input = ft.TextField(
        label="Модель расшифровки (ГС / кружки)",
        value=initial_tr_model,
        text_size=13,
    )
    def _on_tr_dd_change(e):
        v = (tr_models_dd.value or "").strip()
        if v:
            tr_model_input.value = v
            page.update()
    tr_models_dd = ft.Dropdown(
        label="Нейросеть для расшифровки (рекомендуется Gemini)",
        value=initial_tr_model,
        **_dropdown_change_kwargs(_on_tr_dd_change),
        options=[
            ft.dropdown.Option("gemini-2.5-flash", "gemini-2.5-flash (Gemini)"),
            ft.dropdown.Option("gemini-2.0-flash", "gemini-2.0-flash (Gemini)"),
            ft.dropdown.Option("whisper-1", "whisper-1 (Whisper)"),
        ],
    )
    ds_model_input = ft.TextField(
        label="Выбранная модель",
        value=initial_model,
        border_radius=12,
        text_size=13,
    )
    model_cost_lbl = ft.Text(
        f"Тариф модели: {get_model_cost_hint(initial_model)}",
        size=11,
        color="#7BC862",
        text_align=ft.TextAlign.CENTER,
    )

    def _on_dropdown_change(e):
        val = (ds_models_dd.value or "").strip()
        if val:
            ds_model_input.value = val
            model_cost_lbl.value = f"Тариф модели: {get_model_cost_hint(val)}"
            page.update()

    def _on_model_text_change(e):
        val = (ds_model_input.value or "").strip()
        model_cost_lbl.value = f"Тариф модели: {get_model_cost_hint(val)}"
        page.update()

    ds_model_input.on_change = _on_model_text_change

    ds_models_dd = ft.Dropdown(
        label="Список моделей сервера (нажми «Загрузить все»)",
        value=initial_model,
        border_radius=12,
        **_dropdown_change_kwargs(_on_dropdown_change),
        options=[
            ft.dropdown.Option("deepseek-v4.1-flash", f"deepseek-v4.1-flash — {get_model_cost_hint('deepseek-v4.1-flash')}"),
            ft.dropdown.Option("deepseek-v4-pro", f"deepseek-v4-pro — {get_model_cost_hint('deepseek-v4-pro')}"),
            ft.dropdown.Option("deepseek-v4-flash", f"deepseek-v4-flash — {get_model_cost_hint('deepseek-v4-flash')}"),
        ],
    )

    def _format_balance_line() -> str:
        c = load_deepseek_config()
        last_t = int(c.get("last_request_tokens") or 0)
        rem_txt = (c.get("remote_balance_text") or "").strip()
        if rem_txt:
            return f"Доступно токенов (сервер): {rem_txt} • посл. запрос: {last_t}"
        budget = int(c.get("token_budget") or 2000000)
        spent = int(c.get("tokens_spent") or 0)
        left = max(0, budget - spent)
        return f"Локальный остаток: {left:,} (расход: {spent:,}, посл.: {last_t})".replace(",", " ")

    balance_lbl = ft.Text(_format_balance_line(), size=12, color="#7BC862", text_align=ft.TextAlign.CENTER)
    balance_url_input = ft.TextField(
        label="Ссылка на баланс (voidluv.com/u/...)",
        value=cfg.get("balance_url", ""),
        text_size=12,
    )
    def _on_read_receipts_toggle(e):
        cur = load_deepseek_config()
        cur["read_receipts"] = bool(read_receipts_sw.value)
        save_deepseek_config(cur)
        ds_status.value = "Отчёт о прочтении: ВКЛ" if cur["read_receipts"] else "Отчёт о прочтении: ВЫКЛ (невидимка)"
        page.update()

    read_receipts_sw = ft.Switch(
        label="👁 Отчёт о прочтении (галочки)",
        value=bool(cfg.get("read_receipts", True)),
        on_change=_on_read_receipts_toggle,
    )

    async def _refresh_balance_worker():
        cur = load_deepseek_config()
        cur["balance_url"] = (balance_url_input.value or "").strip()
        save_deepseek_config(cur)
        res = await fetch_remote_balance_async(cur)
        balance_lbl.value = _format_balance_line()
        if res.get("ok"):
            ds_status.value = f"Баланс обновлён: {res['text']} токенов"
        else:
            ds_status.value = f"Баланс: {res.get('error', 'ошибка')}"
        page.update()

    refresh_bal_btn = _ELEVATED_BUTTON(
        "🔄 Обновить баланс",
        on_click=lambda e: page.run_task(_refresh_balance_worker),
    )
    ds_status = ft.Text("", size=12, color="#AAAAAA", text_align=ft.TextAlign.CENTER)

    # --- Блок OTA-обновлений ---
    ota_status = ft.Text(f"Текущая версия: v{get_local_version()}", size=12, color="#CCCCCC", text_align=ft.TextAlign.CENTER)
    ota_dl_btn = _ELEVATED_BUTTON("Загрузить", visible=False, expand=True)
    ota_inst_btn = _ELEVATED_BUTTON("Установить", visible=False, expand=True)

    def _close_modal(e=None):
        if modal_backdrop in page.overlay:
            page.overlay.remove(modal_backdrop)
        page.update()

    def _save_ds(e=None):
        cur = load_deepseek_config()
        cur.update({
            "base_url": (ds_url_input.value or "https://api.voidluv.com/v1").strip(),
            "api_key": (ds_key_input.value or "").strip(),
            "model": (ds_model_input.value or "deepseek-v4.1-flash").strip(),
            "balance_url": (balance_url_input.value or "").strip(),
            "read_receipts": bool(read_receipts_sw.value),
            "transcribe_model": (tr_model_input.value or "gemini-2.5-flash").strip(),
            "enabled": True,
        })
        save_deepseek_config(cur)
        balance_lbl.value = _format_balance_line()
        ds_status.value = "Настройки ИИ и токен сохранены."
        ds_status.color = "#06D6A0"
        page.update()

    def _reset_counter(e=None):
        cur = load_deepseek_config()
        cur["tokens_spent"] = 0
        cur["last_request_tokens"] = 0
        save_deepseek_config(cur)
        balance_lbl.value = _format_balance_line()
        ds_status.value = "Счётчик расхода токенов сброшен."
        ds_status.color = "#AAAAAA"
        page.update()

    async def _load_all_models_worker():
        _save_ds()
        ds_status.value = "Загрузка списка всех моделей с сервера..."
        ds_status.color = "#FFD166"
        page.update()

        res = await fetch_available_models()
        if res.get("ok"):
            models = res.get("models") or []
            ds_models_dd.options = [
                ft.dropdown.Option(m["id"], f"{m['id']} • {m['hint']}") for m in models
            ]
            tr_sorted = sorted(models, key=lambda x: (0 if "gemini" in x["id"].lower() else (1 if "audio" in x["id"].lower() or "whisper" in x["id"].lower() else 2), x["id"].lower()))
            tr_models_dd.options = [ft.dropdown.Option(m["id"], f"{m['id']} • {m['hint']}") for m in tr_sorted]
            cur_tr = (tr_model_input.value or "").strip()
            if any(m["id"] == cur_tr for m in tr_sorted):
                tr_models_dd.value = cur_tr
            elif tr_sorted:
                tr_models_dd.value = tr_sorted[0]["id"]
            cur_m = (ds_model_input.value or "").strip()
            if any(m["id"] == cur_m for m in models):
                ds_models_dd.value = cur_m
            elif models:
                ds_models_dd.value = models[0]["id"]
            ds_status.value = f"Загружено моделей: {len(models)}. Выбери любую из списка!"
            ds_status.color = "#06D6A0"
        else:
            ds_status.value = f"Ошибка списка моделей: {res.get('error')}"
            ds_status.color = "#FF6B6B"
        page.update()

    async def _test_ds_worker():
        _save_ds()
        ds_status.value = "Проверка токена и модели..."
        ds_status.color = "#FFD166"
        page.update()
        res = await ask_deepseek("Ответь одним словом: ОК", max_tokens=16)
        if res.get("ok"):
            spent_now = res.get("spent_now", "?")
            balance_lbl.value = _format_balance_line()
            ds_status.value = f"Работает! Ответ: {res['text'].strip()} (списано ~{spent_now} ток.)"
            ds_status.color = "#06D6A0"
        else:
            ds_status.value = f"Ошибка: {res.get('error')}"
            ds_status.color = "#FF6B6B"
        page.update()

    async def _ota_check_worker():
        ota_status.value = "Проверка обновлений..."
        ota_status.color = "#FFD166"
        ota_dl_btn.visible = False
        ota_inst_btn.visible = False
        page.update()

        res = await check_for_updates()
        if not res.get("ok"):
            ota_status.value = f"Ошибка проверки: {res.get('error')}"
            ota_status.color = "#FF6B6B"
        elif res.get("has_update"):
            state["manifest"] = res
            ota_status.value = f"Найдена v{res['remote_version']}: {res.get('notes') or 'без описания'}"
            ota_status.color = "#06D6A0"
            ota_dl_btn.visible = True
        else:
            ota_status.value = f"Установлена последняя версия (v{res['local_version']})."
            ota_status.color = "#AAAAAA"
        page.update()

    async def _ota_download_worker():
        if not state.get("manifest"):
            return
        ota_status.value = "Загрузка файлов..."
        ota_status.color = "#FFD166"
        page.update()
        dl = await download_update(state["manifest"])
        if dl.get("ok"):
            ota_status.value = f"Загружено файлов: {dl['count']}. Нажми «Установить»."
            ota_status.color = "#06D6A0"
            ota_dl_btn.visible = False
            ota_inst_btn.visible = True
        else:
            ota_status.value = dl.get("error", "Ошибка загрузки")
            ota_status.color = "#FF6B6B"
        page.update()

    async def _ota_install_worker():
        inst = install_staged_update()
        if inst.get("ok"):
            ota_status.value = f"Установлено v{inst['version']}! Перезапуск..."
            ota_status.color = "#06D6A0"
            page.update()
            await asyncio.sleep(0.5)
            _close_modal()
            if reload_callback:
                try:
                    await reload_callback()
                except Exception as ex:
                    ota_status.value = f"Обновление установлено, интерфейс не удалось перезапустить: {ex}"
                    ota_status.color = "#FF6B6B"
                    try:
                        page.update()
                    except Exception:
                        pass
        else:
            ota_status.value = inst.get("error", "Ошибка установки")
            ota_status.color = "#FF6B6B"
            page.update()

    ota_dl_btn.on_click = lambda e: page.run_task(_ota_download_worker)
    ota_inst_btn.on_click = lambda e: page.run_task(_ota_install_worker)

    modal_card = ft.Container(
        width=350,
        height=620,
        bgcolor="#1C1C1E",
        border_radius=20,
        padding=_padding_all(16),
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("Профиль и Настройки", size=16, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                        ft.IconButton(icon=ft.Icons.CLOSE, icon_color="#AAAAAA", on_click=_close_modal),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                ft.Container(alignment=_alignment_center(), content=big_avatar_slot),
                name_text,
                meta_text,
                profile_tabs,
                ft.Divider(color="#333336"),
                ds_url_input,
                ds_key_input,
                ds_models_dd,
                ds_model_input,
                model_cost_lbl,
                tr_models_dd,
                tr_model_input,
                balance_url_input,
                refresh_bal_btn,
                read_receipts_sw,
                balance_lbl,
                ft.Row(
                    [
                        _ELEVATED_BUTTON("Загрузить все", on_click=lambda e: page.run_task(_load_all_models_worker), expand=True),
                        _ELEVATED_BUTTON("Сохранить", on_click=_save_ds, expand=True),
                        _ELEVATED_BUTTON("Тест", on_click=lambda e: page.run_task(_test_ds_worker), expand=True),
                    ],
                    spacing=6,
                ),
                ft.TextButton("Сбросить счётчик расхода", on_click=_reset_counter),
                ds_status,
                ft.Divider(color="#333336"),
                ft.Row(
                    [
                        _ELEVATED_BUTTON(
                            "Уведомления",
                            on_click=lambda e: (_close_modal(), open_notify_settings_modal(page)),
                            expand=True,
                        ),
                        _ELEVATED_BUTTON(
                            "Удалённые",
                            on_click=lambda e: (_close_modal(), open_deleted_archive_modal(page)),
                            expand=True,
                        ),
                    ],
                    spacing=8,
                ),
                ft.Divider(color="#333336"),
                ft.Text("Обновления по воздуху (OTA)", size=14, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                ota_status,
                ft.Row(
                    [
                        _ELEVATED_BUTTON("Проверить", on_click=lambda e: page.run_task(_ota_check_worker), expand=True),
                        ota_dl_btn,
                        ota_inst_btn,
                    ],
                    spacing=8,
                ),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=7,
            scroll=ft.ScrollMode.AUTO,
        ),
    )

    modal_backdrop = ft.Container(
        content=modal_card,
        bgcolor="#CC000000",
        alignment=_alignment_center(),
        expand=True,
    )

    def _open_modal(e=None):
        try:
            if (balance_url_input.value or '').strip(): page.run_task(_refresh_balance_worker)
        except Exception:
            pass
        balance_lbl.value = _format_balance_line()
        if on_authorized_callback:
            on_authorized_callback()
        if modal_backdrop not in page.overlay:
            page.overlay.append(modal_backdrop)
        page.update()

    page.update()

    async def _load_profile_loop():
        for _ in range(90):
            try:
                client = _find_active_client()
                me = state.get("me")
                if client is not None and me is None:
                    try:
                        if client.is_connected() and await client.is_user_authorized():
                            start_realtime_engine(page, client)
                            me = await client.get_me()
                            state["me"] = me
                    except Exception:
                        me = None
                if me is not None:
                    full_name = " ".join(x for x in [getattr(me, "first_name", ""), getattr(me, "last_name", "")] if x) or "Пользователь"
                    uname = f"@{me.username}" if getattr(me, "username", None) else "без username"
                    phone = f"+{me.phone}" if getattr(me, "phone", None) else "без телефона"
                    name_text.value = full_name
                    meta_text.value = f"{uname} • {phone}\nID: {me.id}"
                    big_avatar_slot.content = ft.Text("".join(p[0].upper() for p in full_name.split()[:2]) or "Я", color="#FFFFFF", size=24, weight=ft.FontWeight.BOLD)
                    page.update()
                    if client is not None:
                        try:
                            buf = io.BytesIO()
                            res = await client.download_profile_photo(me, file=buf)
                            raw = buf.getvalue()
                            if res and raw:
                                b64 = base64.b64encode(raw).decode("ascii")
                                image_kwargs = {"src_base64": b64, "width": 70, "height": 70, "border_radius": 35}
                                if _IMAGE_FIT_COVER is not None:
                                    image_kwargs["fit"] = _IMAGE_FIT_COVER
                                big_avatar_slot.content = ft.Image(**image_kwargs)
                                page.update()
                        except Exception:
                            pass
                    return
            except Exception:
                pass
            await asyncio.sleep(1.0)

    page.run_task(_load_profile_loop)
