"""Plugin pytest cho test E2E trên staging: ghi từng step (request/response/trace/ảnh) ra result.json cho zephyr-push."""
import contextlib
import datetime
import json
import os
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

SECRET = re.compile(r"pass(word)?|secret|token|private_key|pre_shared_key", re.I)


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def redact(o):
    if isinstance(o, dict):
        return {k: ("***" if SECRET.search(k) else redact(v)) for k, v in o.items()}
    if isinstance(o, list):
        return [redact(x) for x in o]
    return o


class Run:
    def __init__(self, out):
        self.out = Path(out)
        (self.out / "evidence").mkdir(parents=True, exist_ok=True)
        self.results, self.dirty, self.case = [], False, None

    def start(self, cid):
        self.case = {"case": cid, "status": "Pass", "at": now(), "steps": [], "comment": ""}
        self.results.append(self.case)
        return self.case


RUN = None


class Step:
    def __init__(self, index, title):
        self.rec = {"index": index, "title": title, "status": "Pass", "comment": "", "http": [], "evidence": [], "at": now()}


class E2E:
    """Fixture `e2e`: gắn test với case trong testplan, mở step, chụp ảnh, chờ trạng thái async."""

    def __init__(self, run):
        self.run, self.cur = run, None

    def case(self, cid, platform=None):
        return self.run.start(f"{cid}@{platform}" if platform else cid)

    @contextlib.contextmanager
    def step(self, index, title=""):
        if self.run.case is None:
            raise RuntimeError("gọi e2e.case(...) trước e2e.step(...)")
        s = Step(index, title)
        self.run.case["steps"].append(s.rec)
        self.cur = s
        try:
            yield s.rec
        except AssertionError as e:
            s.rec["status"] = "Fail"
            s.rec["comment"] = (s.rec["comment"] + " " + str(e)).strip()
            raise
        except Exception as e:
            s.rec["status"] = "Blocked"
            s.rec["comment"] = f"{type(e).__name__}: {e}"[:500]
            raise
        finally:
            calls = "; ".join(f"{h['method']} {h['status']} trace {h['trace_id']}" for h in s.rec["http"])
            s.rec["comment"] = " | ".join(x for x in (s.rec["comment"], calls) if x)
            self.cur = None

    def note(self, text):
        if self.cur:
            self.cur.rec["comment"] = (self.cur.rec["comment"] + " " + text).strip()

    def shot(self, page, name, full_page=True):
        """Chụp UI vào evidence/ và gắn vào step hiện tại."""
        f = self.run.out / "evidence" / f"{self.run.case['case'].replace('@', '_')}_{name}.png"
        page.screenshot(path=str(f), full_page=full_page)
        if self.cur:
            self.cur.rec["evidence"].append(str(f.relative_to(self.run.out)))
        return f

    def wait_until(self, fn, timeout=300, interval=10, what="trạng thái đích"):
        """Poll tới khi fn() trả truthy; tài nguyên cloud là async nên không dùng sleep cố định."""
        t0, last = time.time(), None
        while time.time() - t0 < timeout:
            last = fn()
            if last:
                self.note(f"đạt {what} sau {int(time.time() - t0)}s")
                return last
            time.sleep(interval)
        raise AssertionError(f"quá {timeout}s chưa đạt {what}; lần cuối: {str(last)[:200]}")

    def pw_wait(self, page, fn, timeout=120, what="FE gửi request"):
        """Như wait_until nhưng chờ bằng page.wait_for_timeout: time.sleep chặn Playwright nhận sự kiện response."""
        t0 = time.time()
        while time.time() - t0 < timeout:
            if fn():
                self.note(f"đạt {what} sau {int(time.time() - t0)}s")
                return True
            page.wait_for_timeout(2000)
        raise AssertionError(f"quá {timeout}s chưa đạt {what}")

    def fe_capture(self, page, keys, store, skip=("track-service", "authorization", "balance", "monitoring", "sentry")):
        """Ghi request ghi (khác GET) mà FE gửi, kèm X-TRACE-ID, vào `store` và step hiện tại; lọc theo chuỗi trong URL."""
        def on(r):
            if "/api/" not in r.url or r.request.method == "GET" or not any(k in r.url for k in keys) or any(k in r.url for k in skip):
                return
            def parse(text):
                try:
                    return redact(json.loads(text))
                except Exception:
                    return text[:800]
            try:
                body = parse(r.text())
            except Exception:
                body = ""
            rec = {"at": now(), "method": f"{r.request.method} (FE)", "path": r.url.split("/api", 1)[1],
                   "request": parse(r.request.post_data or ""), "status": r.status,
                   "response": body, "trace_id": r.headers.get("x-trace-id", ""), "ms": 0}
            store.append(rec)
            if self.cur:
                self.cur.rec["http"].append(rec)
        page.on("response", on)


