# -*- coding: utf-8 -*-
"""大模型摘要层（DeepSeek，OpenAI 兼容协议，只用标准库）。

只做一件事：把已经去重、打分过的快讯，写成"人话版"的三句话 + 要点 + 影响。
没有 key 时静默降级，简报退回规则版。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime

import creds as sec
from compose import Watch, headline, topic_of
from sources import Item

API = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-chat"

SYSTEM = """你是一名 A 股买方研究员，每天早上给个人投资者写隔夜简报。
读者关注 A 股全市场（各板块与 ETF）以及加密货币，不局限于某几个持仓。

写作要求：
1. 只写会影响股价（或加密市场）的事。纯社会新闻、行业论坛、公司品宣一律不写。
2. 同一件事的多条快讯必须合并成一条，不要重复叙述。
3. 「板块影响」要覆盖今天所有真正有事的板块（通常 6-12 个），
   每个板块一行：先给事实，再给方向（利多/利空/中性）和一句逻辑。
4. 若快讯里有加密货币的重大消息（监管、ETF、交易所、稳定币、暴跌等），
   在「板块影响」里单列一条「币圈」，说明对加密资产及相关 A 股概念（算力/矿机/区块链）的影响。
5. 判断要具体。不要出现"值得关注""影响深远""市场情绪"这类空话。
6. 不给买卖建议，不预测点位、不编造数据。信息不足就说"影响不明确"。
7. 只能使用上面快讯里出现过的数字、公司名、机构名。上面没有的具体数字一律不写，
   宁可只写方向（如"大跌""小幅回落"）。
8. 用中文，短句，能一行读完。"""


def available() -> bool:
    return bool(sec.load().get("deepseek_api_key"))


def _pick_diverse(items: list[Item], top_n: int = 48) -> list[Item]:
    """先保证每个板块至少有代表性的一条，再按重要性补满。"""
    from sectors import ALL_SECTORS

    ranked = sorted(items, key=lambda i: (-i.score, -i.ts.timestamp()))
    chosen, seen = [], set()
    for s in ALL_SECTORS:
        for it in ranked:
            if s in it.secs and id(it) not in seen and it.score >= 3:
                chosen.append(it)
                seen.add(id(it))
                break
    for it in ranked:
        if len(chosen) >= top_n:
            break
        if id(it) not in seen and it.score >= 2:
            chosen.append(it)
            seen.add(id(it))
    return sorted(chosen, key=lambda i: (-i.score, -i.ts.timestamp()))[:top_n]


def _payload(items: list[Item], watches: list[Watch], start: datetime, end: datetime,
             top_n: int = 48) -> str:
    picked = _pick_diverse(items, top_n)
    lines = []
    for it in picked:
        body = it.text
        if len(body) > 240:
            body = body[:240] + "…"
        tag = f"〔{'/'.join(it.secs)}〕" if it.secs else "〔未归类〕"
        lines.append(f"[{it.hhmm}]{tag} {headline(it)}｜{body}（{it.source}）")
    hold = "、".join(w.name for w in watches) or "（未启用自选股）"
    return (
        f"时间窗：{start:%m-%d %H:%M} → {end:%m-%d %H:%M}\n"
        f"自选股（只用于标注，可为空）：{hold}\n\n"
        f"快讯（已去重，按重要性排序，含板块预标注）：\n" + "\n".join(lines) + "\n\n"
        "输出格式（严格遵守，不要额外解释）：\n"
        "## 三句话\n"
        "1. …\n2. …\n3. …\n"
        "## 板块影响\n"
        "- **板块名**：事实 → 影响：利多/利空/中性，一句话逻辑\n"
        "（覆盖今天所有有事的板块，6-12 条，按影响从大到小排；币圈大事单列一条）"
    )


def unverified_numbers(text: str, items: list[Item]) -> list[str]:
    """核对模型输出里的数字是否真的来自源快讯。返回源文里找不到的那些。

    允许 ±1% 的相对误差，避免"6.38% 写成 6.4%"被误判。
    """
    import re

    corpus = "\n".join(i.text for i in items)
    src_tok = set(re.findall(r"\d+(?:\.\d+)?", corpus))
    src_val = []
    for x in src_tok:
        try:
            src_val.append(float(x))
        except ValueError:
            pass
    bad = []
    for tok in set(re.findall(r"\d+(?:\.\d+)?", text)):
        if tok in corpus:
            continue
        try:
            v = float(tok)
        except ValueError:
            continue
        if any(abs(v - s) <= max(0.05, abs(s) * 0.01) for s in src_val):
            continue
        bad.append(tok)
    return sorted(bad)


def summarize(items: list[Item], watches: list[Watch], start: datetime, end: datetime,
              top_n: int = 48) -> str | None:
    key = sec.load().get("deepseek_api_key")
    if not key or not items:
        return None
    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": _payload(items, watches, start, end, top_n)},
        ],
        "temperature": 0.3,
        "max_tokens": 1600,
        "stream": False,
    }
    req = urllib.request.Request(
        API,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        return (data["choices"][0]["message"]["content"] or "").strip()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"DeepSeek HTTP {e.code}: {detail}") from None
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"DeepSeek 调用失败: {type(e).__name__} {e}") from None
