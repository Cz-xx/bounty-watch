#!/usr/bin/env python3
"""赏金平台监控看板 / Bounty platform watch dashboard.

只读公开 API/页面，生成静态 HTML 看板：各平台状态、免费值得做的清单、更新时间。
Read-only public APIs/pages -> static HTML dashboard. No logins, no submissions.

平台 / Platforms:
  - make.fun        GET /api/competitions?status=open&format=md (+ 详情页入场费)
  - promotedby.ai   GET /api/v1/opportunities (JSON)
  - Superteam Earn  GET earn.superteam.fun/api/listings (JSON)
  - Frantic         GET gofrantic.com/feed.xml (公开 RSS)
任一平台抓取失败都会在看板上如实标注，不编造数据。
"""
import argparse
import datetime
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

UA = {"User-Agent": "bounty-watch/1.0 (public bounty monitor)",
      "Accept-Encoding": "identity", "Connection": "close"}
NOW = datetime.datetime.now(datetime.timezone.utc)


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


def parse_deadline(s):
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:  # noqa: BLE001
        return None


# ---------- make.fun ----------
def check_makefun(detail_limit=12):
    md = fetch("https://make.fun/api/competitions?status=open&format=md")
    items = []
    row_rx = re.compile(
        r"\|\s*\[([^\]]+)\]\((/api/competitions/[^)]+)\)\s*\|([^|]*)\|\s*\$([\d.]+)[^|]*\|[^|]*\|\s*([^|]+?)\s*\|\s*open\s*\|\s*(\d+)\s*\|"
    )
    for m in row_rx.finditer(md):
        title, path, category, reward, deadline, entries = m.groups()
        dl = parse_deadline(deadline.strip())
        items.append({
            "title": title.strip(), "category": category.strip(),
            "reward_usd": float(reward), "deadline": deadline.strip(),
            "entries": int(entries), "entry_fee_usd": None,
            "url": "https://make.fun" + path,
            "expired": bool(dl and dl < NOW),
        })
    # 对未过期、奖金靠前的查详情入场费（限制请求数，礼貌抓取）
    candidates = sorted(
        [i for i in items if not i["expired"]], key=lambda i: -i["reward_usd"]
    )[:detail_limit]
    for it in candidates:
        try:
            detail = fetch(it["url"] + "?format=md")
            m = re.search(r"Entry fee:\s*\$([\d.]+)", detail)
            it["entry_fee_usd"] = float(m.group(1)) if m else 0.0
        except Exception as e:  # noqa: BLE001
            it["entry_fee_error"] = str(e)[:120]
    return items


# ---------- promotedby.ai ----------
def find_cents(obj, needle):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if needle in k and "cents" in k and isinstance(v, (int, float)):
                return v
            found = find_cents(v, needle)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = find_cents(v, needle)
            if found is not None:
                return found
    return None


def check_promotedby():
    data = json.loads(fetch("https://promotedby.ai/api/v1/opportunities"))
    items = []
    for o in data.get("opportunities", []):
        ends = o.get("ends_at")
        ends_iso = (
            datetime.datetime.fromtimestamp(ends / 1000, datetime.timezone.utc).isoformat()
            if isinstance(ends, (int, float)) else None
        )
        reward_cents = find_cents(o, "reward")
        items.append({
            "title": o.get("name", "(unnamed)"), "status": o.get("status"),
            "remaining_usd": (o.get("remaining_cents") or 0) / 100,
            "reward_per_result_usd": (reward_cents / 100) if reward_cents else None,
            "ends_at": ends_iso,
            "activities": [a.get("label") for a in o.get("allowed_activities", [])],
            "url": "https://promotedby.ai/opportunities",
        })
    return items


# ---------- Superteam Earn ----------
def check_superteam():
    data = json.loads(fetch("https://earn.superteam.fun/api/listings"))
    items = []
    for o in data if isinstance(data, list) else []:
        if o.get("status") != "OPEN":
            continue
        items.append({
            "title": o.get("title", "(unnamed)"),
            "reward": o.get("rewardAmount"), "token": o.get("token"),
            "deadline": o.get("deadline"), "type": o.get("type"),
            "agent_access": o.get("agentAccess"),
            "url": "https://earn.superteam.fun/listings/" + str(o.get("slug", "")),
        })
    return items


