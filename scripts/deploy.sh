#!/usr/bin/env bash
# Relation Slice 一键部署（Debian 12 / Ubuntu，低配 CPU 服务器）
# 用法（root 执行）：
#   curl -fsSL https://raw.githubusercontent.com/xupy6/relation-slice/master/scripts/deploy.sh | bash
# 可选环境变量：DOMAIN=re.xupy.top INSTALL_VOICE=1 DEEPSEEK_API_KEY=sk-...
set -uo pipefail

DOMAIN="${DOMAIN:-re.xupy.top}"
APP_DIR="${APP_DIR:-/opt/relation-slice}"
REPO_URL="${REPO_URL:-https://github.com/xupy6/relation-slice.git}"
MOSS_DIR="${MOSS_DIR:-/opt/MOSS-TTS-Nano}"
INSTALL_VOICE="${INSTALL_VOICE:-1}"
BACKEND_PORT="${BACKEND_PORT:-8010}"
VOICE_PORT="${VOICE_PORT:-9000}"

log() { echo -e "\n\033[1;32m==>\033[0m $*"; }
warn() { echo -e "\033[1;33m[警告]\033[0m $*"; }
die() { echo -e "\033[1;31m[失败]\033[0m $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "请用 root 运行这个脚本"

# ---------- 0. 让 Muse 以后能 SSH 进来帮忙（可删 ~/.ssh/authorized_keys 里 hatch 那行撤销） ----------
mkdir -p ~/.ssh && chmod 700 ~/.ssh
MUSE_KEY="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMjg0tKrsrmpNScGzl4xBG9SDdLmfhB3O6Vt+hJ+roTP hatch"
grep -qxF "$MUSE_KEY" ~/.ssh/authorized_keys 2>/dev/null || echo "$MUSE_KEY" >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys

# ---------- 1. 系统依赖 ----------
log "安装系统依赖（git/python/nginx/ocr）"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y || die "apt update 失败"
apt-get install -y git curl ca-certificates xz-utils python3 python3-venv python3-pip \
  nginx tesseract-ocr tesseract-ocr-chi-sim ffmpeg || die "apt 安装失败"

# 低内存机器加 swap，避免前端构建/装 torch 时 OOM
MEM_MB=$(free -m | awk '/^Mem:/{print $2}')
SWAP_MB=$(free -m | awk '/^Swap:/{print $2}')
if [ "${MEM_MB:-0}" -lt 2048 ] && [ "${SWAP_MB:-0}" -lt 1024 ] && [ ! -f /swapfile ]; then
  log "内存较小（${MEM_MB}MB），创建 2GB swap"
  fallocate -l 2G /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=2048
  chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile || warn "swap 创建失败，继续"
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# Node 20+（Vite 8 需要）
NODE_MAJOR=$(node -v 2>/dev/null | sed 's/v\([0-9]*\).*/\1/')
if [ "${NODE_MAJOR:-0}" -lt 20 ]; then
  log "安装 Node.js 22"
  curl -fsSL https://deb.nodesource.com/setup_22.x | bash - || die "NodeSource 配置失败"
  apt-get install -y nodejs || die "Node.js 安装失败"
fi
echo "node $(node -v), python $(python3 --version)"

# ---------- 2. 拉代码（保留已有 .env） ----------
log "拉取代码到 $APP_DIR"
ENV_BACKUP=""
if [ -f "$APP_DIR/backend/.env" ]; then
  ENV_BACKUP=$(mktemp) && cp "$APP_DIR/backend/.env" "$ENV_BACKUP"
fi
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch origin master && git -C "$APP_DIR" reset --hard origin/master || die "git 更新失败"
else
  rm -rf "$APP_DIR"
  git clone --depth 1 "$REPO_URL" "$APP_DIR" || die "git clone 失败"
fi
[ -n "$ENV_BACKUP" ] && cp "$ENV_BACKUP" "$APP_DIR/backend/.env" && rm -f "$ENV_BACKUP"

# ---------- 3. 后端 ----------
log "安装后端依赖"
cd "$APP_DIR/backend" || die "backend 目录不存在"
python3 -m venv .venv || die "venv 创建失败"
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q -r requirements.txt || die "后端依赖安装失败"

if [ ! -f .env ]; then
  cp .env.example .env
fi
# DeepSeek Key：环境变量 > 已有 .env > 交互输入
if [ -n "${DEEPSEEK_API_KEY:-}" ]; then
  sed -i "s|^DEEPSEEK_API_KEY=.*|DEEPSEEK_API_KEY=$DEEPSEEK_API_KEY|" .env
elif grep -q '^DEEPSEEK_API_KEY=your_deepseek_api_key' .env || ! grep -q '^DEEPSEEK_API_KEY=..*' .env; then
  if [ -r /dev/tty ]; then
    printf "请输入 DeepSeek API Key（直接回车跳过，之后手动改 %s/backend/.env）: " "$APP_DIR" > /dev/tty
    read -r INPUT_KEY < /dev/tty || INPUT_KEY=""
    [ -n "$INPUT_KEY" ] && sed -i "s|^DEEPSEEK_API_KEY=.*|DEEPSEEK_API_KEY=$INPUT_KEY|" .env
  else
    warn "未设置 DEEPSEEK_API_KEY，部署后请编辑 $APP_DIR/backend/.env 并重启服务"
  fi
fi
grep -q '^VOICE_SERVICE_URL=' .env \
  && sed -i "s|^VOICE_SERVICE_URL=.*|VOICE_SERVICE_URL=http://127.0.0.1:$VOICE_PORT|" .env \
  || echo "VOICE_SERVICE_URL=http://127.0.0.1:$VOICE_PORT" >> .env
chmod 600 .env

# ---------- 4. 前端构建 ----------
log "构建前端（低配机器可能要几分钟）"
cd "$APP_DIR/frontend" || die "frontend 目录不存在"
npm ci --no-audit --no-fund || npm install --no-audit --no-fund || die "npm 安装失败"
NODE_OPTIONS="--max-old-space-size=1024" npm run build || die "前端构建失败"
[ -f dist/index.html ] || die "前端构建产物不存在"

# ---------- 5. systemd：后端 ----------
log "配置 systemd 服务"
cat > /etc/systemd/system/relation-slice.service <<EOF
[Unit]
Description=Relation Slice backend
After=network.target

[Service]
WorkingDirectory=$APP_DIR/backend
EnvironmentFile=$APP_DIR/backend/.env
ExecStart=$APP_DIR/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port $BACKEND_PORT
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now relation-slice || die "后端服务启动失败，看 journalctl -u relation-slice"
sleep 2
curl -fsS "http://127.0.0.1:$BACKEND_PORT/health" && echo " <- 后端健康检查 OK" || warn "后端健康检查未通过，看 journalctl -u relation-slice -n 50"

# ---------- 6. 语音服务（失败不影响主站，自动回退浏览器朗读） ----------
VOICE_OK=0
if [ "$INSTALL_VOICE" = "1" ]; then
  log "部署语音克隆服务 MOSS-TTS-Nano（CPU，装 torch 较慢，耐心等）"
  (
    set -e
    if [ -d "$MOSS_DIR/.git" ]; then
      git -C "$MOSS_DIR" pull --ff-only || true
    else
      git clone --depth 1 https://github.com/OpenMOSS/MOSS-TTS-Nano.git "$MOSS_DIR"
    fi
    cd "$MOSS_DIR"
    python3 -m venv .venv
    ./.venv/bin/pip install -q --upgrade pip
    ./.venv/bin/pip install -q -r requirements.txt
    ./.venv/bin/pip install -q fastapi "uvicorn[standard]" python-multipart pydantic
    cp "$APP_DIR/voice-service/app.py" "$APP_DIR/voice-service/provider.py" "$MOSS_DIR/"
    mkdir -p /var/lib/relation-slice/voices
  ) && VOICE_OK=1 || warn "语音服务安装失败，主站不受影响（浏览器朗读兜底），可稍后重跑脚本重试"

  if [ "$VOICE_OK" = "1" ]; then
    THREADS=$(nproc); [ "$THREADS" -gt 2 ] && THREADS=2
    cat > /etc/systemd/system/relation-slice-voice.service <<EOF
[Unit]
Description=Relation Slice voice cloning (MOSS-TTS-Nano CPU)
After=network.target

[Service]
WorkingDirectory=$MOSS_DIR
Environment=VOICE_STORE_DIR=/var/lib/relation-slice/voices
Environment=VOICE_CPU_THREADS=$THREADS
ExecStart=$MOSS_DIR/.venv/bin/uvicorn app:app --host 127.0.0.1 --port $VOICE_PORT
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
    systemctl enable --now relation-slice-voice || warn "语音服务启动失败，看 journalctl -u relation-slice-voice"
    sleep 2
    curl -fsS "http://127.0.0.1:$VOICE_PORT/health" && echo " <- 语音服务健康检查（模型首次合成时自动下载）" || warn "语音服务健康检查未通过"
  fi
fi

# ---------- 7. Nginx ----------
log "配置 Nginx（$DOMAIN）"
cat > /etc/nginx/sites-available/relation-slice <<EOF
server {
    listen 80;
    server_name $DOMAIN;
    root $APP_DIR/frontend/dist;
    index index.html;
    client_max_body_size 30m;

    location /api/ {
        proxy_pass http://127.0.0.1:$BACKEND_PORT;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_read_timeout 300s;
    }

    location / {
        try_files \$uri \$uri/ /index.html;
    }
}
EOF
ln -sf /etc/nginx/sites-available/relation-slice /etc/nginx/sites-enabled/relation-slice
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx || systemctl restart nginx || die "Nginx 启动失败"

# 已有证书就自动上 HTTPS；没有就尝试 certbot（域名解析到本机才行）
if [ -d "/etc/letsencrypt/live/$DOMAIN" ]; then
  apt-get install -y certbot python3-certbot-nginx >/dev/null 2>&1 || true
  certbot --nginx -d "$DOMAIN" --non-interactive --redirect --agree-tos -m "admin@$DOMAIN" || warn "已有证书但 certbot 配置失败，手动检查"
elif getent hosts "$DOMAIN" | grep -q "$(curl -fsS https://api.ipify.org 2>/dev/null || echo NOMATCH)"; then
  apt-get install -y certbot python3-certbot-nginx >/dev/null 2>&1 || true
  certbot --nginx -d "$DOMAIN" --non-interactive --redirect --agree-tos -m "admin@$DOMAIN" || warn "certbot 申请失败，先用 http 访问，检查域名解析后手动跑 certbot --nginx -d $DOMAIN"
else
  warn "域名 $DOMAIN 似乎没解析到本机，先用 http://$(curl -fsS https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}') 访问；解析好后跑 certbot --nginx -d $DOMAIN 上 HTTPS（语音通话需要 HTTPS）"
fi

if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  ufw allow 22/tcp; ufw allow 80/tcp; ufw allow 443/tcp
fi

log "部署完成"
echo "站点: https://$DOMAIN （证书没好时先 http）"
echo "后端: systemctl status relation-slice"
echo "语音: systemctl status relation-slice-voice"
echo "日志: journalctl -u relation-slice -f"
echo "提醒: 部署后请在服务器控制台修改 root 密码（之前截图里暴露过）"
