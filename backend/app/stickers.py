from __future__ import annotations

import base64
import json
import os
import re
import secrets
from pathlib import Path
from typing import Any

BUILTIN_DIR = Path(os.getenv("BUILTIN_STICKER_DIR", str(Path(__file__).resolve().parents[1] / "static" / "stickers")))
BUILTIN_MAP = Path(__file__).with_name("builtin_stickers.json")

STICKER_ROOT = Path(os.getenv("STICKER_DIR", str(Path(__file__).resolve().parents[1] / "data" / "stickers")))
MAX_PER_USER = int(os.getenv("MAX_STICKERS_PER_USER", "50"))
MAX_STICKER_BYTES = int(os.getenv("MAX_STICKER_KB", "512")) * 1024
ALLOWED = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


class StickerError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def _user_dir(username: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", username)[:40] or "guest"
    path = STICKER_ROOT / safe
    path.mkdir(parents=True, exist_ok=True)
    return path


def _meta_path(username: str) -> Path:
    return _user_dir(username) / "meta.json"


def _load_meta(username: str) -> list[dict[str, str]]:
    path = _meta_path(username)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_meta(username: str, items: list[dict[str, str]]) -> None:
    _meta_path(username).write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def list_stickers(username: str) -> list[dict[str, str]]:
    return [
        {"id": item["id"], "name": item["name"], "url": f"/api/stickers/{item['id']}/raw"}
        for item in _load_meta(username)
    ]


def sticker_names(username: str) -> list[str]:
    return [item["name"] for item in _load_meta(username)]


def resolve_url(username: str, name: str) -> str:
    for item in _load_meta(username):
        if item["name"] == name:
            return f"/api/stickers/{item['id']}/raw"
    return ""


def add_sticker(username: str, filename: str, data: bytes) -> dict[str, str]:
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED:
        raise StickerError("只支持 png / jpg / gif / webp 表情包")
    if len(data) > MAX_STICKER_BYTES:
        raise StickerError(f"表情包太大了，请压缩到 {MAX_STICKER_BYTES // 1024}KB 以内")
    if not data:
        raise StickerError("空文件")

    items = _load_meta(username)
    if len(items) >= MAX_PER_USER:
        raise StickerError(f"最多只能存 {MAX_PER_USER} 张表情包", status_code=409)

    sticker_id = secrets.token_hex(6)
    (Path(_user_dir(username)) / f"{sticker_id}{suffix}").write_bytes(data)

    stem = Path(filename or "sticker").stem.strip()[:24] or "sticker"
    name = stem
    existing = {item["name"] for item in items}
    counter = 2
    while name in existing:
        name = f"{stem}{counter}"
        counter += 1

    items.append({"id": sticker_id, "name": name, "file": f"{sticker_id}{suffix}"})
    _save_meta(username, items)
    return {"id": sticker_id, "name": name, "url": f"/api/stickers/{sticker_id}/raw"}


def delete_sticker(username: str, sticker_id: str) -> None:
    items = _load_meta(username)
    remaining = []
    for item in items:
        if item["id"] == sticker_id:
            target = Path(_user_dir(username)) / item["file"]
            target.unlink(missing_ok=True)
        else:
            remaining.append(item)
    if len(remaining) == len(items):
        raise StickerError("表情包不存在", status_code=404)
    _save_meta(username, remaining)


def sticker_path(sticker_id: str) -> Path | None:
    if not re.fullmatch(r"[0-9a-f]{12}", sticker_id):
        return None
    for user_dir in STICKER_ROOT.glob("*"):
        if not user_dir.is_dir():
            continue
        for candidate in user_dir.glob(f"{sticker_id}.*"):
            return candidate
    return None


def stats(username: str) -> dict[str, Any]:
    items = _load_meta(username)
    return {"used": len(items), "limit": MAX_PER_USER}


def _builtin_data() -> list[dict[str, str]]:
    if not BUILTIN_MAP.exists():
        return []
    try:
        data = json.loads(BUILTIN_MAP.read_text(encoding="utf-8"))
    except Exception:
        return []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def builtin_stickers() -> list[dict[str, str]]:
    items = []
    for item in _builtin_data():
        code = str(item.get("id") or "")
        name = str(item.get("name") or "")
        if code and name and ((BUILTIN_DIR / f"{code}.png").exists() or item.get("png_b64")):
            items.append({"id": code, "name": name, "url": f"/api/stickers/builtin/{code}.png"})
    return items


def builtin_names() -> list[str]:
    return [item["name"] for item in builtin_stickers()]


def builtin_url(name: str) -> str:
    for item in builtin_stickers():
        if item["name"] == name:
            return item["url"]
    return ""


def builtin_file(code: str) -> Path | None:
    if not re.fullmatch(r"[0-9A-Fa-f]{4,8}", code):
        return None
    path = BUILTIN_DIR / f"{code}.png"
    return path if path.exists() else None


def builtin_bytes(code: str) -> bytes | None:
    """内置表情图以 base64 存在 builtin_stickers.json 中（便于纯文本仓库推送）。"""
    if not re.fullmatch(r"[0-9A-Fa-f]{4,8}", code):
        return None
    for item in _builtin_data():
        if str(item.get("id") or "") == code and item.get("png_b64"):
            try:
                return base64.b64decode(str(item["png_b64"]))
            except Exception:
                return None
    return None
