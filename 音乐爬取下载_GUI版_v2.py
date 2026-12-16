# -*- coding: utf-8 -*-
"""
音乐元数据爬取 + 批量下载 · 图形界面版（单文件）

= 上一轮「音乐爬虫_改进版.py」+「音乐批量下载器_优化版.py」融合而来 =

功能：
  1. 填关键词、勾选来源，点「一键爬取」→ 后台线程跑 5 个免密钥开放 API，结果填表格
  2. 点「选择下载文件夹」→ 指定保存目录
  3. 在表格里选中行（支持 Ctrl/Shift 多选、全选），点「批量下载选中」→ 后台下载
  4. 下载文件按「标题 - 艺人.后缀」命名，重名自动加短后缀，重跑复用旧名不重复下
  5. 全程不卡界面：进度/日志走队列回主线程，支持「停止」

保留的工程能力：
  爬虫侧：按站限流、可识别 UA、Session+Retry、offset/index 翻页、统一 schema、去重
  下载侧：安全文件名、.part 断点续传(Range/206/416)、幂等跳过、错误页拦截、
          体积上限、按 host 限流、失败清单

依赖：pip install requests   （tkinter 为 Python 标准库）
仅用于采集公开元数据与自己有权保存的直链/开放试听片段。
"""

import csv
import hashlib
import json
import os
import queue
import re
import threading
import time
import tkinter as tk
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from tkinter import filedialog, messagebox, ttk
from urllib.parse import unquote, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ================================================================ 配置

APP_UA = "music-gui-demo/1.0 (learning project; contact: you@example.com)"
HEADERS = {
    "User-Agent": APP_UA,
    "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# 各站公开限流留足余量：MB 1 req/s；iTunes ≈20/min；Deezer 50/5s；
# LRCLIB 已识别客户端 ≈90/min；Radio Browser 建议 2-3 req/s
MIN_INTERVAL = {
    "musicbrainz": 1.1, "itunes": 3.1, "deezer": 0.25,
    "lrclib": 0.8, "radio_browser": 0.5, "html": 1.5,
}
DEFAULT_MAX_SIZE = 100 * 1024 * 1024   # 单文件 100MB 上限
FIELDS = ["source", "title", "artist", "album", "link",
          "preview_url", "cover", "duration", "extra"]

# 文件命名配置
# True  = 重名时拼「URL 稳定短哈希」（推荐：重跑能幂等跳过，不会重复下载）
# False = 重名时拼真随机串（每次重跑都会生成新名字）
STABLE_SUFFIX = True
# "title_artist" → 「标题 - 艺人」；"artist_title" → 「艺人 - 标题」
NAME_ORDER = "title_artist"
EXT_MAP = {
    "audio/mpeg": ".mp3", "audio/mp3": ".mp3",
    "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/aac": ".m4a",
    "audio/ogg": ".ogg", "audio/flac": ".flac", "audio/wav": ".wav",
}

_last_call = {}
_host_lock = threading.Lock()
_host_last = {}
_stop_event = threading.Event()


def emit(log, msg):
    """日志统一出口：GUI 传队列回调，命令行模式直接 print。"""
    if log:
        log(str(msg))
    else:
        print(msg)


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(HEADERS)
    retry = Retry(
        total=3, backoff_factor=1.0,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "HEAD"],
        respect_retry_after_header=True, raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_maxsize=16)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


SESSION = make_session()


def throttle(source: str):
    gap = MIN_INTERVAL.get(source, 1.0)
    elapsed = time.monotonic() - _last_call.get(source, 0.0)
    if elapsed < gap:
        time.sleep(gap - elapsed + 0.02)
    _last_call[source] = time.monotonic()


def throttle_host(host: str, gap: float = 1.0):
    with _host_lock:
        now = time.monotonic()
        wait = gap - (now - _host_last.get(host, 0.0))
        if wait > 0:
            time.sleep(wait)
        _host_last[host] = time.monotonic()


