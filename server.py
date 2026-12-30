#!/usr/bin/env python3
"""视频直连解析 - 零依赖 Python 服务端（标准库 http.server + urllib，Python >= 3.9）。

  GET  /              前端页面（index.html）
  GET  /api/health
  POST /api/parse     {"text": "整段分享文案"} 或 {"url": "..."}
  GET  /api/parse?url=...
  GET  /api/download?url=<直链>&filename=<名>   防盗链代理下载（白名单 CDN 域名）

环境变量：PORT（默认 8787）、HOST（默认 0.0.0.0）
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from lib.parsers import UA_DESKTOP, UA_MOBILE, parse_text

BASE = Path(__file__).resolve().parent
INDEX = BASE / "index.html"

# 下载代理只允许各平台 CDN，避免被当成开放代理/SSRF
DOWNLOAD_ALLOW = [re.compile(p) for p in (
    r"(^|\.)douyinvod\.com$", r"(^|\.)douyin\.com$", r"(^|\.)iesdouyin\.com$",
    r"(^|\.)snssdk\.com$",
    r"(^|\.)bilivideo\.(com|cn)$", r"(^|\.)hdslb\.com$",
    r"(^|\.)kuaishou\.com$", r"(^|\.)chenzhongtech\.com$", r"(^|\.)gifshow\.com$",
    r"(^|\.)yximgs\.com$", r"(^|\.)kwaidc\.com$", r"(^|\.)kwimgs\.com$",
    r"(^|\.)kwaicdn\.com$",
    r"(^|\.)twimg\.com$",
)]


def referer_for(host):
    if re.search(r"douyin|iesdouyin|snssdk", host):
        return "https://www.douyin.com/"
    if re.search(r"bilivideo|hdslb", host):
        return "https://www.bilibili.com/"
    if re.search(r"kuaishou|chenzhongtech|gifshow|yximgs|kwaidc|kwimgs|kwaicdn", host):
        return "https://www.kuaishou.com/"
    if "twimg" in host:
        return "https://x.com/"
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "video-parser/1.0"

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} {fmt % args}", flush=True)

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                body = INDEX.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif u.path == "/api/health":
                self._json(200, {"ok": True, "service": "video-parser"})
            elif u.path == "/api/parse":
                text = (params.get("url") or params.get("text") or [""])[0]
                if not text:
                    return self._json(400, {"ok": False, "error": "缺少 url 参数"})
                self._json(200, parse_text(text))
            elif u.path == "/api/download":
                self._download(params)
            else:
                self._json(404, {"ok": False, "error": "not found"})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self._json(500, {"ok": False, "error": str(e)})
            except Exception:
                pass

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        try:
            if u.path != "/api/parse":
                return self._json(404, {"ok": False, "error": "not found"})
            length = int(self.headers.get("Content-Length") or 0)
            if length > 1024 * 1024:
                return self._json(413, {"ok": False, "error": "请求体过大"})
            raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""
            try:
                body = json.loads(raw or "{}")
            except Exception:
                body = {"text": raw}
            text = body.get("text") or body.get("url") or ""
            if not text:
                return self._json(400, {"ok": False, "error": "缺少 text/url"})
            self._json(200, parse_text(text))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self._json(500, {"ok": False, "error": str(e)})
            except Exception:
                pass

    def _download(self, params):
        target = (params.get("url") or [""])[0]
        parsed = urllib.parse.urlparse(target)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or not any(r.search(host) for r in DOWNLOAD_ALLOW):
            return self._json(403, {"ok": False,
                                    "error": f"下载代理只允许平台 CDN 域名，拒绝 {host or target[:60]}"})
        filename = re.sub(r'[\\/:*?"<>|\r\n]', "_",
                          (params.get("filename") or ["video.mp4"])[0])[:120]
        headers = {
            "User-Agent": UA_DESKTOP if re.search(r"twimg|bilivideo", host) else UA_MOBILE,
        }
        ref = referer_for(host)
        if ref:
            headers["Referer"] = ref
        if self.headers.get("Range"):
            headers["Range"] = self.headers["Range"]
        req = urllib.request.Request(target, headers=headers)
        try:
            upstream = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as e:
            return self._json(502, {"ok": False,
                                    "error": f"上游 CDN 返回 HTTP {e.code}（直链可能已过期，重新解析一次）"})
        except Exception as e:
            return self._json(502, {"ok": False, "error": f"上游请求失败：{e}"})
        with upstream:
            self.send_response(upstream.status)
            self.send_header("Content-Type", upstream.headers.get("Content-Type", "video/mp4"))
            self.send_header("Content-Disposition",
                             f"attachment; filename*=UTF-8''{urllib.parse.quote(filename)}")
            self.send_header("Accept-Ranges", "bytes")
            self._cors()
            for h in ("Content-Length", "Content-Range"):
                v = upstream.headers.get(h)
                if v:
                    self.send_header(h, v)
            self.end_headers()
            while True:
                chunk = upstream.read(64 * 1024)
                if not chunk:
                    break
                self.wfile.write(chunk)


def main():
    port = int(os.environ.get("PORT", "8787"))
    host = os.environ.get("HOST", "0.0.0.0")
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"video-parser listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
