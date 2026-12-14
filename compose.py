# -*- coding: utf-8 -*-
"""去重、分类、打分、渲染。

目标不是"把新闻都堆给你"，而是回答一个问题：
这条消息在多大程度上会动到 A 股的股价（尤其是你的持仓）。
"""
from __future__ import annotations

import re
from datetime import datetime

from sources import Item
from sectors import sectors_of

# --------------------------------------------------------------------------
# 分类词表：命中即打标签
# --------------------------------------------------------------------------
CATS: dict[str, list[str]] = {
    "宏观政策": [
        "国务院", "政治局", "发改委", "财政部", "工信部", "商务部", "央行", "人民银行",
        "证监会", "金融监管", "国常会", "中央经济工作", "两会", "降准", "降息",
        "LPR", "MLF", "逆回购", "专项债", "特别国债", "减税", "补贴", "十五五",
        "关税", "出口管制", "制裁", "反倾销", "实体清单", "美联储", "议息",
        "PMI", "采购经理", "统计局", "社融", "进出口", "CPI", "PPI", "非农",
    ],
    "海外市场": [
        "鲍威尔", "FOMC", "非农", "CPI", "PPI", "PCE", "GDP",
        "纳斯达克", "纳指", "道琼斯", "标普", "英伟达", "苹果", "特斯拉", "微软",
        "台积电", "日经", "欧洲央行", "日本央行", "美债", "美元指数", "离岸人民币",
        "地缘", "俄乌", "中东", "以色列", "伊朗", "OPEC", "原油", "黄金", "铜价",
    ],
    "公司个股": [
        "公告", "业绩", "财报", "预增", "预亏", "回购", "减持", "增持", "中标",
        "签约", "并购", "重组", "停牌", "复牌", "退市", "IPO", "定增",
        "股权激励", "分红", "中标", "签约",
    ],
    "产业科技": [
        "半导体", "芯片", "光刻", "存储", "算力", "人工智能", "大模型", "机器人",
        "新能源", "光伏", "锂电", "储能", "风电", "核电", "氢能", "医药", "创新药",
        "军工", "卫星", "低空经济", "固态电池", "自动驾驶", "消费电子",
    ],
    "资金面": [
        "北向", "南向", "融资余额", "两融", "解禁", "限售", "ETF", "公募", "私募",
        "险资", "养老金", "汇金", "成交额", "涨停", "跌停", "龙虎榜",
    ],
}

# 越高越"会动股价"
STRONG_WORDS = {
    "降准": 3, "降息": 3, "加息": 3, "禁止": 2, "制裁": 3, "关税": 2,
    "出口管制": 3, "实体清单": 3, "退市": 3, "立案": 3, "调查": 2, "爆雷": 3,
    "违约": 3, "破产": 3, "暴跌": 2, "暴涨": 2, "涨停": 2, "跌停": 2, "停牌": 2,
    "重组": 2, "并购": 2, "回购": 2, "预增": 2, "预亏": 2, "减持": 2, "增持": 2,
    "战争": 2, "袭击": 1, "封锁": 3, "OPEC": 2, "非农": 2, "CPI": 2, "议息": 2,
    "熔断": 3, "暂停交易": 3, "超预期": 2, "不及预期": 2, "增持计划": 2,
}

# 明显与股价无关的软文/边角料，直接降权
NOISE_HINTS = (
    "招聘", "征文", "直播预告", "活动报名", "发明展", "威士忌", "酒类",
    "旅游", "美食", "体育", "演唱会", "论坛在", "研讨会", "座谈会", "论坛", "峰会",
    "年会", "颁奖", "选美", "枪击", "车祸",
    # 公司软文/促销：跟股价基本无关
    "新品上线", "零售价", "限时", "优惠", "抽奖", "品鉴", "上市发布会",
)

