# -*- coding: utf-8 -*-
"""入口。

用法：
  python main.py                    # 抓最近 12 小时，写 out/
  python main.py --hours 18         # 指定时间窗
  python main.py --push             # 按 config.json 的通道推到微信
  python main.py --no-llm           # 跳过模型摘要，只用规则版

2026-12 改版：不再依赖同花顺自选股/持仓，主线是「全市场板块 + 币圈」。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import crypto  # noqa: E402
import push  # noqa: E402
from compose import Watch, dedupe, render_markdown, render_wechat, score  # noqa: E402
from sources import CN_TZ, fetch_all  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "config.json")


def load_config() -> dict:
    if not os.path.exists(CONFIG):
        return {}
    with open(CONFIG, encoding="utf-8") as f:
        return json.load(f)


def build_watches(cfg: dict) -> list[Watch]:
    """自选股已停用；只有显式打开 use_watchlist 时才读配置里的清单。"""
    if not cfg.get("use_watchlist"):
        return []
    out, seen = [], set()
    for r in cfg.get("watchlist") or []:
        if isinstance(r, str):
            name, code, aliases = r, "", []
        elif isinstance(r, dict):
            name, code, aliases = r.get("name", ""), r.get("code", ""), r.get("aliases") or []
        else:
            continue
        if not name and not code:
            continue
        if (name, code) in seen:
            continue
        seen.add((name, code))
        out.append(Watch(name, code, aliases))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=12.0)
    ap.add_argument("--push", action="store_true", help="推送到配置的通道")
    ap.add_argument("--no-llm", action="store_true", help="跳过模型摘要，只用规则版")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    cfg = load_config()
    end = datetime.now(tz=CN_TZ)
    start = end - timedelta(hours=args.hours)

    items, errors = fetch_all(since=start)
    items = dedupe(items)
    watches = build_watches(cfg)
    for it in items:
        score(it, watches)

    crypto_data = None
    try:
        crypto_data = crypto.load(items)
    except Exception as e:  # noqa: BLE001
        print(f"[crypto] 失败：{e}", file=sys.stderr)

    ai_block = None
    if not args.no_llm:
        try:
            import llm
            if llm.available():
                ai_block = llm.summarize(items, watches, start, end)
                bad = llm.unverified_numbers(ai_block, items)
                if bad:
                    print(f"[llm] 警告：这些数字在源文里找不到 {bad}", file=sys.stderr)
                    ai_block += (
                        "\n\n> ⚠️ 数字核对："
                        + "、".join(bad[:6])
                        + " 未在原始快讯中找到，请自行复核。"
                    )
                else:
                    print("[llm] 摘要已生成，数字核对通过", file=sys.stderr)
            else:
                print("[llm] 未配置 key，用规则版", file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            print(f"[llm] 失败，退回规则版：{e}", file=sys.stderr)

    md = render_markdown(items, start, end, watches, errors,
                         ai_block=ai_block, crypto=crypto_data)
    plain = render_wechat(items, start, end, watches,
                          ai_block=ai_block, crypto=crypto_data)

    outdir = os.path.join(HERE, "out")
    os.makedirs(outdir, exist_ok=True)
    tag = push.now_tag()
    md_path = os.path.join(outdir, f"brief_{tag}.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    txt_path = os.path.join(outdir, f"wechat_{tag}.txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(plain)

    if not args.quiet:
        print(md)
        print(f"\n--- 已写入 {md_path}")

    if args.push:
        ok, msg = push.send(cfg.get("push", {}), f"隔夜要闻 {end:%m-%d %H:%M}", md, plain)
        print(f"[push] {'OK' if ok else 'FAIL'} {msg}", file=sys.stderr if not ok else sys.stdout)
        if not ok:
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