class Api:
    """HTTP client ghi lại từng request vào step hiện tại; từ chối host ngoài allowlist."""

    def __init__(self, e2e):
        self.e2e = e2e
        self.base = os.environ["E2E_API_BASE"].rstrip("/")
        allowed = [h.strip() for h in os.environ.get("E2E_ALLOWED_HOSTS", "").split(",") if h.strip()]
        host = urllib.parse.urlparse(self.base).hostname
        if not allowed or host not in allowed:
            pytest.exit(f"E2E_API_BASE host {host} không nằm trong E2E_ALLOWED_HOSTS — chặn để không bắn nhầm prod", 2)
        self.token = Path(os.path.expanduser(os.environ["E2E_TOKEN_FILE"])).read_text().strip()
        self.ctx = ssl.create_default_context()
        if os.environ.get("E2E_INSECURE") == "1":
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE

    def request(self, method, path, json_body=None, record=True, timeout=120):
        data = json.dumps(json_body).encode() if json_body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Authorization": "Bearer " + self.token, "Content-Type": "application/json",
            "User-Agent": os.environ.get("E2E_USER_AGENT", "stg-e2e")})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=timeout) as r:
                status, headers, raw = r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            status, headers, raw = e.code, e.headers, e.read()
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = raw[:1000].decode(errors="replace")
        resp = Resp(status, body, headers.get("X-TRACE-ID") or headers.get("traceparent", ""))
        if record and self.e2e.cur:
            self.e2e.cur.rec["http"].append({
                "at": now(), "method": method, "path": path, "request": redact(json_body), "status": status,
                "response": redact(body) if isinstance(body, (dict, list)) else body,
                "trace_id": resp.trace_id, "ms": int((time.time() - t0) * 1000)})
        return resp

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.request("POST", path, body, **kw)

    def put(self, path, body=None, **kw):
        return self.request("PUT", path, body, **kw)

    def delete(self, path, **kw):
        return self.request("DELETE", path, **kw)


class Resp:
    def __init__(self, status, body, trace_id):
        self.status, self.body, self.trace_id = status, body, trace_id

    @property
    def message(self):
        return self.body.get("message") if isinstance(self.body, dict) else str(self.body)[:200]

    def __repr__(self):
        return f"HTTP {self.status} {self.message!r} trace={self.trace_id}"


class Cleanup:
    """Đăng ký việc dọn ngay sau khi tạo; chạy ngược thứ tự kể cả khi test fail, kết quả thành step 'post'."""

    def __init__(self, e2e):
        self.e2e, self.jobs = e2e, []

    def add(self, desc, fn, verify=None):
        self.jobs.append((desc, fn, verify))

    def run(self):
        if not self.jobs or self.e2e.run.case is None:
            return
        errs = []
        with contextlib.suppress(Exception), self.e2e.step("post", "dọn dữ liệu test") as rec:
            for desc, fn, verify in reversed(self.jobs):
                try:
                    fn()
                    if verify and not self.e2e.wait_until(verify, timeout=180, interval=10, what=f"đã dọn: {desc}"):
                        errs.append(desc)
                except Exception as e:
                    errs.append(f"{desc}: {e}")
            if errs:
                rec["status"] = "Fail"
                rec["comment"] = "CHƯA DỌN: " + "; ".join(errs)
                self.e2e.run.dirty = True


@pytest.fixture(scope="session")
def e2e_run():
    return RUN


@pytest.fixture
def e2e(e2e_run):
    return E2E(e2e_run)


@pytest.fixture
def api(e2e):
    return Api(e2e)


@pytest.fixture
def cleanup(e2e):
    c = Cleanup(e2e)
    yield c
    c.run()


def pytest_addoption(parser):
    parser.addoption("--e2e-out", default="e2e-out", help="thư mục ghi result.json + evidence/")


def pytest_configure(config):
    global RUN
    RUN = Run(config.getoption("--e2e-out"))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    case = RUN.case
    if case is None or rep.when != "call":
        return
    if rep.failed:
        bad = [s for s in case["steps"] if s["status"] != "Pass" and s["index"] != "post"]
        case["status"] = bad[0]["status"] if bad else "Fail"
        case["comment"] = (case["comment"] + " " + str(rep.longrepr).splitlines()[-1][:300]).strip()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item, nextitem):
    yield
    case = RUN.case
    if case is not None and any(s["index"] == "post" and s["status"] != "Pass" for s in case["steps"]):
        case["comment"] = (case["comment"] + " Dọn dữ liệu chưa sạch.").strip()


def pytest_runtest_setup(item):
    RUN.case = None


def commit():
    c = os.environ.get("E2E_COMMIT", "")
    if c:
        return c
    with contextlib.suppress(Exception):
        return subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], text=True).strip()
    return ""


def pytest_sessionfinish(session, exitstatus):
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%MZ")
    sha = commit()
    out = {"run_id": f"{ts}-{sha[:7] or 'nocommit'}", "env": os.environ.get("E2E_ENV_NAME", "Staging"),
           "commit": sha, "api_base": os.environ.get("E2E_API_BASE", ""), "finished_at": now(),
           "dirty": RUN.dirty, "results": RUN.results, "attachments": ["result.json"]}
    (RUN.out / "result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"\n[stg-e2e] {len(RUN.results)} case → {RUN.out / 'result.json'}{' (DIRTY: dọn dữ liệu chưa sạch)' if RUN.dirty else ''}")
