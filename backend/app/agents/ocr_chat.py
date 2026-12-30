from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.common import get_deepseek_llm, invoke_json_agent
from app.parser import ChatMessage

OCR_STRUCTURE_PROMPT = """
You convert OCR text from a chat screenshot into structured chat messages.

Rules:
- Output JSON only: {"messages": [{"sender": "...", "content": "...", "time": "HH:MM"}]}
- Keep the original language and wording, including slang and typos from OCR.
- Merge OCR line breaks that belong to one message bubble into one message.
- Drop UI noise: status bar times like 9:41, battery percentages, "发送", "取消",
  buttons, timestamps printed on the right side of bubbles, and duplicated lines.
- The OCR text already marks each line with "我:" (right-side bubbles) or
  "TA:" (left-side bubbles). Keep those two sender labels. Only replace them
  with real names when the name is clearly visible in the OCR text.
- Never invent participant names such as 用户A/用户B/截图用户.
- If there are timestamps at the top like "昨天 21:30" or "10月2日 18:04", you may
  use them as the time for the messages that follow.
- Never invent content that is not in the OCR text.
- If the text does not look like a real conversation (menu items, buttons,
  headings, app UI copy), return {"messages": []} instead of making things up.
""".strip()


def structure_ocr_messages(raw_text: str, title_hint: str = "") -> list[ChatMessage]:
    """把 OCR 出来的原始文本交给 LLM，整理成标准聊天消息。"""
    fallback = _fallback_messages(raw_text, title_hint)

    payload: dict[str, Any] = {"ocr_text": raw_text[:6000]}
    if title_hint:
        payload["chat_title"] = title_hint

    data = invoke_json_agent(OCR_STRUCTURE_PROMPT, payload, {"messages": []})
    items = data.get("messages") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        return fallback

    base = datetime.now(timezone.utc).replace(microsecond=0)
    messages: list[ChatMessage] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        sender = str(item.get("sender") or "TA").strip() or "TA"
        stamp = _parse_time_hint(str(item.get("time") or ""), base, index)
        messages.append(ChatMessage(sender=sender, content=content, timestamp=stamp))

    return messages or fallback


def _parse_time_hint(value: str, base: datetime, index: int) -> datetime:
    value = value.strip()
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            parsed = datetime.strptime(value, fmt)
            return base.replace(hour=parsed.hour, minute=parsed.minute, second=parsed.second)
        except ValueError:
            continue

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%m-%d %H:%M"):
        try:
            parsed = datetime.strptime(value, fmt)
            if fmt.startswith("%m"):
                parsed = parsed.replace(year=base.year)
            return parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            continue

    return base + timedelta(seconds=index)


def _fallback_messages(raw_text: str, title_hint: str) -> list[ChatMessage]:
    """LLM 不可用时的兜底：按行切片，左右交替猜测说话人。"""
    base = datetime.now(timezone.utc).replace(microsecond=0)
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    messages: list[ChatMessage] = []
    for index, line in enumerate(lines):
        messages.append(
            ChatMessage(
                sender=title_hint or "TA",
                content=line,
                timestamp=base + timedelta(seconds=index),
            )
        )
    return messages