_SRC_TAG = re.compile(r"（[^）]{0,12}(新浪|金十|见闻|财联社|央视|新华社|蓝鲸|每经|证券时报)[^）]{0,12}）")
_BRACKET = re.compile(r"^【([^】]{4,90})】")
_JIN10 = re.compile(r"^金十数据[^，。]{0,12}[，。]")


class Watch:
    def __init__(self, name: str, code: str = "", aliases: list[str] | None = None):
        self.name = name
        self.code = code
        self.aliases = [a for a in (aliases or []) if a] + ([name] if name else [])

    def match(self, text: str) -> str | None:
        """返回命中的最具体的别名（越长越具体）。"""
        best = None
        if self.code and self.code in text:
            best = self.name
        for a in self.aliases:
            if len(a) >= 2 and a in text and (best is None or len(a) > len(best)):
                best = a
        return best


_LEAD_CLAUSE = re.compile(
    r"^(据[^，。]{2,30}(报道|消息|称|获悉|了解)[，,]|据悉[，,]|消息称[，,]|"
    r"记者获悉[，,]|记者[^，。]{0,10}获悉[，,]|公告称[，,]|公司表示[，,]|数据显示[，,]|注[：:])"
)
_BAD_TAIL = ("的", "了", "在", "和", "与", "及", "对", "为", "是", "将", "把", "被",
             "而", "但", "却", "等", "或", "并", "中", "上", "下", "从", "向", "也",
             "表示", "称", "认为", "指出", "称，", "说", "显示", "公布")

_LEAD_DATE = re.compile(
    r"^(周[一二三四五六日]|星期[一二三四五六日])?\s*[（(]?\d{1,2}月\d{1,2}日[）)]?\s*[，,]?\s*"
)


def headline(it: Item) -> str:
    """提取一条快讯的"标题"：优先【】，否则取第一句，去掉"据…报道""周五（10月30日）"这类引导语。"""
    t = it.text.strip()
    m = _BRACKET.match(t)
    if m:
        return m.group(1).strip()
    t = _JIN10.sub("", t)
    for _ in range(2):
        t2 = _LEAD_DATE.sub("", t)
        t2 = _LEAD_CLAUSE.sub("", t2).strip()
        if t2 == t:
            break
        t = t2
    for sep in ("。", "；", "，", " "):
        idx = t.find(sep)
        if 10 <= idx <= 70:
            head = t[:idx].strip()
            if head.endswith(_BAD_TAIL):
                idx2 = t.find(sep, idx + 1)
                if 10 <= idx2 <= 90:
                    head = t[:idx2].strip()
            return head
    return t[:50].strip()


def _headline_repeated(it: Item) -> bool:
    """【】标题在正文里重复一遍的，去掉重复。"""
    t = it.text
    m = _BRACKET.match(t)
    if not m:
        return False
    title = m.group(1)
    body = t[m.end():]
    return body.strip().startswith(title[:12])


def body_of(it: Item, limit: int = 260) -> str:
    t = it.text
    m = _BRACKET.match(t)
    if m:
        title = m.group(1)
        rest = t[m.end():].strip()
        if rest.startswith(title[:12]):
            rest = rest[len(title):].lstrip("，。 ")
            # 常见格式：标题 —— 正文
        else:
            rest = rest.lstrip("，。 ")
        core = rest or title
    else:
        core = _JIN10.sub("", t)
    core = core.strip()
    if len(core) > limit:
        core = core[:limit].rstrip("，、；：") + "…"
    return core


# 媒体名会被误当成"证券""银行"等持仓词，匹配前先剔除
MEDIA_NAMES = (
    "证券时报", "中国证券报", "上海证券报", "证券日报", "21财经", "财联社",
    "每日经济新闻", "第一财经", "新华社", "央视新闻", "央视财经", "新浪财经",
    "华尔街见闻", "金十数据", "澎湃新闻", "经济观察报", "中国基金报", "蓝鲸新闻",
)


