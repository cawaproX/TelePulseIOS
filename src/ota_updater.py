import asyncio
import json
import os
import shutil
import ssl
import time
import urllib.request
import flet as ft
from ota_config import BRANCH, BUILTIN_VERSION, REPO_SLUG


def _base_storage() -> str:
    base = os.getenv("FLET_APP_STORAGE_DATA") or os.path.expanduser("~/Documents")
    os.makedirs(base, exist_ok=True)
    return base


def get_ota_current_dir() -> str:
    return os.path.join(_base_storage(), "ota_current")


def _ota_staging_dir() -> str:
    return os.path.join(_base_storage(), "ota_staging")


def _version_file() -> str:
    return os.path.join(_base_storage(), "ota_version.json")


def get_local_version() -> str:
    vf = _version_file()
    if os.path.exists(vf):
        try:
            with open(vf, "r", encoding="utf-8") as f:
                return json.load(f).get("version", BUILTIN_VERSION)
        except Exception:
            pass
    return BUILTIN_VERSION


def _save_local_version(version: str) -> None:
    with open(_version_file(), "w", encoding="utf-8") as f:
        json.dump({"version": version}, f)


def _ssl_ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _raw_url(rel_path: str) -> str:
    ts = int(time.time())
    return f"https://raw.githubusercontent.com/{REPO_SLUG}/{BRANCH}/{rel_path}?t={ts}"


def _fetch_bytes(rel_path: str) -> bytes:
    api_url = f"https://api.github.com/repos/{REPO_SLUG}/contents/{rel_path}?ref={BRANCH}"
    req = urllib.request.Request(
        api_url,
        headers={
            "User-Agent": "TelePulse-OTA/1.0",
            "Accept": "application/vnd.github.v3.raw",
            "Cache-Control": "no-cache",
        },
    )
    with urllib.request.urlopen(req, timeout=20, context=_ssl_ctx()) as resp:
        return resp.read()


def _sync_check() -> dict:
    try:
        data = json.loads(_fetch_bytes("ota_manifest.json").decode("utf-8"))
        remote_ver = str(data.get("version", "0.0.0"))
        local_ver = get_local_version()
        return {
            "ok": True,
            "has_update": remote_ver != local_ver,
            "local_version": local_ver,
            "remote_version": remote_ver,
            "notes": data.get("notes", ""),
            "files": data.get("files", []),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _sync_download(manifest: dict) -> dict:
    staging = _ota_staging_dir()
    if os.path.exists(staging):
        shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging, exist_ok=True)

    files = manifest.get("files") or []
    if not files:
        return {"ok": False, "error": "Список файлов в манифесте пуст."}

    try:
        for fname in files:
            raw = _fetch_bytes(f"src/{fname}")
            text = raw.decode("utf-8")
            compile(text, fname, "exec")  # Проверка синтаксиса до установки
            with open(os.path.join(staging, fname), "w", encoding="utf-8") as f:
                f.write(text)
        with open(os.path.join(staging, "_staged_meta.json"), "w", encoding="utf-8") as f:
            json.dump({"version": manifest.get("remote_version")}, f)
        return {"ok": True, "count": len(files)}
    except Exception as e:
        shutil.rmtree(staging, ignore_errors=True)
        return {"ok": False, "error": f"Ошибка загрузки/проверки: {e}"}


def install_staged_update() -> dict:
    staging = _ota_staging_dir()
    meta_path = os.path.join(staging, "_staged_meta.json")
    if not os.path.exists(meta_path):
        return {"ok": False, "error": "Сначала загрузите обновление."}

    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            ver = json.load(f).get("version", BUILTIN_VERSION)

        current = get_ota_current_dir()
        backup = current + "_bak"
        if os.path.exists(backup):
            shutil.rmtree(backup, ignore_errors=True)
        if os.path.exists(current):
            os.rename(current, backup)
        os.rename(staging, current)
        _save_local_version(ver)
        if os.path.exists(backup):
            shutil.rmtree(backup, ignore_errors=True)
        return {"ok": True, "version": ver}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def check_for_updates() -> dict:
    return await asyncio.to_thread(_sync_check)


async def download_update(manifest: dict) -> dict:
    return await asyncio.to_thread(_sync_download, manifest)


def attach_ota_startup_check(page: ft.Page, reload_callback):
    async def _auto_check():
        await asyncio.sleep(2.5)
        res = await check_for_updates()
        if not res.get("ok") or not res.get("has_update"):
            return

        status = ft.Text(
            f"Доступна версия {res['remote_version']} (у тебя {res['local_version']}).\n"
            f"{res.get('notes') or ''}".strip(),
            size=13,
            color="#DDDDDD",
            text_align=ft.TextAlign.CENTER,
        )

        def _close(e=None):
            if backdrop in page.overlay:
                page.overlay.remove(backdrop)
            page.update()

        async def _do_update():
            update_btn.disabled = True
            status.value = "Загрузка обновления..."
            status.color = "#FFD166"
            page.update()

            dl = await download_update(res)
            if not dl.get("ok"):
                status.value = dl.get("error", "Ошибка загрузки")
                status.color = "#FF6B6B"
                update_btn.disabled = False
                page.update()
                return

            inst = install_staged_update()
            if not inst.get("ok"):
                status.value = inst.get("error", "Ошибка установки")
                status.color = "#FF6B6B"
                update_btn.disabled = False
                page.update()
                return

            status.value = f"Установлено v{inst['version']}! Перезапуск..."
            status.color = "#06D6A0"
            page.update()
            await asyncio.sleep(0.6)
            _close()
            await reload_callback()

        update_btn = ft.ElevatedButton(
            "Загрузить и установить",
            on_click=lambda e: page.run_task(_do_update),
            width=260,
        )

        card = ft.Container(
            width=320,
            bgcolor="#1C1C1E",
            border_radius=20,
            padding=ft.padding.all(18),
            content=ft.Column(
                [
                    ft.Text("Доступно обновление", size=17, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                    status,
                    update_btn,
                    ft.TextButton("Позже", on_click=_close),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
                tight=True,
            ),
        )
        backdrop = ft.Container(
            content=card,
            bgcolor="#CC000000",
            alignment=ft.alignment.center,
            expand=True,
        )
        page.overlay.append(backdrop)
        page.update()

    page.run_task(_auto_check)
