"""Relation Slice voice-service：MOSS-TTS-Nano ONNX CPU 声音克隆。

和主后端跑在同一台低配服务器上即可（无 GPU、单核 CPU 可跑，官方口径）。
主后端通过 VOICE_SERVICE_URL 调用：
- GET    /health            模型是否就绪（未就绪也返回 200，ready=false 并说明原因）
- POST   /voices            multipart: audio + transcript -> {voice_id}
- POST   /tts               {voice_id, text} -> wav 音频
- DELETE /voices/{voice_id} 删除参考音频与档案

推理细节在 provider.py（可插拔适配层），部署见 README.md。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from provider import VoiceProviderError, build_provider

STORE_DIR = Path(os.getenv("VOICE_STORE_DIR", Path(__file__).resolve().parent / "data" / "voices"))
MAX_AUDIO_MB = int(os.getenv("VOICE_MAX_UPLOAD_MB", "25"))
AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".ogg", ".webm", ".flac", ".mp4", ".aac"}
_VOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

app = FastAPI(title="Relation Slice Voice Service", version="0.2.0")
provider = build_provider()


def _store_dir() -> Path:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    return STORE_DIR


@app.on_event("startup")
def _maybe_preload() -> None:
    if os.getenv("VOICE_PRELOAD", "").strip() in {"1", "true", "yes"}:
        provider.preload()


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "ready": provider.ready,
        "provider": provider.name,
        "model_dir": provider.model_dir or "models/（官方自动下载）",
        "detail": provider.detail,
    }


@app.post("/voices")
async def create_voice(
    audio: UploadFile = File(...),
    transcript: str = Form(""),
) -> dict[str, object]:
    suffix = Path(audio.filename or "").suffix.lower()
    if suffix not in AUDIO_SUFFIXES:
        suffix = ".wav"
    data = await audio.read(MAX_AUDIO_MB * 1024 * 1024 + 1)
    await audio.close()
    if len(data) > MAX_AUDIO_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"录音超过大小上限（{MAX_AUDIO_MB}MB），建议 10-30 秒即可。")
    if len(data) < 1024:
        raise HTTPException(status_code=400, detail="录音太短或为空，建议 10-30 秒清晰人声。")
    voice_id = uuid4().hex
    store = _store_dir()
    (store / f"{voice_id}{suffix}").write_bytes(data)
    (store / f"{voice_id}.json").write_text(
        json.dumps({"transcript": transcript.strip(), "suffix": suffix}, ensure_ascii=False),
        encoding="utf-8",
    )
    return {"voice_id": voice_id, "status": "ready", "provider": provider.name}


class TtsRequest(BaseModel):
    voice_id: str
    text: str


@app.post("/tts")
def synthesize(request: TtsRequest):
    if not request.text.strip():
        raise HTTPException(status_code=400, detail="text 不能为空")
    if not _VOICE_ID_RE.match(request.voice_id):
        raise HTTPException(status_code=400, detail="voice_id 无效")
    store = _store_dir()
    meta_path = store / f"{request.voice_id}.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail="音色档案不存在，请重新上传录音创建。")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    prompt_audio = store / f"{request.voice_id}{meta.get('suffix', '.wav')}"
    if not prompt_audio.exists():
        raise HTTPException(status_code=404, detail="参考音频文件缺失，请重新上传录音创建。")
    try:
        wav_bytes = provider.synthesize(request.text.strip(), str(prompt_audio))
    except VoiceProviderError as exc:
        return JSONResponse(status_code=503, content={"detail": str(exc)})
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"语音合成失败：{exc}") from exc
    return Response(content=wav_bytes, media_type="audio/wav")


@app.delete("/voices/{voice_id}")
def delete_voice(voice_id: str) -> dict[str, object]:
    if not _VOICE_ID_RE.match(voice_id):
        raise HTTPException(status_code=400, detail="voice_id 无效")
    store = _store_dir()
    removed = False
    for candidate in store.glob(f"{voice_id}.*"):
        candidate.unlink(missing_ok=True)
        removed = True
    return {"voice_id": voice_id, "deleted": removed}
