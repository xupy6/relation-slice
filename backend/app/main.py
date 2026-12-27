import json
import logging
import os
import re
import time
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from app.agents.clone import chat_with_clone, distill_clone
from app.graph import run_analysis
from app.logging_config import setup_logging
from app.parser import ChatMessage, ChatParseError, dedupe_and_sort, parse_upload, summarize_messages
from app.rate_limit import RateLimitExceeded, check_api_rate_limit
from app.responses import api_error, api_success


load_dotenv(Path(__file__).resolve().parents[1] / ".env")
setup_logging()
logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_ALLOWED_ORIGINS = "https://re.xupy.top,http://127.0.0.1:5173,http://localhost:5173"
AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".ogg", ".webm", ".flac", ".mp4", ".aac"}
_VOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def _allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS)
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    return origins or DEFAULT_ALLOWED_ORIGINS.split(",")


def _voice_service_url() -> str:
    return os.getenv("VOICE_SERVICE_URL", "").strip().rstrip("/")


def _voice_data_dir() -> Path:
    configured = os.getenv("VOICE_DATA_DIR", "").strip()
    path = Path(configured) if configured else BACKEND_DIR / "data" / "voices"
    path.mkdir(parents=True, exist_ok=True)
    return path


class AnalyzeRequest(BaseModel):
    chat_messages: list[ChatMessage]


class CloneDistillRequest(BaseModel):
    chat_messages: list[ChatMessage]


class CloneChatRequest(BaseModel):
    profile: dict[str, object]
    message: str
    conversation: list[dict[str, str]] = Field(default_factory=list)
    use_rag: bool = False


class VoiceSynthesisRequest(BaseModel):
    text: str
    voice_id: str | None = None
    profile: dict[str, object] = Field(default_factory=dict)


app = FastAPI(
    title="Relation Slice API",
    description="Backend API for Relation Slice chat analysis.",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    started_at = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("Request failed: %s %s", request.method, request.url.path)
        raise
    elapsed_ms = (time.perf_counter() - started_at) * 1000
    logger.info("%s %s -> %s %.2fms", request.method, request.url.path, response.status_code, elapsed_ms)
    return response


@app.get("/health")
async def health_check() -> dict[str, object]:
    return api_success({"status": "ok"})


@app.post("/api/upload", dependencies=[Depends(check_api_rate_limit)])
async def upload_chat_file(file: UploadFile = File(...)) -> dict[str, object]:
    messages = await _save_and_parse_upload(file)
    return _chat_messages_response(messages, file.filename or "")


@app.post("/api/upload/batch", dependencies=[Depends(check_api_rate_limit)])
async def upload_chat_files(files: list[UploadFile] = File(...)) -> dict[str, object]:
    if not files:
        raise HTTPException(status_code=400, detail="files 不能为空")
    all_messages: list[ChatMessage] = []
    errors: list[str] = []
    for file in files:
        try:
            all_messages.extend(await _save_and_parse_upload(file))
        except HTTPException as exc:
            errors.append(f"{file.filename or '未知文件'}：{exc.detail}")
    if not all_messages:
        detail = "；".join(errors[:5]) or "没有找到有效的聊天消息。"
        raise HTTPException(status_code=400, detail=detail)
    if errors:
        logger.warning("Some uploaded files failed to parse: %s", "; ".join(errors[:5]))
    filenames = " ".join(file.filename or "" for file in files)
    return _chat_messages_response(dedupe_and_sort(all_messages), filenames)


async def _save_and_parse_upload(file: UploadFile) -> list[ChatMessage]:
    upload_dir = BACKEND_DIR / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    max_bytes = _env_int("MAX_UPLOAD_MB", 25) * 1024 * 1024
    original_suffix = Path(file.filename or "").suffix.lower()
    saved_path = upload_dir / f"{uuid4().hex}{original_suffix}"
    total = 0
    try:
        with saved_path.open("wb") as handle:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"文件超过大小上限（{max_bytes // (1024 * 1024)}MB），请拆分或只导出需要的会话。",
                    )
                handle.write(chunk)
        return parse_upload(str(saved_path))
    except ChatParseError as exc:
        logger.warning("Chat file parsing failed: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        await file.close()
        saved_path.unlink(missing_ok=True)


def _chat_messages_response(messages: list[ChatMessage], filename: str = "") -> dict[str, object]:
    return api_success(
        {
            "chat_messages": [message.model_dump(mode="json") for message in messages],
            "summary": summarize_messages(messages, filename),
        }
    )


@app.post("/api/analyze", dependencies=[Depends(check_api_rate_limit)])
async def analyze_chat(request: AnalyzeRequest) -> dict[str, object]:
    if not request.chat_messages:
        raise HTTPException(status_code=400, detail="chat_messages 不能为空")
    try:
        report = run_analysis(request.chat_messages)
    except Exception as exc:
        logger.exception("Analysis failed")
        raise HTTPException(status_code=500, detail=f"分析失败：{exc}") from exc
    return api_success(report)


@app.post("/api/clone/distill", dependencies=[Depends(check_api_rate_limit)])
async def distill_cyber_clone(request: CloneDistillRequest) -> dict[str, object]:
    if not request.chat_messages:
        raise HTTPException(status_code=400, detail="chat_messages 不能为空")
    try:
        profile = distill_clone(request.chat_messages)
    except Exception as exc:
        logger.exception("Clone distillation failed")
        raise HTTPException(status_code=500, detail=f"克隆蒸馏失败：{exc}") from exc
    return api_success(profile)


@app.post("/api/clone/chat", dependencies=[Depends(check_api_rate_limit)])
async def chat_cyber_clone(request: CloneChatRequest) -> dict[str, object]:
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="message 不能为空")
    try:
        reply = chat_with_clone(request.profile, request.conversation, request.message.strip(), request.use_rag)
    except Exception as exc:
        logger.exception("Clone chat failed")
        raise HTTPException(status_code=500, detail=f"克隆对话失败：{exc}") from exc
    return api_success({"reply": reply})