def _strip_media(t: str) -> str:
    for m in MEDIA_NAMES:
        t = t.replace(m, "")
    return t


def classify(it: Item) -> None:
    it.cats = [c for c, words in CATS.items() if any(w in it.text for w in words)]
    it.secs = sectors_of(it.text)


def score(it: Item, watches: list[Watch]) -> None:
    """打分只看"这件事本身有多重要"，和是不是你的持仓无关。

    自选股只贡献一个 ★ 标记，不参与"要不要发"的判断——
    否则没买的板块出了大事你就看不见。
    """
    classify(it)
    s = 0.0
    matchable = _strip_media(it.text)
    if it.important:
        s += 4
    for w, v in STRONG_WORDS.items():
        if w in it.text:
            s += v
    if len(it.cats) >= 2:
        s += 1
    # 能对上具体板块 = 有人会被影响，否则可能是纯宏观/纯社会新闻
    s += min(len(it.secs), 2) * 1.5
    if any(n in it.text for n in NOISE_HINTS):
        s -= 8
    if len(it.text) < 12:
        s -= 2

    hits: list[str] = []
    for w in watches:
        hit = w.match(matchable)
        if hit and hit not in hits:
            hits.append(hit)
    for r in it.related:
        nm = r.split("(")[0]
        if any(nm == w.name for w in watches) and nm not in hits:
            hits.append(nm)
    it.hits = sorted(hits, key=len, reverse=True)[:3]
    it.score = s


# --------------------------------------------------------------------------
# 去重：字符二元组包含率 + 时间窗
# --------------------------------------------------------------------------
def _clean_for_sim(t: str) -> str:
    t = _SRC_TAG.sub("", t or "")
    m = _BRACKET.match(t)
    if m and len(t) - m.end() >= 40:
        t = t[m.end():]          # 正文够长时丢掉【标题】，避免同一通稿因标题不同而漏合并
    else:
        t = t.replace("【", "").replace("】", "")
    return re.sub(r"[\W_]+", "", t)


def _shingles(t: str) -> set[str]:
    return {t[i:i + 2] for i in range(len(t) - 1)} if len(t) > 2 else set()


