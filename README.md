# 关系切片 · Relation Slice

> 上传聊天记录或聊天截图，让 AI 把两个人之间的语气、节奏与情绪回声，切成一份清爽的关系报告；也可以把一段关系蒸馏成可对话的「赛博克隆」。

**在线体验：<https://re.xupy.top>**（DeepSeek + LangGraph 驱动，服务端账号体系，每日注册名额有限）

<p>
  <img alt="FastAPI" src="https://img.shields.io/badge/Backend-FastAPI-009688">
  <img alt="LangGraph" src="https://img.shields.io/badge/Agent-LangGraph-1c3d5a">
  <img alt="DeepSeek" src="https://img.shields.io/badge/LLM-DeepSeek-4d6bfe">
  <img alt="React" src="https://img.shields.io/badge/Frontend-React%2019-61dafb">
  <img alt="License" src="https://img.shields.io/badge/License-MIT-green">
</p>

## 目录

- [功能概览](#功能概览)
- [界面截图](#界面截图)
- [系统架构](#系统架构)
- [快速开始](#快速开始)
- [环境变量](#环境变量)
- [API 一览](#api-一览)
- [目录结构](#目录结构)
- [部署](#部署)
- [安全与合规](#安全与合规)
- [Roadmap](#roadmap)

## 功能概览

### 关系切片

- **多源导入**：微信 / QQ / WhatsApp 导出文件（JSON/JSONL、CSV、TXT、ZIP、HTML/MHT、XLSX）与聊天截图；编码支持 UTF-8 与 GBK，解析后去重排序并给出参与者/时间范围预览。微信加密数据库（`.db`）不直接上传，见下方导入教程。
- **截图 OCR**：先做灰度放大与自动对比度，再按气泡左右位置判断说话人（`我` / `TA`），最后由模型整理成结构化消息。
- **多 Agent 分析**：LangGraph 并行调度语言风格、情绪、互动三个分析 Agent，再汇总为关系报告。
- **报告维度**：亲密值、依赖指数、默契程度、性格光谱、情绪波动、关系类型、趣味建议与摘要，并附带聊天热力图。

### 赛博克隆

- **两种人格来源**：上传聊天记录蒸馏，或**不上传任何文件、直接用一段话描述** Ta 的样子。
- **角色卡沉淀**：身份边界、语气契约、说话风格、口癖、回复规则。
- **表情包**：内置 78 张开源表情（OpenMoji，CC BY-SA 4.0），文本与表情可混排。
- **声音克隆**：上传或现场录制 10-30 秒录音（需授权确认）创建音色档案，对话回复可语音播放，支持网页内语音通话（浏览器语音识别 + 克隆语音回复）。合成由独立 `voice-service` 提供：MOSS-TTS-Nano 100M ONNX CPU 版，可与主后端跑在同一台低配服务器；未部署时自动回退浏览器朗读。

### 账号与配额

- 服务端注册 / 登录（PBKDF2-SHA256 加盐，密码不落明文），Token 鉴权。
- 每日注册名额上限 20（可配置），分析 / 克隆接口必须登录，避免 Key 被白嫖。
- 注册与登录接口带 IP 限速，上传文件限制 25MB，解析后立即清理临时文件。

## 界面截图

| 账号 | 上传 |
| --- | --- |
| ![账号注册](截图/账号注册.png) | ![选择文件](截图/选择聊天记录文件.png) |

| 解析 | 报告 |
| --- | --- |
| ![解析中](截图/聊天记录解析中.png) | ![关系图谱](截图/关系图谱展示.png) |

> 更多截图见 [`截图/`](截图) 目录。

## 导入教程

克隆页顶部可按平台查看步骤，简要版：

- **微信**：先把手机记录迁移/备份到电脑，再在自己电脑上用 WeChatMsg/MemoTrace、WeFlow 等本地工具导出某个会话为 JSON、CSV、TXT 或 HTML 后上传。不要上传微信加密数据库（`.db`/`.sqlite`）和密钥，服务器无法也不应该解密。
- **QQ**：电脑 QQ/TIM 打开目标会话的消息管理器，导出 TXT、HTML 或 MHT（也支持 QQChatExporter 的 JSON）后上传。
- **WhatsApp**：手机会话里「导出聊天」，选不含媒体得到 `.txt` 或包含媒体得到 `.zip`，直接上传。
- **通用**：JSON/JSONL、CSV（中英文表头、常见分隔符）、TXT（多种时间+发送者格式）、XLSX、截图 OCR。解析后会先预览消息数、参与者和时间范围，确认后再蒸馏。

## 声音克隆

```text
浏览器（录音/上传 + 授权确认）
   │  POST /api/clone/voice/profile
主后端 FastAPI ──VOICE_SERVICE_URL──▶ voice-service（同机，127.0.0.1:9000）
   │  POST /api/clone/voice                MOSS-TTS-Nano 100M ONNX，CPU 推理
   └─ 未配置 voice-service 时返回 reserved，前端回退浏览器朗读
```

- 模型选型针对低配服务器：MOSS-TTS-Nano（OpenMOSS，100M，Apache-2.0）ONNX 版官方称单核 CPU 可跑、无 PyTorch 推理依赖；质量上限不如大模型。部署步骤见 [`voice-service/README.md`](voice-service/README.md)。
- 只克隆已获得本人明确授权的声音；参考录音存放在服务端受控目录，不进 git，删除音色时同步删除。
- 说明：声音合成的真实效果需在部署机器上下载权重后验证，本仓库的自动化测试只覆盖接口与兜底逻辑。

## 系统架构

```text
┌──────────────┐   HTTPS    ┌───────────────┐   LangGraph   ┌────────────┐
│ React 19 SPA │ ─────────▶ │ FastAPI + WS  │ ────────────▶ │ DeepSeek   │
│ (Vite build) │            │ SQLite / OCR  │ ◀──────────── │ deepseek-  │
└──────────────┘            └───────────────┘               │ chat       │
                                   │                        └────────────┘
                              ┌────┴─────┐
                              │ Tesseract│  chi_sim + eng
                              └──────────┘
```

- **前端**：React 19 + TypeScript + Tailwind + Recharts，Vite 构建为纯静态资源。
- **后端**：FastAPI；LangGraph 编排分析 Agent，`langchain-deepseek` 调用模型。
- **存储**：SQLite（账号、Agent、聊天与游戏数据），文件系统存上传临时文件。
- **图片理解**：Tesseract OCR + LLM 结构化，不依赖视觉模型。

## 快速开始

### 后端

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # 填入 DEEPSEEK_API_KEY
uvicorn app.main:app --reload --port 8000
```

### 前端

```bash
cd frontend
npm install
npm run dev               # 默认代理到 http://127.0.0.1:8000
```

构建产物：

```bash
npm run build             # 输出到 frontend/dist
```

## 环境变量

| 变量 | 说明 | 默认 |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | DeepSeek API Key（必填） | — |
| `ALLOWED_ORIGINS` | CORS 允许来源，逗号分隔 | `https://re.xupy.top,http://127.0.0.1:5173` |
| `MAX_UPLOAD_MB` | 单文件上传上限 | `25` |
| `AUTH_SECRET` | 账号 Token 签名密钥（必填） | — |
| `DAILY_REGISTER_LIMIT` | 每日注册名额 | `20` |
| `MUSIC_API_URL` | 在线歌单接口（Meting 协议） | `api.injahow.cn/meting` |
| `MUSIC_TRACKS` | 接口不可用时的兜底歌单（JSON） | 空 |
| `OCR_LANG` | Tesseract 语言包 | `chi_sim+eng` |
| `VOICE_SERVICE_URL` | voice-service 地址（同机部署用 `http://127.0.0.1:9000`），未配置时浏览器朗读兜底 | 空 |
| `VOICE_DATA_DIR` | 未部署 voice-service 时参考录音的本地存放目录 | `backend/data/voices` |
| `VOICE_MAX_UPLOAD_MB` | 参考录音大小上限 | `25` |

## API 一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/auth/register` | 注册，返回 token |
| POST | `/api/auth/login` | 登录 |
| GET | `/api/auth/stats` | 今日注册名额 |
| POST | `/api/upload`、`/api/upload/batch` | 上传并解析聊天记录 / 截图 |
| POST | `/api/analyze` | 生成关系报告（需登录） |
| POST | `/api/clone/distill` | 由聊天记录蒸馏克隆（需登录） |
| POST | `/api/clone/describe` | 由文字描述生成克隆（需登录） |
| POST | `/api/clone/chat` | 与克隆对话 |
| POST | `/api/clone/voice/profile` | 上传录音创建音色档案（需授权确认） |
| POST | `/api/clone/voice` | 克隆语音合成（返回 wav，未部署时 reserved 兜底） |
| DELETE | `/api/clone/voice/profile/{voice_id}` | 删除音色档案 |
| GET | `/api/stickers/builtin` | 内置表情列表 |
| GET | `/api/music/tracks` | 在线歌单 |

## 目录结构

```text
.
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI 入口、路由、鉴权
│   │   ├── auth.py          # 账号、Token、每日名额
│   │   ├── parser.py        # JSON/CSV/TXT/数据库/截图解析
│   │   ├── graph.py         # LangGraph 分析流程
│   │   ├── stickers.py      # 表情包
│   │   └── agents/          # 各分析 Agent、克隆、OCR 结构化
│   └── tests/
├── frontend/
│   └── src/                 # React 页面与组件
├── voice-service/           # MOSS-TTS-Nano ONNX CPU 声音克隆服务（独立部署）
├── samples/                 # 示例数据
└── scripts/                 # 发布脚本
```

## 部署

生产环境使用 Nginx + systemd + Let's Encrypt：

```bash
# 后端
useradd -r -s /sbin/nologin appuser || true
rsync -a backend/ /opt/relation-slice/backend/
python3 -m venv /opt/relation-slice/backend/.venv
/opt/relation-slice/backend/.venv/bin/pip install -r /opt/relation-slice/backend/requirements.txt

# systemd
systemctl daemon-reload && systemctl enable --now relation-slice

# Nginx（站点根目录指向 frontend/dist，/api 反代 127.0.0.1:8010）
certbot --nginx -d re.xupy.top
```

系统依赖：`python3-venv`、`tesseract-ocr`、`tesseract-ocr-chi-sim`。

声音克隆与主后端同机部署即可（低配 CPU 服务器）：按 [`voice-service/README.md`](voice-service/README.md) 在服务器上克隆 MOSS-TTS-Nano 官方仓库、装依赖、下载 ONNX 权重，以 systemd 或 Docker 启动 voice-service（只绑 `127.0.0.1:9000`），再给主后端设置 `VOICE_SERVICE_URL=http://127.0.0.1:9000`。

## 安全与合规

- **不要提交** `.env`、API Key、真实聊天记录、数据库与未授权截图；`.gitignore` 已覆盖。
- 服务的 API Key 只保存在服务器环境变量中，前端不接触。
- 克隆结果只是基于文本风格的 AI 模拟，不代表真人本人，禁止用于冒充、骚扰、诈骗等场景。
- 若公开部署，请自行配置访问控制与日志审计，并按所在地法律处理用户数据。

## Roadmap

- [ ] Dockerfile / docker-compose 一键部署
- [ ] 分析结果持久化与服务端历史
- [x] 真实声音克隆接入与授权校验（MOSS-TTS-Nano ONNX CPU，待部署机器实测效果）
- [x] 微信/QQ/WhatsApp 导出导入流程与解析预览
- [ ] 多语言界面

## License

MIT
