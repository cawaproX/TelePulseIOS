import asyncio
import json
import os
import ssl
import urllib.error
import urllib.request

DEFAULT_CONFIG = {
    "api_key": "",
    "model": "deepseek-v4.1-flash",
    "base_url": "https://api.voidluv.com/v1",
    "enabled": True,
    "token_budget": 2000000,
    "tokens_spent": 0,
    "last_request_tokens": 0,
}

# Базовые ориентиры расхода токенов (множители списания с пула)
MODEL_COST_HINTS = {
    "deepseek-v4.1-flash": "×0.35–0.65 (эконом, ~1500+ ответов)",
    "deepseek-v4-flash": "×0.35 (самая экономная)",
    "deepseek-v4.1-flash-1017": "×0.50 (быстрая Flash)",
    "deepseek-v4-pro": "×0.85 (флагман DeepSeek)",
    "deepseek-chat": "×0.50 (DeepSeek Chat)",
    "deepseek-reasoner": "×1.00 (R1 с рассуждением)",
    "gpt-4o-mini": "×0.40 (лёгкая GPT)",
    "gemini-2.5-flash": "×0.45 (быстрая Gemini)",
    "qwen": "×0.50 (семейство Qwen)",
    "claude": "×2.50–5.00 (премиум, высокий расход)",
    "gpt-5": "×3.00+ (высокий расход)",
}


def get_model_cost_hint(model_id: str, raw_meta: dict | None = None) -> str:
    mid = (model_id or "").lower().strip()
    if raw_meta:
        # Если прокси возвращает pricing или multiplier в /v1/models
        pricing = raw_meta.get("pricing") or {}
        if isinstance(pricing, dict) and (pricing.get("prompt") or pricing.get("completion")):
            return f"in: {pricing.get('prompt', '?')} / out: {pricing.get('completion', '?')}"
        mult = raw_meta.get("multiplier") or raw_meta.get("ratio")
        if mult is not None:
            return f"множитель ×{mult}"
    for key, desc in MODEL_COST_HINTS.items():
        if key in mid:
            return desc
    return "стандартный тариф пула (×1.0)"


def _config_path() -> str:
    base_dir = os.getenv("FLET_APP_STORAGE_DATA") or os.path.expanduser("~/Documents")
    os.makedirs(base_dir, exist_ok=True)
    return os.path.join(base_dir, "deepseek_config.json")


def load_deepseek_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    path = _config_path()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    return cfg


def save_deepseek_config(cfg: dict) -> None:
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    path = _config_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _normalize_v1_root(raw_url: str) -> str:
    u = (raw_url or DEFAULT_CONFIG["base_url"]).strip().rstrip("/")
    if not u:
        u = DEFAULT_CONFIG["base_url"]
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    if u.endswith("/chat/completions"):
        u = u[: -len("/chat/completions")]
    if u.endswith("/models"):
        u = u[: -len("/models")]
    if not u.endswith("/v1") and "api.deepseek.com" not in u:
        u = u + "/v1"
    return u


def _chat_endpoint(raw_url: str) -> str:
    return _normalize_v1_root(raw_url) + "/chat/completions"


def _models_endpoint(raw_url: str) -> str:
    return _normalize_v1_root(raw_url) + "/models"


def _sync_fetch_models(cfg: dict) -> dict:
    api_key = (cfg.get("api_key") or "").strip()
    if not api_key:
        return {"ok": False, "error": "Сначала введи API-ключ."}
    url = _models_endpoint(cfg.get("base_url") or DEFAULT_CONFIG["base_url"])
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "TelePulse-AI/1.0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=20, context=_ssl_context()) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        raw_list = body.get("data") if isinstance(body, dict) else body
        if not isinstance(raw_list, list):
            return {"ok": False, "error": "Неожиданный формат ответа /v1/models"}
        models = []
        for item in raw_list:
            if isinstance(item, dict) and item.get("id"):
                mid = str(item["id"])
                models.append(
                    {
                        "id": mid,
                        "hint": get_model_cost_hint(mid, item),
                    }
                )
            elif isinstance(item, str):
                models.append({"id": item, "hint": get_model_cost_hint(item)})
        # Сортируем: сначала модели deepseek, затем остальные по алфавиту
        models.sort(key=lambda x: (0 if "deepseek" in x["id"].lower() else 1, x["id"].lower()))
        return {"ok": True, "models": models}
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="ignore")
        except Exception:
            pass
        return {"ok": False, "error": f"HTTP {e.code}: {err_body or e.reason}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _sync_request(messages: list[dict], cfg: dict, max_tokens: int = 512) -> dict:
    api_key = (cfg.get("api_key") or "").strip()
    if not api_key:
        return {"ok": False, "error": "Не указан API токен."}

    payload = {
        "model": (cfg.get("model") or "deepseek-v4.1-flash").strip(),
        "messages": messages,
        "max_tokens": max_tokens,
        "stream": False,
    }
    req = urllib.request.Request(
        _chat_endpoint(cfg.get("base_url") or DEFAULT_CONFIG["base_url"]),
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "TelePulse-AI/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["choices"][0]["message"]["content"]
        usage = body.get("usage") or {}
        total_used = int(usage.get("total_tokens") or 0)
        if total_used <= 0:
            # Резервный подсчёт по символам, если прокси не прислал usage
            in_chars = sum(len(str(m.get("content", ""))) for m in messages)
            total_used = max(1, (in_chars + len(text)) // 3)

        # Обновляем счётчик потраченных токенов на диске
        cur = load_deepseek_config()
        cur["tokens_spent"] = int(cur.get("tokens_spent") or 0) + total_used
        cur["last_request_tokens"] = total_used
        save_deepseek_config(cur)

        return {"ok": True, "text": text, "usage": usage, "spent_now": total_used}
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="ignore")
        except Exception:
            pass
        return {"ok": False, "error": f"HTTP {e.code}: {err_body or e.reason}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def fetch_available_models(config: dict | None = None) -> dict:
    cfg = config or load_deepseek_config()
    return await asyncio.to_thread(_sync_fetch_models, cfg)


async def ask_deepseek(
    prompt: str,
    system_prompt: str = "",
    history: list[dict] | None = None,
    config: dict | None = None,
    max_tokens: int = 512,
) -> dict:
    cfg = config or load_deepseek_config()
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": prompt})
    return await asyncio.to_thread(_sync_request, messages, cfg, max_tokens)
