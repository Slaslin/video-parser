#!/usr/bin/env bash
# 在服务器上部署 video-parser 后端（Debian/Ubuntu，Python 3 标准库零依赖）。
# 用法：把本目录放到服务器后，在目录内执行  sudo bash deploy.sh [端口]
# 默认端口 8787，写 systemd unit 并启动；重复执行可更新。
set -euo pipefail

PORT="${1:-8787}"
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
SERVICE="video-parser"
RUN_USER="${SUDO_USER:-$(id -un)}"

command -v python3 >/dev/null || { echo "需要 python3（apt install -y python3）"; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3, 9), sys.version'

echo "==> 部署目录: $APP_DIR  端口: $PORT  运行用户: $RUN_USER"

# 内存小的机器（512MB）限制服务内存，解析是 IO 型，128MB 足够
cat > "/etc/systemd/system/${SERVICE}.service" <<EOF
[Unit]
Description=Video Parser API (douyin/kuaishou/bilibili/twitter)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${APP_DIR}
Environment=PORT=${PORT}
Environment=HOST=0.0.0.0
ExecStart=/usr/bin/python3 ${APP_DIR}/server.py
Restart=on-failure
RestartSec=3
MemoryMax=192M
NoNewPrivileges=true
ProtectSystem=full
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now "${SERVICE}"
sleep 1
systemctl --no-pager --full status "${SERVICE}" | head -12 || true

echo "==> 本机健康检查:"
curl -s "http://127.0.0.1:${PORT}/api/health" || wget -qO- "http://127.0.0.1:${PORT}/api/health"
echo
cat <<EOF

完成。后续二选一给它套 HTTPS（GitHub Pages 前端调 HTTP 后端会被浏览器拦）：
  A) Cloudflare Tunnel（推荐，见 README「HTTPS 方案」）
  B) sslip.io 域名 + acme.sh 证书 + 现有 443 服务反代（见 README）
注意：云厂商安全组/防火墙如需直连 ${PORT} 端口要放行；走 Tunnel 则不用开任何入站端口。
日志: journalctl -u ${SERVICE} -f
EOF