def get_json(url, params, source, timeout=15, log=None):
    throttle(source)
    try:
        resp = SESSION.get(url, params=params, timeout=timeout)
        if resp.status_code in (429, 503):
            wait = float(resp.headers.get("Retry-After", 3))
            emit(log, f"[{source}] 触发限流，等待 {wait:.1f}s")
            time.sleep(wait + 0.3)
            throttle(source)
            resp = SESSION.get(url, params=params, timeout=timeout)
        if resp.status_code != 200:
            emit(log, f"[{source}] 请求失败 {resp.status_code}: {resp.text[:100]}")
            return None
        return resp.json()
    except (requests.RequestException, ValueError) as e:
        emit(log, f"[{source}] 请求异常：{e}")
        return None


def normalize(item: dict) -> dict:
    base = {"source": "", "title": "", "artist": "", "album": "",
            "link": "", "preview_url": "", "cover": "", "duration": "", "extra": ""}
    base.update({k: v for k, v in item.items() if v is not None})
    return base


# ================================================================ 爬虫适配器

def search_itunes(keyword, pages=1, limit=25, country="us", log=None):
    out = []
    for p in range(pages):
        if _stop_event.is_set():
            break
        data = get_json("https://itunes.apple.com/search",
                        {"term": keyword, "media": "music", "entity": "song",
                         "limit": limit, "offset": p * limit, "country": country},
                        "itunes", log=log)
        if not data:
            break
        for d in data.get("results", []):
            out.append(normalize({
                "source": "itunes", "title": d.get("trackName", ""),
                "artist": d.get("artistName", ""),
                "album": d.get("collectionName", ""),
                "link": d.get("trackViewUrl", ""),
                "preview_url": d.get("previewUrl", ""),
                "cover": (d.get("artworkUrl100") or "").replace("100x100", "600x600"),
                "duration": round(d.get("trackTimeMillis", 0) / 1000, 1),
                "extra": json.dumps({"genre": d.get("primaryGenreName", ""),
                                     "releaseDate": d.get("releaseDate", "")},
                                    ensure_ascii=False),
            }))
        if len(data.get("results", [])) < limit:
            break
    return out


def search_deezer(keyword, pages=1, limit=25, log=None):
    out = []
    for p in range(pages):
        if _stop_event.is_set():
            break
        data = get_json("https://api.deezer.com/search",
                        {"q": keyword, "index": p * limit, "limit": limit},
                        "deezer", log=log)
        if not data or "error" in data:
            break
        rows = data.get("data", [])
        for d in rows:
            if d.get("type", "track") != "track":
                continue
            out.append(normalize({
                "source": "deezer",
                "title": d.get("title_short") or d.get("title", ""),
                "artist": (d.get("artist") or {}).get("name", ""),
                "album": (d.get("album") or {}).get("title", ""),
                "link": d.get("link", ""), "preview_url": d.get("preview", ""),
                "cover": (d.get("album") or {}).get("cover_medium", ""),
                "duration": d.get("duration", ""),
                "extra": json.dumps({"rank": d.get("rank"), "isrc": d.get("isrc", "")},
                                    ensure_ascii=False),
            }))
        if len(rows) < limit or (data.get("total") is not None
                                 and (p + 1) * limit >= data["total"]):
            break
    return out


def search_musicbrainz(keyword, pages=1, limit=25, log=None):
    out = []
    for p in range(pages):
        if _stop_event.is_set():
            break
        data = get_json("https://musicbrainz.org/ws/2/recording/",
                        {"query": keyword, "fmt": "json", "limit": min(limit, 100),
                         "offset": p * limit}, "musicbrainz", log=log)
        if not data:
            break
        rows = data.get("recordings", [])
        for d in rows:
            credits = d.get("artist-credit") or []
            artist = "".join(c.get("name", "") if isinstance(c, dict) else str(c)
                             for c in credits) or ""
            releases = d.get("releases") or []
            out.append(normalize({
                "source": "musicbrainz", "title": d.get("title", ""),
                "artist": artist,
                "album": releases[0].get("title", "") if releases else "",
                "link": f"https://musicbrainz.org/recording/{d.get('id', '')}",
                "duration": round(d.get("length", 0) / 1000, 1) if d.get("length") else "",
                "extra": json.dumps({"mbid": d.get("id", ""), "score": d.get("score"),
                                     "disambiguation": d.get("disambiguation", "")},
                                    ensure_ascii=False),
            }))
        if len(rows) < limit or p * limit + len(rows) >= data.get("count", 0):
            break
    return out


