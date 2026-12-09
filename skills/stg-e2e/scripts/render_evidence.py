#!/usr/bin/env python3
"""Dựng ảnh PNG cho từng step có HTTP trong result.json (request/response thật + trace id) và gắn vào evidence."""
import glob
import html
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

CSS = """body{font-family:'DejaVu Sans',Arial,sans-serif;margin:0;background:#f4f6f9;color:#1d2433;width:1200px}
.h{background:#1d2433;color:#fff;padding:14px 22px}.h b{font-size:18px}.h div{font-size:12.5px;color:#c9d1e0;margin-top:4px}
.x{background:#fff;border:1px solid #d9dee8;border-radius:8px;margin:14px 16px;padding:12px 14px}
.m{font-family:'DejaVu Sans Mono',monospace;font-size:12px;background:#f7f8fb;border:1px solid #e3e7ef;border-radius:6px;padding:8px;white-space:pre-wrap;word-break:break-all;max-height:420px;overflow:hidden}
.c{display:inline-block;padding:2px 8px;border-radius:4px;color:#fff;font-weight:bold;font-family:monospace}.ok{background:#1f8a4c}.bad{background:#c0392b}
.k{color:#5a6478;font-size:12px;margin:8px 0 4px}"""


def card(h):
    req = json.dumps(h["request"], ensure_ascii=False, indent=1) if h["request"] is not None else ""
    res = json.dumps(h["response"], ensure_ascii=False, indent=1) if isinstance(h["response"], (dict, list)) else str(h["response"])
    cls = "ok" if h["status"] < 400 else "bad"
    return (f"<div class=x><div class=m>{html.escape(h['method'] + ' ' + h['path'])}\n{html.escape(req)}</div>"
            f"<div class=k>Response · {h['ms']} ms</div><span class='c {cls}'>HTTP {h['status']}</span>"
            f"<div class=m>{html.escape(res[:3000])}</div>"
            f"<div class=k>Thời điểm (UTC) · trace id</div><div class=m>{h['at']} · {h['trace_id'] or '—'}</div></div>")


def main(out_dir):
    out = Path(out_dir)
    rf = out / "result.json"
    r = json.loads(rf.read_text())
    sub = (f"{r['env']} · {r['api_base']} · commit {r['commit'] or '?'} · run {r['run_id']} — "
           "ảnh dựng từ request/response thật script nhận được, không phải ảnh chụp màn hình")
    pages = []
    for c in r["results"]:
        for s in c["steps"]:
            if not s.get("http"):
                continue
            name = f"evidence/{c['case'].replace('@', '_')}_s{s['index']}_api.png"
            if name in s["evidence"]:
                continue
            title = f"{c['case']} · bước {s['index']}: {s.get('title', '')} · {s['status']}"
            doc = (f"<html><head><meta charset=utf-8><style>{CSS}</style></head><body><div class=h><b>{html.escape(title)}</b>"
                   f"<div>{html.escape(sub)}</div></div>{''.join(card(h) for h in s['http'])}</body></html>")
            pages.append((name, doc))
            s["evidence"].append(name)
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, **({"executable_path": chromium()} if chromium() else {}))
        pg = b.new_page(viewport={"width": 1200, "height": 400})
        for name, doc in pages:
            pg.set_content(doc)
            pg.screenshot(path=str(out / name), full_page=True)
        b.close()
    rf.write_text(json.dumps(r, ensure_ascii=False, indent=1))
    print(f"{len(pages)} ảnh API → {out / 'evidence'}")


def chromium():
    """E2E_CHROMIUM, hoặc bản chromium đã cài mới nhất khi bản Playwright cần chưa được tải."""
    if os.environ.get("E2E_CHROMIUM"):
        return os.environ["E2E_CHROMIUM"]
    found = sorted(glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))
                   + glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium-*/chrome-linux/chrome")))
    return found[-1] if found else None


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "e2e-out")
