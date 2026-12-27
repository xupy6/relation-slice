"""声音克隆 provider 适配层（可插拔）。

默认 provider：moss-nano-onnx —— MOSS-TTS-Nano 100M 的 ONNX CPU 版
（OpenMOSS/MOSS-TTS-Nano，Apache-2.0）。按官方仓库 README 的 ONNX 用法接入：
官方入口 infer_onnx.py 使用 `from onnx_tts_runtime import OnnxTtsRuntime`，
构造 `OnnxTtsRuntime(model_dir=..., thread_count=..., execution_provider="cpu")`，
再调用 `runtime.synthesize(text=..., prompt_audio_path=..., output_audio_path=...)`。
model_dir 省略时官方代码会自动把权重下载到 ./models 下的
MOSS-TTS-Nano-100M-ONNX 与 MOSS-Audio-Tokenizer-Nano-ONNX 两个目录。

低配服务器优化：
- 懒加载：首次合成才加载模型，服务先能起来、/health 能报状态；
- 单并发：全局锁串行合成，避免多请求同时吃满 CPU/内存；
- 长文本按句切分逐句合成再拼 wav，降低单次推理峰值；
- CPU 线程数可调（VOICE_CPU_THREADS，默认 2）。

以后若有 GPU，可在这里新增 CosyVoice 等 provider，接口层 app.py 不用改。
"""
from __future__ import annotations

import io
import os
import re
import sys
import tempfile
import threading
import wave
from pathlib import Path


class VoiceProviderError(RuntimeError):
    pass


class MossNanoOnnxProvider:
    name = "moss-nano-onnx"

    def __init__(self) -> None:
        self.model_dir = os.getenv("MOSS_TTS_MODEL_DIR", "").strip() or None
        self.repo_dir = os.getenv("MOSS_TTS_REPO_DIR", "").strip()
        self.cpu_threads = max(1, int(os.getenv("VOICE_CPU_THREADS", "2")))
        self.enable_wetext = os.getenv("VOICE_ENABLE_WETEXT", "0").strip() in {"1", "true", "yes"}
        self._runtime = None
        self._error: str | None = None
        self._load_lock = threading.Lock()
        self._synth_lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return self._runtime is not None

    @property
    def detail(self) -> str:
        if self._runtime is not None:
            return "MOSS-TTS-Nano ONNX 模型已加载（CPU 推理）"
        if self._error:
            return f"模型未就绪：{self._error}"
        return "模型尚未加载（首次合成时懒加载，或设置 VOICE_PRELOAD=1）"

    def preload(self) -> None:
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        if self._runtime is not None:
            return self._runtime
        with self._load_lock:
            if self._runtime is not None:
                return self._runtime
            try:
                if self.repo_dir and self.repo_dir not in sys.path:
                    sys.path.insert(0, self.repo_dir)
                from onnx_tts_runtime import OnnxTtsRuntime

                self._runtime = OnnxTtsRuntime(
                    model_dir=self.model_dir,
                    thread_count=self.cpu_threads,
                    execution_provider="cpu",
                )
                self._error = None
            except Exception as exc:
                self._error = f"{type(exc).__name__}: {exc}"
                self._runtime = None
            return self._runtime

    def synthesize(self, text: str, prompt_audio_path: str) -> bytes:
        """用参考音频克隆音色合成 text，返回 wav 字节。单并发串行执行。"""
        runtime = self._load()
        if runtime is None:
            raise VoiceProviderError(
                f"MOSS-TTS-Nano ONNX 模型未就绪：{self._error or '未知原因'}。"
                "请确认已按 voice-service/README.md 克隆官方仓库、装好依赖并下载权重。"
            )
        chunks = _split_sentences(text)
        with self._synth_lock:
            wav_parts: list[bytes] = []
            for chunk in chunks:
                with tempfile.TemporaryDirectory(prefix="voice-service-") as temp_dir:
                    output_path = Path(temp_dir) / "output.wav"
                    runtime.synthesize(
                        text=chunk,
                        prompt_audio_path=prompt_audio_path,
                        output_audio_path=str(output_path),
                        streaming=True,
                        voice_clone_max_text_tokens=75,
                        enable_wetext=self.enable_wetext,
                        enable_normalize_tts_text=True,
                    )
                    if not output_path.exists():
                        raise VoiceProviderError("语音合成没有生成音频文件。")
                    wav_parts.append(output_path.read_bytes())
        return _concat_wav(wav_parts)


def _split_sentences(text: str, max_chars: int = 120) -> list[str]:
    text = text.strip()
    if len(text) <= max_chars:
        return [text]
    pieces = re.split(r"(?<=[。！？!?；;\n])", text)
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        if len(current) + len(piece) <= max_chars:
            current += piece
        else:
            if current:
                chunks.append(current)
            current = piece
    if current:
        chunks.append(current)
    return chunks or [text]


def _concat_wav(parts: list[bytes]) -> bytes:
    if len(parts) == 1:
        return parts[0]
    params = None
    frames: list[bytes] = []
    for part in parts:
        with wave.open(io.BytesIO(part), "rb") as wav:
            if params is None:
                params = wav.getparams()
            frames.append(wav.readframes(wav.getnframes()))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setparams(params)
        for frame in frames:
            out.writeframes(frame)
    return buffer.getvalue()


def build_provider() -> MossNanoOnnxProvider:
    # VOICE_PROVIDER 预留给未来 GPU provider（如 cosyvoice），当前只实现 CPU 版
    return MossNanoOnnxProvider()
