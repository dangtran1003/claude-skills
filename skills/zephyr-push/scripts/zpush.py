#!/usr/bin/env python3
"""Đẩy test case + test cycle lên Zephyr Scale Server (rest/atm/1.0) theo testplan, chạy lại không tạo trùng."""
import argparse
import base64
import hashlib
import json
import mimetypes
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
# Nằm ngoài thư mục skill để update plugin (thay cache) không xoá token.
ENV_FILE = next((f for f in (Path.home() / ".config/claude-skills/zephyr-push/.env", SKILL_DIR / ".env") if f.exists()), Path.home() / ".config/claude-skills/zephyr-push/.env")
ATM = "/rest/atm/1.0"
TECHNIQUES = {"EP", "BVA", "decision-table", "state-transition", "error-guessing", "use-case", "regression"}
TYPES = {"positive", "negative", "security", "regression", "boundary"}
STATUSES = {"Pass", "Fail", "Blocked", "Not Executed", "In Progress"}
VAGUE = re.compile(r"^\s*(ok|thành công|đúng|như mong đợi|hoạt động bình thường|pass)\s*\.?\s*$|TBD", re.I)


def load_env():
    env = {}
    f = ENV_FILE
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip("'\"")
    env.update({k: v for k, v in os.environ.items() if k.startswith(("JIRA_", "ZEPHYR_"))})
    return env


class Jira:
    def __init__(self, env):
        missing = [k for k in ("JIRA_URL", "JIRA_USERNAME", "JIRA_API_TOKEN") if not env.get(k)]
        if missing:
            sys.exit(f"Thiếu {', '.join(missing)} trong {ENV_FILE} hoặc biến môi trường")
        self.base = env["JIRA_URL"].rstrip("/")
        cred = f"{env['JIRA_USERNAME']}:{env['JIRA_API_TOKEN']}".encode()
        self.auth = "Basic " + base64.b64encode(cred).decode()
        self.ctx = ssl.create_default_context()
        if env.get("JIRA_INSECURE") == "1":
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE

    def call(self, method, path, data=None, raw=None, ctype="application/json"):
        body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
        headers = {"Authorization": self.auth, "Content-Type": ctype, "Accept": "application/json"}
        req = urllib.request.Request(self.base + path, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=120) as r:
                b = r.read()
                return r.status, (json.loads(b) if b else None)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")[:2000]

    def ok(self, method, path, data=None, **kw):
        s, r = self.call(method, path, data, **kw)
        if s >= 300:
            sys.exit(f"{method} {path} -> {s}: {r}")
        return r

    def search(self, kind, tql, limit=200):
        q = urllib.parse.quote(tql)
        return self.ok("GET", f"{ATM}/{kind}/search?query={q}&maxResults={limit}") or []

    def upload(self, path, file):
        f = Path(file)
        b = uuid.uuid4().hex
        ct = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        head = f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{f.name}"\r\nContent-Type: {ct}\r\n\r\n'
        body = head.encode() + f.read_bytes() + f"\r\n--{b}--\r\n".encode()
        return self.ok("POST", path, raw=body, ctype=f"multipart/form-data; boundary={b}")

    def attached(self, path):
        s, r = self.call("GET", path)
        return {a["filename"] for a in r} if s == 200 and isinstance(r, list) else set()


def tql_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def load(path):
    text = Path(path).read_text()
    if path.endswith((".yaml", ".yml")):
        import yaml
        return yaml.safe_load(text)
    return json.loads(text)


def expand(plan):
    """Mỗi case × mỗi platform = 1 test case Zephyr (giống cách QC tách OSP/VMW)."""
    out = []
    for c in plan["cases"]:
        if c.get("platform_mode") == "combined":
            out.append({**c, "cid": c["id"], "plat": None})
            continue
        for p in c.get("platform") or [None]:
            cid = f"{c['id']}@{p}" if p else c["id"]
            out.append({**c, "cid": cid, "plat": p})
    return out


def case_name(c):
    p = (c["plat"] or "").upper()
    if "{platform}" in c["name"]:
        return c["name"].replace("{platform}", p)
    return f"{c['name']} ({p})" if p else c["name"]


