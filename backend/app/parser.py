from __future__ import annotations

import csv
import html
import io
import json
import os
import quopri
import re
import shlex
import subprocess
import tempfile
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class ChatParseError(ValueError):
    """Raised when an uploaded chat file cannot be converted into messages."""


class ChatMessage(BaseModel):
    sender: str
    content: str
    timestamp: datetime
    msg_type: str = Field(default="text")


SENDER_KEYS = (
    "sender", "Sender", "sender_name", "senderName", "talker", "talkerName", "talker_name",
    "displayName", "display_name", "fromUser", "from_user", "from", "author", "user",
    "user_name", "username", "nickname", "nick_name", "name", "发送者", "发送人", "昵称", "姓名",
    "发送者身份", "发送人ID", "发送者ID", "发送人id", "talker_id", "sender_id",
)
CONTENT_KEYS = (
    "content", "Content", "textContent", "text_content", "msgContent", "msg_content",
    "body", "text", "message", "msg", "StrContent", "strContent", "内容", "消息内容", "消息",
)
TIME_KEYS = (
    "timestamp", "Timestamp", "time", "datetime", "date", "create_time", "createTime",
    "CreateTime", "msgTime", "msg_time", "sent_at", "sentAt", "send_time", "sendTime",
    "时间", "消息时间", "发送时间", "日期",
)
TYPE_KEYS = (
    "msg_type", "msgType", "message_type", "messageType", "type", "Type", "MsgType",
    "消息类型", "类型",
)
SELF_KEYS = ("is_self", "isSelf", "is_sender", "isSender", "IsSender", "from_me", "fromMe", "is_me", "isMe")
EXPORTED_FILE_TYPES = ".json/.jsonl、.csv、.txt、.zip、.html/.mht、.xlsx 或聊天截图"
IMAGE_FILE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
TEXT_FILE_TYPES = {".txt", ".log", ".md"}

# 微信 MsgType 数值 -> (msg_type, 占位文本)
_WECHAT_TYPE_MAP: dict[int, tuple[str, str]] = {
    1: ("text", ""),
    3: ("image", "[图片]"),
    34: ("voice", "[语音]"),
    42: ("card", "[名片]"),
    43: ("video", "[视频]"),
    47: ("sticker", "[表情]"),
    48: ("location", "[位置]"),
    49: ("link", "[链接/文件]"),
    50: ("call", "[音视频通话]"),
    10000: ("system", ""),
}
_TYPE_ALIASES = {
    "text": ("text", ""), "txt": ("text", ""), "文本": ("text", ""), "文本消息": ("text", ""),
    "image": ("image", "[图片]"), "img": ("image", "[图片]"), "picture": ("image", "[图片]"),
    "photo": ("image", "[图片]"), "图片": ("image", "[图片]"), "图片消息": ("image", "[图片]"),
    "voice": ("voice", "[语音]"), "audio": ("voice", "[语音]"), "语音": ("voice", "[语音]"),
    "语音消息": ("voice", "[语音]"),
    "video": ("video", "[视频]"), "视频": ("video", "[视频]"), "视频消息": ("video", "[视频]"),
    "sticker": ("sticker", "[表情]"), "emoji": ("sticker", "[表情]"), "表情": ("sticker", "[表情]"),
    "表情消息": ("sticker", "[表情]"),
    "file": ("file", "[文件]"), "文件": ("file", "[文件]"), "文件消息": ("file", "[文件]"),
    "link": ("link", "[链接]"), "链接": ("link", "[链接]"), "链接消息": ("link", "[链接]"),
    "location": ("location", "[位置]"), "位置": ("location", "[位置]"), "位置消息": ("location", "[位置]"),
    "card": ("card", "[名片]"), "名片": ("card", "[名片]"),
    "call": ("call", "[音视频通话]"), "通话": ("call", "[音视频通话]"),
    "system": ("system", ""), "系统": ("system", ""), "系统消息": ("system", ""),
    "recall": ("system", ""), "撤回": ("system", ""),
}

_SYSTEM_CONTENT_PATTERNS = (
    re.compile(r"messages and calls are end-to-end encrypted", re.I),
    re.compile(r"消息和通话.*端到端加密"),
    re.compile(r"created (the )?group", re.I),
    re.compile(r"changed the subject", re.I),
    re.compile(r"security code changed", re.I),
    re.compile(r"^\S+ (added|removed|left|joined)\b", re.I),
    re.compile(r"撤回了一条消息"),
    re.compile(r"拍了拍"),
    re.compile(r"^系统消息[:：]"),
)

