# -*- coding: utf-8 -*-
"""凭据读取：secrets.json 优先，其次环境变量。

secrets.json 放在项目目录，不要提交到任何仓库：
{
  "deepseek_api_key": "sk-...",
  "serverchan_key": "SCT..."
}
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SECRETS = os.path.join(HERE, "secrets.json")


def load() -> dict:
    data = {}
    if os.path.exists(SECRETS):
        try:
            data = json.load(open(SECRETS, encoding="utf-8"))
        except Exception:
            data = {}
    env_map = {
        "deepseek_api_key": "DEEPSEEK_API_KEY",
        "serverchan_key": "SERVERCHAN_KEY",
        "wecom_webhook": "WECOM_WEBHOOK",
    }
    for k, env in env_map.items():
        if not data.get(k) and os.environ.get(env):
            data[k] = os.environ[env]
    return data


def save(updates: dict) -> None:
    cur = {}
    if os.path.exists(SECRETS):
        try:
            cur = json.load(open(SECRETS, encoding="utf-8"))
        except Exception:
            cur = {}
    cur.update({k: v for k, v in updates.items() if v})
    with open(SECRETS, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(SECRETS, 0o600)
    except OSError:
        pass
