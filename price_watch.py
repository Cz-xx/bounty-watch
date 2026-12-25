#!/usr/bin/env python3
"""价格监控框架 / Price watch framework.

配置 JSON 驱动：抓公开页面，用正则提取数值（价格/预算/汇率等），
与上次对比，变化时写日志并打印 ALERT。只读公开页面，不登录。
Config-driven: fetch public pages, extract a number via regex,
compare with the previous run, log + alert on change.
"""
import argparse
import datetime
import json
import os
import re
import sys
import urllib.request

UA = {"User-Agent": "bounty-watch/price-watch 1.0 (public page monitor)",
      "Accept-Encoding": "identity", "Connection": "close"}
HERE = os.path.dirname(os.path.abspath(__file__))


def fetch(url, timeout=30, retries=2):
    """抓取公开页面：先 urllib（走环境变量代理），截断/失败时兜底 curl。

    某些代理会截断 urllib 的大响应；curl 传输更稳。两者都只读公开页面。
    """
    import http.client
    import shutil
    import subprocess
    last = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "ignore")
        except Exception as e:  # noqa: BLE001 - 记录后兜底
            last = e
    if shutil.which("curl"):
        out = subprocess.run(
            ["curl", "-sL", "-m", str(timeout), "-A", UA["User-Agent"], url],
            capture_output=True, timeout=timeout + 10,
        )
        if out.returncode == 0 and out.stdout:
            return out.stdout.decode("utf-8", "ignore")
        last = RuntimeError(f"curl exit {out.returncode}")
    raise last


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=os.path.join(HERE, "price_watch_config.json"))
    ap.add_argument("--state", default=os.path.join(HERE, "price_state.json"))
    ap.add_argument("--log", default=os.path.join(HERE, "price_watch.log"))
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    state = {}
    if os.path.isfile(args.state):
        with open(args.state, encoding="utf-8") as f:
            state = json.load(f)

    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    log_lines, alerts = [], 0
    for target in cfg.get("targets", []):
        name, url, pattern = target["name"], target["url"], target["regex"]
        unit = target.get("unit", "")
        threshold = float(target.get("alert_change_pct", 0))
        try:
            page = fetch(url)
            m = re.search(pattern, page)
            if not m:
                raise ValueError(f"regex not matched: {pattern}")
            value = float(m.group(1).replace(",", ""))
        except Exception as e:  # noqa: BLE001 - 如实记录
            line = f"[{now}] ERROR {name}: {type(e).__name__}: {e}"[:300]
            print(line)
            log_lines.append(line)
            continue
        prev = state.get(name, {}).get("value")
        if prev is None:
            line = f"[{now}] BASELINE {name}: {value}{unit} ({url})"
        elif value == prev:
            line = f"[{now}] OK {name}: {value}{unit} (unchanged)"
        else:
            pct = (value - prev) / prev * 100 if prev else float("inf")
            tag = "ALERT" if abs(pct) >= threshold else "CHANGE"
            if tag == "ALERT":
                alerts += 1
            line = (f"[{now}] {tag} {name}: {prev}{unit} -> {value}{unit} "
                    f"({pct:+.2f}%) ({url})")
        print(line)
        log_lines.append(line)
        state[name] = {"value": value, "url": url, "updated_at": now}

    with open(args.state, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    with open(args.log, "a", encoding="utf-8") as f:
        f.write("\n".join(log_lines) + "\n")
    print(f"done: {len(log_lines)} targets, {alerts} alerts; log -> {args.log}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
