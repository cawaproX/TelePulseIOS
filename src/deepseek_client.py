import asyncio
import json
import os
import ssl
import urllib.error
import urllib.request

DEFAULT_CONFIG = {
    "api_key": "",
    "model": "deepseek-v4.1-flash",
    "transcribe_model": "gemini-2.5-flash",
    "base_url": "https://api.voidluv.com/v1",
    "enabled": True,
    "token_budget": 2000000,
    "tokens_spent": 0,
    "last_request_tokens": 0,
    "balance_url": "",
    "remote_balance_text": "",
    "remote_tokens_left": -1,
    "read_receipts": True,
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
        with urllib.request.urlopen(req, timeout=90, context=_ssl_context()) as resp:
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
        with urllib.request.urlopen(req, timeout=90, context=_ssl_context()) as resp:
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


def _build_multipart_audio(file_path: str, model_name: str, prompt: str = "") -> tuple[bytes, str]:
    import uuid
    boundary = f"----TelePulseBoundary{uuid.uuid4().hex}"
    fname = os.path.basename(file_path) or "voice.ogg"
    ext = os.path.splitext(fname)[1].lower()
    ctype = "audio/ogg" if ext in (".ogg", ".oga") else ("audio/mp4" if ext in (".m4a", ".mp4") else "audio/mpeg")

    parts = []
    # Поле model
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="model"\r\n\r\n'
        f"{model_name}\r\n".encode("utf-8")
    )
    # Поле language=ru для точной русской расшифровки
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="language"\r\n\r\n'
        f"ru\r\n".encode("utf-8")
    )
    if prompt:
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="prompt"\r\n\r\n'
            f"{prompt}\r\n".encode("utf-8")
        )
    # Бинарный файл
    with open(file_path, "rb") as f:
        raw_bytes = f.read()
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{fname}"\r\n'
        f"Content-Type: {ctype}\r\n\r\n".encode("utf-8")
        + raw_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _pick_audio_chat_model(cfg: dict) -> str:
    """Находит мультимодальную модель (Gemini / GPT-Audio / Qwen-Omni) из доступных на сервере."""
    res = _sync_fetch_models(cfg)
    ids = [m["id"] for m in (res.get("models") or [])] if res.get("ok") else []
    preferred_patterns = (
        "gemini-4-neon",
        "gemini-4-argon",
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini",
        "gpt-4o-audio",
        "gpt-4o-mini-audio",
        "qwen-omni",
    )
    for pat in preferred_patterns:
        for mid in ids:
            if pat in mid.lower() and "image" not in mid.lower() and "veo" not in mid.lower():
                return mid
    return "gemini-2.5-flash"


