# -*- coding: utf-8 -*-
"""财经快讯采集器：新浪财经 7x24 / 华尔街见闻 / 金十数据。

只用标准库，避免依赖问题。每个 fetch_* 返回 Item 列表。
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

CN_TZ = timezone(timedelta(hours=8))
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


@dataclass
class Item:
    ts: datetime
    text: str
    source: str
    url: str = ""
    important: bool = False
    related: list[str] = field(default_factory=list)
    cats: list[str] = field(default_factory=list)
    secs: list[str] = field(default_factory=list)
    score: float = 0.0
    hits: list[str] = field(default_factory=list)

    @property
    def hhmm(self) -> str:
        return self.ts.strftime("%H:%M")


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[\s\u3000]+")


def clean(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = _TAG_RE.sub("", text)
    text = text.replace("\u200b", "").replace("\xa0", " ")
    return _WS_RE.sub(" ", text).strip()


def get_json(url: str, headers: dict | None = None, retries: int = 3):
    last = None
    for i in range(retries):
        try:
            h = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
            if headers:
                h.update(headers)
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.2 * (i + 1))
    raise last  # type: ignore[misc]


def _dt(s: str) -> datetime | None:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s.strip(), fmt).replace(tzinfo=CN_TZ)
        except ValueError:
            continue
    return None


# --------------------------------------------------------------------------
# 新浪财经 7x24（国内 + 全球，速度快，带关联个股）
# --------------------------------------------------------------------------
def fetch_sina(pages: int = 4, since: datetime | None = None) -> list[Item]:
    out: list[Item] = []
    for page in range(1, pages + 1):
        url = (
            "https://zhibo.sina.com.cn/api/zhibo/feed?"
            f"page={page}&page_size=100&zhibo_id=152&tag_id=0&dire=f&dpc=1"
        )
        try:
            data = get_json(url, headers={"Referer": "https://finance.sina.com.cn/7x24/"})
        except Exception:
            break
        feeds = data.get("result", {}).get("data", {}).get("feed", {}).get("list", []) or []
        if not feeds:
            break
        oldest = None
        for f in feeds:
            ts = _dt(f.get("create_time", ""))
            if not ts:
                continue
            oldest = ts if oldest is None else min(oldest, ts)
            text = clean(f.get("rich_text") or f.get("text") or "")
            if not text or len(text) < 6:
                continue
            related = []
            try:
                ext = json.loads(f.get("ext") or "{}")
                for s in ext.get("stocks") or []:
                    nm = s.get("name") or ""
                    cd = s.get("code") or ""
                    if nm or cd:
                        related.append(f"{nm}({cd})" if cd else nm)
            except Exception:
                pass
            out.append(
                Item(
                    ts=ts,
                    text=text,
                    source="新浪7x24",
                    url=f"https://finance.sina.com.cn/7x24/",
                    related=related,
                )
            )
        if since and oldest and oldest < since:
            break
    return out


# --------------------------------------------------------------------------
# 华尔街见闻（全球宏观质量较高）
# --------------------------------------------------------------------------
WSCN_CHANNELS = {
    "global-channel": "全球",
    "a-stock-channel": "A股",
    "us-stock-channel": "美股",
    "forex-channel": "外汇",
    "commodity-channel": "商品",
    "bond-channel": "债券",
}


def fetch_wscn(limit: int = 60, since: datetime | None = None) -> list[Item]:
    out: list[Item] = []
    seen: set[int] = set()
    for ch in WSCN_CHANNELS:
        url = (
            "https://api-one.wallstcn.com/apiv1/content/lives"
            f"?channel={ch}&client=pc&limit={limit}"
        )
        try:
            data = get_json(url, headers={"Referer": "https://wallstreetcn.com/lives"})
        except Exception:
            continue
        for it in (data.get("data") or {}).get("items") or []:
            if it.get("id") in seen:
                continue
            seen.add(it.get("id"))
            ts_raw = it.get("display_time")
            if not ts_raw:
                continue
            ts = datetime.fromtimestamp(int(ts_raw), tz=CN_TZ)
            if since and ts < since:
                continue
            text = clean(it.get("content_text") or it.get("content") or "")
            if not text or len(text) < 6:
                continue
            important = bool(it.get("is_important")) or "wscn-channel-important" in str(
                it.get("channels")
            )
            uri = it.get("uri") or ""
            out.append(
                Item(
                    ts=ts,
                    text=text,
                    source="见闻",
                    url=uri if uri.startswith("http") else "https://wallstreetcn.com/lives",
                    important=important,
                )
            )
    return out


# --------------------------------------------------------------------------
# 金十数据（带官方"重要"标记，盘中/隔夜都很快）
# --------------------------------------------------------------------------
def fetch_jin10(since: datetime | None = None) -> list[Item]:
    out: list[Item] = []
    headers = {
        "Referer": "https://www.jin10.com/",
        "x-app-id": "bVBF4FyRTn5NJF5n",
        "x-version": "1.0.0",
    }
    for ch in ("-8200",):  # 全部
        url = f"https://flash-api.jin10.com/get_flash_list?channel={ch}&vip=1"
        try:
            data = get_json(url, headers=headers)
        except Exception:
            continue
        for it in data.get("data") or []:
            if it.get("type") not in (0, 1):
                continue
            ts = _dt(it.get("time", ""))
            if not ts:
                continue
            if since and ts < since:
                continue
            d = it.get("data") or {}
            title = clean(d.get("title") or "")
            body = clean(d.get("content") or "")
            text = f"{title}：{body}" if title and body else (title or body)
            if not text or len(text) < 6:
                continue
            out.append(
                Item(
                    ts=ts,
                    text=text,
                    source="金十",
                    url=f"https://flash.jin10.com/detail/{it.get('id')}",
                    important=bool(it.get("important")),
                )
            )
    return out


def fetch_all(since: datetime | None = None) -> tuple[list[Item], list[str]]:
    """并发抓取所有源，返回 (items, 错误信息)。"""
    from concurrent.futures import ThreadPoolExecutor

    jobs = {
        "新浪7x24": lambda: fetch_sina(pages=5, since=since),
        "华尔街见闻": lambda: fetch_wscn(limit=60, since=since),
        "金十数据": lambda: fetch_jin10(since=since),
    }
    items: list[Item] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = {name: ex.submit(fn) for name, fn in jobs.items()}
        for name, fut in futs.items():
            try:
                items.extend(fut.result())
            except Exception as e:  # noqa: BLE001
                errors.append(f"{name}: {type(e).__name__} {e}")
    if since:
        items = [i for i in items if i.ts >= since]
    return items, errors