# ---------------------------------------------------------------- 声音克隆
# 主后端只做转发与兜底；真正的 MOSS-TTS-Nano ONNX 推理在独立的 voice-service（CPU，同机可跑）里。
# 未配置 VOICE_SERVICE_URL 时：录音先存本地 data/voices，合成返回 reserved，
# 前端回退浏览器朗读，云端部署好 voice-service 后把录音迁过去即可。

@app.post("/api/clone/voice/profile", dependencies=[Depends(check_api_rate_limit)])
async def create_voice_profile(
    audio: UploadFile = File(...),
    transcript: str = Form(...),
    consent: str = Form(...),
) -> dict[str, object]:
    if consent.strip().lower() not in {"true", "1", "yes"}:
        raise HTTPException(status_code=400, detail="必须勾选授权确认：仅克隆已获得本人明确授权的声音。")
    if not transcript.strip():
        raise HTTPException(status_code=400, detail="请填写录音对应的文字（transcript），克隆效果会明显更好。")
    suffix = Path(audio.filename or "").suffix.lower()
    content_type = (audio.content_type or "").lower()
    if suffix not in AUDIO_SUFFIXES and not content_type.startswith("audio/"):
        raise HTTPException(status_code=400, detail="只支持音频文件（wav/mp3/m4a/ogg/webm/flac）。")
    if suffix not in AUDIO_SUFFIXES:
        suffix = ".webm" if "webm" in content_type else ".wav"
    max_bytes = _env_int("VOICE_MAX_UPLOAD_MB", 25) * 1024 * 1024
    data = await audio.read(max_bytes + 1)
    await audio.close()
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"录音超过大小上限（{max_bytes // (1024 * 1024)}MB），建议 10-30 秒即可。")
    if len(data) < 1024:
        raise HTTPException(status_code=400, detail="录音太短或为空，建议录制 10-30 秒清晰人声。")

    service_url = _voice_service_url()
    if service_url:
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(
                    f"{service_url}/voices",
                    files={"audio": (f"reference{suffix}", data, content_type or "audio/wav")},
                    data={"transcript": transcript.strip()},
                )
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            logger.warning("Voice service create profile failed: %s", exc)
            raise HTTPException(status_code=502, detail="声音克隆服务暂时不可用，请稍后再试。") from exc
        voice_id = payload.get("voice_id")
        if not voice_id:
            raise HTTPException(status_code=502, detail="声音克隆服务没有返回 voice_id。")
        return api_success(
            {"voice_id": voice_id, "status": "ready", "provider": "moss-nano-onnx", "message": "音色档案已创建。"}
        )

    voice_id = uuid4().hex
    voice_dir = _voice_data_dir()
    (voice_dir / f"{voice_id}{suffix}").write_bytes(data)
    (voice_dir / f"{voice_id}.json").write_text(
        json.dumps({"transcript": transcript.strip(), "suffix": suffix}, ensure_ascii=False),
        encoding="utf-8",
    )
    return api_success(
        {
            "voice_id": voice_id,
            "status": "pending_service",
            "provider": "browser-speech-fallback",
            "message": "录音已保存。声音克隆服务（voice-service）部署并配置 VOICE_SERVICE_URL 后即可用克隆声音播放；现在先用浏览器朗读兜底。",
        }
    )