def case_steps(c):
    steps = list(c.get(f"steps_{c['plat']}") or c.get("steps") or []) if c["plat"] else list(c.get("steps") or [])
    if c.get("postcondition"):
        steps.append({"action": f"Dọn dữ liệu test: {c['postcondition']}", "expected": c.get("postcondition_expected", "Tài nguyên test đã xoá, môi trường về trạng thái trước khi chạy")})
    return steps


def desired(plan, c):
    ch = plan["change"]
    labels = [f"tc:{ch['key']}.{c['cid']}", f"change:{ch['key']}", f"type:{c.get('type', 'positive')}", "src:ai", "verify:dev"]
    labels += [f"platform:{p}" for p in ([c["plat"]] if c["plat"] else c.get("platform") or [])]
    if c.get("kind") == "unit":
        labels.append("unit-test")
    labels += c.get("labels", [])
    pre = c.get("precondition") or []
    body = {
        "projectKey": ch["project"],
        "name": case_name(c),
        "objective": c["objective"],
        "precondition": "<br />".join(f"{i}. {p}" for i, p in enumerate(pre, 1)),
        "priority": c.get("priority", "Medium"),
        "folder": c.get("folder", ch["folder_case"]),
        "labels": list(dict.fromkeys(labels)),
        "customFields": {"Test Type": c.get("test_type", "API")},
        "testScript": {"type": "STEP_BY_STEP", "steps": [
            {"description": s["action"], "expectedResult": s["expected"], **({"testData": s["data"]} if s.get("data") else {})}
            for s in case_steps(c)]},
    }
    links = ([ch["bug"]] if ch.get("bug") else []) + c.get("links", [])
    if links:
        body["issueLinks"] = links
    return body


def norm(s):
    return re.sub(r"\s+", " ", re.sub(r"<br\s*/?>", "\n", s or "")).strip()


def diff_case(want, have):
    d = []
    for k in ("name", "objective", "precondition", "priority", "folder"):
        if norm(want.get(k)) != norm(have.get(k)):
            d.append(k)
    if want["customFields"].get("Test Type") != (have.get("customFields") or {}).get("Test Type"):
        d.append("Test Type")
    if set(want["labels"]) - set(have.get("labels") or []):
        d.append("labels+")
    if set(want.get("issueLinks", [])) - set(have.get("issueLinks") or []):
        d.append("issueLinks+")
    hs = [(norm(s.get("description")), norm(s.get("expectedResult"))) for s in (have.get("testScript") or {}).get("steps", [])]
    ws = [(norm(s["description"]), norm(s["expectedResult"])) for s in want["testScript"]["steps"]]
    if hs != ws:
        d.append(f"steps({len(hs)}→{len(ws)})")
    return d


# ---------------------------------------------------------------- validate

