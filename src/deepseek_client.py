import json
import os
import ssl
import urllib.request

CONFIG_PATH = os.path.expanduser("~/.telepulse_deepseek.json")

DEFAULT_CONFIG = {
    "api_key": "",
    "model": "deepseek-chat",
    "base_url": "https://api.deepseek.com/chat/completions",
}


def load_deepseek_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    cfg.update(data)
    except Exception:
        pass
    return cfg


def save_deepseek_config(config: dict) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if isinstance(config, dict):
        cfg.update(config)
    try:
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return cfg


async def ask_deepseek(prompt: str, system_prompt: str = "", config: dict | None = None) -> str:
    cfg = load_deepseek_config()
    if isinstance(config, dict):
        cfg.update(config)
    api_key = (cfg.get("api_key") or "").strip()
    if not api_key:
        return "Не задан API-ключ DeepSeek."

    model = cfg.get("model") or "deepseek-chat"
    url = cfg.get("base_url") or "https://api.deepseek.com/chat/completions"

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    payload = json.dumps({
        "model": model,
        "messages": messages,
        "stream": False,
    }).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }

    req = urllib.request.Request(
        url,
        data=payload,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60, context=ssl.create_default_context()) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
        choices = data.get("choices") or []
        if choices:
            msg = choices[0].get("message") or {}
            return (msg.get("content") or "").strip()
        return ""