_MEDIA_PLACEHOLDERS = {
    "<media omitted>": "[媒体]",
    "media omitted": "[媒体]",
    "image omitted": "[图片]",
    "video omitted": "[视频]",
    "audio omitted": "[语音]",
    "sticker omitted": "[表情]",
    "gif omitted": "[表情]",
    "document omitted": "[文件]",
    "<省略媒体文件>": "[媒体]",
    "省略的媒体文件": "[媒体]",
}


def parse_upload(file_path: str) -> list[ChatMessage]:
    path = Path(file_path)
    if not path.exists():
        raise ChatParseError(f"上传文件不存在：{file_path}")

    suffix = path.suffix.lower()
    if suffix in {".json", ".jsonl"}:
        messages = _parse_json(path)
    elif suffix == ".csv":
        messages = _parse_csv(path)
    elif suffix in TEXT_FILE_TYPES:
        messages = _parse_text(path)
    elif suffix == ".zip":
        messages = _parse_zip(path)
    elif suffix in {".html", ".htm", ".mht", ".mhtml"}:
        messages = _parse_html(path)
    elif suffix in {".xlsx", ".xlsm"}:
        messages = _parse_xlsx(path)
    elif suffix in IMAGE_FILE_TYPES:
        messages = _parse_image_ocr(path)
    elif suffix in {".db", ".sqlite", ".sqlite3"}:
        messages = _parse_wechat_database(path)
    else:
        raise ChatParseError(
            f"不支持的文件类型：{suffix or '未知'}。请上传 {EXPORTED_FILE_TYPES}。"
        )
    return dedupe_and_sort(messages)


def dedupe_and_sort(messages: list[ChatMessage]) -> list[ChatMessage]:
    seen: set[tuple[str, str, str, str]] = set()
    unique: list[ChatMessage] = []
    for message in messages:
        key = (message.sender, message.content, message.timestamp.isoformat(), message.msg_type)
        if key in seen:
            continue
        seen.add(key)
        unique.append(message)
    unique.sort(key=lambda item: _sort_epoch(item.timestamp))
    return unique


def _sort_epoch(value: datetime) -> float:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc).timestamp()
    return value.timestamp()