def _sync_transcribe_media(file_path: str, cfg: dict | None = None, prompt: str = "") -> dict:
    import base64
    c = cfg or load_deepseek_config()
    api_key = (c.get("api_key") or "").strip()
    if not api_key:
        return {"ok": False, "error": "Не указан API токен."}
    if not file_path or not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
        return {"ok": False, "error": "Аудиофайл не найден на устройстве."}

    root = _normalize_v1_root(c.get("base_url") or DEFAULT_CONFIG["base_url"])
    tr_model = (c.get("transcribe_model") or "").strip()
    if not tr_model or tr_model.lower() == "auto":
        tr_model = _pick_audio_chat_model(c)

    def _try_whisper(w_models):
        err = ""
        for wm in w_models:
            try:
                body_b, ctype = _build_multipart_audio(
                    file_path, wm, prompt="Расшифруй голосовое сообщение на русском языке."
                )
                req = urllib.request.Request(
                    f"{root}/audio/transcriptions",
                    data=body_b,
                    headers={
                        "Content-Type": ctype,
                        "Authorization": f"Bearer {api_key}",
                        "User-Agent": "TelePulse-AI/1.0",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=90, context=_ssl_context()) as resp:
                    raw = resp.read().decode("utf-8", errors="ignore")
                try:
                    t = (json.loads(raw).get("text") or "").strip()
                except Exception:
                    t = raw.strip()
                if t:
                    try:
                        cur = load_deepseek_config()
                        est = max(60, len(t) * 2)
                        cur["tokens_spent"] = int(cur.get("tokens_spent") or 0) + est
                        cur["last_request_tokens"] = est
                        save_deepseek_config(cur)
                    except Exception:
                        pass
                    return {"ok": True, "text": t}
            except Exception as ex:
                err = str(ex)
        return {"ok": False, "error": err}

    def _try_multimodal(model_name):
        with open(file_path, "rb") as f:
            b64_audio = base64.b64encode(f.read()).decode("ascii")
        ext = os.path.splitext(file_path)[1].lower().lstrip(".") or "ogg"
        if ext == "oga":
            ext = "ogg"
        mime = f"audio/{ext}" if ext in ("ogg", "mp3", "wav", "m4a", "aac", "flac") else "audio/ogg"
        instr = (
            "Дословно и точно расшифруй это голосовое сообщение на русском языке "
            "с правильной пунктуацией. Выведи ТОЛЬКО расшифрованный текст без пояснений."
        )
        blocks_list = [
            [{"type": "text", "text": instr}, {"type": "input_audio", "input_audio": {"data": b64_audio, "format": ext}}],
            [{"type": "text", "text": instr}, {"type": "audio_url", "audio_url": {"url": f"data:{mime};base64,{b64_audio}"}}],
            [{"type": "text", "text": instr}, {"type": "input_audio", "input_audio": {"data": b64_audio, "format": "mp3"}}],
        ]
        err = ""
        for bl in blocks_list:
            res = _sync_request([{"role": "user", "content": bl}], {**c, "model": model_name}, max_tokens=1024)
            if res.get("ok") and (res.get("text") or "").strip():
                return {"ok": True, "text": res["text"].strip()}
            err = res.get("error") or err
        return {"ok": False, "error": err}

    is_w = any(k in tr_model.lower() for k in ("whisper", "transcribe"))
    if is_w:
        r1 = _try_whisper((tr_model, "whisper-1"))
        if r1["ok"]:
            return r1
        r2 = _try_multimodal(_pick_audio_chat_model(c))
        return r2 if r2["ok"] else {"ok": False, "error": f"Ошибка расшифровки: {r2.get('error') or r1.get('error')}"}

    r1 = _try_multimodal(tr_model)
    if r1["ok"]:
        return r1
    r2 = _try_whisper(("whisper-1", "gpt-4o-mini-transcribe"))
    return r2 if r2["ok"] else {"ok": False, "error": f"Ошибка расшифровки: {r1.get('error') or r2.get('error')}"}


def _parse_balance_from_html(html: str) -> tuple[int, str]:
    import re as _re
    cleaned = _re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=_re.S | _re.I)
    text = _re.sub(r"<[^>]+>", " ", cleaned)
    text = _re.sub(r"[\s\u00a0]+", " ", text).strip()

    def _to_int(num_s: str, unit: str = "") -> int:
        s = num_s.replace(" ", "").replace(",", ".").strip()
        try:
            v = float(s)
        except Exception:
            return -1
        u = (unit or "").lower()
        if u in ("m", "м", "млн"):
            v *= 1_000_000
        elif u in ("k", "к", "тыс"):
            v *= 1_000
        return int(round(v))

    pats = [
        r"(?:осталось|остаток|доступно|баланс|remaining|available|left)[^0-9]{0,28}(\d[\d\s.,]{1,18})\s*(млн|тыс|[mмkк])?",
        r"(\d[\d\s.,]{1,18})\s*(млн|тыс|[mмkк])?\s*(?:токен|token)",
    ]
    for pat in pats:
        m = _re.search(pat, text, flags=_re.I)
        if m:
            val = _to_int(m.group(1), m.group(2) or "")
            if val >= 0:
                return val, f"{val:,}".replace(",", " ")
    return -1, ""


def fetch_remote_balance(cfg: dict | None = None) -> dict:
    c = cfg or load_deepseek_config()
    b_url = (c.get("balance_url") or "").strip()
    if b_url:
        try:
            req = urllib.request.Request(
                b_url,
                headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"},
            )
            with urllib.request.urlopen(req, timeout=20, context=_ssl_context()) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
            val, pretty = _parse_balance_from_html(html)
            if val >= 0:
                cur = load_deepseek_config()
                cur["remote_tokens_left"] = val
                cur["remote_balance_text"] = pretty
                save_deepseek_config(cur)
                return {"ok": True, "left": val, "text": pretty}
            return {"ok": False, "error": "Не найдено число токенов на странице баланса"}
        except Exception as ex:
            return {"ok": False, "error": str(ex)}

    api_key = (c.get("api_key") or "").strip()
    if not api_key:
        return {"ok": False, "error": "Укажи ссылку на баланс или API-ключ"}
    root = _normalize_v1_root(c.get("base_url") or DEFAULT_CONFIG["base_url"])
    for ep in (f"{root}/balance", f"{root}/me", f"{root}/dashboard/billing/subscription"):
        try:
            req = urllib.request.Request(
                ep,
                headers={"Authorization": f"Bearer {api_key}", "User-Agent": "TelePulse-AI/1.0"},
            )
            with urllib.request.urlopen(req, timeout=15, context=_ssl_context()) as resp:
                d = json.loads(resp.read().decode("utf-8", errors="ignore"))
            for k in ("remaining_tokens", "tokens_left", "balance", "remaining", "tokens"):
                if k in d and isinstance(d[k], (int, float)):
                    val = int(d[k])
                    pretty = f"{val:,}".replace(",", " ")
                    cur = load_deepseek_config()
                    cur["remote_tokens_left"] = val
                    cur["remote_balance_text"] = pretty
                    save_deepseek_config(cur)
                    return {"ok": True, "left": val, "text": pretty}
        except Exception:
            continue
    return {"ok": False, "error": "Вставь ссылку на баланс (voidluv.com/u/...) в поле ниже"}


async def fetch_remote_balance_async(cfg: dict | None = None) -> dict:
    return await asyncio.to_thread(fetch_remote_balance, cfg)
