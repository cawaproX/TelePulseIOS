#!/bin/bash
set -e
NOTES="${1:-Обновление интерфейса и функций}"

python3 - << PY
import json
with open("ota_manifest.json", "r", encoding="utf-8") as f:
    m = json.load(f)
parts = [int(x) for x in m.get("version", "1.0.0").split(".")]
while len(parts) < 3:
    parts.append(0)
parts[2] += 1
new_ver = ".".join(str(x) for x in parts)
m["version"] = new_ver
m["notes"] = """$NOTES"""
with open("ota_manifest.json", "w", encoding="utf-8") as f:
    json.dump(m, f, ensure_ascii=False, indent=2)
print(f"OTA версия поднята до v{new_ver}")
PY

python3 -m py_compile src/app_core.py src/qr_auth.py src/deepseek_client.py src/profile_panel.py src/ota_updater.py
git add ota_manifest.json src/
git commit -m "OTA update: $NOTES [skip ci]"
git push
echo "Готово! Обновление отправлено на GitHub (без сборки .ipa). Открой приложение на iPhone."
