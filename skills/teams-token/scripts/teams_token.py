#!/usr/bin/env python3
"""Capture Microsoft 365 access tokens from your own Teams web session (Playwright), refresh them headless."""
import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path

HOME = Path(os.environ.get("TEAMS_TOKEN_HOME", Path.home() / ".teams-cli"))
PROFILE = HOME / "profile"
TOKENS = HOME / "tokens.json"
ALIASES = {
    "graph": "https://graph.microsoft.com",
    "spaces": "https://api.spaces.skype.com",
    "ic3": "https://ic3.teams.office.com",
    "outlook": "https://outlook.office.com/",
    "substrate": "https://substrate.office.com",
    "sharepoint": "00000003-0000-0ff1-ce00-000000000000",
}
# Teams web always requests these on a bare load, so a headless refresh can renew them.
# graph / mail tokens are only emitted when their surfaces load, so they may need an interactive `login`.
WAIT_FOR = (ALIASES["spaces"],)
HEADLESS_REFRESHABLE = {ALIASES["spaces"], ALIASES["ic3"], ALIASES["outlook"], ALIASES["sharepoint"]}


def jwt_claims(tok):
    try:
        p = tok.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
    except Exception:
        return {}


def _load():
    return json.loads(TOKENS.read_text()) if TOKENS.exists() else {}


def _save(found):
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    TOKENS.write_text(json.dumps({**_load(), **found}, indent=1))
    os.chmod(TOKENS, 0o600)


def capture(headless=True, wait_s=60):
    """Open Teams web with the saved profile and record every bearer token it sends, keyed by audience."""
    from playwright.sync_api import sync_playwright

    found = {}

    def on_request(req):
        auth = req.headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            return
        tok = auth[7:]
        c = jwt_claims(tok)
        aud = c.get("aud")
        if aud and c.get("exp", 0) > found.get(aud, {}).get("exp", 0):
            found[aud] = {"token": tok, "exp": c["exp"], "scp": c.get("scp", "")}

    PROFILE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with sync_playwright() as p:
        # Playwright may want a newer Chromium build than installed; fall back to any local one.
        exe = sorted(Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux64/chrome"))
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE), headless=headless, viewport={"width": 1280, "height": 800},
            executable_path=str(exe[-1]) if exe else None,
        )
        ctx.on("request", on_request)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://teams.microsoft.com/v2/")
        deadline = time.time() + wait_s
        while time.time() < deadline and not all(a in found for a in WAIT_FOR):
            page.wait_for_timeout(1000)
        page.wait_for_timeout(3000)
        ctx.close()
    if ALIASES["spaces"] not in found:
        sys.exit("Không bắt được token Teams: phiên đăng nhập đã hết hạn, chạy `teams_token.py login`.")
    _save(found)
    return found


def token(aud="graph", min_valid_s=120):
    """Return a valid bearer token for `aud` (alias or full audience), refreshing headless when near expiry."""
    aud = ALIASES.get(aud, aud)
    v = _load().get(aud)
    if not v or v["exp"] < time.time() + min_valid_s:
        capture(headless=True)
        v = _load().get(aud)
    if not v:
        sys.exit(f"Teams web không dùng token cho {aud}; xem `teams_token.py status`.")
    if v["exp"] < time.time() + min_valid_s:
        hint = "chạy `teams_token.py login` để đăng nhập lại" if aud not in HEADLESS_REFRESHABLE \
            else "phiên đăng nhập đã hết hạn, chạy `teams_token.py login`"
        sys.exit(f"Token {aud} đã hết hạn và refresh ẩn không lấy được bản mới ({hint}).")
    return v["token"]


def skype():
    """Exchange the spaces token for a skypetoken + regional chat service URL (what Teams web uses to read chats)."""
    import requests

    r = requests.post("https://teams.microsoft.com/api/authsvc/v1.0/authz",
                      headers={"Authorization": "Bearer " + token("spaces")}, timeout=30)
    r.raise_for_status()
    j = r.json()
    return {"skypetoken": j["tokens"]["skypeToken"], "chat_service": j["regionGtms"]["chatService"]}


def cmd_status(_):
    t = _load()
    if not t:
        sys.exit("Chưa có token; chạy `teams_token.py login`.")
    rev = {v: k for k, v in ALIASES.items()}
    for aud, v in sorted(t.items(), key=lambda kv: rev.get(kv[0], "~" + kv[0])):
        left = int((v["exp"] - time.time()) / 60)
        state = f"còn {left} phút" if left > 0 else "HẾT HẠN"
        print(f"{rev.get(aud, '-'):10} {aud:45} {state:14} {v.get('scp', '')[:90]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("login", help="mở cửa sổ Chromium để đăng nhập Teams (lần đầu / phiên hết hạn)")
    sp.add_parser("refresh", help="làm mới token headless bằng phiên đã lưu")
    sp.add_parser("status", help="liệt kê audience, hạn, scope (không in token)")
    g = sp.add_parser("get", help="in token của 1 audience ra stdout (để dùng trong $(...))")
    g.add_argument("aud", help="alias: " + ", ".join(ALIASES) + " hoặc audience đầy đủ")
    sp.add_parser("skype", help="in JSON {skypetoken, chat_service} cho API chat nội bộ của Teams")
    a = ap.parse_args()
    if a.cmd == "login":
        capture(headless=False, wait_s=300)
        cmd_status(a)
    elif a.cmd == "refresh":
        capture(headless=True)
        cmd_status(a)
    elif a.cmd == "status":
        cmd_status(a)
    elif a.cmd == "get":
        print(token(a.aud))
    elif a.cmd == "skype":
        print(json.dumps(skype()))


if __name__ == "__main__":
    main()
