# -*- coding: utf-8 -*-
"""币圈数据：主流币行情 + 恐慌贪婪指数 + 快讯。

数据源（均为公开接口，无需 key）：
- Binance 24h ticker（主力币种）  失败则退回 OKX
- alternative.me 恐惧贪婪指数
- Cointelegraph / The Block RSS
- 已抓取的主流行情快讯里，含加密关键词的条目
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

CN_TZ = timezone(timedelta(hours=8))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

COINS = [
    ("BTCUSDT", "BTC", "比特币"),
    ("ETHUSDT", "ETH", "以太坊"),
    ("SOLUSDT", "SOL", "Solana"),
    ("BNBUSDT", "BNB", "BNB"),
    ("XRPUSDT", "XRP", "XRP"),
]

CRYPTO_KEYWORDS = [
    "比特币", "以太坊", "加密货币", "数字货币", "稳定币", "币安", "Coinbase",
    "USDT", "USDC", "BTC", "ETH", "SOL", "BNB", "XRP", "区块链", "链上",
    "加密资产", "加密市场", "DeFi", "NFT", "挖矿", "矿机", "算力",
    "美联储数字", "CBDC", "数字资产",
]

FNG_CN = {
    "Extreme Fear": "极度恐慌", "Fear": "恐慌", "Neutral": "中性",
    "Greed": "贪婪", "Extreme Greed": "极度贪婪",
}


def _get(url: str, timeout: int = 15, raw: bool = False):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        b = r.read()
    if raw:
        return b
    return json.loads(b.decode("utf-8", "replace"))


def fetch_prices() -> tuple[list[dict], str | None]:
    """返回 [{symbol, name, price, pct, high, low}]。"""
    syms = json.dumps([c[0] for c in COINS])
    try:
        data = _get(f"https://api.binance.com/api/v3/ticker/24hr?symbols={urllib.request.quote(syms)}")
        out = []
        for row in data:
            sym = row.get("symbol", "")
            meta = next((c for c in COINS if c[0] == sym), None)
            if not meta:
                continue
            out.append({
                "symbol": meta[1], "name": meta[2],
                "price": float(row.get("lastPrice") or 0),
                "pct": float(row.get("priceChangePercent") or 0),
                "high": float(row.get("highPrice") or 0),
                "low": float(row.get("lowPrice") or 0),
            })
        if out:
            return out, None
    except Exception as e:  # noqa: BLE001
        first_err = f"binance: {e}"
    else:
        first_err = "binance: empty"
    # fallback OKX
    try:
        out = []
        for inst, sym, name in COINS:
            inst_id = inst.replace("USDT", "-USDT")
            d = _get(f"https://www.okx.com/api/v5/market/ticker?instId={inst_id}")
            row = (d.get("data") or [{}])[0]
            if not row.get("last"):
                continue
            last = float(row["last"])
            open24 = float(row.get("open24h") or last)
            out.append({
                "symbol": sym, "name": name, "price": last,
                "pct": (last - open24) / open24 * 100 if open24 else 0.0,
                "high": float(row.get("high24h") or 0),
                "low": float(row.get("low24h") or 0),
            })
        return out, None if out else first_err
    except Exception as e:  # noqa: BLE001
        return [], f"{first_err}; okx: {e}"


def fetch_fng() -> dict | None:
    try:
        d = _get("https://api.alternative.me/fng/?limit=1")
        row = (d.get("data") or [{}])[0]
        val = int(row.get("value", 0))
        cls = row.get("value_classification", "")
        return {"value": val, "label": FNG_CN.get(cls, cls), "raw": cls}
    except Exception:
        return None


def _parse_rss(url: str, source: str, limit: int = 5) -> list[dict]:
    out = []
    try:
        root = ET.fromstring(_get(url, raw=True))
    except Exception:
        return out
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub = (item.findtext("pubDate") or "").strip()
        try:
            ts = parsedate_to_datetime(pub).astimezone(CN_TZ) if pub else None
        except Exception:
            ts = None
        if title:
            out.append({"title": title, "url": link, "ts": ts, "source": source})
        if len(out) >= limit:
            break
    return out


def fetch_rss_news(limit: int = 6) -> list[dict]:
    feeds = [
        ("Cointelegraph", "https://cointelegraph.com/rss"),
        ("The Block", "https://www.theblock.co/rss.xml"),
    ]
    out = []
    for name, url in feeds:
        out.extend(_parse_rss(url, name, limit=3))
    out.sort(key=lambda x: (x["ts"] is None, -(x["ts"].timestamp() if x["ts"] else 0)))
    return out[:limit]


def _news_from_items(items: list, n: int = 4) -> list[dict]:
    """从已抓的财经快讯里挑加密相关的（中文，质量通常比 RSS 好）。"""
    out = []
    for it in sorted(items, key=lambda i: (-i.score, -i.ts.timestamp())):
        if "币圈" not in getattr(it, "secs", []):
            continue
        if it.score < 3:
            continue
        from compose import headline
        out.append({
            "title": headline(it),
            "url": it.url,
            "ts": it.ts,
            "source": it.source,
            "cn": True,
        })
        if len(out) >= n:
            break
    return out


def load(items=None) -> dict:
    prices, err = fetch_prices()
    fng = fetch_fng()
    rss = fetch_rss_news()
    cn = _news_from_items(items or [])
    return {
        "ok": bool(prices),
        "prices": prices,
        "fng": fng,
        "rss": rss,
        "news": cn,
        "error": err,
        "asof": datetime.now(tz=CN_TZ).strftime("%Y-%m-%d %H:%M"),
    }


if __name__ == "__main__":
    r = load()
    print("ok:", r["ok"], "err:", r["error"])
    for p in r["prices"]:
        print(f"  {p['symbol']:4} {p['name']:6} {p['price']:>12,.2f}  {p['pct']:+.2f}%")
    print("FNG:", r["fng"])
    print("RSS:", len(r["rss"]))
    for n in r["rss"][:3]:
        print("   ", n["source"], "|", n["title"][:70])
