# voice-service · 声音克隆服务（CPU 版）

用 **MOSS-TTS-Nano**（OpenMOSS，100M 参数，Apache-2.0）的 **ONNX CPU 版**做零样本
声音克隆：上传 10-30 秒参考录音，即可用该音色合成任意文本，支持中文与流式生成。

选它就是因为服务器配置低：官方称 ONNX 版无 PyTorch 推理依赖、单核 CPU 可流畅运行，
可以和主后端跑在**同一台低配服务器**上，不需要 GPU。代价是 100M 小模型的质量上限
不如大模型，定位是「实时可用」而非录音棚级。

主后端通过环境变量 `VOICE_SERVICE_URL` 调用本服务；未部署时主后端自动回退浏览器朗读。

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | `{ready, provider, model_dir, detail}`，模型未就绪也返回 200 并说明原因 |
| POST | `/voices` | multipart：`audio` 文件 + `transcript` 文字（可选），返回 `{voice_id}` |
| POST | `/tts` | JSON：`{voice_id, text}`，返回 `audio/wav` |
| DELETE | `/voices/{voice_id}` | 删除参考音频与档案 |

推理适配在 `provider.py`（可插拔）：默认 `moss-nano-onnx`，懒加载 + 单并发串行合成 +
长文本按句切分，尽量压低内存与 CPU 峰值。以后若有 GPU，可在 provider 层加
CosyVoice 等大模型 provider，接口不变（当前未实现）。

## 部署（和主后端同一台低配服务器）

Python 3.10+（官方示例用 3.12）。

```bash
# 1) 克隆官方仓库
git clone https://github.com/OpenMOSS/MOSS-TTS-Nano.git
cd MOSS-TTS-Nano
python3 -m venv .venv && source .venv/bin/activate

# 2) 装依赖。注意：官方 requirements.txt 里包含 torch/torchaudio——
#    ONNX 推理计算本身不用 PyTorch，但官方 onnx_tts_runtime 模块仍会 import 它，
#    所以现阶段按官方清单装；磁盘紧张时优先保证这一步装得下。
pip install -r requirements.txt
pip install fastapi "uvicorn[standard]" python-multipart pydantic

# 3) 把本服务的 app.py、provider.py 放到官方仓库根目录
#    （provider 需要能 import 官方的 onnx_tts_runtime；也可以不拷贝，
#     用 MOSS_TTS_REPO_DIR 指向官方仓库目录）
cp /path/to/relation-slice/voice-service/app.py /path/to/relation-slice/voice-service/provider.py .

# 4) 启动。模型权重首次合成时由官方代码自动下载到 ./models 下：
#    MOSS-TTS-Nano-100M-ONNX 与 MOSS-Audio-Tokenizer-Nano-ONNX
#    （也可以提前手动下载后用 MOSS_TTS_MODEL_DIR 指向 models 目录）
VOICE_STORE_DIR=/var/lib/relation-slice/voices \
VOICE_CPU_THREADS=2 \
uvicorn app:app --host 127.0.0.1 --port 9000
```

然后在主后端环境变量里设置（同机部署用回环地址即可）：

```bash
VOICE_SERVICE_URL=http://127.0.0.1:9000
```

本服务无鉴权，**只绑 127.0.0.1**、不要暴露公网，只让主后端调用。

先手动验证官方链路能跑通，再接本服务：

```bash
python infer_onnx.py --prompt-audio-path assets/audio/zh_1.wav --text "你好，这是测试。"
```

## 环境变量

| 变量 | 说明 | 默认 |
| --- | --- | --- |
| `MOSS_TTS_REPO_DIR` | 官方仓库目录（不在同一目录时设置） | 空 |
| `MOSS_TTS_MODEL_DIR` | 模型目录（官方 `models/` 结构） | 空（自动下载到 `./models`） |
| `VOICE_STORE_DIR` | 参考音频存放目录 | `voice-service/data/voices` |
| `VOICE_CPU_THREADS` | ONNX 推理线程数，低配机器 1-2 | `2` |
| `VOICE_MAX_UPLOAD_MB` | 参考录音大小上限 | `25` |
| `VOICE_PRELOAD` | `1` 时启动即加载模型 | 关（懒加载） |
| `VOICE_ENABLE_WETEXT` | `1` 时启用官方 WeTextProcessing 文本规范化（依赖较重） | 关 |

## Docker（CPU）

见同目录 `Dockerfile` 与 `docker-compose.yml`：普通 CPU 镜像，模型权重走 volume
挂载（`./models`），不打进镜像；compose 里限制了 CPU/内存上限，适合低配机器。

## 合规

只克隆已获得本人明确授权的声音。参考录音属于敏感生物特征数据：
存放在受控目录、不要提交 git、用户删除音色时同步删除文件（接口已支持）。
