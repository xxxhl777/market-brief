# -*- coding: utf-8 -*-
"""定时入口：close / evening / premarket

- 用 state.json 记住"上次发到哪儿了"，所以 21:30 那版只覆盖 15:35 之后的，
  08:45 那版覆盖整夜（含 23:00–05:00 断电期间，快讯源有历史，开机后补抓）。
- 非交易日（周末/节假日）不推进"收盘版""晚间版"，避免推空消息。
- 用 .lock 文件防止两个任务同时跑。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")
LOCK = os.path.join(HERE, ".lock")
PY = sys.executable

sys.path.insert(0, HERE)
from sources import CN_TZ  # noqa: E402


def read_state() -> dict:
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {}


def write_state(s: dict) -> None:
    json.dump(s, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def is_trading_today() -> bool:
    """用上证指数最新行情的日期判断今天是不是交易日。"""
    import re
    import urllib.request

    try:
        req = urllib.request.Request(
            "https://qt.gtimg.cn/q=sh000001",
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"},
        )
        raw = urllib.request.urlopen(req, timeout=10).read().decode("gbk", "ignore")
        m = re.search(r'"1~上证指数~\d+~[\d.]+~[\d.]+~[\d.]+~[\d.]+~(\d{8})', raw)
        if m:
            return m.group(1) == datetime.now(tz=CN_TZ).strftime("%Y%m%d")
    except Exception:
        pass
    return datetime.now(tz=CN_TZ).weekday() < 5   # 拿不到就退回"工作日"判断


def _lock_pid() -> int | None:
    try:
        return int(open(LOCK, encoding="utf-8").read().strip().splitlines()[0])
    except Exception:
        return None


def _pid_alive(pid: int) -> bool:
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259   # STILL_ACTIVE
    except Exception:
        return False


def _lock_is_stale() -> bool:
    """锁文件还在，但持锁进程已经死了（断电/被杀）——这种锁必须当不存在。"""
    if not os.path.exists(LOCK):
        return False
    pid = _lock_pid()
    if pid and _pid_alive(pid):
        return False
    try:
        age = (datetime.now() - datetime.fromtimestamp(os.path.getmtime(LOCK))).total_seconds()
    except OSError:
        return True
    return age > 300 or not pid


def main() -> int:
    mode = (sys.argv[1] if len(sys.argv) > 1 else "close").lower()
    if os.path.exists(LOCK) and not _lock_is_stale():
        print("另一个任务在跑，跳过", file=sys.stderr)
        return 0
    if os.path.exists(LOCK):
        print("[warn] 清理遗留锁（上次运行异常结束）", file=sys.stderr)
        try:
            os.remove(LOCK)
        except OSError:
            pass
    open(LOCK, "w", encoding="utf-8").write(f"{os.getpid()}\n{datetime.now().isoformat()}\n")
    try:
        now = datetime.now(tz=CN_TZ)
        st = read_state()
        last = st.get("last_sent_at")
        if mode in ("close", "evening") and not is_trading_today():
            print(f"[{mode}] 非交易日，跳过", file=sys.stderr)
            return 0

        if last:
            span_h = (now - datetime.fromisoformat(last)).total_seconds() / 3600
        else:
            span_h = 24.0
        floor, cap = {
            "close": (4, 30),       # 接上次盘前版，补上 08:45–15:35
            "evening": (3, 12),     # 接收盘版
            "premarket": (6, 72),   # 覆盖整夜 + 断电时段，最长到周末 72 小时
        }[mode]
        hours = min(max(span_h, floor), cap)

        args = [PY, os.path.join(HERE, "main.py"), "--hours", f"{hours:.1f}", "--push", "--quiet"]
        print(f"[{mode}] 抓最近 {hours:.1f} 小时", file=sys.stderr)
        rc = subprocess.call(args, cwd=HERE)

        if rc == 0:
            st["last_sent_at"] = now.isoformat()
            st[f"last_{mode}"] = now.isoformat()
            write_state(st)
        return rc
    finally:
        try:
            os.remove(LOCK)
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
