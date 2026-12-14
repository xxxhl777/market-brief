# -*- coding: utf-8 -*-
"""推送适配器：先只支持两条"正规"通道，个人微信 hook 那种不做（封号风险）。

- serverchan : Server酱 Turbo，消息以微信服务号形式进微信（sctapi.ftqq.com）
- wecom      : 企业微信群机器人 Webhook，最稳，无额度限制
- local      : 只写文件，不发送
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import datetime


def _post(url: str, payload: dict | None = None, form: bool = False) -> str:
    if form and payload:
        data = urllib.parse.urlencode(payload).encode()
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"}
        )
    elif payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"}
        )
    else:
        req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def send_serverchan(key: str, title: str, body_md: str) -> str:
    if not key:
        raise ValueError("缺少 Server酱 SendKey")
    url = f"https://sctapi.ftqq.com/{key}.send"
    return _post(url, {"title": title[:32], "desp": body_md}, form=True)


def send_wecom(webhook: str, text: str) -> str:
    if not webhook:
        raise ValueError("缺少企业微信 Webhook")
    payload = {"msgtype": "text", "text": {"content": text}}
    return _post(webhook, payload)


def send(cfg: dict, title: str, md: str, plain: str) -> tuple[bool, str]:
    cfg = dict(cfg or {})
    try:
        import creds as sec
        s = sec.load()
    except Exception:
        s = {}
    for k in ("serverchan_key", "wecom_webhook"):
        if not cfg.get(k) and s.get(k):
            cfg[k] = s[k]
    # 配了 key 但没指定通道时，自动选 Server酱
    if cfg.get("channel") in (None, "", "local") and cfg.get("serverchan_key"):
        cfg["channel"] = "serverchan"
    ch = cfg.get("channel", "local")
    try:
        if ch == "serverchan":
            # 微信里读长文很痛苦，服务号正文用精简纯文本版
            r = send_serverchan(cfg.get("serverchan_key", ""), title, plain)
            return True, f"serverchan: {r[:200]}"
        if ch == "wecom":
            # 企业微信文本消息上限 2048 字节，超了会自动截断
            r = send_wecom(cfg.get("wecom_webhook", ""), plain)
            return True, f"wecom: {r[:200]}"
        return True, "local: 未配置推送通道，仅写文件"
    except Exception as e:  # noqa: BLE001
        return False, f"{ch}: {type(e).__name__} {e}"


def now_tag() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M")