def validate(plan):
    """Rubric tối thiểu trước khi đưa QC: FAIL chặn apply, WEAK chỉ cảnh báo."""
    ch = plan.get("change") or {}
    issues = []

    def add(level, where, msg):
        issues.append((level, where, msg))

    for k in ("key", "project", "title", "folder_case", "folder_run"):
        if not ch.get(k):
            add("FAIL", "change", f"thiếu change.{k}")
    if not ch.get("bug"):
        add("WEAK", "change", "chưa có change.bug → test case không link được Bug (tìm/tạo bằng /mr-ticket trước)")
    conds = {c["id"]: c for c in plan.get("conditions") or []}
    if not conds:
        add("FAIL", "conditions", "chưa có danh sách điều kiện test (test matrix)")
    seen, covered = set(), {}
    plats = set(ch.get("platforms") or [])
    for c in plan.get("cases") or []:
        w = c.get("id", "?")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", w):
            add("FAIL", w, "id phải là slug a-z0-9- (id là khoá chống trùng, không được đổi sau khi đã push)")
        if w in seen:
            add("FAIL", w, "id trùng")
        seen.add(w)
        if c.get("name", "").count(" | ") < 2:
            add("WEAK", w, "name nên theo mẫu QC '<Tính năng> | <Khu vực> | <Hành vi>'")
        if not c.get("objective"):
            add("FAIL", w, "thiếu objective")
        if not c.get("precondition"):
            add("FAIL", w, "thiếu precondition")
        if c.get("technique") not in TECHNIQUES:
            add("WEAK", w, f"technique nên là một trong {sorted(TECHNIQUES)}")
        if c.get("type", "positive") not in TYPES:
            add("WEAK", w, f"type nên là một trong {sorted(TYPES)}")
        for cv in c.get("covers") or []:
            if cv not in conds:
                add("FAIL", w, f"covers {cv} không có trong conditions")
            covered.setdefault(cv, []).append(w)
        if not c.get("covers"):
            add("FAIL", w, "case không trỏ tới điều kiện nào (covers) → case thừa hoặc thiếu traceability")
        all_steps = [s for k, v in c.items() if k == "steps" or k.startswith("steps_") for s in v]
        if not all_steps and c.get("kind") != "unit":
            add("FAIL", w, "không có step")
        for s in all_steps:
            if not s.get("expected") or VAGUE.search(s["expected"]):
                add("FAIL", w, f"expected mơ hồ/TBD ở step '{s.get('action', '')[:40]}' → ghi kết quả quan sát được")
        if c.get("test_type", "API") == "API" and c.get("kind") != "unit" and not any(re.search(r"\b[1-5]\d\d\b", s.get("expected", "")) for s in all_steps):
            add("WEAK", w, "case API nhưng không step nào nêu HTTP status")
        if c.get("creates") and not c.get("postcondition"):
            add("FAIL", w, "case tạo dữ liệu (creates: true) phải có postcondition dọn dẹp")
        if c.get("kind") == "unit" and not c.get("unit"):
            add("FAIL", w, "case unit phải liệt kê nodeid pytest trong `unit`")
        if c.get("kind") != "unit" and plats and set(c.get("platform") or []) != plats and not c.get("platform_skip_reason"):
            add("FAIL", w, f"chỉ chạy {c.get('platform')} trong khi change ảnh hưởng {sorted(plats)} → thêm platform hoặc platform_skip_reason")
    for cid, cond in conds.items():
        if cid not in covered:
            add("FAIL", cid, f"điều kiện chưa có case nào phủ: {cond.get('desc', '')}")
    return issues, covered


def print_validate(plan):
    issues, covered = validate(plan)
    print("== Ma trận điều kiện → case")
    for c in plan.get("conditions") or []:
        print(f"  {c['id']:<6} {c.get('technique', ''):<16} {', '.join(covered.get(c['id'], ['—'])):<50} {c.get('desc', '')[:70]}")
    print("\n== Rubric")
    for lv, w, m in issues:
        print(f"  {lv:<5} {w:<28} {m}")
    fails = sum(1 for i in issues if i[0] == "FAIL")
    print(f"\n{'FAIL' if fails else 'PASS'}: {fails} FAIL, {sum(1 for i in issues if i[0] == 'WEAK')} WEAK")
    return fails == 0


# ---------------------------------------------------------------- test case sync

def resolve_case(j, plan, c):
    ch = plan["change"]
    label = f"tc:{ch['key']}.{c['cid']}"
    hits = j.search("testcase", f'projectKey = {tql_str(ch["project"])} AND labels IN ({tql_str(label)})')
    if len(hits) > 1:
        return "DUP", [h["key"] for h in hits]
    if hits:
        return "LABEL", hits[0]["key"]
    pinned = c.get("keys", {}).get(c["plat"]) if isinstance(c.get("keys"), dict) else c.get("key")
    if pinned:
        return "ADOPT", pinned
    name = case_name(c)
    folder = c.get("folder", ch["folder_case"])
    same = [h for h in j.search("testcase", f'projectKey = {tql_str(ch["project"])} AND folder = {tql_str(folder)} AND name ~ {tql_str(name[:60])}') if norm(h["name"]) == norm(name)]
    if same:
        return "ADOPT", same[0]["key"]
    return "NEW", None


def plan_cases(j, plan):
    rows = []
    for c in expand(plan):
        want = desired(plan, c)
        how, key = resolve_case(j, plan, c)
        if how == "DUP":
            rows.append(("DUP", c, key, want, ["nhiều case cùng label → gộp tay rồi chạy lại"]))
            continue
        if how == "NEW":
            rows.append(("CREATE", c, None, want, []))
            continue
        have = j.ok("GET", f"{ATM}/testcase/{key}")
        d = diff_case(want, have)
        rows.append(("UPDATE" if d else "SKIP", c, key, want, d + (["adopt"] if how == "ADOPT" else [])))
    known = {r[2] for r in rows if r[2]}
    ch = plan["change"]
    for h in j.search("testcase", f'projectKey = {tql_str(ch["project"])} AND labels IN ({tql_str("change:" + ch["key"])})'):
        if h["key"] not in known:
            rows.append(("ORPHAN", None, h["key"], None, [h["name"][:70]]))
    return rows