@app.delete("/api/clone/voice/profile/{voice_id}", dependencies=[Depends(check_api_rate_limit)])
async def delete_voice_profile(voice_id: str) -> dict[str, object]:
    if not _VOICE_ID_RE.match(voice_id):
        raise HTTPException(status_code=400, detail="voice_id 无效。")
    service_url = _voice_service_url()
    if service_url:
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                await client.delete(f"{service_url}/voices/{voice_id}")
        except httpx.HTTPError as exc:
            logger.warning("Voice service delete failed: %s", exc)
    voice_dir = _voice_data_dir()
    removed = False
    for candidate in voice_dir.glob(f"{voice_id}.*"):
        candidate.unlink(missing_ok=True)
        removed = True
    return api_success({"voice_id": voice_id, "deleted": removed})


@app.post("/api/clone/voice", dependencies=[Depends(check_api_rate_limit)])
async def synthesize_clone_voice(request: VoiceSynthesisRequest):
    if not request.text.strip():
        raise HTTPException(status_code=400, detail="text 不能为空")
    service_url = _voice_service_url()
    voice_id = request.voice_id or str(request.profile.get("voice_id") or "")
    if service_url and voice_id:
        try:
            async with httpx.AsyncClient(timeout=120) as client:
                response = await client.post(
                    f"{service_url}/tts",
                    json={"voice_id": voice_id, "text": request.text.strip()},
                )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("Voice service TTS failed: %s", exc)
            raise HTTPException(status_code=502, detail="声音合成失败，请稍后再试或改用浏览器朗读。") from exc
        return Response(content=response.content, media_type="audio/wav")
    message = (
        "已配置声音克隆服务，但还没有音色档案：请先上传一段录音创建音色。"
        if service_url
        else "声音克隆服务尚未部署（未配置 VOICE_SERVICE_URL），前端将用浏览器朗读兜底。"
    )
    return api_success(
        {
            "status": "reserved",
            "provider": "browser-speech-fallback",
            "audio_url": None,
            "message": message,
        }
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=api_error(exc.status_code, str(exc.detail)))


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content=api_error(422, str(exc)))


@app.exception_handler(RateLimitExceeded)
async def rate_limit_exception_handler(_request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content=api_error(429, str(exc)),
        headers={"Retry-After": str(exc.retry_after)},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled API error", exc_info=exc)
    return JSONResponse(status_code=500, content=api_error(500, "服务器内部错误"))