def summarize_messages(messages: list[ChatMessage], filename: str = "") -> dict[str, Any]:
    counts = Counter(message.sender for message in messages)
    participants = [
        {"name": name, "count": count}
        for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    time_range = None
    if messages:
        ordered = dedupe_and_sort(messages)
        time_range = {
            "start": ordered[0].timestamp.isoformat(),
            "end": ordered[-1].timestamp.isoformat(),
        }
    return {
        "total": len(messages),
        "participants": participants,
        "time_range": time_range,
        "platform_guess": guess_platform(filename, messages),
    }


def guess_platform(filename: str = "", messages: list[ChatMessage] | None = None) -> str:
    name = (filename or "").lower()
    if "whatsapp" in name or "_chat" in name:
        return "whatsapp"
    if "wechat" in name or "weixin" in name or "微信" in name or "memotrace" in name or "weflow" in name:
        return "wechat"
    if re.search(r"(^|[^a-z])qq([^a-z]|$)", name) or "腾讯" in name:
        return "qq"
    if messages:
        sample = " ".join(message.content for message in messages[:20]).lower()
        if "whatsapp" in sample:
            return "whatsapp"
    return "generic"


def decode_bytes(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_text(path: Path) -> str:
    return decode_bytes(path.read_bytes())


# ---------------------------------------------------------------- JSON / JSONL

def _parse_json(path: Path) -> list[ChatMessage]:
    text = _read_text(path).strip()
    if not text:
        raise ChatParseError("JSON 文件为空。")
    payload: Any = None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        records: list[Any] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        if not records:
            raise ChatParseError("JSON/JSONL 文件无法解析，请确认导出文件完整。")
        payload = records
    records = _extract_records(payload)
    if not records:
        raise ChatParseError("JSON 中没有找到消息列表（支持消息数组、messages/data/records 字段或 JSONL）。")
    return _normalize_records(records)


def _extract_records(payload: Any, defaults: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    defaults = defaults or {}
    if isinstance(payload, list):
        records: list[dict[str, Any]] = []
        for item in payload:
            records.extend(_extract_records(item, defaults))
        return records
    if not isinstance(payload, dict):
        return []
    # 嵌套结构：会话对象里带 messages 等列表
    for key in ("chat_messages", "messages", "data", "records", "list", "items", "history", "chats"):
        value = payload.get(key)
        if isinstance(value, list) and value:
            merged = dict(defaults)
            for meta_key in ("name", "talkerName", "talker", "displayName", "nickname", "sender_name"):
                if payload.get(meta_key):
                    merged.setdefault("talkerName", payload[meta_key])
                    break
            return _extract_records(value, merged)
        if isinstance(value, dict):
            nested = _extract_records(value, defaults)
            if nested:
                return nested
    # dict of lists，如 {"会话A": [...], "会话B": [...]}
    list_values = [v for v in payload.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
    if list_values and not _looks_like_message(payload):
        records = []
        for value in list_values:
            records.extend(_extract_records(value, defaults))
        if records:
            return records
    if _looks_like_message(payload):
        record = {**defaults, **payload}
        return [record]
    return []


def _looks_like_message(record: dict[str, Any]) -> bool:
    keys = set(record.keys())
    has_content = bool(keys & set(CONTENT_KEYS)) or bool(keys & set(TYPE_KEYS))
    has_time_or_sender = bool(keys & (set(TIME_KEYS) | set(SENDER_KEYS) | set(SELF_KEYS)))
    return has_content and has_time_or_sender


# ---------------------------------------------------------------- CSV / XLSX

def _parse_csv(path: Path) -> list[ChatMessage]:
    text = _read_text(path)
    if not text.strip():
        raise ChatParseError("CSV 文件为空。")
    return _parse_csv_text(text)


def _parse_csv_text(text: str) -> list[ChatMessage]:
    sample = text[:8192]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        delimiter = dialect.delimiter
    except csv.Error:
        first_line = sample.splitlines()[0] if sample.splitlines() else ""
        for candidate in ("\t", ";", "|"):
            if candidate in first_line and "," not in first_line:
                delimiter = candidate
                break
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if not rows:
        raise ChatParseError("CSV 文件没有消息行。")
    return _rows_to_messages(rows)


def _rows_to_messages(rows: list[list[Any]]) -> list[ChatMessage]:
    header = [str(cell).strip().lstrip("\ufeff") for cell in rows[0]]
    known = set(SENDER_KEYS) | set(CONTENT_KEYS) | set(TIME_KEYS) | set(TYPE_KEYS) | set(SELF_KEYS)
    if any(cell in known for cell in header):
        records = []
        for row in rows[1:]:
            record = {header[i]: row[i] for i in range(min(len(header), len(row))) if header[i]}
            # Excel 导出常有前导说明行（序号/时间/发送者...在第 5 行），跳过无内容行由 normalize 处理
            records.append(record)
        # 表头可能不在第一行（说明行在前）：若解析失败，尝试向下找表头
        try:
            return _normalize_records(records)
        except ChatParseError:
            for index in range(1, min(len(rows), 10)):
                candidate = [str(c).strip() for c in rows[index]]
                if sum(1 for c in candidate if c in known) >= 2:
                    return _rows_to_messages(rows[index:])
            raise
    for index in range(1, min(len(rows), 10)):
        candidate = [str(c).strip() for c in rows[index]]
        if sum(1 for c in candidate if c in known) >= 2:
            return _rows_to_messages(rows[index:])
    # 无表头：按列猜测（时间, 发送者, 内容）或（发送者, 时间, 内容）
    records = []
    for row in rows:
        cells = [cell for cell in row]
        if len(cells) < 3:
            continue
        first, second = cells[0], cells[1]
        if _try_parse_timestamp(first) is not None:
            records.append({"timestamp": first, "sender": second, "content": " ".join(str(c) for c in cells[2:])})
        elif _try_parse_timestamp(second) is not None:
            records.append({"sender": first, "timestamp": second, "content": " ".join(str(c) for c in cells[2:])})
    if not records:
        raise ChatParseError("CSV 表头无法识别，请确认包含发送者、内容、时间列（中英文表头均可）。")
    return _normalize_records(records)


def _parse_xlsx(path: Path) -> list[ChatMessage]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ChatParseError("解析 .xlsx 需要 openpyxl 依赖，请在后端安装 requirements 后重试，或改传 CSV/TXT。") from exc
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise ChatParseError(f"Excel 文件无法打开：{exc}") from exc
    errors: list[str] = []
    all_messages: list[ChatMessage] = []
    for sheet in workbook.worksheets:
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        rows = [row for row in rows if any(cell is not None and str(cell).strip() for cell in row)]
        if len(rows) < 2:
            continue
        try:
            all_messages.extend(_rows_to_messages(rows))
        except ChatParseError as exc:
            errors.append(str(exc))
    if not all_messages:
        raise ChatParseError("Excel 中没有找到可解析的聊天记录。" + (f"（{errors[0]}）" if errors else ""))
    return all_messages


# ---------------------------------------------------------------- ZIP / HTML

def _parse_zip(path: Path) -> list[ChatMessage]:
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ChatParseError("ZIP 文件损坏或不是有效的压缩包。") from exc
    infos = [info for info in archive.infolist() if not info.is_dir()]
    if len(infos) > 2000:
        raise ChatParseError("ZIP 内文件过多，请只打包聊天导出文件。")
    if sum(info.file_size for info in infos) > 200 * 1024 * 1024:
        raise ChatParseError("ZIP 解压后体积过大（超过 200MB），请只保留聊天文本导出。")

    def priority(info: zipfile.ZipInfo) -> tuple[int, str]:
        name = Path(info.filename).name.lower()
        suffix = Path(info.filename).suffix.lower()
        if name == "_chat.txt":
            return (0, name)
        order = {".txt": 1, ".json": 2, ".jsonl": 2, ".csv": 3, ".html": 4, ".htm": 4, ".mht": 4, ".xlsx": 5}
        return (order.get(suffix, 99), name)

    candidates = [
        info for info in infos
        if Path(info.filename).suffix.lower() in {".txt", ".json", ".jsonl", ".csv", ".html", ".htm", ".mht", ".xlsx"}
        and "__MACOSX" not in info.filename
    ]
    if not candidates:
        raise ChatParseError("ZIP 里没有找到聊天文本（WhatsApp 导出应包含 _chat.txt），请确认导出时选择了包含聊天记录。")
    candidates.sort(key=priority)
    messages: list[ChatMessage] = []
    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="relation-slice-zip-") as temp_dir:
        for info in candidates:
            suffix = Path(info.filename).suffix.lower()
            target = Path(temp_dir) / f"entry{len(messages)}_{abs(hash(info.filename)) % 99999}{suffix}"
            target.write_bytes(archive.read(info))
            try:
                messages.extend(parse_upload(str(target)))
            except ChatParseError as exc:
                errors.append(f"{Path(info.filename).name}: {exc}")
            # WhatsApp zip 只需 _chat.txt，解析成功就不必再读其他文件
            if Path(info.filename).name.lower() == "_chat.txt" and messages:
                break
    if not messages:
        raise ChatParseError("ZIP 内的聊天文件无法解析。" + ("；".join(errors[:3])))
    return messages


class _TextExtractor(HTMLParser):
    _BLOCK = {"p", "div", "tr", "li", "br", "h1", "h2", "h3", "h4", "table", "section", "article"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in {"script", "style", "head"}:
            self._skip += 1
        if tag in self._BLOCK:
            self.parts.append("\n")
        elif tag in {"td", "th", "span"}:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "head"} and self._skip:
            self._skip -= 1
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip and data.strip():
            self.parts.append(data.strip())


def _parse_html(path: Path) -> list[ChatMessage]:
    raw = path.read_bytes()
    text = decode_bytes(raw)
    if path.suffix.lower() in {".mht", ".mhtml"} or "quoted-printable" in text[:4000].lower():
        # MHT 常为 quoted-printable 编码的 HTML
        try:
            decoded = quopri.decodestring(raw)
            candidate = decode_bytes(decoded)
            if "<" in candidate:
                text = candidate
        except Exception:
            pass
    extractor = _TextExtractor()
    try:
        extractor.feed(text)
    except Exception:
        pass
    plain = html.unescape("".join(extractor.parts))
    lines = [line.strip() for line in plain.splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        raise ChatParseError("HTML/MHT 文件中没有提取到文本。")
    try:
        return _parse_text_lines(lines)
    except ChatParseError as exc:
        raise ChatParseError(
            "HTML/MHT 导出格式无法识别。建议改用同一工具导出 TXT/CSV/JSON 后再上传。"
        ) from exc


# ---------------------------------------------------------------- TXT 多格式

_DT = r"\d{4}[-/]\d{1,2}[-/]\d{1,2}[ ]+\d{1,2}:\d{2}(?::\d{2})?"
_SLASH_DT = r"\d{1,2}/\d{1,2}/\d{2,4},?\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AaPp]\.?[Mm]\.?)?"

_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # WhatsApp iOS: [dd/mm/yyyy, HH:MM:SS] Name: msg / [2026-08-25 12:00:00] Alice: hi
    ("inline", re.compile(rf"^\[(?P<time>{_SLASH_DT}|{_DT})\]\s*(?P<sender>[^:：]{{1,60}})[:：]\s*(?P<content>.*)$")),
    # WhatsApp Android: dd/mm/yyyy, HH:MM - Name: msg / m/d/yy, h:mm AM - Name: msg
    ("inline", re.compile(rf"^(?P<time>{_SLASH_DT})\s*-\s*(?P<sender>[^:：]{{1,60}})[:：]\s*(?P<content>.*)$")),
    # 通用: 2026-08-25 12:00:00 Alice: hi
    ("inline", re.compile(rf"^(?P<time>{_DT})\s+(?P<sender>[^:：]{{1,60}})[:：]\s*(?P<content>.*)$")),
    # QQ: 2026-08-25 12:00:03 昵称(QQ号)  / 昵称<邮箱>
    ("header", re.compile(rf"^(?P<time>{_DT})\s+(?P<sender>.+?)(?:\((?P<id>\d{{5,}})\)|<(?P<email>[^>]+)>)\s*$")),
    # QQ: 昵称<邮箱> 2026-08-25 12:00:03 / 昵称(QQ号) 时间
    ("header", re.compile(rf"^(?P<sender>.+?)(?:\((?P<id>\d{{5,}})\)|<(?P<email>[^>]+)>)\s+(?P<time>{_DT})\s*$")),
    # 微信/QQ: 发送者 2026-08-25 12:00:03（下一行内容）
    ("header", re.compile(rf"^(?P<sender>[^\s:：]{{1,30}})\s+(?P<time>{_DT})\s*$")),
    # 微信: 2026-08-25 12:00:03 发送者（下一行内容）
    ("header", re.compile(rf"^(?P<time>{_DT})\s+(?P<sender>[^\s:：]{{1,30}})\s*$")),
)

_SKIP_LINE_PATTERNS = (
    re.compile(r"^=+$"),
    re.compile(r"^-+$"),
    re.compile(r"^(消息记录|聊天记录|消息分组|日期)[:：]"),
    re.compile(r"^(QQ|微信).*(聊天记录|消息记录)"),
    re.compile(r"^(导出时间|Exported)[:：]"),
)


def _parse_text(path: Path) -> list[ChatMessage]:
    return _parse_text_lines(_read_text(path).splitlines())


def _merge_triple_lines(lines: list[str]) -> list[str]:
    """HTML 导出常把时间/发送者/内容拆成三行，合并成「时间 发送者」表头 + 内容。"""
    cleaned = [line.strip() for line in lines if line.strip()]
    merged: list[str] = []
    index = 0

    def is_time(value: str) -> bool:
        return bool(re.fullmatch(rf"{_DT}|{_SLASH_DT}", value))

    def is_sender(value: str) -> bool:
        return len(value) <= 30 and ":" not in value and "：" not in value and not is_time(value)

    while index < len(cleaned):
        if index + 2 < len(cleaned):
            first, second, third = cleaned[index], cleaned[index + 1], cleaned[index + 2]
            if is_time(first) and is_sender(second) and not is_time(third):
                merged.append(f"{first} {second}")
                merged.append(third)
                index += 3
                continue
            if is_sender(first) and is_time(second) and not is_time(third):
                merged.append(f"{second} {first}")
                merged.append(third)
                index += 3
                continue
        merged.append(cleaned[index])
        index += 1
    return merged


def _parse_text_lines(lines: list[str]) -> list[ChatMessage]:
    lines = _merge_triple_lines(lines)
    records: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    pending_time: str | None = None
    pending_sender: str | None = None

    def start(time_text: str, sender: str, content: str = "") -> None:
        nonlocal current, pending_time, pending_sender
        current = {
            "timestamp": time_text.strip(),
            "sender": sender.strip(),
            "content": content.strip(),
            "msg_type": "text",
        }
        records.append(current)
        pending_time = None
        pending_sender = None

    for raw_line in lines:
        line = raw_line.strip().lstrip("\ufeff").replace("\u200e", "").replace("\u200f", "")
        if not line:
            continue
        if any(pattern.match(line) for pattern in _SKIP_LINE_PATTERNS):
            continue
        if _is_system_content(line):
            continue

        matched = False
        for kind, pattern in _TEXT_PATTERNS:
            match = pattern.match(line)
            if not match:
                continue
            sender = match.group("sender").strip()
            if _is_system_content(sender):
                matched = True
                break
            start(match.group("time"), sender, match.groupdict().get("content") or "")
            matched = True
            break
        if matched:
            continue

        # HTML 提取常见：时间、发送者、内容各占一行（或发送者、时间、内容）
        if _try_parse_timestamp(line) is not None and re.fullmatch(rf"{_DT}|{_SLASH_DT}", line):
            pending_time = line
            if pending_sender is None:
                current = None
            continue
        if pending_time and pending_sender:
            start(pending_time, pending_sender, line)
            continue
        if pending_time and pending_sender is None and len(line) <= 30 and "：" not in line and ":" not in line:
            pending_sender = line
            continue
        if pending_sender is None and current is None and len(line) <= 30:
            # 可能是 发送者 / 时间 / 内容 的第一行，先暂存，下一行是时间才生效
            pending_sender = line
            continue

        if current is not None:
            current["content"] = f"{current['content']}\n{line}".strip() if current["content"] else line
        # 首条消息之前的说明行直接忽略

    records = [record for record in records if record["content"].strip()]
    if not records:
        raise ChatParseError(
            "TXT 格式无法识别。支持微信/QQ 导出（时间 发送者，下一行内容）、"
            "WhatsApp 导出（[日期, 时间] 姓名: 内容 或 日期, 时间 - 姓名: 内容）"
            "以及「2026-08-25 12:00:00 Alice: 你好」这类通用格式。"
        )
    return _normalize_records(records)


def ocr_image_text(path: Path) -> str:
    """对聊天截图做 OCR，并按左右气泡位置标注说话人（我 / TA）。"""
    import pytesseract
    from PIL import Image, ImageOps

    try:
        image = Image.open(path)
    except Exception as exc:
        raise ChatParseError(f"无法读取图片: {exc}") from exc

    image = image.convert("L")
    width, height = image.size
    if width < 900:
        scale = 900 / max(1, width)
        image = image.resize((int(width * scale), int(height * scale)), Image.LANCZOS)
        width, height = image.size
    image = ImageOps.autocontrast(image)

    config = os.getenv("OCR_TESSERACT_CONFIG", "--psm 6")
    lang = os.getenv("OCR_LANG", "chi_sim+eng")

    try:
        data = pytesseract.image_to_data(
            image, lang=lang, config=config, output_type=pytesseract.Output.DICT
        )
    except Exception as exc:
        raise ChatParseError(f"截图 OCR 失败: {exc}") from exc

    grouped: dict[tuple[int, int, int], dict[str, Any]] = {}
    for index, raw_text in enumerate(data.get("text", [])):
        text = (raw_text or "").strip()
        if not text:
            continue
        key = (
            int(data["block_num"][index]),
            int(data["par_num"][index]),
            int(data["line_num"][index]),
        )
        entry = grouped.setdefault(
            key, {"words": [], "left": 10**9, "right": 0, "top": 10**9, "bottom": 0}
        )
        entry["words"].append(text)
        left = int(data["left"][index])
        entry["left"] = min(entry["left"], left)
        entry["right"] = max(entry["right"], left + int(data["width"][index]))
        entry["top"] = min(entry["top"], int(data["top"][index]))
        entry["bottom"] = max(entry["bottom"], int(data["top"][index]) + int(data["height"][index]))

    if not grouped:
        raise ChatParseError("截图里没有识别到可读文字，换一张清晰一点的截图试试。")

    lines = sorted(grouped.values(), key=lambda item: (item["top"], item["left"]))
    rendered: list[str] = []
    previous_sender = ""
    previous_bottom = -10**9
    for item in lines:
        content = " ".join(item["words"]).strip()
        if not content:
            continue

        center = (item["left"] + item["right"]) / 2 / max(1, width)

        # 顶部居中那一行通常是聊天标题/状态栏，直接丢掉
        if item["top"] < height * 0.12 and 0.3 <= center <= 0.7:
            continue

        sender = "我" if center >= 0.58 else "TA"
        same_bubble = (
            sender == previous_sender and rendered and (item["top"] - previous_bottom) < 30
        )
        if same_bubble:
            rendered[-1] = rendered[-1] + content
        else:
            rendered.append(f"{sender}: {content}")
            previous_sender = sender
        previous_bottom = item["bottom"]

    return "\n".join(rendered)

def _parse_image_ocr(path: Path) -> list[ChatMessage]:
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        raise ChatParseError(
            "截图 OCR 需要 pillow 与 pytesseract 以及 Tesseract 程序；"
            "也可以改传导出的 JSON/CSV/TXT 文件。"
        ) from exc
    try:
        text = pytesseract.image_to_string(Image.open(path), lang=os.getenv("OCR_LANG", "chi_sim+eng"))
    except Exception as exc:
        raise ChatParseError(f"截图 OCR 失败：{exc}") from exc
    if not text.strip():
        raise ChatParseError("截图 OCR 没有识别到文字。")
    try:
        return _parse_text_lines(text.splitlines())
    except ChatParseError:
        return _parse_ocr_fallback_lines(text.splitlines())


def _parse_ocr_fallback_lines(lines: list[str]) -> list[ChatMessage]:
    records: list[dict[str, str]] = []
    base_time = datetime.now(timezone.utc)
    sender_pattern = re.compile(r"^(?P<sender>[^:：]{1,24})[:：]\s*(?P<content>.+)$")
    for line in lines:
        stripped = line.strip()
        if not stripped or _is_ocr_noise_line(stripped):
            continue
        match = sender_pattern.match(stripped)
        sender = match.group("sender").strip() if match else f"截图用户{chr(65 + (len(records) % 2))}"
        content = match.group("content").strip() if match else stripped
        if not content:
            continue
        records.append(
            {
                "timestamp": (base_time + timedelta(seconds=len(records) * 30)).isoformat(),
                "sender": sender,
                "content": content,
                "msg_type": "ocr_text",
            }
        )
    if not records:
        raise ChatParseError("截图 OCR 提取到了文字，但没有可用的聊天行。")
    return _normalize_records(records)


def _is_ocr_noise_line(text: str) -> bool:
    normalized = re.sub(r"\s+", "", text).lower()
    if len(normalized) <= 1:
        return True
    return normalized in {"微信", "wechat", "聊天信息", "聊天记录", "昨天", "今天"}


# ---------------------------------------------------------------- 微信数据库

_DB_GUIDANCE = (
    "不要直接上传微信加密数据库（.db/.sqlite），服务器无法也不应该解密它，更不要上传数据库密钥。"
    "请先在自己电脑上用 WeChatMsg/MemoTrace、WeFlow 等本地工具导出某个会话的 "
    "JSON、CSV、TXT 或 HTML 文件，再把导出文件上传到这里。"
)


def _parse_wechat_database(path: Path) -> list[ChatMessage]:
    """兼容旧配置：若部署方自备本地导出命令则调用，否则给出中文指引。"""
    command_template = os.getenv("WECHATMSG_EXPORT_COMMAND")
    if not command_template:
        raise ChatParseError(_DB_GUIDANCE)
    output_suffix = os.getenv("WECHATMSG_EXPORT_FORMAT", "json").lower().lstrip(".")
    if output_suffix not in {"json", "csv", "txt", "html"}:
        raise ChatParseError("WECHATMSG_EXPORT_FORMAT 必须是 json、csv、txt 或 html。")
    with tempfile.TemporaryDirectory(prefix="relation-slice-wechatmsg-") as temp_dir:
        output_path = Path(temp_dir) / f"wechatmsg_export.{output_suffix}"
        command = command_template.format(input=str(path), output=str(output_path))
        try:
            result = subprocess.run(
                shlex.split(command, posix=os.name != "nt"),
                capture_output=True,
                check=False,
                encoding="utf-8",
                errors="replace",
                timeout=int(os.getenv("WECHATMSG_EXPORT_TIMEOUT", "120")),
            )
        except FileNotFoundError as exc:
            raise ChatParseError(f"本地导出命令不存在。{_DB_GUIDANCE}") from exc
        except subprocess.TimeoutExpired as exc:
            raise ChatParseError(f"本地导出命令超时。{_DB_GUIDANCE}") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            raise ChatParseError(f"本地导出命令失败：{detail or '未知错误'}。{_DB_GUIDANCE}")
        if not output_path.exists():
            raise ChatParseError(f"本地导出命令没有生成导出文件。{_DB_GUIDANCE}")
        return parse_upload(str(output_path))


# ---------------------------------------------------------------- 归一化

def _normalize_records(records: list[Any]) -> list[ChatMessage]:
    messages: list[ChatMessage] = []
    errors: list[str] = []
    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            errors.append(f"第 {index} 行：不是对象")
            continue
        try:
            message = _record_to_message(record)
        except (ChatParseError, ValueError, TypeError) as exc:
            errors.append(f"第 {index} 行：{exc}")
            continue
        if message is not None:
            messages.append(message)
    if not messages:
        joined = "；".join(errors[:5])
        raise ChatParseError(f"没有找到有效的聊天消息。{joined}".strip())
    return dedupe_and_sort(messages)


def _record_to_message(record: dict[str, Any]) -> ChatMessage | None:
    msg_type, placeholder = _coerce_type(record)
    if msg_type == "system":
        return None
    raw_content = _first_present(record, CONTENT_KEYS, default=None)
    content = _coerce_content(raw_content)
    if _is_system_content(content):
        return None
    placeholder_key = content.strip().lower()
    if placeholder_key in _MEDIA_PLACEHOLDERS:
        content = _MEDIA_PLACEHOLDERS[placeholder_key]
        if msg_type == "text":
            msg_type = "media"
    if not content:
        if placeholder:
            content = placeholder
        else:
            return None
    # XML 形式的微信富媒体内容压缩成占位，避免把整段 XML 喂给模型
    if content.lstrip().startswith("<") and ("<msg" in content or "<appmsg" in content or "<emoji" in content):
        content = placeholder or "[富媒体消息]"
        if msg_type == "text":
            msg_type = "media"
    sender = _coerce_sender(record)
    timestamp = _parse_timestamp(_first_present(record, TIME_KEYS))
    return ChatMessage(sender=sender, content=content.strip(), timestamp=timestamp, msg_type=msg_type)


def _coerce_content(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        for key in CONTENT_KEYS + ("title", "desc", "description"):
            if value.get(key):
                return str(value[key]).strip()
        return ""
    if isinstance(value, list):
        parts = [_coerce_content(item) for item in value]
        return "\n".join(part for part in parts if part)
    return str(value).strip()


def _coerce_type(record: dict[str, Any]) -> tuple[str, str]:
    raw = _first_present(record, TYPE_KEYS, default=None)
    if raw is None or raw == "":
        return "text", ""
    if isinstance(raw, bool):
        return "text", ""
    if isinstance(raw, (int, float)) or (isinstance(raw, str) and raw.strip().isdigit()):
        return _WECHAT_TYPE_MAP.get(int(raw), ("media", "[其他消息]"))
    key = str(raw).strip().lower()
    if key in _TYPE_ALIASES:
        return _TYPE_ALIASES[key]
    return key, ""


def _is_system_content(content: str) -> bool:
    if not content:
        return False
    return any(pattern.search(content) for pattern in _SYSTEM_CONTENT_PATTERNS)


def _coerce_sender(record: dict[str, Any]) -> str:
    sender = _first_present(record, SENDER_KEYS, default=None)
    if isinstance(sender, dict):
        for key in ("name", "nickname", "displayName", "display_name", "username"):
            if sender.get(key):
                sender = sender[key]
                break
        else:
            sender = None
    if sender is not None and str(sender).strip():
        return str(sender).strip()
    for key in SELF_KEYS:
        if key in record and record[key] is not None and record[key] != "":
            value = record[key]
            is_self = value is True or str(value).strip().lower() in {"1", "true", "yes", "y"}
            return "我" if is_self else "TA"
    raise ChatParseError("缺少发送者字段")


def _first_present(record: dict[str, Any], keys: tuple[str, ...], default: Any = ...):
    for key in keys:
        value = record.get(key)
        if value is not None and value != "":
            return value
    if default is not ...:
        return default
    raise ChatParseError(f"缺少字段，期望以下之一：{', '.join(keys[:6])} 等")


def _try_parse_timestamp(value: Any) -> datetime | None:
    try:
        return _parse_timestamp(value)
    except (ChatParseError, ValueError, TypeError, OverflowError, OSError):
        return None


def _parse_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, bool):
        raise ChatParseError("时间字段无效")
    if isinstance(value, (int, float)):
        return _datetime_from_epoch(float(value))
    text = str(value).strip().strip("[]")
    if not text:
        raise ChatParseError("时间为空")
    if re.fullmatch(r"-?\d+(\.\d+)?", text):
        return _datetime_from_epoch(float(text))

    normalized = text.replace("Z", "+00:00").replace("T", " ")
    normalized = re.sub(r"(\d{4})年(\d{1,2})月(\d{1,2})日", r"\1-\2-\3", normalized)
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        pass

    ampm = None
    ampm_match = re.search(r"\b([AaPp])\.?[Mm]\.?\b", normalized)
    if ampm_match:
        ampm = ampm_match.group(1).lower()
        normalized = re.sub(r"\s*\b[AaPp]\.?[Mm]\.?\b", "", normalized).strip()
    if "上午" in normalized or "下午" in normalized:
        ampm = "p" if "下午" in normalized else "a"
        normalized = normalized.replace("上午", "").replace("下午", "").strip()

    # 斜杠日期：带 AM/PM 多为美式 m/d/yy，否则按 d/m/yyyy（WhatsApp 国际版）
    slash = re.fullmatch(
        r"(\d{1,2})/(\d{1,2})/(\d{2,4}),?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?",
        normalized,
    )
    if slash:
        first, second, year, hour, minute, second_of_minute = slash.groups()
        first_i, second_i = int(first), int(second)
        if first_i > 12:
            day, month = first_i, second_i
        elif second_i > 12:
            month, day = first_i, second_i
        elif ampm:
            month, day = first_i, second_i
        else:
            day, month = first_i, second_i
        year_i = int(year)
        if year_i < 100:
            year_i += 2000
        return _make_datetime(year_i, month, day, int(hour), int(minute), int(second_of_minute or 0), ampm)

    for fmt in (
        "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M",
        "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d", "%Y/%m/%d",
    ):
        try:
            parsed = datetime.strptime(normalized, fmt)
            return _apply_ampm(parsed, ampm)
        except ValueError:
            continue
    raise ChatParseError(f"时间格式无法识别：{text}")


def _make_datetime(year: int, month: int, day: int, hour: int, minute: int, second: int, ampm: str | None) -> datetime:
    parsed = datetime(year, month, day, hour % 24, minute, second)
    return _apply_ampm(parsed, ampm)


def _apply_ampm(parsed: datetime, ampm: str | None) -> datetime:
    if ampm == "p" and parsed.hour < 12:
        return parsed.replace(hour=parsed.hour + 12)
    if ampm == "a" and parsed.hour == 12:
        return parsed.replace(hour=0)
    return parsed


def _datetime_from_epoch(value: float) -> datetime:
    if value > 1e14:  # 微秒
        value /= 1_000_000
    elif value > 1e11:  # 毫秒
        value /= 1000
    return datetime.fromtimestamp(value, tz=timezone.utc)