def apply_cases(j, rows):
    keys = {}
    for act, c, key, want, _ in rows:
        if act == "CREATE":
            key = j.ok("POST", f"{ATM}/testcase", {**want, "status": "Draft"})["key"]
        elif act == "UPDATE":
            have = j.ok("GET", f"{ATM}/testcase/{key}")
            body = {**want,
                    "labels": list(dict.fromkeys((have.get("labels") or []) + want["labels"])),
                    "issueLinks": list(dict.fromkeys((have.get("issueLinks") or []) + want.get("issueLinks", [])))}
            body.pop("projectKey")
            j.ok("PUT", f"{ATM}/testcase/{key}", body)
        if c is not None and key:
            keys[c["cid"]] = key
    return keys


# ---------------------------------------------------------------- results

def junit_status(junit_path, nodeids):
    """nodeid pytest ↔ testcase junit (classname.name); case Pass khi mọi nodeid Pass."""
    root = ET.parse(junit_path).getroot()
    got = {}
    for tc in root.iter("testcase"):
        full = f"{tc.get('classname', '')}.{tc.get('name', '')}"
        bad = tc.find("failure") is not None or tc.find("error") is not None
        skip = tc.find("skipped") is not None
        got[full] = "Fail" if bad else ("Not Executed" if skip else "Pass")
    out = []
    for nid in nodeids:
        dotted, rest = _nid_dotted(nid)
        st = next((v for k, v in got.items() if _nid_match(k, dotted, rest)), "Not Executed")
        out.append((nid, st))
    return out


def _nid_dotted(nid):
    path, _, rest = nid.partition("::")
    return path[:-3].replace("/", ".") + "." + rest.replace("::", "."), rest


def _nid_match(full, dotted, rest):
    cls = full.rsplit(".", 2)[-2] if full.count(".") >= 2 else ""
    return (full.endswith(dotted) or dotted.endswith(full)
            or full.rsplit(".", 1)[-1].split("[")[0] == rest.split("[")[0] and cls == dotted.rsplit(".", 2)[-2])


def missing_nodeids(plan, junit_path):
    """nodeid khai trong testplan mà junit không có → khớp sai (thường thiếu tên class)."""
    root = ET.parse(junit_path).getroot()
    got = [f"{tc.get('classname', '')}.{tc.get('name', '')}" for tc in root.iter("testcase")]
    miss = []
    for c in expand(plan):
        for nid in c.get("unit") or [] if c.get("kind") == "unit" else []:
            dotted, rest = _nid_dotted(nid)
            if not any(_nid_match(k, dotted, rest) for k in got):
                miss.append(f"{c['cid']}: {nid}")
    return miss


def build_results(plan, result, junit):
    """Gộp result.json (staging) + junit (unit) thành item theo cid."""
    by_cid = {r["case"]: r for r in (result or {}).get("results", [])}
    items = {}
    for c in expand(plan):
        if c.get("kind") == "unit":
            if not junit:
                continue
            st = junit_status(junit, c["unit"])
            final = "Fail" if any(s == "Fail" for _, s in st) else ("Pass" if all(s == "Pass" for _, s in st) else "Not Executed")
            items[c["cid"]] = {"status": final, "comment": "<br />".join(f"{s} {n}" for n, s in st),
                               "steps": [], "attachments": c.get("evidence", [])}
            continue
        r = by_cid.get(c["cid"])
        if r:
            items[c["cid"]] = r
        elif c.get("staging", True) and result:
            items[c["cid"]] = {"status": "Not Executed", "comment": "Không có trong lượt chạy này", "steps": []}
    unknown = set(by_cid) - {c["cid"] for c in expand(plan)}
    if unknown:
        sys.exit(f"result.json có case không có trong testplan: {sorted(unknown)}")
    return items


def run_id_of(result, junit):
    """Lượt chỉ có unit lấy id theo nội dung junit để apply lại vẫn REUSE đúng cycle."""
    if (result or {}).get("run_id"):
        return result["run_id"]
    return "unit-" + hashlib.sha1(Path(junit).read_bytes()).hexdigest()[:10] if junit else "unit-none"


