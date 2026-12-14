#!/usr/bin/env python3
"""Tìm ticket Jira cho một thay đổi/MR, soạn + tạo Bug khi chưa có, gắn link hai chiều ticket ↔ MR."""
import argparse
import base64
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
# Nằm ngoài thư mục skill để update plugin (thay cache) không xoá token.
ENV_FILE = next((f for f in (Path.home() / ".config/claude-skills/mr-ticket/.env", SKILL_DIR / ".env") if f.exists()), Path.home() / ".config/claude-skills/mr-ticket/.env")
KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]{1,9}-\d{1,7})\b")
PORT_SUFFIX = re.compile(r"-(stg-compute|stg|staging|master)$")


def load_env():
    env = {}
    f = ENV_FILE
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip("'\"")
    env.update({k: v for k, v in os.environ.items() if k.startswith(("JIRA_", "GITLAB_", "TICKET_", "BUG_"))})
    return env


def ctx(insecure):
    c = ssl.create_default_context()
    if insecure:
        c.check_hostname = False
        c.verify_mode = ssl.CERT_NONE
    return c


def http(method, url, headers, data=None, sslctx=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method, headers={**headers, "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, context=sslctx, timeout=90) as r:
            b = r.read()
            return r.status, (json.loads(b) if b else None)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:1500]


class Jira:
    def __init__(self, env, alt=False):
        if alt:
            self.base = env["JIRA_ALT_URL"].rstrip("/")
            self.h = {"Authorization": "Bearer " + env["JIRA_ALT_TOKEN"]}
            self.ctx = ctx(env.get("JIRA_INSECURE") == "1")
            return
        for k in ("JIRA_URL", "JIRA_USERNAME", "JIRA_API_TOKEN"):
            if not env.get(k):
                sys.exit(f"Thiếu {k} trong {ENV_FILE} hoặc biến môi trường")
        self.base = env["JIRA_URL"].rstrip("/")
        cred = f"{env['JIRA_USERNAME']}:{env['JIRA_API_TOKEN']}".encode()
        self.h = {"Authorization": "Basic " + base64.b64encode(cred).decode()}
        self.ctx = ctx(env.get("JIRA_INSECURE") == "1")

    def call(self, method, path, data=None):
        return http(method, self.base + path, self.h, data, self.ctx)

    def issue(self, key):
        s, r = self.call("GET", f"/rest/api/2/issue/{key}?fields=summary,status,issuetype,assignee,reporter,labels,updated")
        return r if s == 200 else None

    def jql(self, q, n=10, strict=False):
        s, r = self.call("GET", "/rest/api/2/search?" + urllib.parse.urlencode({
            "jql": q, "maxResults": n, "fields": "summary,status,issuetype,assignee,updated"}))
        if s != 200:
            if strict:
                sys.exit(f"Không kiểm được trùng (JQL lỗi {s}) → dừng, không tạo: {str(r)[:200]}")
            print(f"  ! JQL lỗi {s}: {q} → {str(r)[:200]}")
            return []
        return r.get("issues", [])


def text_q(s):
    """Bỏ ký tự đặc biệt của Lucene để dùng trong `text ~` / `summary ~`."""
    return re.sub(r'[\[\]{}()+\-&|!^~*?:\\/"]', " ", s).strip()


class GitLab:
    def __init__(self, env):
        self.ok = bool(env.get("GITLAB_URL") and env.get("GITLAB_TOKEN"))
        if self.ok:
            base = env["GITLAB_URL"].rstrip("/")
            self.base = (base if base.startswith("http") else "https://" + base) + "/api/v4"
            self.h = {"PRIVATE-TOKEN": env["GITLAB_TOKEN"]}
            self.ctx = ctx(env.get("GITLAB_INSECURE") == "1")

    def call(self, method, path, data=None):
        return http(method, self.base + path, self.h, data, self.ctx)

    def mr(self, ref):
        proj, iid = ref.rsplit("!", 1)
        s, r = self.call("GET", f"/projects/{urllib.parse.quote(proj, safe='')}/merge_requests/{iid}")
        if s != 200:
            sys.exit(f"Không đọc được MR {ref}: {s} {r}")
        return r

    def siblings(self, m):
        """MR port cùng fix sang nhánh khác: cùng tác giả, cùng tiêu đề, nhánh nguồn chỉ khác hậu tố."""
        q = urllib.parse.urlencode({"search": m["title"][:80], "in": "title", "state": "all", "author_id": m["author"]["id"], "per_page": 20})
        s, r = self.call("GET", f"/projects/{m['project_id']}/merge_requests?{q}")
        base = PORT_SUFFIX.sub("", m["source_branch"])
        return [x for x in (r if s == 200 else []) if x["iid"] != m["iid"] and PORT_SUFFIX.sub("", x["source_branch"]) == base]


def git(*a):
    try:
        return subprocess.check_output(["git", *a], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""


def load_yaml(path):
    import yaml
    return yaml.safe_load(Path(path).read_text())


def keywords_of(title):
    t = re.sub(r"^\w+(\([^)]*\))?!?:\s*", "", title or "")
    return t[:80]


# ---------------------------------------------------------------- find

def find(env, a):
    j, g = Jira(env), GitLab(env)
    alt_projects = {p.strip() for p in env.get("TICKET_ALT_PROJECTS", "").split(",") if p.strip()}
    alt = Jira(env, alt=True) if alt_projects and env.get("JIRA_ALT_URL") and env.get("JIRA_ALT_TOKEN") else None
    projects = [p.strip() for p in env.get("TICKET_SEARCH_PROJECTS", env.get("BUG_PROJECT", "")).split(",") if p.strip()]
    signals = {}  # key -> nguồn

    known = set(projects) | alt_projects | {p.strip() for p in env.get("TICKET_KEY_PROJECTS", "").split(",") if p.strip()}

    def note(text, src):
        for k in KEY_RE.findall(text or ""):
            if not known or k.split("-")[0] in known:  # bỏ chuỗi giống key như tên policy SSD-4000
                signals.setdefault(k, set()).add(src)

    mrs = []
    for ref in a.mr or []:
        m = g.mr(ref) if g.ok else sys.exit("Thiếu GITLAB_URL/GITLAB_TOKEN để đọc MR")
        mrs.append(m)
        for s in g.siblings(m):
            mrs.append(s)
    for m in mrs:
        note(m["title"], f"MR !{m['iid']} title")
        note(m.get("description"), f"MR !{m['iid']} description")
        note(m["source_branch"], f"MR !{m['iid']} branch")
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    note(branch, "branch local")
    if a.target:
        base = git("merge-base", "HEAD", f"origin/{a.target}")
        if base:
            note(git("log", "--format=%s%n%b", f"{base}..HEAD"), "commit")
    plan = load_yaml(a.testplan) if a.testplan else None
    if plan:
        note((plan.get("change") or {}).get("bug", ""), "testplan change.bug")

    print("== MR liên quan")
    for m in mrs or [{"iid": "-", "target_branch": "-", "state": "-", "title": "(không truyền --mr)", "web_url": ""}]:
        print(f"  !{m['iid']:<6} {m['target_branch']:<16} {m['state']:<8} {m['title'][:70]}")

    linked = []
    print("\n== Ticket nhắc tới trong MR / branch / commit / testplan")
    for k, src in sorted(signals.items()):
        i = (alt if alt and k.split("-")[0] in alt_projects else j).issue(k)
        if i:
            f = i["fields"]
            linked.append((k, f))
            print(f"  {k:<11} {f['issuetype']['name']:<8} {f['status']['name']:<12} {(f['assignee'] or {}).get('name', '-'):<22} {f['summary'][:60]}  ← {', '.join(sorted(src))}")
        else:
            print(f"  {k:<11} không tra được trên JIRA_URL (sai key, không có quyền, hoặc nằm ở Jira khác như servicedesk)  ← {', '.join(sorted(src))}")

    cands = {}
    kw = a.keywords or (keywords_of(mrs[0]["title"]) if mrs else "")
    pj = f"project in ({','.join(projects)}) AND " if projects else ""
    if kw:
        for w in [x.strip() for x in kw.split("|") if x.strip()]:
            for i in j.jql(f'{pj}text ~ "{text_q(w)}" AND created >= -{a.days}d ORDER BY updated DESC'):
                cands.setdefault(i["key"], (i, set()))[1].add("trùng nội dung")
    if plan and (plan.get("change") or {}).get("key"):
        for i in j.jql(f'labels = "change-{plan["change"]["key"]}"'):
            cands.setdefault(i["key"], (i, set()))[1].add("label change")
    print(f"\n== Ứng viên tìm thêm (từ khoá: {kw or '—'}, {a.days} ngày)")
    for k, (i, why) in cands.items():
        if k in signals:
            continue
        f = i["fields"]
        print(f"  {k:<11} {f['issuetype']['name']:<8} {f['status']['name']:<12} {(f['assignee'] or {}).get('name', '-'):<22} {f['summary'][:60]}  ← {', '.join(sorted(why))}")

    required = [b.strip() for b in env.get("TICKET_REQUIRED_BRANCHES", "master,staging").split(",") if b.strip()]
    targets = {m["target_branch"] for m in mrs} or ({a.target} if a.target else set())
    open_linked = [k for k, f in linked if f["status"]["statusCategory"]["key"] != "done"] if linked else []
    project_linked = [k for k, _ in linked if not projects or k.split("-")[0] in projects]
    if project_linked:
        verdict = f"ĐÃ CÓ: {', '.join(project_linked)} — dùng lại, chỉ cần `link` cho MR còn thiếu"
    elif cands:
        verdict = "HỎI USER: có ứng viên có thể trùng — dùng lại một cái hay tạo mới"
    elif targets & set(required):
        verdict = f"ĐỀ XUẤT TẠO MỚI: MR vào {sorted(targets & set(required))} mà chưa có ticket"
    else:
        verdict = "TUỲ CHỌN: MR không vào nhánh bắt buộc có ticket"
    mine = [i for i in j.jql(f"{pj}assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC", 20)
            if i["key"] not in cands and i["key"] not in signals]
    if mine:
        print("\n== Ticket đang mở của bạn (tham khảo: gắn vào Epic/Task cha nếu thuộc, không tính là trùng)")
        for i in mine:
            f = i["fields"]
            print(f"  {i['key']:<11} {f['issuetype']['name']:<11} {f['status']['name']:<12} {f['summary'][:70]}")
    print(f"\n== Kết luận: {verdict}")
    if linked and not project_linked:
        print(f"  (ticket ngoài project tìm kiếm như {', '.join(k for k, _ in linked)} chỉ là nguồn — vẫn cần ticket trong {projects or 'project'} nếu quy trình đòi)")
    if open_linked:
        print(f"  Đang mở: {', '.join(open_linked)}")
    if a.json:
        Path(a.json).write_text(json.dumps({"verdict": verdict, "linked": [k for k, _ in linked],
                                            "candidates": [k for k in cands if k not in signals],
                                            "mrs": [m["web_url"] for m in mrs]}, ensure_ascii=False, indent=1))


# ---------------------------------------------------------------- draft / create

def lint(env, t):
    issues = []
    desc = t.get("description", "")
    for sec in [s.strip() for s in env.get("TICKET_REQUIRED_SECTIONS", "Triệu chứng,Vị trí code,Nguyên nhân,Tác động,Cách sửa").split(",") if s.strip()]:
        if not re.search(rf"^h[1-4]\.\s*{re.escape(sec)}", desc, re.M):
            issues.append(("FAIL", f"thiếu mục 'h3. {sec}'"))
    bare = re.sub(r"\{\{.*?\}\}", "", desc)
    bare = re.sub(r"\{(code|noformat|quote|panel)(:[^}]*)?\}.*?\{\1\}", "", bare, flags=re.S)
    for m in set(re.findall(r"\{[A-Za-z_][\w-]*\}", bare)):
        issues.append(("FAIL", f"{m} sẽ bị Jira hiểu là macro → bọc trong {{{{ }}}} hoặc đổi thành <...>"))
    for m in sorted(set(re.findall(r"(?<![\w{])[A-Za-z]+_[A-Za-z_]+(?![\w}])", bare)))[:5]:
        issues.append(("WEAK", f"'{m}' có '_' ngoài {{{{ }}}} → Jira có thể in nghiêng"))
    pref = env.get("TICKET_SUMMARY_REGEX")
    if pref and not re.search(pref, t.get("summary", "")):
        issues.append(("FAIL", f"summary không khớp mẫu {pref}"))
    if not t.get("change_key"):
        issues.append(("WEAK", "thiếu change_key → lần sau không tìm lại được bằng label"))
    return issues


def create(env, a):
    t = load_yaml(a.ticket)
    issues = lint(env, t)
    for lv, m in issues:
        print(f"  {lv:<5} {m}")
    if any(lv == "FAIL" for lv, _ in issues):
        sys.exit("Ticket chưa đạt → sửa rồi chạy lại")
    j = Jira(env)
    project = t.get("project") or env.get("BUG_PROJECT")
    labels = list(dict.fromkeys(([f"change-{t['change_key']}"] if t.get("change_key") else []) + t.get("labels", [])))
    dup = j.jql(f'project = {project} AND labels = "change-{t["change_key"]}"', strict=True) if t.get("change_key") else []
    dup += [i for i in j.jql(f'project = {project} AND summary ~ "{text_q(t["summary"])[:80]}" AND created >= -30d', 20, strict=True)
            if i["fields"]["summary"].strip() == t["summary"].strip()]
    if dup:
        sys.exit(f"Đã có ticket: {', '.join(sorted({i['key'] for i in dup}))} — dùng lại, không tạo mới")
    fields = {"project": {"key": project}, "issuetype": {"name": t.get("type", "Bug")}, "summary": t["summary"],
              "description": t["description"], "labels": labels}
    if env.get("BUG_COMPONENT_ID"):
        fields["components"] = [{"id": env["BUG_COMPONENT_ID"]}]
    if env.get("BUG_PRIORITY_ID"):
        fields["priority"] = {"id": env["BUG_PRIORITY_ID"]}
    if t.get("assignee") or env.get("BUG_ASSIGNEE"):
        fields["assignee"] = {"name": t.get("assignee") or env["BUG_ASSIGNEE"]}
    for k, v in env.items():
        if k.startswith("BUG_FIELD_customfield_"):
            fields[k[len("BUG_FIELD_"):]] = {"id": v}
    if not a.apply:
        print("\nDRY-RUN — sẽ tạo:")
        print(json.dumps({k: v for k, v in fields.items() if k != "description"}, ensure_ascii=False, indent=1))
        print("--- description ---\n" + fields["description"])
        return
    s, r = j.call("POST", "/rest/api/2/issue", {"fields": fields})
    if s >= 300:
        sys.exit(f"Tạo ticket lỗi {s}: {r}")
    print(f"Đã tạo {r['key']}: {j.base}/browse/{r['key']}")
    if a.testplan:
        write_testplan(a.testplan, r["key"])


def write_testplan(path, key):
    text = Path(path).read_text()
    new = re.sub(r"^(\s*bug:)\s*(''|\"\"|null|~)?\s*$", rf"\1 {key}", text, count=1, flags=re.M)
    if new != text:
        Path(path).write_text(new)
        print(f"Đã ghi change.bug: {key} vào {path}")
    elif not re.search(r"^\s*bug:\s*\S", text, re.M):
        print(f"! testplan chưa có dòng `bug:` — thêm tay `bug: {key}` dưới change")


# ---------------------------------------------------------------- link

def link(env, a):
    j, g = Jira(env), GitLab(env)
    if not g.ok:
        sys.exit("Thiếu GITLAB_URL/GITLAB_TOKEN")
    if not j.issue(a.key):
        sys.exit(f"Không thấy {a.key}")
    mrs = []
    for ref in a.mr:
        m = g.mr(ref)
        mrs += [m] + ([] if a.no_siblings else g.siblings(m))
    s, rl = j.call("GET", f"/rest/api/2/issue/{a.key}/remotelink")
    have = {x["object"]["url"] for x in rl} if s == 200 and isinstance(rl, list) else set()
    url = f"{j.base}/browse/{a.key}"
    for m in {m["web_url"]: m for m in mrs}.values():
        need_remote = m["web_url"] not in have
        need_desc = a.key not in (m.get("description") or "") and a.key not in m["title"]
        print(f"  !{m['iid']:<6} {m['target_branch']:<16} remote link: {'THÊM' if need_remote else 'có rồi'} · MR description: {'THÊM dòng Jira' if need_desc else 'có rồi'}")
        if not a.apply:
            continue
        if need_remote:
            body = {"globalId": m["web_url"], "object": {"url": m["web_url"], "title": f"MR !{m['iid']} ({m['target_branch']}): {m['title'][:80]}"}}
            s, r = j.call("POST", f"/rest/api/2/issue/{a.key}/remotelink", body)
            if s >= 300:
                print(f"    ! remote link lỗi {s}: {r}")
        if need_desc:
            desc = f"Jira: [{a.key}]({url})\n\n" + (m.get("description") or "")
            s, r = g.call("PUT", f"/projects/{m['project_id']}/merge_requests/{m['iid']}", {"description": desc})
            if s >= 300:
                print(f"    ! sửa description lỗi {s}: {r}")
    if a.testplan and a.apply:
        write_testplan(a.testplan, a.key)
    if not a.apply:
        print("DRY-RUN. Chạy lại với --apply sau khi user đồng ý.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find", help="tìm ticket đã có cho MR/branch hiện tại")
    f.add_argument("--mr", action="append", help="group/project!iid, lặp được; tự kéo thêm MR port sang nhánh khác")
    f.add_argument("--target", help="nhánh đích để đọc commit message (khi chưa có MR)")
    f.add_argument("--keywords", help="từ khoá tìm nội dung; mặc định lấy từ tiêu đề MR")
    f.add_argument("--testplan")
    f.add_argument("--days", type=int, default=90)
    f.add_argument("--json", help="ghi kết quả ra file")
    c = sub.add_parser("create", help="kiểm + tạo ticket từ ticket.yaml (mặc định dry-run)")
    c.add_argument("ticket")
    c.add_argument("--testplan", help="ghi key vào change.bug sau khi tạo")
    c.add_argument("--apply", action="store_true")
    li = sub.add_parser("link", help="gắn ticket ↔ MR (remote link + dòng Jira trong description)")
    li.add_argument("key")
    li.add_argument("--mr", action="append", required=True)
    li.add_argument("--no-siblings", action="store_true")
    li.add_argument("--testplan")
    li.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    env = load_env()
    {"find": find, "create": create, "link": link}[a.cmd](env, a)


if __name__ == "__main__":
    main()