def search_lrclib(keyword, log=None):
    data = get_json("https://lrclib.net/api/search", {"q": keyword}, "lrclib", log=log)
    if not isinstance(data, list):
        return []
    out = []
    for d in data[:20]:
        lyrics = d.get("plainLyrics") or ""
        out.append(normalize({
            "source": "lrclib", "title": d.get("trackName", ""),
            "artist": d.get("artistName", ""), "album": d.get("albumName", ""),
            "link": f"https://lrclib.net/api/get/{d.get('id', '')}",
            "duration": d.get("duration", ""),
            "extra": json.dumps({"lyrics_excerpt": lyrics[:120],
                                 "synced": bool(d.get("syncedLyrics"))},
                                ensure_ascii=False),
        }))
    return out


def search_radio_browser(keyword, limit=25, log=None):
    data = get_json("https://de1.api.radio-browser.info/json/stations/search",
                    {"name": keyword, "hidebroken": "true", "order": "clickcount",
                     "reverse": "true", "limit": limit}, "radio_browser", log=log)
    if not isinstance(data, list):
        return []
    return [normalize({
        "source": "radio_browser", "title": d.get("name", "").strip(),
        "link": d.get("homepage", ""),
        "preview_url": d.get("url_resolved", ""),   # 电台流地址，非可下载文件
        "cover": d.get("favicon", ""),
        "extra": json.dumps({"country": d.get("country", ""), "tags": d.get("tags", ""),
                             "codec": d.get("codec", ""), "bitrate": d.get("bitrate", ""),
                             "votes": d.get("votes", "")}, ensure_ascii=False),
    }) for d in data]


ADAPTERS = {
    "itunes": search_itunes, "deezer": search_deezer,
    "musicbrainz": search_musicbrainz, "lrclib": search_lrclib,
    "radio_browser": search_radio_browser,
}
SOURCE_LABELS = {
    "itunes": "iTunes", "deezer": "Deezer", "musicbrainz": "MusicBrainz",
    "lrclib": "LRCLIB", "radio_browser": "Radio Browser",
}


def crawl(keyword, sources, pages=1, limit=25, log=None) -> list:
    """按来源调度 + 去重。返回统一 schema 的列表。"""
    all_rows = []
    for name in sources:
        if _stop_event.is_set():
            break
        fn = ADAPTERS.get(name)
        if not fn:
            continue
        emit(log, f"▶ 正在爬取 {SOURCE_LABELS.get(name, name)} ...")
        try:
            if name in ("itunes", "deezer", "musicbrainz"):
                rows = fn(keyword, pages, limit, log=log)
            elif name == "lrclib":
                rows = fn(keyword, log=log)
            else:
                rows = fn(keyword, limit, log=log)
            emit(log, f"  ✓ {SOURCE_LABELS.get(name, name)} 抓到 {len(rows)} 条")
            all_rows.extend(rows)
        except Exception as e:
            emit(log, f"  ✗ {name} 适配器异常：{e}")
    seen, unique = set(), []
    for r in all_rows:
        key = (r["source"], str(r["title"]).lower(), str(r["artist"]).lower())
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def save_rows(rows, prefix="music_data"):
    with open(f"{prefix}.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(f"{prefix}.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows([{k: r.get(k, "") for k in FIELDS} for r in rows])


# ================================================================ 下载核心

def sanitize(name: str, fallback="download.bin") -> str:
    # 先替换非法字符（含 / \），再取 basename；否则曲名里的 "/" 会被当路径
    # 分隔符，导致「夜曲 / 轻音乐」只剩后半截。
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", unquote(name or "")).strip(" .")
    name = os.path.basename(name).strip(" .")
    if not name or name in (".", ".."):
        name = fallback
    stem, ext = os.path.splitext(name)
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,8}", ext):
        stem, ext = name, ".bin"
    return stem[:120] + ext