def run_description(plan, result, run_id):
    ch = plan["change"]
    meta = result or {}
    parts = [
        "Dev tự verify, chưa qua QC.",
        f"change={ch['key']}; run_id={run_id}; commit={meta.get('commit', '')}; env={meta.get('env', '')}",
        "MR: " + ", ".join(ch.get("mrs", [])),
    ]
    if meta.get("dirty"):
        parts.append("CẢNH BÁO: dọn dữ liệu test chưa sạch, xem comment từng case.")
    return "<br />".join(parts)


def find_cycle(j, plan, run_id):
    ch = plan["change"]
    mine, same = [], None
    for r in j.search("testrun", f'projectKey = {tql_str(ch["project"])} AND folder = {tql_str(ch["folder_run"])}', 500):
        if not r.get("name", "").startswith("[Dev verify]"):
            if ch.get("bug") and r.get("issueKey") == ch["bug"]:
                mine.append(r)  # cycle tạo tay trước khi có marker vẫn tính là một Round
            continue
        desc = r.get("description")
        if desc is None:
            desc = (j.ok("GET", f"{ATM}/testrun/{r['key']}") or {}).get("description") or ""
        if f"change={ch['key']};" in desc:
            mine.append(r)
            if f"run_id={run_id};" in desc:
                same = r
    return mine, same


def plan_run(j, plan, result, junit, keys):
    items = build_results(plan, result, junit)
    run_id = run_id_of(result, junit)
    mine, same = find_cycle(j, plan, run_id)
    if same:
        done = {i["testCaseKey"] for i in same.get("items", []) if i.get("status") not in (None, "Not Executed")}
        todo = {cid: v for cid, v in items.items() if keys.get(cid) not in done}
        return "REUSE", same["key"], len(mine), items, todo, run_id
    return "CREATE", None, len(mine) + 1, items, items, run_id


def scripted(c_items, c):
    steps = []
    for s in c_items.get("steps", []):
        idx = s["index"]
        if idx == "post":
            idx = len(case_steps(c)) - 1
        steps.append({"index": idx, "status": s.get("status", "Pass"), "comment": s.get("comment", "")})
    return steps


def apply_run(j, plan, result, keys, run_plan, base_dir):
    act, cycle, rnd, items, todo, run_id = run_plan
    ch = plan["change"]
    env = (result or {}).get("env") or os.environ.get("ZEPHYR_ENV", "Staging")
    cases = {c["cid"]: c for c in expand(plan)}
    payload = []
    for cid, it in todo.items():
        if cid not in keys:
            sys.exit(f"Case {cid} chưa có key Zephyr — chạy apply cho test case trước")
        payload.append({"testCaseKey": keys[cid], "status": it["status"], "environment": env,
                        "comment": it.get("comment", ""), "scriptResults": scripted(it, cases[cid]),
                        **({"executionDate": it["at"]} if it.get("at") else {})})
    if act == "CREATE":
        body = {"projectKey": ch["project"], "name": f"[Dev verify] Round {rnd}: {ch['title']}", "folder": ch["folder_run"],
                "description": run_description(plan, result, run_id), "items": payload}
        if ch.get("bug"):
            body["issueKey"] = ch["bug"]
        cycle = j.ok("POST", f"{ATM}/testrun", body)["key"]
    elif payload:
        j.ok("POST", f"{ATM}/testrun/{cycle}/testresults", payload)
    latest = {}
    for r in j.ok("GET", f"{ATM}/testrun/{cycle}/testresults") or []:
        if r["testCaseKey"] not in latest or r["id"] > latest[r["testCaseKey"]]["id"]:
            latest[r["testCaseKey"]] = r
    up = 0
    for cid, it in items.items():
        res = latest.get(keys.get(cid))
        if not res:
            continue
        targets = [(f"{ATM}/testresult/{res['id']}/attachments", f) for f in it.get("attachments", [])]
        n_steps = len(case_steps(cases[cid]))
        for s in it.get("steps", []):
            idx = n_steps - 1 if s["index"] == "post" else s["index"]
            targets += [(f"{ATM}/testresult/{res['id']}/step/{idx}/attachments", f) for f in s.get("evidence", [])]
        up += upload_missing(j, targets, base_dir)
    up += upload_missing(j, [(f"{ATM}/testrun/{cycle}/attachments", f) for f in (result or {}).get("attachments", [])], base_dir)
    return cycle, up


