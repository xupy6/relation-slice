# voice-service 镜像：MOSS-TTS-Nano ONNX CPU 版（无 GPU，权重走 volume 挂载）
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    MOSS_TTS_REPO_DIR=/opt/MOSS-TTS-Nano \
    MOSS_TTS_MODEL_DIR=/models \
    VOICE_STORE_DIR=/data/voices \
    VOICE_CPU_THREADS=2

RUN apt-get update && apt-get install -y --no-install-recommends \
        git ffmpeg libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt
RUN git clone --depth 1 https://github.com/OpenMOSS/MOSS-TTS-Nano.git
WORKDIR /opt/MOSS-TTS-Nano
# 官方 requirements 含 torch/torchaudio（ONNX 推理计算不用，但官方 runtime 会 import）
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir fastapi "uvicorn[standard]" python-multipart pydantic

COPY app.py provider.py /opt/MOSS-TTS-Nano/
EXPOSE 9000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "9000"]