def filename_from_url(url):
    return sanitize(urlparse(url).path.rsplit("/", 1)[-1])


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f}{u}"
        n /= 1024
    return f"{n:.1f}TB"


def download_one(url, save_dir="downloads", file_name=None,
                 max_size=DEFAULT_MAX_SIZE, min_interval=1.0,
                 log=None, verbose=True) -> dict:
    os.makedirs(save_dir, exist_ok=True)
    fname = sanitize(file_name) if file_name else filename_from_url(url)
    final_path = os.path.join(save_dir, fname)
    part_path = final_path + ".part"
    host = urlparse(url).netloc or "_"
    result = {"url": url, "ok": False, "path": final_path,
              "bytes": 0, "skipped": False, "error": ""}
    try:
        throttle_host(host, min_interval)
        headers = {}
        resume = os.path.getsize(part_path) if os.path.exists(part_path) else 0
        if resume > 0:
            headers["Range"] = f"bytes={resume}-"
        with SESSION.get(url, headers=headers, stream=True, timeout=(10, 60)) as r:
            if r.status_code == 416 and resume > 0:
                os.replace(part_path, final_path)
                result.update(ok=True, bytes=os.path.getsize(final_path))
                return result
            if r.status_code not in (200, 206):
                result["error"] = f"HTTP {r.status_code}"
                return result
            ctype = (r.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype or "application/json" in ctype:
                result["error"] = f"疑似错误页（{ctype}）"
                return result
            clen = int(r.headers.get("Content-Length") or 0)
            if r.status_code == 206:
                crange = r.headers.get("Content-Range", "")
                total = int(crange.split("/")[-1]) if "/" in crange else resume + clen
                mode, done = "ab", resume
            else:
                total, mode, done = clen, "wb", 0
            if total and total > max_size:
                result["error"] = f"{human(total)} 超过上限"
                return result
            if mode == "wb" and os.path.exists(final_path) and total \
                    and os.path.getsize(final_path) == total:
                result.update(ok=True, skipped=True, bytes=total)
                return result
            start_t = last_t = time.monotonic()
            last_done = done
            with open(part_path, mode) as f:
                for chunk in r.iter_content(chunk_size=64 * 1024):
                    if _stop_event.is_set():
                        result["error"] = "用户停止，保留 .part 供续传"
                        return result
                    if not chunk:
                        continue
                    f.write(chunk)
                    done += len(chunk)
                    if done > max_size:
                        result["error"] = "超过体积上限"
                        return result
                    now = time.monotonic()
                    if verbose and log and (now - last_t > 0.3 or done == total):
                        speed = (done - last_done) / (now - last_t) if now > last_t else 0
                        pct = f"{done / total * 100:.0f}%" if total else human(done)
                        emit(log, f"  {fname[:32]} {pct}  {human(speed)}/s")
                        last_t, last_done = now, done
        if total and done != total:
            result["error"] = f"未下完整({done}/{total})，.part 可续传"
            return result
        os.replace(part_path, final_path)
        if verbose:
            emit(log, f"  ✓ {fname}  {human(done)} / {time.monotonic() - start_t:.1f}s")
        result.update(ok=True, bytes=done)
        return result
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        return result


def download_batch(jobs, save_dir, workers=3, max_size=DEFAULT_MAX_SIZE,
                   min_interval=1.0, log=None, on_result=None) -> dict:
    """jobs: [(url, 保存文件名)] —— 由 build_download_jobs 生成。"""
    emit(log, f"开始下载 {len(jobs)} 个链接 → {save_dir}（并发 {workers}）")
    results = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(download_one, u, save_dir, fname, max_size,
                             min_interval, log): u for u, fname in jobs}
        for fut in as_completed(futures):
            r = fut.result()
            results.append(r)
            if not r["ok"]:
                emit(log, f"  ✗ {r['url'][:70]} → {r['error']}")
            if on_result:
                on_result(r)
            if _stop_event.is_set():
                break
    ok = [r for r in results if r["ok"] and not r["skipped"]]
    skipped = [r for r in results if r["skipped"]]
    failed = [r for r in results if not r["ok"]]
    summary = {"total": len(jobs), "downloaded": len(ok), "skipped": len(skipped),
               "failed": len(failed), "bytes": sum(r["bytes"] for r in ok)}
    try:
        with open(os.path.join(save_dir, "download_report.json"), "w",
                  encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        if failed:
            with open(os.path.join(save_dir, "failed.jsonl"), "w", encoding="utf-8") as f:
                for r in failed:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
    except OSError as e:
        emit(log, f"报告写入失败：{e}")
    emit(log, f"下载完成：新下 {summary['downloaded']} / 跳过 {summary['skipped']} / "
              f"失败 {summary['failed']}，共 {human(summary['bytes'])}")
    return summary


def pick_download_urls(rows) -> list:
    """从爬取结果里挑真正可下载的直链；电台流地址不算文件。"""
    out, seen = [], set()
    for r in rows:
        u = (r.get("preview_url") or "").strip()
        if not u or not u.startswith(("http://", "https://")):
            continue
        if r.get("source") == "radio_browser":
            continue  # url_resolved 是直播流，不是可下载文件
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


# ================================================================ 文件命名

def url_key(url):
    """忽略会随签名刷新的 query，稳定标识一个资源。"""
    p = urlparse(url)
    return p.netloc + p.path


def guess_ext(url, content_type=""):
    """优先用 URL 路径后缀，否则按 Content-Type 推断，避免存成 .bin。"""
    ext = os.path.splitext(urlparse(url).path)[1].lower()
    if re.fullmatch(r"\.[a-z0-9]{2,5}", ext):
        return ext
    ctype = (content_type or "").lower()
    for k, v in EXT_MAP.items():
        if k in ctype:
            return v
    return ".bin"


def make_filename(row, url):
    """用爬取到的 标题 + 艺人 拼文件名，而不是 CDN 的内容哈希。"""
    title = re.sub(r"\s+", " ", str(row.get("title") or "").strip())
    artist = re.sub(r"\s+", " ", str(row.get("artist") or "").strip())
    parts = [title, artist] if NAME_ORDER == "title_artist" else [artist, title]
    stem = " - ".join(p for p in parts if p) or "untitled"
    return sanitize(stem + guess_ext(url))


def short_suffix(key):
    """重名后缀：默认 URL 稳定短哈希（重跑幂等），可切真随机。"""
    if STABLE_SUFFIX:
        return hashlib.sha1(key.encode("utf-8")).hexdigest()[:6]
    return uuid.uuid4().hex[:6]


def load_name_map(save_dir):
    p = os.path.join(save_dir, "name_map.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_name_map(save_dir, mapping):
    try:
        with open(os.path.join(save_dir, "name_map.json"), "w", encoding="utf-8") as f:
            json.dump(mapping, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def build_download_jobs(rows, save_dir):
    """生成 [(url, 文件名)]：标题+艺人命名；重名加后缀；重跑复用旧名保证幂等。

    name_map.json 记录「资源 key → 文件名」，这样即使 Deezer 的签名 URL 变了，
    重跑仍能命中同一文件名，交给 download_one 做「已存在且大小吻合」跳过。
    """
    os.makedirs(save_dir, exist_ok=True)
    mapping = load_name_map(save_dir)
    jobs, used = [], set()
    for r in rows:
        u = (r.get("preview_url") or "").strip()
        if not u.startswith(("http://", "https://")) or r.get("source") == "radio_browser":
            continue
        key, base = url_key(u), make_filename(r, u)
        stem, ext = os.path.splitext(base)
        cached = mapping.get(key)
        if cached and os.path.exists(os.path.join(save_dir, cached)):
            fname = cached               # 复用旧名 → 幂等跳过
        else:
            fname = base
            if fname.lower() in used or os.path.exists(os.path.join(save_dir, fname)):
                suffix = short_suffix(key)
                fname = f"{stem}_{suffix}{ext}"
                n = 1
                while fname.lower() in used or os.path.exists(os.path.join(save_dir, fname)):
                    n += 1
                    fname = f"{stem}_{suffix}_{n}{ext}"
            mapping[key] = fname
        used.add(fname.lower())
        jobs.append((u, fname))
    save_name_map(save_dir, mapping)
    return jobs


# ================================================================ GUI

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("音乐元数据爬取 + 批量下载")
        self.geometry("1000x720")
        self.minsize(860, 600)
        self.log_q = queue.Queue()
        self.rows = []            # 当前爬取结果（与表格行一一对应）
        self.save_dir = os.path.join(os.getcwd(), "music_downloads")
        self.worker = None
        self._build_ui()
        self.after(80, self._drain_log)
        self._log("就绪。填关键词 → 一键爬取 → 选文件夹 → 选中行 → 批量下载。")
        self._log(f"当前下载目录：{self.save_dir}")

    # -------------------------------------------------- 布局
    def _build_ui(self):
        top = ttk.LabelFrame(self, text=" 爬取设置 ", padding=10)
        top.pack(fill="x", padx=12, pady=(12, 6))

        ttk.Label(top, text="关键词：").grid(row=0, column=0, sticky="w")
        self.kw = ttk.Entry(top, width=32)
        self.kw.insert(0, "轻音乐")
        self.kw.grid(row=0, column=1, sticky="w", padx=(0, 18))

        ttk.Label(top, text="页数：").grid(row=0, column=2, sticky="w")
        self.pages = ttk.Spinbox(top, from_=1, to=10, width=5)
        self.pages.set(1)
        self.pages.grid(row=0, column=3, sticky="w", padx=(0, 18))

        ttk.Label(top, text="每页：").grid(row=0, column=4, sticky="w")
        self.limit = ttk.Spinbox(top, from_=1, to=100, width=5)
        self.limit.set(25)
        self.limit.grid(row=0, column=5, sticky="w", padx=(0, 18))

        ttk.Label(top, text="并发：").grid(row=0, column=6, sticky="w")
        self.workers = ttk.Spinbox(top, from_=1, to=8, width=5)
        self.workers.set(3)
        self.workers.grid(row=0, column=7, sticky="w")

        src = ttk.Frame(top)
        src.grid(row=1, column=0, columnspan=8, sticky="w", pady=(10, 0))
        ttk.Label(src, text="来源：").pack(side="left")
        self.src_vars = {}
        for key, label in SOURCE_LABELS.items():
            v = tk.BooleanVar(value=True)
            self.src_vars[key] = v
            ttk.Checkbutton(src, text=label, variable=v).pack(side="left", padx=(0, 12))

        btns = ttk.Frame(self)
        btns.pack(fill="x", padx=12, pady=6)
        self.btn_crawl = ttk.Button(btns, text="① 一键爬取", command=self.on_crawl)
        self.btn_crawl.pack(side="left", padx=(0, 8))
        self.btn_dir = ttk.Button(btns, text="② 选择下载文件夹", command=self.on_choose_dir)
        self.btn_dir.pack(side="left", padx=(0, 8))
        self.btn_dl = ttk.Button(btns, text="③ 批量下载选中", command=self.on_download)
        self.btn_dl.pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="全选", command=self.select_all).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="保存结果", command=self.on_save).pack(side="left", padx=(0, 8))
        self.btn_stop = ttk.Button(btns, text="停止", command=self.on_stop)
        self.btn_stop.pack(side="left")

        self.dir_label = ttk.Label(self, text="", foreground="#1a6fb5")
        self.dir_label.pack(fill="x", padx=14)
        self._refresh_dir_label()

        # 表格
        table_frame = ttk.LabelFrame(self, text=" 爬取结果（Ctrl/Shift 多选，双击行可打开链接） ",
                                     padding=6)
        table_frame.pack(fill="both", expand=True, padx=12, pady=6)
        cols = ("source", "title", "artist", "album", "dl", "link")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings",
                                 selectmode="extended")
        heads = {"source": ("来源", 100), "title": ("标题", 210),
                 "artist": ("艺人", 150), "album": ("专辑", 160),
                 "dl": ("可下载", 70), "link": ("链接", 330)}
        for c in cols:
            self.tree.heading(c, text=heads[c][0])
            self.tree.column(c, width=heads[c][1], anchor="w")
        vs = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        hs = ttk.Scrollbar(table_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        self.tree.bind("<Double-1>", self.on_open_link)

        # 日志
        log_frame = ttk.LabelFrame(self, text=" 运行日志 ", padding=6)
        log_frame.pack(fill="both", padx=12, pady=(0, 6), ipady=2)
        self.log_text = tk.Text(log_frame, height=9, state="disabled",
                                bg="#161b22", fg="#d6deeb", insertbackground="#d6deeb")
        sb = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        self.status = ttk.Label(self, text="就绪", relief="sunken", anchor="w", padding=4)
        self.status.pack(fill="x", side="bottom")

    # -------------------------------------------------- 日志/状态
    def _log(self, msg):
        self.log_q.put(str(msg))

    def _drain_log(self):
        try:
            while True:
                msg = self.log_q.get_nowait()
                self.log_text.configure(state="normal")
                self.log_text.insert("end", msg + "\n")
                self.log_text.see("end")
                self.log_text.configure(state="disabled")
        except queue.Empty:
            pass
        self.after(80, self._drain_log)

    def _set_status(self, text):
        self.status.configure(text=text)

    def _refresh_dir_label(self):
        self.dir_label.configure(text=f"下载文件夹：{self.save_dir}")

    def _busy(self, busy: bool):
        state = "disabled" if busy else "normal"
        for b in (self.btn_crawl, self.btn_dir, self.btn_dl):
            b.configure(state=state)
        self._set_status("运行中… 可点「停止」中止" if busy else "就绪")

    def _start_worker(self, fn):
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("提示", "已有任务在运行，请等待或点「停止」")
            return False
        _stop_event.clear()
        self._busy(True)
        self.worker = threading.Thread(target=fn, daemon=True)
        self.worker.start()
        return True

    def _finished(self, msg):
        self._busy(False)
        self._set_status(msg)

    # -------------------------------------------------- 事件
    def on_crawl(self):
        keyword = self.kw.get().strip()
        if not keyword:
            messagebox.showwarning("输入", "请先填关键词")
            return
        sources = [k for k, v in self.src_vars.items() if v.get()]
        if not sources:
            messagebox.showwarning("输入", "至少勾选一个来源")
            return
        try:
            pages, limit = int(self.pages.get()), int(self.limit.get())
        except ValueError:
            messagebox.showwarning("输入", "页数/每页必须是数字")
            return
        log = self._log

        def task():
            try:
                rows = crawl(keyword, sources, pages, limit, log=log)
                self.rows = rows
                self.after(0, lambda: self._fill_table(rows))
                try:
                    save_rows(rows)
                    emit(log, "结果已保存 music_data.jsonl / music_data.csv")
                except OSError as e:
                    emit(log, f"结果保存失败：{e}")
                n_dl = len(pick_download_urls(rows))
                emit(log, f"爬取结束：共 {len(rows)} 条，其中 {n_dl} 条带可下载试听直链")
                self.after(0, lambda: self._finished(
                    f"爬取完成：{len(rows)} 条 / 可下载 {n_dl} 条"))
            except Exception as e:
                emit(log, f"爬取任务异常：{e}")
                self.after(0, lambda: self._finished("爬取异常结束"))

        self._start_worker(task)

    def _fill_table(self, rows):
        self.tree.delete(*self.tree.get_children())
        for r in rows:
            dl = "✓ 直链" if (r.get("preview_url") and
                              r.get("source") != "radio_browser") \
                else ("电台流" if r.get("source") == "radio_browser" else "—")
            self.tree.insert("", "end", values=(
                SOURCE_LABELS.get(r["source"], r["source"]),
                r["title"], r["artist"], r["album"], dl, r["link"]))
        self._set_status(f"已载入 {len(rows)} 条结果")

    def select_all(self):
        self.tree.selection_set(self.tree.get_children())

    def on_choose_dir(self):
        d = filedialog.askdirectory(title="选择下载文件夹", initialdir=os.getcwd())
        if d:
            self.save_dir = d
            self._refresh_dir_label()
            self._log(f"下载目录已设为：{d}")

    def on_save(self):
        if not self.rows:
            messagebox.showinfo("提示", "还没有爬取结果")
            return
        f = filedialog.asksaveasfilename(defaultextension=".jsonl",
                                         filetypes=[("JSONL", "*.jsonl"), ("CSV", "*.csv")])
        if not f:
            return
        prefix = os.path.splitext(f)[0]
        try:
            save_rows(self.rows, prefix)
            self._log(f"已保存 {prefix}.jsonl / .csv")
        except OSError as e:
            messagebox.showerror("错误", str(e))

    def on_download(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先在表格里选中要下载的行（或点「全选」）")
            return
        idxs = [self.tree.index(i) for i in sel]
        chosen = [self.rows[i] for i in idxs if i < len(self.rows)]
        urls = pick_download_urls(chosen)
        skipped = len(chosen) - len(urls)
        if not urls:
            messagebox.showinfo("无可下载项",
                                "所选行没有文件直链（MusicBrainz/LRCLIB 只有元数据，"
                                "Radio Browser 是电台流地址）。\n建议勾选 iTunes / Deezer 的结果。")
            return
        if not messagebox.askyesno("确认", f"将下载 {len(urls)} 个试听/直链到：\n{self.save_dir}"
                                          f"\n（另有 {skipped} 条无直链已跳过）\n\n开始？"):
            return
        try:
            workers = int(self.workers.get())
        except ValueError:
            workers = 3
        log, d = self._log, self.save_dir

        def task():
            try:
                jobs = build_download_jobs(chosen, d)
                for _, fn in jobs[:5]:
                    emit(log, f"  保存为：{fn}")
                if len(jobs) > 5:
                    emit(log, f"  …… 其余 {len(jobs) - 5} 个见 name_map.json")
                done = [0]
                def on_result(r):
                    done[0] += 1
                    self.after(0, lambda n=done[0]: self._set_status(
                        f"下载进度 {n}/{len(jobs)}"))
                download_batch(jobs, d, workers, log=log, on_result=on_result)
                self.after(0, lambda: self._finished(
                    f"下载结束，报告在 {d}/download_report.json"))
            except Exception as e:
                emit(log, f"下载任务异常：{e}")
                self.after(0, lambda: self._finished("下载异常结束"))

        self._start_worker(task)

    def on_stop(self):
        _stop_event.set()
        self._log("已发出停止信号，当前请求结束后中止（.part 会保留供续传）")

    def on_open_link(self, event):
        item = self.tree.identify_row(event.y)
        if not item:
            return
        i = self.tree.index(item)
        if i < len(self.rows):
            url = self.rows[i].get("link") or self.rows[i].get("preview_url")
            if url:
                import webbrowser
                webbrowser.open(url)


if __name__ == "__main__":
    App().mainloop()