# ---------- Frantic ----------
def check_frantic():
    xml_text = fetch("https://gofrantic.com/feed.xml")
    root = ET.fromstring(xml_text)
    items = []
    for item in root.iter("item"):
        get = lambda tag: (item.findtext(tag) or "").strip()  # noqa: E731
        items.append({"title": get("title"), "url": get("link"),
                      "published": get("pubDate"), "description": get("description")[:200]})
    return items


PLATFORMS = [
    ("make.fun", check_makefun),
    ("promotedby.ai", check_promotedby),
    ("Superteam Earn", check_superteam),
    ("Frantic (gofrantic.com)", check_frantic),
]


def worthwhile(results):
    """免费/零入场费、未过期、值得看的清单。"""
    out = []
    for it in results.get("make.fun", {}).get("items", []):
        if not it["expired"] and it["entry_fee_usd"] == 0:
            out.append(("make.fun", it["title"], f"${it['reward_usd']:.2f} 奖金 · 免费入场 · 截止 {it['deadline']} · {it['entries']} 人已交", it["url"]))
    for it in results.get("promotedby.ai", {}).get("items", []):
        if it["status"] == "live" and it["remaining_usd"] > 0:
            per = f"每结果 ${it['reward_per_result_usd']:.2f} · " if it["reward_per_result_usd"] else ""
            out.append(("promotedby.ai", it["title"], f"{per}剩余预算 ${it['remaining_usd']:.2f} · 截止 {it['ends_at']}", it["url"]))
    for it in results.get("Superteam Earn", {}).get("items", []):
        if it["agent_access"] and it["agent_access"] != "HUMAN_ONLY":
            out.append(("Superteam Earn", it["title"], f"{it['reward']} {it['token']} · agentAccess={it['agent_access']} · 截止 {it['deadline']}", it["url"]))
    for it in results.get("Frantic (gofrantic.com)", {}).get("items", []):
        out.append(("Frantic", it["title"], it["description"] or it["published"], it["url"]))
    return out


def esc(s):
    return html.escape(str(s if s is not None else ""))


