import asyncio
import base64
import os
import struct
import zlib
import flet as ft
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

SESSION_STATE = {
    "session_path": None,
    "client": None,
}

_orig_exists = os.path.exists


def _tracked_exists(path):
    try:
        if isinstance(path, str) and path.endswith(".session"):
            SESSION_STATE["session_path"] = path
    except Exception:
        pass
    return _orig_exists(path)


def install_session_tracker():
    if os.path.exists is not _tracked_exists:
        os.path.exists = _tracked_exists


# --- Встроенный генератор QR-кодов (ISO/IEC 18004, Byte mode, ECC L, V1-V9) ---
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_encode(data: list[int], nsym: int) -> list[int]:
    gen = [1]
    for i in range(nsym):
        nxt = [0] * (len(gen) + 1)
        g = _GF_EXP[i]
        for j, coef in enumerate(gen):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, g)
        gen = nxt
    res = list(data) + [0] * nsym
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


# (version, size, num_blocks, data_per_block, ecc_per_block, align_centers)
_QR_VERSIONS = [
    (1, 21, 1, 19, 7, []),
    (2, 25, 1, 34, 10, [6, 18]),
    (3, 29, 1, 55, 15, [6, 22]),
    (4, 33, 1, 80, 20, [6, 26]),
    (5, 37, 1, 108, 26, [6, 30]),
    (6, 41, 2, 68, 18, [6, 34]),
    (7, 45, 2, 78, 20, [6, 22, 38]),
    (8, 49, 2, 97, 24, [6, 24, 42]),
    (9, 53, 2, 116, 30, [6, 26, 46]),
]