def upload_missing(j, targets, base_dir):
    n, cache = 0, {}
    for path, f in targets:
        fp = Path(f) if Path(f).is_absolute() else base_dir / f
        if not fp.exists():
            print(f"  ! thiếu file bằng chứng {fp}")
            continue
        if path not in cache:
            cache[path] = j.attached(path)
        if fp.name in cache[path]:
            continue
        j.upload(path, fp)
        cache[path].add(fp.name)
        n += 1
    return n


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cmd", choices=["validate", "plan", "apply"])
    ap.add_argument("testplan")
    ap.add_argument("--result", help="result.json do stg-e2e sinh")
    ap.add_argument("--junit", help="junit.xml của pytest unit")
    ap.add_argument("--cases-only", action="store_true", help="chỉ đồng bộ test case, không tạo cycle")
    ap.add_argument("--allow-dirty", action="store_true", help="vẫn push khi lượt chạy dọn dữ liệu chưa sạch")
    ap.add_argument("--allow-weak-run", action="store_true", help="vẫn push khi có case Fail/Blocked/Not Executed")
    a = ap.parse_args()
    plan = load(a.testplan)
    if a.cmd == "validate":
        sys.exit(0 if print_validate(plan) else 1)
    env = load_env()
    j = Jira(env)
    if not print_validate(plan):
        sys.exit("Rubric còn FAIL → sửa testplan trước khi plan/apply")
    if a.junit and (miss := missing_nodeids(plan, a.junit)):
        sys.exit("nodeid không có trong junit (thiếu tên class? khác đường dẫn?):\n  " + "\n  ".join(miss))
    result = load(a.result) if a.result else None
    base_dir = Path(a.result).resolve().parent if a.result else Path(a.testplan).resolve().parent
    rows = plan_cases(j, plan)
    print("\n== Test case")
    for act, c, key, want, d in rows:
        print(f"  {act:<7} {key or '-':<12} {(c['cid'] if c else ''):<34} {', '.join(d) if d else (want['name'][:60] if want else '')}")
    if any(r[0] == "DUP" for r in rows):
        sys.exit("Có case trùng label — xử lý tay trước")
    keys = {r[1]["cid"]: r[2] for r in rows if r[1] is not None and r[2]}
    run_plan = None
    if not a.cases_only and (result or a.junit):
        if result and result.get("dirty") and not a.allow_dirty:
            sys.exit("Lượt chạy dọn dữ liệu chưa sạch (dirty) → dọn xong hoặc thêm --allow-dirty")
        run_plan = plan_run(j, plan, result, a.junit, {**keys, **{r[1]["cid"]: "?" for r in rows if r[0] == "CREATE"}})
        act, cycle, rnd, items, todo, run_id = run_plan
        print(f"\n== Test cycle: {act} {cycle or f'Round {rnd}'} (run_id={run_id})")
        for cid, it in items.items():
            mark = "+" if cid in todo else "="
            ev = len(it.get("attachments", [])) + sum(len(s.get("evidence", [])) for s in it.get("steps", []))
            print(f"  {mark} {cid:<34} {it['status']:<13} ảnh/file: {ev}")
        bad = [cid for cid, it in todo.items() if it["status"] != "Pass"]
        if bad and not a.allow_weak_run:
            print(f"  ! {len(bad)} case không Pass: {bad} — push vẫn được nhưng cần --allow-weak-run")
    if a.cmd == "plan":
        print("\nDRY-RUN. Đưa bảng trên cho user duyệt rồi chạy lại với `apply`.")
        return
    if run_plan and any(it["status"] != "Pass" for it in run_plan[4].values()) and not a.allow_weak_run:
        sys.exit("Có case không Pass → thêm --allow-weak-run nếu thật sự muốn push")
    keys.update(apply_cases(j, rows))
    print(f"\nTest case: {', '.join(f'{k}={v}' for k, v in sorted(keys.items()))}")
    if run_plan:
        cycle, up = apply_run(j, plan, result, keys, plan_run(j, plan, result, a.junit, keys), base_dir)
        print(f"Test cycle: {cycle} — upload thêm {up} file")
    orphans = [r[2] for r in rows if r[0] == "ORPHAN"]
    if orphans:
        print(f"Case cũ không còn trong testplan (không tự xoá): {orphans} → hỏi user đổi status Deprecated hay giữ")


if __name__ == "__main__":
    main()