def _sim(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def dedupe(
    items: list[Item],
    window_min: int = 240,
    thresh: float = 0.62,
    prefix_len: int = 28,
) -> list[Item]:
    """两条相近的去重规则：
    1) 正文开头 prefix_len 个字完全一致（同一发布会/同一篇通稿的多家转载）
    2) 二元组包含率 ≥ thresh（同一件事的不同写法）
    """
    out: list[Item] = []
    sig: list[set[str]] = []
    pre: list[str] = []
    for it in sorted(items, key=lambda i: i.ts):
        t = _clean_for_sim(it.text)
        a = _shingles(t)
        p = t[:prefix_len] if len(t) >= prefix_len else ""
        merged = False
        for j in range(len(out) - 1, -1, -1):
            prev = out[j]
            if (it.ts - prev.ts).total_seconds() > window_min * 60:
                break
            if (p and p == pre[j]) or _sim(a, sig[j]) >= thresh:
                if len(it.text) > len(prev.text) + 10:
                    prev.text = it.text
                    sig[j], pre[j] = a, p
                prev.important = prev.important or it.important
                for src in it.source.split("/"):
                    if src and src not in prev.source:
                        prev.source = f"{prev.source}/{src}"
                merged = True
                break
        if not merged:
            out.append(it)
            sig.append(a)
            pre.append(p)
    return out


# --------------------------------------------------------------------------
# 渲染
# --------------------------------------------------------------------------
def _line(it: Item, limit: int = 150) -> str:
    h = headline(it)
    b = body_of(it, limit)
    txt = h if (not b or b.startswith(h[:8])) else f"{h}　{b}"
    if len(txt) > limit + 90:
        txt = txt[: limit + 90].rstrip() + "…"
    return f"- **{it.hhmm}** {txt}（{it.source}）"


# 同一件事在一节里最多留几条（避免 6 条伊朗局势刷屏）
TOPICS = [
    "采购经理", "PMI", "三季报", "QFII", "北向", "美联储", "降息", "加息",
    "关税", "制裁", "出口管制", "伊朗", "美伊", "俄乌", "中东", "黄金", "原油",
    "半导体", "芯片", "人工智能", "算力", "机器人", "创新药", "医药", "煤炭",
    "有色", "稀土", "核电", "光伏", "储能", "锂电", "银行", "证券", "房地产",
    "汽车", "白酒", "消费", "通信", "游戏", "传媒", "军工", "北交所",
    "科创板", "创业板", "港股", "美股", "纳指", "标普",
]


def topic_of(it: Item) -> str:
    best = ""
    for t in TOPICS:
        if t in it.text and len(t) > len(best):
            best = t
    return best


def _cap_topic(items: list[Item], limit: int, per_topic: int = 2) -> list[Item]:
    out, cnt = [], {}
    for it in items:
        t = topic_of(it)
        if t and cnt.get(t, 0) >= per_topic:
            continue
        if t:
            cnt[t] = cnt.get(t, 0) + 1
        out.append(it)
        if len(out) >= limit:
            break
    return out


def _short(it: Item, n: int = 30) -> str:
    h = headline(it)
    if len(h) <= n:
        return h
    cut = max(h.rfind("，", 0, n), h.rfind("、", 0, n), h.rfind(" ", 0, n))
    return (h[:cut] if cut >= n // 2 else h[: n - 1]) + "…"


def sector_radar(items: list[Item], limit: int = 12) -> list[tuple[str, Item]]:
    """每个板块挑今天最值得看的一条，按重要性排序。覆盖没买的板块。"""
    best: dict[str, Item] = {}
    for it in sorted(items, key=lambda i: (-i.score, -i.ts.timestamp())):
        if it.score < 2:
            break
        for s in it.secs:
            if s not in best:
                best[s] = it
    return sorted(best.items(), key=lambda kv: -kv[1].score)[:limit]


def _quote_block(quotes: list[dict]) -> list[str]:
    rows = []
    for q in quotes:
        try:
            rows.append((q.get("name", ""), float(str(q.get("pct", "")).strip("%") or "nan")))
        except ValueError:
            continue
    if not rows:
        return []
    rows.sort(key=lambda x: x[1])
    n = len(rows)
    up = sum(1 for _, p in rows if p > 0)
    down = sum(1 for _, p in rows if p < 0)
    avg = sum(p for _, p in rows) / n
    worst = "｜".join(f"{nm} {p:+.2f}%" for nm, p in rows[:5])
    best = "｜".join(f"{nm} {p:+.2f}%" for nm, p in rows[::-1][:3])
    L = ["## 📊 你的自选（上一交易日收盘）", ""]
    L.append(f"- 平均 **{avg:+.2f}%**　涨 {up} / 跌 {down} / 平 {n - up - down}（共 {n} 只）")
    L.append(f"- 跌幅前五：{worst}")
    if up:
        L.append(f"- 逆势上涨：{best}")
    L.append("")
    return L


def _crypto_price(p: dict) -> str:
    v = p.get("price", 0)
    if v >= 1000:
        return f"{v:,.0f}"
    if v >= 1:
        return f"{v:,.2f}"
    return f"{v:.4f}"


def _crypto_block(c: dict) -> list[str]:
    """Markdown 版币圈块：行情表 + 恐慌贪婪 + 快讯。"""
    if not c or not c.get("prices"):
        return []
    L = ["## 🪙 币圈", ""]
    L.append("| 币种 | 价格(USD) | 24h |")
    L.append("|---|---|---|")
    for p in c["prices"][:5]:
        L.append(f"| {p['symbol']} {p['name']} | {_crypto_price(p)} | {p['pct']:+.2f}% |")
    L.append("")
    fng = c.get("fng")
    if fng:
        L.append(f"- 恐慌贪婪指数：**{fng['value']}（{fng['label']}）**")
        L.append("")
    news = c.get("news") or []
    if news:
        L.append("**币圈快讯**")
        L.append("")
        for n in news[:4]:
            L.append(f"- {n['title']}（{n['source']}）")
        L.append("")
    else:
        rss = c.get("rss") or []
        if rss:
            L.append("**海外币圈头条**")
            L.append("")
            for n in rss[:3]:
                L.append(f"- {n['title']}（{n['source']}）")
            L.append("")
    L.append(f"_行情时间：{c.get('asof', '')}_")
    L.append("")
    return L


def _crypto_wechat(c: dict) -> list[str]:
    """微信版币圈块：一行行情 + 一条快讯。"""
    if not c or not c.get("prices"):
        return []
    parts = [f"{p['symbol']} ${_crypto_price(p)}（{p['pct']:+.2f}%）"
             for p in c["prices"][:4]]
    L = ["▍币圈", "· " + "｜".join(parts)]
    fng = c.get("fng")
    if fng:
        L.append(f"· 恐慌贪婪 {fng['value']} · {fng['label']}")
    news = (c.get("news") or []) or (c.get("rss") or [])
    for n in news[:2]:
        L.append(f"· {_clip(n['title'], 62)}（{n['source']}）")
    L.append("")
    return L


def _holdings_block(h: dict) -> list[str]:
    """持仓块：逐只盈亏 + 占总资产比重 + 文件新鲜度。"""
    if not h or not h.get("ok") or not h.get("positions"):
        return []
    pos = sorted(h["positions"], key=lambda x: -x["mv"])
    L = ["## 💼 你的持仓", ""]
    L.append(f"共 {h['count']} 只｜市值 {h['total_mv']:,.2f}｜持仓盈亏 "
             f"**{h['total_pnl']:+,.2f}**｜当日 {h['day_pnl']:+,.2f}")
    L.append("")
    L.append("| 代码 | 名称 | 数量 | 成本 | 现价 | 盈亏 | 盈亏% | 市值 | 仓位 |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for p in pos[:15]:
        L.append(
            f"| {p['code']} | {p['name']} | {p['qty']:.0f} | {p['cost']:.3f} | "
            f"{p['price']:.3f} | {p['pnl']:+.2f} | {p['pnl_pct']:+.2f}% | "
            f"{p['mv']:,.0f} | {p['weight']:.1f}% |"
        )
    L.append("")
    stale = h.get("stale_days", 0)
    note = f"_持仓文件导出时间：{h['asof']}_"
    if stale >= 3:
        note += f"　⚠️ **已 {stale} 天未更新，请重新导出**"
    L.append(note)
    L.append("")
    return L


def render_markdown(
    items: list[Item],
    start: datetime,
    end: datetime,
    watches: list[Watch],
    errors: list[str] | None = None,
    must_n: int = 6,
    quotes: list[dict] | None = None,
    ai_block: str | None = None,
    holdings: dict | None = None,
    crypto: dict | None = None,
) -> str:
    L: list[str] = []
    picked = sorted(items, key=lambda i: (-i.score, -i.ts.timestamp()))
    must = _cap_topic([i for i in picked if i.score >= 5], must_n)
    must_ids = {id(i) for i in must}
    mine = _cap_topic(
        [i for i in picked if i.hits and i.score >= 8 and id(i) not in must_ids], 6
    )

    L.append("# 隔夜全球资讯简报")
    L.append("")
    L.append(
        f"**时间窗** {start:%Y-%m-%d %H:%M} → {end:%Y-%m-%d %H:%M}　"
        f"**原始** {len(items)} 条　**必看** {len(must)} 条"
    )
    L.append("")

    if ai_block:
        L.append(ai_block.strip())
        L.append("")
    elif must:
        L.append("## 一句话")
        L.append("")
        L.append("；".join(_short(i) for i in must[:3]) + "。")
        L.append("")

    radar = sector_radar(items)
    if radar:
        L.append("## 🧭 板块雷达")
        L.append("")
        for name, it in radar:
            star = " ★" if it.hits else ""
            L.append(f"- **{name}**　{it.hhmm} {headline(it)}（{it.source}）{star}")
        L.append("")

    if crypto:
        L.extend(_crypto_block(crypto))

    L.append("## 🔴 必看")
    L.append("")
    if must:
        for it in must:
            tag = "".join(f"`{c}`" for c in it.cats[:2])
            L.append(f"- **{it.hhmm}** {headline(it)}　{tag}")
            b = body_of(it, 200)
            if b and not b.startswith(headline(it)[:8]):
                L.append(f"  > {b}")
    else:
        L.append("_本轮没有达到阈值的消息。_")
    L.append("")

    if mine:
        L.append("## ⭐ 你的自选/持仓相关")
        L.append("")
        for it in mine:
            L.append(f"- **{it.hhmm}** {headline(it)}　`{'/'.join(it.hits)}`")
        L.append("")

    if quotes:
        L.extend(_quote_block(quotes))

    if holdings:
        L.extend(_holdings_block(holdings))

    used = {id(i) for i in must} | {id(i) for i in mine}
    for cat in ["宏观政策", "海外市场", "公司个股", "产业科技", "资金面"]:
        bucket = _cap_topic(
            [i for i in picked if cat in i.cats and id(i) not in used and i.score >= 2],
            5,
        )
        if not bucket:
            continue
        L.append(f"## {cat}")
        L.append("")
        L.extend(_line(i) for i in bucket)
        L.append("")
        used |= {id(i) for i in bucket}

    rest = [i for i in picked if id(i) not in used and i.score >= 4][:4]
    if rest:
        L.append("## 其他")
        L.append("")
        L.extend(_line(i, 110) for i in rest)
        L.append("")

    if errors:
        L.append("---")
        L.append("")
        L.append("**采集异常**：" + "；".join(errors))
        L.append("")

    return "\n".join(L)


def render_wechat(
    items: list[Item],
    start: datetime,
    end: datetime,
    watches: list[Watch],
    limit: int = 9,
    quotes: list[dict] | None = None,
    ai_block: str | None = None,
    crypto: dict | None = None,
) -> str:
    """微信服务号正文：纯文本，控制在 1800 字以内，手机上三屏读完。"""
    picked = sorted(items, key=lambda i: (-i.score, -i.ts.timestamp()))
    must = _cap_topic([i for i in picked if i.score >= 5], limit)

    gist = _ai_gist(ai_block) if ai_block else []
    pts = _ai_points(ai_block, 10) if ai_block else []
    holds = _ai_holds(ai_block, 2) if ai_block else []
    n_sec = len(pts) or len({s for _, it in sector_radar(items, 20) for s in it.secs})

    L = [f"【隔夜要闻 {end:%m-%d %H:%M}】",
         f"窗口 {start:%m-%d %H:%M} → {end:%m-%d %H:%M}｜{len(items)} 条｜{n_sec} 个板块",
         ""]

    if gist:
        L.append("▍三句话")
        L.extend(gist)
        L.append("")

    if pts:
        L.append("▍板块影响")
        L.extend(pts)
        L.append("")
    elif must:
        L.append("▍一句话")
        L.append("· " + "；".join(_short(i, 24) for i in must[:2]) + "。")
        L.append("")
        rr = sector_radar(items, 9)
        if rr:
            L.append("▍板块雷达")
            for name, it in rr:
                L.append(f"· {name}：{headline(it)[:46]}")

    if crypto:
        L.extend(_crypto_wechat(crypto))

    if holds:
        L.append("▍和你持仓相关")
        L.extend(holds)
        L.append("")

    mine = [i for i in picked if i.hits and id(i) not in {id(m) for m in must}][:2]
    if mine and not ai_block:
        L.append("▍和你持仓直接相关")
        for i in mine:
            L.append(f"· ({i.hhmm}) {headline(i)[:40]}　[{'/'.join(i.hits)}]")

    if quotes:
        rows = []
        for q in quotes:
            try:
                rows.append((q.get("name", ""), float(str(q.get("pct", "")).strip("%") or "nan")))
            except ValueError:
                continue
        if rows:
            rows.sort(key=lambda x: x[1])
            up = sum(1 for _, p in rows if p > 0)
            down = sum(1 for _, p in rows if p < 0)
            avg = sum(p for _, p in rows) / len(rows)
            L.append("")
            L.append("▍你的自选（上一交易日）")
            L.append(f"平均 {avg:+.2f}%　涨{up} / 跌{down} / 共{len(rows)}只")
            L.append("最惨：" + "、".join(f"{nm}{p:+.1f}%" for nm, p in rows[:3]))
            if up:
                L.append("逆势：" + "、".join(f"{nm}{p:+.1f}%" for nm, p in rows[::-1][:3]))

    txt = "\n".join(L)[:1800]
    return re.sub(r"\n{3,}", "\n\n", txt).strip()


def _ai_gist(ai_block: str) -> list[str]:
    """从模型输出里摘出「三句话」段落。"""
    out, on = [], False
    for line in ai_block.splitlines():
        s = line.strip()
        if s.startswith("##"):
            if on:
                break
            on = "三句话" in s
            continue
        if not on or not s:
            continue
        s = re.sub(r"^\d+\s*[.、)）]\s*", "", s).lstrip("·- ")
        if s:
            out.append("· " + s)
    return out[:3]


def _clip(s: str, n: int) -> str:
    """在标点处截断，避免把数字/词切一半。"""
    if len(s) <= n:
        return s
    cut = max(s.rfind("，", 0, n), s.rfind("、", 0, n), s.rfind("；", 0, n))
    if cut >= int(n * 0.6):
        return s[:cut] + "…"
    return s[:n].rstrip("，、；：") + "…"


def _ai_holds(ai_block: str, n: int = 2, width: int = 76) -> list[str]:
    """摘出「与你持仓」段落。"""
    out, on = [], False
    for line in ai_block.splitlines():
        s = line.strip()
        if s.startswith("##"):
            if on:
                break
            on = ("与你持仓" in s) or ("持仓相关" in s)
            continue
        if not on or not s.startswith(("-", "*")):
            continue
        s = s.lstrip("-* ").replace("**", "").strip()
        if "无明显" in s:
            return []
        out.append("· " + _clip(s, width))
        if len(out) >= n:
            break
    return out


def _ai_points(ai_block: str, n: int = 6, fact_w: int = 38, impact_w: int = 58) -> list[str]:
    """从模型输出里摘出「要点」段落。事实和影响分开截断，保证「→ 影响」不被吃掉。"""
    out, on = [], False
    for line in ai_block.splitlines():
        s = line.strip()
        if s.startswith("##"):
            if on:
                break
            on = ("板块影响" in s) or ("要点" in s)
            continue
        if not on or not s.startswith(("-", "*")):
            continue
        s = s.lstrip("-* ").replace("**", "").strip()
        s = re.sub(r"^[：:\s]+", "", s)
        if "→" in s:
            fact, impact = s.split("→", 1)
            fact, impact = fact.strip(" ："), impact.strip()
            s = f"{_clip(fact, fact_w)} → {_clip(impact, impact_w)}"
        elif len(s) > fact_w + impact_w:
            s = _clip(s, fact_w + impact_w)
        out.append(f"· {s}")
        if len(out) >= n:
            break
    return out