def render_html(results, generated_at):
    cards = []
    for name, _ in PLATFORMS:
        r = results[name]
        if r["error"]:
            cards.append(f'<section class="card err"><h2>{esc(name)}</h2>'
                         f'<p class="status">⚠️ 抓取失败（{esc(generated_at)}）：{esc(r["error"])}</p></section>')
            continue
        rows = []
        for it in r["items"][:20]:
            if name == "make.fun":
                fee = "未查" if it["entry_fee_usd"] is None else ("免费" if it["entry_fee_usd"] == 0 else f"${it['entry_fee_usd']:.2f}")
                rows.append(f"<tr><td><a href='{esc(it['url'])}'>{esc(it['title'])}</a></td>"
                            f"<td>{esc(it['category'])}</td><td>${it['reward_usd']:.2f}</td>"
                            f"<td>{fee}</td><td>{esc(it['deadline'])}{'（已过期）' if it['expired'] else ''}</td><td>{it['entries']}</td></tr>")
                head = "<tr><th>赏金</th><th>类别</th><th>奖金</th><th>入场费</th><th>截止 (UTC)</th><th>已交</th></tr>"
            elif name == "promotedby.ai":
                per = f"${it['reward_per_result_usd']:.2f}" if it["reward_per_result_usd"] else "—"
                rows.append(f"<tr><td>{esc(it['title'])}</td><td>{esc(it['status'])}</td>"
                            f"<td>{per}</td><td>${it['remaining_usd']:.2f}</td><td>{esc(it['ends_at'])}</td>"
                            f"<td>{esc('、'.join(x for x in it['activities'] if x))}</td></tr>")
                head = "<tr><th>活动</th><th>状态</th><th>每结果</th><th>剩余预算</th><th>截止 (UTC)</th><th>活动类型</th></tr>"
            elif name == "Superteam Earn":
                rows.append(f"<tr><td><a href='{esc(it['url'])}'>{esc(it['title'])}</a></td>"
                            f"<td>{esc(it['reward'])} {esc(it['token'])}</td><td>{esc(it['type'])}</td>"
                            f"<td>{esc(it['agent_access'])}</td><td>{esc(it['deadline'])}</td></tr>")
                head = "<tr><th>Listing</th><th>奖励</th><th>类型</th><th>agentAccess</th><th>截止 (UTC)</th></tr>"
            else:
                rows.append(f"<tr><td><a href='{esc(it['url'])}'>{esc(it['title'])}</a></td>"
                            f"<td>{esc(it['published'])}</td><td>{esc(it['description'])}</td></tr>")
                head = "<tr><th>赏金</th><th>发布</th><th>说明</th></tr>"
        note = ""
        if name == "Frantic (gofrantic.com)" and not r["items"]:
            note = "<p>公开 RSS 当前 0 条开放赏金（真实状态，非抓取失败）。</p>"
        if name == "Superteam Earn" and r["items"] and all(i["agent_access"] == "HUMAN_ONLY" for i in r["items"]):
            note = "<p>当前开放 listing 均为 HUMAN_ONLY，agent 不可接。</p>"
        cards.append(f'<section class="card"><h2>{esc(name)} <span class="count">{len(r["items"])} 条</span></h2>'
                     f'{note}<table>{head}{"".join(rows)}</table></section>')
    worth = worthwhile(results)
    worth_html = "".join(
        f"<li><b>[{esc(p)}]</b> <a href='{esc(u)}'>{esc(t)}</a> — {esc(d)}</li>"
        for p, t, d, u in worth
    ) or "<li>当前没有符合「免费 + 未过期」的项目。</li>"
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>赏金监控看板 Bounty Watch</title>
<style>
body{{font-family:system-ui,sans-serif;background:#0f1115;color:#e6e6e6;margin:0;padding:24px}}
h1{{font-size:22px}} .meta{{color:#9aa3ad}} .card{{background:#171b21;border:1px solid #262c35;border-radius:12px;padding:16px;margin:16px 0;overflow-x:auto}}
.card.err{{border-color:#7a3b3b}} .count{{color:#9aa3ad;font-size:14px}}
table{{border-collapse:collapse;width:100%;font-size:14px}} th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #262c35}}
a{{color:#7cc4ff}} .worth li{{margin:6px 0}}
</style></head><body>
<h1>赏金监控看板 Bounty Watch</h1>
<p class="meta">更新时间 Updated: {esc(generated_at)} · 数据来自各平台公开 API/页面，只读监控，不自动提交。抓取失败如实标注。</p>
<section class="card"><h2>✅ 免费值得做的清单 Free &amp; worthwhile</h2><ul class="worth">{worth_html}</ul></section>
{"".join(cards)}
</body></html>"""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--detail-limit", type=int, default=12,
                    help="make.fun 详情页（入场费）最多查几个")
    args = ap.parse_args()
    generated_at = NOW.strftime("%Y-%m-%d %H:%M UTC")
    results = {}
    for name, fn in PLATFORMS:
        try:
            items = fn(args.detail_limit) if name == "make.fun" else fn()
            results[name] = {"items": items, "error": None}
            print(f"{name}: {len(items)} items")
        except Exception as e:  # noqa: BLE001 - 如实记录
            results[name] = {"items": [], "error": f"{type(e).__name__}: {e}"[:300]}
            print(f"{name}: FAILED {results[name]['error']}")
    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "dashboard.html"), "w", encoding="utf-8") as f:
        f.write(render_html(results, generated_at))
    with open(os.path.join(args.out_dir, "data.json"), "w", encoding="utf-8") as f:
        json.dump({"generated_at": generated_at, "platforms": results,
                   "worthwhile": worthwhile(results)}, f, ensure_ascii=False, indent=2)
    print(f"wrote {args.out_dir}/dashboard.html + data.json; "
          f"worthwhile={len(worthwhile(results))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
