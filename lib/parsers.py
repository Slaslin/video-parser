"""各平台公开解析方法（Python 标准库，零依赖）。

全部走公开分享页 / 公开接口，不带任何账号 Cookie / 密钥。
平台改版后这里是唯一需要修的地方。
"""
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request

UA_MOBILE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
UA_DESKTOP = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")


def http_get(url, ua=UA_MOBILE, referer=None, cookie=None, timeout=15):
    headers = {
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/json,*/*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    if referer:
        headers["Referer"] = referer
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(req, timeout=timeout)


def http_text(url, **kw):
    with http_get(url, **kw) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        raw = resp.read()
        if raw[:2] == b"\x1f\x8b":  # 部分站点无视 Accept-Encoding 直接 gzip
            import gzip
            raw = gzip.decompress(raw)
        return raw.decode(charset, errors="replace"), resp.geturl()


def http_json(url, **kw):
    text, _ = http_text(url, **kw)
    return json.loads(text)


def resolve_final_url(url):
    with http_get(url, ua=UA_MOBILE) as resp:
        return resp.geturl() or url


def extract_urls(text):
    if not text:
        return []
    found = re.findall(r"https?://[^\s<>\"'，。；、）】]+", str(text), flags=re.I)
    out = []
    for u in found:
        u = u.rstrip(".,;:!?")
        if u not in out:
            out.append(u)
    return out


def extract_assigned_json(html, marker):
    """在 HTML 里找 `marker = { ... }` 并按括号配平切出 JSON。"""
    idx = html.find(marker)
    if idx < 0:
        return None
    start = html.find("{", idx + len(marker))
    if start < 0:
        return None
    depth, in_str, esc = 0, False, False
    for i in range(start, len(html)):
        ch = html[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(html[start:i + 1])
                except Exception:
                    return None
    return None


def deep_find(obj, keys, depth=0):
    if not isinstance(obj, dict) or depth > 12:
        return None
    for k in keys:
        v = obj.get(k)
        if v not in (None, ""):
            return v
    for v in obj.values():
        hit = deep_find(v, keys, depth + 1)
        if hit is not None:
            return hit
    return None


def clean_title(s, fallback):
    t = re.sub(r"\s+", " ", str(s or "")).strip()
    return t or fallback


# ---------------- 抖音 ----------------
# 短链跳转拿 aweme_id -> iesdouyin 分享页 window._ROUTER_DATA
# -> loaderData.*.videoInfoRes.item_list[0].video.play_addr
# playwm 换 play 去水印；bit_rate 给多档。
# 注：2026-12 实测抖音 www 分享页结构已变，iesdouyin 移动分享页仍是公开可用路径。
def parse_douyin(url):
    m = re.search(r"/video/(\d{10,})", url) or re.search(r"modal_id=(\d{10,})", url)
    aweme_id = m.group(1) if m else None
    if not aweme_id:
        final = resolve_final_url(url)
        m = (re.search(r"/video/(\d{10,})", final) or re.search(r"modal_id=(\d{10,})", final)
             or re.search(r"/share/video/(\d{10,})", final))
        if not m:
            raise ValueError(f"抖音短链跳转后未找到作品 ID（落点：{final[:120]}）")
        aweme_id = m.group(1)
    html, _ = http_text(f"https://www.iesdouyin.com/share/video/{aweme_id}/",
                        ua=UA_MOBILE, referer="https://www.douyin.com/")
    data = extract_assigned_json(html, "_ROUTER_DATA")
    if not data:
        raise ValueError("iesdouyin 分享页未返回 _ROUTER_DATA（可能被风控或页面改版）")
    item = None
    for v in (data.get("loaderData") or {}).values():
        lst = isinstance(v, dict) and (v.get("videoInfoRes") or {}).get("item_list")
        if isinstance(lst, list) and lst:
            item = lst[0]
            break
    if not item:
        raise ValueError("分享页数据里没有 item_list（作品可能已删除/私密）")
    video = item.get("video") or {}
    formats, seen = [], set()

    def push(label, u, w=None, h=None):
        if not u:
            return
        clean = u.replace("\\u002F", "/").replace("\\/", "/").replace("/playwm/", "/play/")
        if clean in seen:
            return
        seen.add(clean)
        formats.append({"label": label, "url": clean, "width": w, "height": h})

    for br in video.get("bit_rate") or []:
        pa = br.get("play_addr") or {}
        push(f"{pa.get('height') or br.get('gear_name') or '档位'}p",
             (pa.get("url_list") or [None])[0], pa.get("width"), pa.get("height"))
    pa0 = video.get("play_addr") or {}
    push(f"{pa0['height']}p" if pa0.get("height") else "默认",
         (pa0.get("url_list") or [None])[0], pa0.get("width"), pa0.get("height"))
    if not formats and pa0.get("uri"):
        push("默认", "https://www.douyin.com/aweme/v1/play/?video_id="
             + urllib.parse.quote(pa0["uri"]) + "&ratio=1080p&line=0")
    if not formats:
        raise ValueError("分享页里没有播放地址（可能是图文作品）")
    formats.sort(key=lambda f: -(f["height"] or 0))
    return {
        "platform": "douyin",
        "title": clean_title(item.get("desc"), "抖音视频"),
        "author": (item.get("author") or {}).get("nickname", ""),
        "cover": ((video.get("cover") or {}).get("url_list") or [""])[0],
        "duration": round(video["duration"] / 1000) if video.get("duration") else None,
        "formats": formats,
        "sourceUrl": f"https://www.douyin.com/video/{aweme_id}",
    }


# ---------------- 快手 ----------------
# 短链跳转拿 photoId -> v.m.chenzhongtech.com/fw/photo/{id} 移动分享页
# -> window.INIT_STATE，递归定位 photo 节点，manifest 阶梯取直链。
# 兜底 __INITIAL_STATE__ 的 videoUrl。
def parse_kuaishou(url):
    pat = r"/(?:fw/photo|short-video|fw/long-video)/([A-Za-z0-9_-]+)"
    m = re.search(pat, url)
    photo_id = m.group(1) if m else None
    if not photo_id:
        final = resolve_final_url(url)
        m = re.search(pat, final) or re.search(r"[?&]photoId=([A-Za-z0-9_-]+)", final)
        if not m:
            raise ValueError(f"快手短链跳转后未找到作品 ID（落点：{final[:120]}）")
        photo_id = m.group(1)
    page_url = f"https://v.m.chenzhongtech.com/fw/photo/{photo_id}"
    html, _ = http_text(page_url, ua=UA_MOBILE)
    state = (extract_assigned_json(html, "window.INIT_STATE")
             or extract_assigned_json(html, "INIT_STATE")
             or extract_assigned_json(html, "window.__INITIAL_STATE__"))
    if not state:
        raise ValueError("快手分享页未返回 INIT_STATE（可能被风控或页面改版）")

    photo = None

    def walk(o, d=0):
        nonlocal photo
        if photo is not None or not isinstance(o, dict) or d > 10:
            return
        if o.get("manifest") and ("caption" in o or o.get("coverUrls")):
            photo = o
            return
        for v in o.values():
            walk(v, d + 1)

    walk(state)
    formats, seen = [], set()

    def push(label, u, w=None, h=None):
        if not u or u in seen:
            return
        seen.add(u)
        formats.append({"label": label, "url": u, "width": w, "height": h})

    if photo and photo.get("manifest"):
        for s in photo["manifest"].get("adaptationSet") or []:
            reps = sorted(s.get("representation") or [],
                          key=lambda r: -(r.get("avgBitrate") or r.get("bitrate") or 0))
            seen_h = set()
            for rep in reps:
                h = rep.get("height")
                if h and h in seen_h:
                    continue  # 同高度多编码只留码率最高
                if h:
                    seen_h.add(h)
                push(f"{h or '?'}p", rep.get("url") or (rep.get("backupUrl") or [None])[0],
                     rep.get("width"), h)
    if not formats:
        vu = deep_find(state, ["videoUrl", "photoUrl", "mainUrl"])
        if isinstance(vu, str) and vu.startswith("http"):
            push("默认", vu)
    if not formats:
        raise ValueError("快手分享页里没有视频直链（可能是图集作品）")
    formats.sort(key=lambda f: -(f["height"] or 0))
    cover = ""
    if photo and photo.get("coverUrls"):
        c0 = photo["coverUrls"][0]
        cover = c0.get("url", "") if isinstance(c0, dict) else c0
    if not cover:
        cover = deep_find(state, ["coverUrl"]) or ""
    return {
        "platform": "kuaishou",
        "title": clean_title(photo and photo.get("caption"), "快手视频"),
        "author": (photo and (photo.get("userName") or (photo.get("user") or {}).get("name"))) \
                  or deep_find(state, ["userName"]) or "",
        "cover": cover if isinstance(cover, str) else "",
        "duration": round(photo["duration"] / 1000) if photo and photo.get("duration") else None,
        "formats": formats,
        "sourceUrl": page_url,
    }


# ---------------- B站 ----------------
# 公开 API：x/web-interface/view 拿 cid -> x/player/playurl fnval=1 合并流。
# 未登录最高 720P（qn=64）。匿名 buvid 设备标识降低 -412 风控。
def parse_bilibili(url):
    m = re.search(r"(BV[0-9A-Za-z]{10})", url)
    bvid = m.group(1) if m else None
    m = re.search(r"/av(\d+)", url, flags=re.I)
    aid = m.group(1) if m else None
    if not bvid and not aid:
        final = resolve_final_url(url)
        m = re.search(r"(BV[0-9A-Za-z]{10})", final)
        bvid = m.group(1) if m else None
        m = re.search(r"/av(\d+)", final, flags=re.I)
        aid = m.group(1) if m else None
        if not bvid and not aid:
            raise ValueError(f"B站链接里未找到 BV/av 号（落点：{final[:120]}）")
    m = re.search(r"[?&]p=(\d+)", url)
    page = int(m.group(1)) if m else 1
    id_param = f"bvid={bvid}" if bvid else f"aid={aid}"
    cookie = ""
    try:
        spi = http_json("https://api.bilibili.com/x/frontend/finger/spi", ua=UA_DESKTOP)
        if spi.get("data"):
            cookie = f"buvid3={spi['data']['b_3']}; buvid4={spi['data']['b_4']}"
    except Exception:
        pass
    view = None
    for attempt in range(3):
        if attempt:
            time.sleep(1.5 * attempt)
        try:
            view = http_json(f"https://api.bilibili.com/x/web-interface/view?{id_param}",
                             ua=UA_DESKTOP, referer="https://www.bilibili.com/", cookie=cookie)
        except Exception as e:
            view = {"code": -1, "message": str(e)}
        if view.get("code") == 0:
            break
        if not re.search(r"banned|-412|fetch|timed out|reset", f"{view.get('code')} {view.get('message')}", re.I):
            break
    if view and view.get("code") == 0:
        info = view["data"]
    else:
        # view 接口被风控（412/banned）时兜底：抓视频页 __INITIAL_STATE__
        info = _bilibili_page_info(bvid, aid, cookie)
        if not info:
            raise ValueError(f"B站 view 接口失败：{view.get('message') if view else '无响应'}"
                             "（频繁请求会触发临时风控，稍后再试）")
    pages = info.get("pages") or []
    part = pages[page - 1] if 0 < page <= len(pages) else (pages[0] if pages else {})
    cid = part.get("cid") or info.get("cid")
    formats, seen = [], set()
    for qn in (64, 32, 16):
        try:
            play = http_json(
                f"https://api.bilibili.com/x/player/playurl?{id_param}&cid={cid}&qn={qn}&fnval=1&fourk=0",
                ua=UA_DESKTOP, referer=f"https://www.bilibili.com/video/{info['bvid']}", cookie=cookie)
        except Exception:
            continue
        if play.get("code") != 0:
            continue
        d = play.get("data") or {}
        durl = d.get("durl") or []
        if not durl:
            continue
        u = durl[0]["url"]
        if u in seen:
            continue
        seen.add(u)
        q = d.get("quality")
        formats.append({"label": {64: "720P", 32: "480P", 16: "360P"}.get(q, str(q)),
                        "url": u, "width": None,
                        "height": {64: 720, 32: 480, 16: 360}.get(q)})
        if (q or 0) >= 64:
            break
    if not formats:
        raise ValueError("B站 playurl 接口未返回合并流（可能需登录/地区限制）")
    title = info.get("title", "")
    if len(pages) > 1:
        title += f" P{page} {part.get('part', '')}"
    return {
        "platform": "bilibili",
        "title": clean_title(title, "B站视频"),
        "author": (info.get("owner") or {}).get("name", ""),
        "cover": info.get("pic", ""),
        "duration": part.get("duration") or info.get("duration"),
        "formats": formats,
        "sourceUrl": f"https://www.bilibili.com/video/{info['bvid']}" + (f"?p={page}" if page > 1 else ""),
        "note": "未登录最高 720P 合并流；更高画质需登录态，本工具不带 Cookie。",
    }


def _bilibili_page_info(bvid, aid, cookie):
    """从视频页 __INITIAL_STATE__ 提取与 view 接口同构的 info，失败返回 None。"""
    if not bvid:
        return None
    try:
        html, _ = http_text(f"https://www.bilibili.com/video/{bvid}",
                            ua=UA_DESKTOP, referer="https://www.bilibili.com/", cookie=cookie)
    except Exception:
        return None
    state = extract_assigned_json(html, "window.__INITIAL_STATE__")
    vd = (state or {}).get("videoData") or {}
    if not vd.get("cid"):
        return None
    return {
        "bvid": vd.get("bvid") or bvid,
        "title": vd.get("title", ""),
        "pic": vd.get("pic", ""),
        "duration": vd.get("duration"),
        "cid": vd.get("cid"),
        "owner": vd.get("owner") or {},
        "pages": vd.get("pages") or [],
    }


# ---------------- 推特 / X ----------------
# syndication 公开接口（嵌入卡片同款）：cdn.syndication.twimg.com/tweet-result
# token 由 id 派生（react-tweet 公开算法）。部分机房 IP 被 403 时走 FxTwitter 公开接口兜底。
def _syndication_token(tid):
    s = format((int(tid) / 1e15) * math.pi, ".20f")
    # JS Number.toString(36) 的等价近似：服务端实际不校验 token 内容
    n = (int(tid) / 1e15) * math.pi
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    int_part = int(n)
    frac = n - int_part
    out = digits[int_part] if int_part < 36 else "1"
    for _ in range(12):
        frac *= 36
        d = int(frac)
        out += digits[d]
        frac -= d
    return re.sub(r"(0+|\.)", "", out) or "1"


def parse_twitter(url):
    m = re.search(r"/status(?:es)?/(\d{10,})", url)
    tid = m.group(1) if m else None
    if not tid:
        final = resolve_final_url(url)
        m = re.search(r"/status(?:es)?/(\d{10,})", final)
        if not m:
            raise ValueError(f"推特链接里未找到 status ID（落点：{final[:120]}）")
        tid = m.group(1)
    api = (f"https://cdn.syndication.twimg.com/tweet-result?id={tid}"
           f"&lang=en&token={_syndication_token(tid)}")
    try:
        data = http_json(api, ua=UA_DESKTOP)
    except urllib.error.HTTPError as e:
        return _parse_twitter_fx(tid, e.code)
    except Exception:
        return _parse_twitter_fx(tid, "网络错误")
    if data.get("__typename") == "TweetTombstone":
        raise ValueError("该推文不可见（敏感/年龄限制/已删除），公开接口拿不到媒体")
    formats, cover, duration = [], "", None
    for media in data.get("mediaDetails") or []:
        if media.get("type") not in ("video", "animated_gif"):
            continue
        cover = cover or media.get("media_url_https", "")
        vi = media.get("video_info") or {}
        if vi.get("duration_millis"):
            duration = duration or round(vi["duration_millis"] / 1000)
        for v in vi.get("variants") or []:
            if v.get("content_type") != "video/mp4":
                continue
            dim = re.search(r"/(\d+)x(\d+)/", v["url"])
            formats.append({
                "label": f"{dim.group(2)}p" if dim else f"{round((v.get('bitrate') or 0) / 1000)}kbps",
                "url": v["url"],
                "width": int(dim.group(1)) if dim else None,
                "height": int(dim.group(2)) if dim else None,
                "bitrate": v.get("bitrate"),
            })
    if not formats:
        return _parse_twitter_fx(tid, "无媒体")
    formats.sort(key=lambda f: -(f.get("bitrate") or 0))
    user = data.get("user") or {}
    return {
        "platform": "twitter",
        "title": clean_title(data.get("text"), "推特视频"),
        "author": f"{user.get('name', '')} (@{user.get('screen_name', '')})" if user.get("name") else "",
        "cover": cover,
        "duration": duration,
        "formats": formats,
        "sourceUrl": f"https://x.com/{user.get('screen_name') or 'i'}/status/{tid}",
    }


def _parse_twitter_fx(tid, syndication_status):
    """FxTwitter 公开接口兜底（第三方公开服务，返回 video.twimg.com 原始直链）。"""
    try:
        data = http_json(f"https://api.fxtwitter.com/status/{tid}", ua=UA_DESKTOP)
    except urllib.error.HTTPError as e:
        raise ValueError(f"推特解析失败：syndication {syndication_status}，FxTwitter HTTP {e.code}")
    tweet = data.get("tweet")
    if not tweet:
        raise ValueError("推特解析失败：FxTwitter 未返回推文数据")
    formats, cover, duration = [], "", None
    for v in ((tweet.get("media") or {}).get("videos") or []):
        cover = cover or v.get("thumbnail_url", "")
        duration = duration or v.get("duration")
        for f in v.get("formats") or []:
            if f.get("container") != "mp4":
                continue
            dim = re.search(r"/(\d+)x(\d+)/", f["url"])
            formats.append({
                "label": f"{dim.group(2)}p" if dim else f"{round((f.get('bitrate') or 0) / 1000)}kbps",
                "url": f["url"],
                "width": int(dim.group(1)) if dim else None,
                "height": int(dim.group(2)) if dim else None,
                "bitrate": f.get("bitrate"),
            })
        if not formats and v.get("url"):
            formats.append({"label": f"{v['height']}p" if v.get("height") else "默认",
                            "url": v["url"], "width": v.get("width"),
                            "height": v.get("height"), "bitrate": None})
    if not formats:
        raise ValueError("该推文没有可下载的视频（可能是纯文字/图片推文）")
    formats.sort(key=lambda f: -(f.get("bitrate") or 0))
    author = tweet.get("author") or {}
    return {
        "platform": "twitter",
        "title": clean_title(tweet.get("text"), "推特视频"),
        "author": f"{author.get('name', '')} (@{author.get('screen_name', '')})" if author.get("name") else "",
        "cover": cover,
        "duration": duration,
        "formats": formats,
        "sourceUrl": tweet.get("url") or f"https://x.com/i/status/{tid}",
        "note": "经 FxTwitter 公开接口解析（syndication 接口对当前服务器 IP 返回 403 时自动兜底）。",
    }


# ---------------- 平台识别 ----------------
def detect_platform(url):
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except Exception:
        return "unknown"
    if re.search(r"(^|\.)douyin\.com$", host) or re.search(r"(^|\.)iesdouyin\.com$", host):
        return "douyin"
    if re.search(r"(^|\.)(kuaishou|chenzhongtech|gifshow)\.com$", host):
        return "kuaishou"
    if re.search(r"(^|\.)bilibili\.com$", host) or host == "b23.tv":
        return "bilibili"
    if re.search(r"(^|\.)(twitter|x)\.com$", host) or host == "t.co":
        return "twitter"
    if re.search(r"(^|\.)weixin\.qq\.com$", host) or host == "finder.video.qq.com":
        return "wechat-channels"
    return "unknown"


_PARSERS = {
    "douyin": parse_douyin,
    "kuaishou": parse_kuaishou,
    "bilibili": parse_bilibili,
    "twitter": parse_twitter,
}


def parse_one(url):
    platform = detect_platform(url)
    try:
        if platform in _PARSERS:
            return {"ok": True, "input": url, **_PARSERS[platform](url)}
        if platform == "wechat-channels":
            return {"ok": False, "input": url, "platform": platform,
                    "error": "视频号暂不支持：微信视频号没有可靠的公开解析方法"
                             "（分享页需微信登录态且接口加密），本工具不编造结果。"
                             "可在微信内转发/收藏后用桌面端工具处理。"}
        return {"ok": False, "input": url, "platform": platform,
                "error": f"暂不支持该链接（{url[:80]}）。支持：抖音 / 快手 / B站 / 推特(X)。"}
    except Exception as e:
        return {"ok": False, "input": url, "platform": platform, "error": str(e)}


def parse_text(text):
    urls = extract_urls(text)
    if not urls:
        return {"ok": False, "error": "没有在文案里找到链接，把整段分享文案粘贴进来即可。", "results": []}
    results = [parse_one(u) for u in urls[:10]]
    return {"ok": any(r["ok"] for r in results), "results": results}
