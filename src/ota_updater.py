import json
import os
import shutil
import ssl
import time
import urllib.request

REPO_OWNER = "cawaproX"
REPO_NAME = "TelePulseIOS"
BRANCH = "main"
RAW_BASE = f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{BRANCH}"


def _ssl_ctx():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _live_dir() -> str:
    base = os.getenv("FLET_APP_STORAGE_DATA") or os.path.expanduser("~/Documents")
    d = os.path.join(base, "ota_live")
    os.makedirs(d, exist_ok=True)
    return d


def get_local_version() -> str:
    for p in (
        os.path.join(_live_dir(), "ota_manifest.json"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "ota_manifest.json"),
        "ota_manifest.json",
    ):
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    v = str(json.load(f).get("version") or "").strip()
                if v and v != "0.0.0":
                    return v
            except Exception:
                pass
    return "1.2.0"


def _fetch_text(url: str) -> str:
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(
        f"{url}{sep}t={int(time.time())}",
        headers={"User-Agent": "TelePulse-OTA/1.2.8", "Cache-Control": "no-cache"},
    )
    with urllib.request.urlopen(req, timeout=20, context=_ssl_ctx()) as resp:
        return resp.read().decode("utf-8")


def check_for_updates() -> dict:
    try:
        raw = _fetch_text(f"{RAW_BASE}/ota_manifest.json")
        manifest = json.loads(raw)
        remote_ver = str(manifest.get("version") or "0.0.0").strip()
        local_ver = get_local_version()
        notes = str(manifest.get("notes") or "Обновление").strip()
        files = manifest.get("files") or []
        has_update = remote_ver != "0.0.0" and remote_ver != local_ver
        return {
            "ok": True,
            "has_update": has_update,
            "local_version": local_ver,
            "remote_version": remote_ver,
            "notes": notes,
            "files": files,
            "manifest": manifest,
        }
    except Exception as e:
        return {"ok": False, "error": str(e), "local_version": get_local_version()}


def download_and_install(manifest: dict | None = None) -> dict:
    try:
        if not manifest:
            chk = check_for_updates()
            if not chk.get("ok"):
                return chk
            manifest = chk["manifest"]

        files = manifest.get("files") or []
        if not files:
            return {"ok": False, "error": "Пустой список файлов в манифесте"}

        stage_dir = os.path.join(_live_dir(), "_stage")
        if os.path.exists(stage_dir):
            shutil.rmtree(stage_dir)
        os.makedirs(stage_dir, exist_ok=True)

        for fname in files:
            content = _fetch_text(f"{RAW_BASE}/src/{fname}")
            with open(os.path.join(stage_dir, fname), "w", encoding="utf-8") as f:
                f.write(content)

        with open(os.path.join(stage_dir, "ota_manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)

        live = _live_dir()
        for fname in os.listdir(stage_dir):
            shutil.copy2(os.path.join(stage_dir, fname), os.path.join(live, fname))
        shutil.rmtree(stage_dir, ignore_errors=True)
        return {"ok": True, "version": manifest.get("version")}
    except Exception as e:
        return {"ok": False, "error": str(e)}
