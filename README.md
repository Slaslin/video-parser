# 视频直连解析 video-parser

粘贴整段分享文案（可一次多条），解析出**抖音 / 快手 / B站 / 推特(X)** 的无水印直链并下载。
静态前端 + 零依赖 Python 服务端（标准库 `http.server` + `urllib`，无需 pip 安装任何包）。

```
index.html        静态前端（可部署 GitHub Pages）
server.py         后端入口：/api/parse、/api/download（防盗链代理）、/api/health
lib/parsers.py    各平台公开解析方法（平台改版只改这里）
deploy.sh         服务器一键部署（systemd）
```

## 本地运行

```bash
python3 server.py            # 默认 http://localhost:8787
PORT=9000 python3 server.py  # 换端口
```

打开页面粘贴分享文案即可。同源部署时前端 API 地址留空。

接口：

```bash
curl -X POST localhost:8787/api/parse -H 'Content-Type: application/json' \
  -d '{"text":"复制打开抖音 https://v.douyin.com/xxxx/"}'
curl 'localhost:8787/api/parse?url=https://www.bilibili.com/video/BVxxxx'
# 下载代理（处理防盗链，仅允许平台 CDN 域名）
curl -L 'localhost:8787/api/download?url=<直链>&filename=video.mp4' -o video.mp4
```

## 各平台状态（2026-12-30 实测）

| 平台 | 方法 | 状态 |
|---|---|---|
| 抖音 | 短链跳转拿 ID → `iesdouyin.com/share/video/{id}` 分享页 `_ROUTER_DATA`，`playwm→play` 去水印 | ✅ 实测通过（用户分享链接，含下载代理 206） |
| 快手 | 短链跳转拿 photoId → `v.m.chenzhongtech.com/fw/photo/{id}` 的 `INIT_STATE` manifest 阶梯 | ✅ 实测通过（1920p/1280p，下载代理 206） |
| B站 | 公开 API `view` + `playurl`（fnval=1 合并流），匿名 buvid 降风控；view 被风控时抓视频页 `__INITIAL_STATE__` 兜底 | ✅ 实测通过 720P（未登录上限）。注意：频繁请求会触发 412 临时风控，过一会儿恢复；个别 CDN 节点下载偶发 403，重新解析换节点 |
| 推特/X | syndication 公开接口；被 403 时自动走 FxTwitter 公开接口兜底 | ✅ 实测通过（本机 syndication 全 403，FxTwitter 返回 1080p/720p/360p/270p，下载代理 206） |
| 视频号 | 无可靠公开方法（需微信登录态、接口加密） | ❌ 明确返回不支持，不编造结果 |

全部走公开分享页/公开接口，**不带任何账号 Cookie / 密钥**。直链有时效，过期重新解析。
平台随时可能改版或风控，解析失败时先看返回的错误信息，修 `lib/parsers.py` 对应函数。

## 部署

### 前端 → GitHub Pages

仓库根目录就是站点根（`index.html`）。仓库 Settings → Pages → Deploy from branch（main / root）即可。
Pages 是 HTTPS，**调 HTTP 后端会被浏览器以混合内容拦截**，后端必须有 HTTPS（见下），
然后在页面「后端 API 地址」里填后端域名（存 localStorage，只填一次）。

### 后端 → 自己的服务器（512MB 内存足够）

```bash
git clone <仓库地址> video-parser && cd video-parser
sudo bash deploy.sh          # 默认 8787 端口，写 systemd unit 并启动
sudo bash deploy.sh 9000     # 或指定端口
journalctl -u video-parser -f
```

服务内存上限在 unit 里设了 192M（解析是 IO 型，实际占用远低于此）。

### HTTPS 方案（二选一）

前提：服务器 80/443 已被现有服务占用、内存 512MB。

**A. Cloudflare Tunnel（推荐，最省事）**
- 优点：不用开任何入站端口、不用管证书、自动 HTTPS；`cloudflared` 静态二进制常驻约 20–40MB 内存，512MB 机器无压力；不影响现有 80/443 服务。
- 前提：有一个域名托管在 Cloudflare（免费版即可）。没有域名的话可用 Quick Tunnel 临时试用，但 URL 每次重启会变，不适合长期填进前端。
- 步骤：
  1. 服务器装 cloudflared：`curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared`（ARM 机器换 arm64 包）
  2. `cloudflared tunnel login`（浏览器授权）→ `cloudflared tunnel create video-parser`
  3. `cloudflared tunnel route dns video-parser vp.你的域名`
  4. 写 `~/.cloudflared/config.yml`：`tunnel: <id>`、`credentials-file: <json路径>`，ingress 把 `vp.你的域名` 指到 `http://localhost:8787`
  5. `sudo cloudflared service install && sudo systemctl enable --now cloudflared`
  6. 前端 API 地址填 `https://vp.你的域名`

**B. sslip.io 域名 + Let's Encrypt（无自有域名时）**
- `你的IP.sslip.io` 免费解析到服务器 IP，配合 acme.sh 申请证书。
- 难点：HTTP-01 验证需要 80 端口，而 80 已被占用——要么临时停现有服务申请、要么在现有 443 服务里加反代把 `IP.sslip.io` 转到 8787（取决于现有服务是什么）；certbot 在 512MB 上偏重，用 acme.sh（纯 shell）更合适。证书 90 天要续期，acme.sh 可自动续，但续期同样要过验证。
- 结论：能用 A 就用 A；B 只适合没有域名、且愿意折腾现有 443 服务反代的情况。

### 其他后端托管选项

- **Render / Railway**：直接连 GitHub 仓库，启动命令 `python3 server.py`（平台注入 `PORT`，代码已兼容），自带 HTTPS。免费档会休眠、冷启动慢，且机房 IP 解析抖音/B站可能被风控（海外 IP 对 B站尤其不友好），不如自己的服务器。
- **Cloudflare Workers**：本项目是 Python，Workers 不直接支持；要移植需把 `lib/parsers.py` 改写成 JS fetch 版，工作量不大但不在本仓库范围内。
- **VPS**：即上面的 `deploy.sh` 路线。

## 安全说明

- `/api/download` 只代理白名单内的平台 CDN 域名，避免被当开放代理。
- 服务本身无鉴权：公网部署后任何人都能调用解析。介意的话在反代/Tunnel 层加访问控制（如 Cloudflare Access），或只在自己用时启动。
- 仅供个人保存自己有权使用的内容，请遵守各平台条款与版权法规。

## License

MIT