def _encode_qr_matrix(text: str) -> list[list[int]]:
    raw = text.encode("utf-8")
    chosen = None
    for v in _QR_VERSIONS:
        if len(raw) <= v[2] * v[3] - 2:
            chosen = v
            break
    if chosen is None:
        raise ValueError("Слишком длинный URL для QR-кода")

    ver, size, n_blocks, d_per_blk, e_per_blk, aligns = chosen
    total_data_cw = n_blocks * d_per_blk

    bits: list[int] = []
    for val, width in ((0b0100, 4), (len(raw), 8)):
        for s in range(width - 1, -1, -1):
            bits.append((val >> s) & 1)
    for b in raw:
        for s in range(7, -1, -1):
            bits.append((b >> s) & 1)

    max_bits = total_data_cw * 8
    term = min(4, max_bits - len(bits))
    bits.extend([0] * term)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw = []
    for i in range(0, len(bits), 8):
        byte = 0
        for b in bits[i : i + 8]:
            byte = (byte << 1) | b
        data_cw.append(byte)

    pad_bytes = (0xEC, 0x11)
    p_idx = 0
    while len(data_cw) < total_data_cw:
        data_cw.append(pad_bytes[p_idx & 1])
        p_idx += 1

    blocks = [data_cw[i * d_per_blk : (i + 1) * d_per_blk] for i in range(n_blocks)]
    ecc_blocks = [_rs_encode(blk, e_per_blk) for blk in blocks]

    codewords = []
    for i in range(d_per_blk):
        for blk in blocks:
            codewords.append(blk[i])
    for i in range(e_per_blk):
        for eblk in ecc_blocks:
            codewords.append(eblk[i])

    all_bits = []
    for cw in codewords:
        for s in range(7, -1, -1):
            all_bits.append((cw >> s) & 1)

    grid = [[0] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def _place_finder(r0: int, c0: int):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < size and 0 <= c < size:
                    reserved[r][c] = True
                    if 0 <= dr <= 6 and 0 <= dc <= 6:
                        if dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                            grid[r][c] = 1
                        else:
                            grid[r][c] = 0
                    else:
                        grid[r][c] = 0

    _place_finder(0, 0)
    _place_finder(0, size - 7)
    _place_finder(size - 7, 0)

    for ar in aligns:
        for ac in aligns:
            if (ar < 8 and ac < 8) or (ar < 8 and ac >= size - 8) or (ar >= size - 8 and ac < 8):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    r, c = ar + dr, ac + dc
                    reserved[r][c] = True
                    grid[r][c] = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0

    for i in range(8, size - 8):
        val = 1 if i % 2 == 0 else 0
        if not reserved[6][i]:
            reserved[6][i] = True
            grid[6][i] = val
        if not reserved[i][6]:
            reserved[i][6] = True
            grid[i][6] = val

    reserved[size - 8][8] = True
    grid[size - 8][8] = 1

    for i in range(9):
        reserved[8][i] = True
        reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
    for i in range(7):
        reserved[size - 1 - i][8] = True

    if ver >= 7:
        d = ver << 12
        for i in range(17, 11, -1):
            if (d >> i) & 1:
                d ^= 0x1F25 << (i - 12)
        vbits = (ver << 12) | d
        for i in range(18):
            bit = (vbits >> i) & 1
            r1, c1 = size - 11 + (i % 3), i // 3
            r2, c2 = i // 3, size - 11 + (i % 3)
            reserved[r1][c1] = True
            grid[r1][c1] = bit
            reserved[r2][c2] = True
            grid[r2][c2] = bit

    col = size - 1
    upward = True
    b_idx = 0
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[r][c]:
                    grid[r][c] = all_bits[b_idx] if b_idx < len(all_bits) else 0
                    b_idx += 1
        upward = not upward
        col -= 2

    mask_fns = [
        lambda r, c: (r + c) % 2 == 0,
        lambda r, c: r % 2 == 0,
        lambda r, c: c % 3 == 0,
        lambda r, c: (r + c) % 3 == 0,
        lambda r, c: ((r // 2) + (c // 3)) % 2 == 0,
        lambda r, c: ((r * c) % 2) + ((r * c) % 3) == 0,
        lambda r, c: (((r * c) % 2) + ((r * c) % 3)) % 2 == 0,
        lambda r, c: (((r + c) % 2) + ((r * c) % 3)) % 2 == 0,
    ]

    best_mask = 0
    best_grid = None
    best_score = 10**9

    for m_id, m_fn in enumerate(mask_fns):
        cand = [row[:] for row in grid]
        for r in range(size):
            for c in range(size):
                if not reserved[r][c] and m_fn(r, c):
                    cand[r][c] ^= 1

        f_data = (0b01 << 3) | m_id
        fd = f_data << 10
        for i in range(14, 9, -1):
            if (fd >> i) & 1:
                fd ^= 0x537 << (i - 10)
        fmt = ((f_data << 10) | fd) ^ 0x5412

        coords1 = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
        coords2 = [(size - 1 - i, 8) for i in range(7)] + [(8, size - 8 + i) for i in range(8)]
        for i in range(15):
            bit = (fmt >> (14 - i)) & 1
            r1, c1 = coords1[i]
            r2, c2 = coords2[i]
            cand[r1][c1] = bit
            cand[r2][c2] = bit

        score = 0
        for r in range(size):
            run = 1
            for c in range(1, size):
                if cand[r][c] == cand[r][c - 1]:
                    run += 1
                    if run == 5:
                        score += 3
                    elif run > 5:
                        score += 1
                else:
                    run = 1
        for c in range(size):
            run = 1
            for r in range(1, size):
                if cand[r][c] == cand[r - 1][c]:
                    run += 1
                    if run == 5:
                        score += 3
                    elif run > 5:
                        score += 1
                else:
                    run = 1
        if score < best_score:
            best_score = score
            best_mask = m_id
            best_grid = cand

    return best_grid


def _make_qr_base64(url: str, scale: int = 8, border: int = 4) -> str:
    mat = _encode_qr_matrix(url)
    n = len(mat)
    img_size = (n + border * 2) * scale

    raw_rows = bytearray()
    white_row = b"\x00" + (b"\xff" * img_size)
    for _ in range(border * scale):
        raw_rows.extend(white_row)

    for r in range(n):
        line = bytearray(b"\x00")
        line.extend(b"\xff" * (border * scale))
        for c in range(n):
            px = b"\x00" if mat[r][c] else b"\xff"
            line.extend(px * scale)
        line.extend(b"\xff" * (border * scale))
        for _ in range(scale):
            raw_rows.extend(line)

    for _ in range(border * scale):
        raw_rows.extend(white_row)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", img_size, img_size, 8, 0, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw_rows), 6)) + _chunk(b"IEND", b"")
    return base64.b64encode(png).decode("ascii")


def _collect_text_fields(control, out: list):
    if control is None:
        return
    if isinstance(control, ft.TextField):
        out.append(control)
    for attr in ("content", "leading", "trailing", "title", "subtitle"):
        child = getattr(control, attr, None)
        if child is not None:
            _collect_text_fields(child, out)
    for list_attr in ("controls", "actions", "tabs"):
        children = getattr(control, list_attr, None)
        if isinstance(children, list):
            for ch in children:
                _collect_text_fields(ch, out)


def _guess_api_creds(page: ft.Page):
    fields = []
    for c in page.controls:
        _collect_text_fields(c, fields)
    api_id = ""
    api_hash = ""
    for tf in fields:
        val = (tf.value or "").strip()
        lbl = f"{tf.label or ''} {tf.hint_text or ''}".lower()
        if not api_id and (val.isdigit() and 5 <= len(val) <= 12 or "api_id" in lbl or "api id" in lbl):
            if val.isdigit():
                api_id = val
        if not api_hash and (len(val) == 32 and all(ch in "0123456789abcdefABCDEF" for ch in val) or "hash" in lbl):
            if len(val) == 32:
                api_hash = val
    return api_id, api_hash


def _resolve_session_path() -> str:
    path = SESSION_STATE.get("session_path")
    if path:
        return path[:-8] if path.endswith(".session") else path
    base_dir = os.getenv("FLET_APP_STORAGE_DATA") or os.path.expanduser("~/Documents")
    os.makedirs(base_dir, exist_ok=True)
    return os.path.join(base_dir, "telepulse")


def attach_qr_login_overlay(page: ft.Page, restart_callback):
    # QR_PILL_DISABLED_V126
    return lambda *a, **kw: None
    active_task = {"task": None, "client": None, "url": ""}

    api_id_input = ft.TextField(
        label="API ID",
        hint_text="Например: 12345678",
        keyboard_type=ft.KeyboardType.NUMBER,
        border_radius=12,
        text_size=14,
    )
    api_hash_input = ft.TextField(
        label="API Hash",
        hint_text="32 символа с my.telegram.org",
        border_radius=12,
        text_size=14,
    )
    password_input = ft.TextField(
        label="Облачный пароль (2FA)",
        password=True,
        can_reveal_password=True,
        border_radius=12,
        visible=False,
    )
    status_text = ft.Text(
        "Введи API ID и API Hash и нажми «Сгенерировать QR-код».",
        size=13,
        color="#CCCCCC",
        text_align=ft.TextAlign.CENTER,
    )
    qr_image = ft.Image(
        src_base64="",
        width=220,
        height=220,
        visible=False,
    )
    qr_frame = ft.Container(
        content=qr_image,
        bgcolor="#FFFFFF",
        padding=ft.padding.all(10),
        border_radius=16,
        alignment=ft.alignment.center,
        visible=False,
    )

    def _open_in_tg(e):
        url = active_task.get("url")
        if url:
            try:
                page.set_clipboard(url)
            except Exception:
                pass
            page.launch_url(url)

    open_tg_btn = ft.ElevatedButton(
        "Открыть в Telegram напрямую",
        on_click=_open_in_tg,
        width=300,
        visible=False,
    )

    async def _cleanup_client():
        cl = active_task.get("client")
        active_task["client"] = None
        if cl is not None:
            try:
                await cl.disconnect()
            except Exception:
                pass

    def _close_modal(e=None):
        t = active_task.get("task")
        if t is not None and not t.done():
            t.cancel()
        page.run_task(_cleanup_client)
        modal_backdrop.visible = False
        page.update()

    async def _qr_worker():
        raw_id = (api_id_input.value or "").strip()
        raw_hash = (api_hash_input.value or "").strip()
        if not raw_id.isdigit() or len(raw_hash) < 16:
            status_text.value = "Укажи корректные числовой API ID и API Hash."
            status_text.color = "#FF6B6B"
            page.update()
            return

        await _cleanup_client()
        prev_client = SESSION_STATE.get("client")
        if prev_client is not None:
            try:
                await prev_client.disconnect()
            except Exception:
                pass

        session_base = _resolve_session_path()
        os.makedirs(os.path.dirname(os.path.abspath(session_base)), exist_ok=True)

        status_text.value = "Подключение к Telegram..."
        status_text.color = "#FFD166"
        password_input.visible = False
        submit_2fa_btn.visible = False
        open_tg_btn.visible = False
        page.update()

        client = TelegramClient(session_base, int(raw_id), raw_hash)
        active_task["client"] = client

        try:
            await client.connect()
            if await client.is_user_authorized():
                await client.disconnect()
                modal_backdrop.visible = False
                floating_pill.visible = False
                await restart_callback()
                return

            qr = await client.qr_login()
            while True:
                active_task["url"] = qr.url
                qr_image.src_base64 = _make_qr_base64(qr.url)
                qr_image.visible = True
                qr_frame.visible = True
                open_tg_btn.visible = True
                status_text.value = (
                    "Отсканируй QR в Telegram:\n"
                    "Настройки → Устройства → Подключить устройство\n"
                    "или нажми кнопку ниже для входа на этом iPhone."
                )
                status_text.color = "#A8E6CF"
                page.update()

                try:
                    await qr.wait(timeout=25)
                    break
                except asyncio.TimeoutError:
                    await qr.recreate()
                except SessionPasswordNeededError:
                    qr_frame.visible = False
                    open_tg_btn.visible = False
                    password_input.visible = True
                    submit_2fa_btn.visible = True
                    status_text.value = "Включена двухэтапная аутентификация. Введи облачный пароль:"
                    status_text.color = "#FFD166"
                    page.update()
                    return

            status_text.value = "Вход выполнен! Открываем чаты..."
            status_text.color = "#06D6A0"
            page.update()
            await client.disconnect()
            active_task["client"] = None
            modal_backdrop.visible = False
            floating_pill.visible = False
            await restart_callback()
        except asyncio.CancelledError:
            pass
        except Exception as ex:
            status_text.value = f"Ошибка QR-входа: {ex}"
            status_text.color = "#FF6B6B"
            page.update()

    async def _submit_2fa():
        cl = active_task.get("client")
        pwd = password_input.value or ""
        if cl is None or not pwd:
            return
        try:
            status_text.value = "Проверка пароля..."
            status_text.color = "#FFD166"
            page.update()
            await cl.sign_in(password=pwd)
            await cl.disconnect()
            active_task["client"] = None
            modal_backdrop.visible = False
            floating_pill.visible = False
            await restart_callback()
        except Exception as ex:
            status_text.value = f"Неверный пароль или ошибка: {ex}"
            status_text.color = "#FF6B6B"
            page.update()

    def _start_qr(e=None):
        t = active_task.get("task")
        if t is not None and not t.done():
            t.cancel()
        active_task["task"] = page.run_task(_qr_worker)

    submit_2fa_btn = ft.ElevatedButton(
        "Подтвердить пароль",
        on_click=lambda e: page.run_task(_submit_2fa),
        visible=False,
    )

    modal_card = ft.Container(
        width=340,
        bgcolor="#1C1C1E",
        border_radius=20,
        padding=ft.padding.all(18),
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("Вход в Telegram по QR", size=17, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                        ft.IconButton(icon=ft.Icons.CLOSE, icon_color="#AAAAAA", on_click=_close_modal),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                api_id_input,
                api_hash_input,
                qr_frame,
                open_tg_btn,
                password_input,
                submit_2fa_btn,
                status_text,
                ft.ElevatedButton(
                    "Сгенерировать QR-код",
                    on_click=_start_qr,
                    width=300,
                ),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
            tight=True,
        ),
    )

    modal_backdrop = ft.Container(
        content=modal_card,
        bgcolor="#CC000000",
        alignment=ft.alignment.center,
        expand=True,
        visible=False,
    )

    def _open_modal(e):
        guessed_id, guessed_hash = _guess_api_creds(page)
        if guessed_id and not api_id_input.value:
            api_id_input.value = guessed_id
        if guessed_hash and not api_hash_input.value:
            api_hash_input.value = guessed_hash
        modal_backdrop.visible = True
        page.update()
        if api_id_input.value and api_hash_input.value:
            _start_qr()

    def _hide_pill(e):
        floating_pill.visible = False
        page.update()

    floating_pill = ft.Container(
        top=52,
        right=14,
        bgcolor="#2481CC",
        border_radius=20,
        padding=ft.padding.symmetric(horizontal=12, vertical=6),
        content=ft.Row(
            [
                ft.GestureDetector(
                    on_tap=_open_modal,
                    content=ft.Row(
                        [
                            ft.Icon(ft.Icons.QR_CODE, color="#FFFFFF", size=18),
                            ft.Text("QR-вход", color="#FFFFFF", size=13, weight=ft.FontWeight.BOLD),
                        ],
                        spacing=6,
                        tight=True,
                    ),
                ),
                ft.GestureDetector(
                    on_tap=_hide_pill,
                    content=ft.Icon(ft.Icons.CLOSE, color="#D0E8FF", size=16),
                ),
            ],
            spacing=8,
            tight=True,
        ),
    )

    page.overlay.extend([floating_pill, modal_backdrop])
    page.update()
