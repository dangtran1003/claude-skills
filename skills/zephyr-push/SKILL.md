---
name: zephyr-push
description: >
  Đẩy test case + test cycle lên Zephyr Scale (Jira Server/DC, rest/atm/1.0) từ một file testplan.yaml,
  kèm kết quả unit (junit.xml) và kết quả chạy staging (result.json của /stg-e2e) có ảnh bằng chứng.
  Chạy lại bao nhiêu lần cũng không tạo trùng: case khớp theo label cố định, cycle khớp theo run_id,
  ảnh khớp theo tên file. Có rubric chặn case kém chất lượng trước khi đưa QC. Dùng khi user nói
  "push testcase lên Zephyr", "tạo test cycle", "update testcase cho ticket", "đẩy kết quả test staging
  lên Jira", "tạo testcase như QC". Ticket Bug thì tìm/tạo bằng /mr-ticket. Trigger - /zephyr-push.
  SKIP khi chỉ cần đọc test case có sẵn (dùng MCP Jira) hoặc Zephyr Cloud (API khác).
---

# zephyr-push — testplan → Zephyr, không trùng, không thừa

```
testplan.yaml ──► validate (rubric) ──► plan (dry-run, so với Zephyr) ──► user duyệt ──► apply
  + junit.xml (unit)                     CREATE / UPDATE / SKIP / ORPHAN        test case
  + result.json + evidence/ (staging)    cycle: CREATE Round n / REUSE           cycle + ảnh
```

Script: `scripts/zpush.py` (chỉ stdlib + PyYAML). Credential trong `~/.config/claude-skills/zephyr-push/.env` (bản cũ `.env` cạnh SKILL.md vẫn đọc được)
(xem `.env.example`) hoặc biến môi trường.

## Lệnh

```bash
Z=${CLAUDE_SKILL_DIR}/scripts/zpush.py
python3 $Z validate testplan.yaml                       # rubric + ma trận điều kiện → case, không gọi mạng
python3 $Z plan testplan.yaml --junit junit.xml --result e2e-out/result.json   # dry-run toàn bộ
python3 $Z apply testplan.yaml --junit junit.xml --result e2e-out/result.json  # đẩy thật
python3 $Z apply testplan.yaml --cases-only             # chỉ đồng bộ test case
```

**Luôn chạy `plan` rồi đưa bảng cho user duyệt trước `apply`.** Tạo Bug / test case / cycle là thao
tác ra ngoài, người khác (QC, lead) nhìn thấy.

## Vì sao chạy lại không trùng

| Đối tượng | Khoá nhận diện | Không khớp | Khớp |
|---|---|---|---|
| Test case | label `tc:<change.key>.<case id>[@platform]` | thử `key:` ghim tay, rồi trùng tên trong folder (adopt case cũ), không có → CREATE | so từng trường → UPDATE nếu khác, SKIP nếu giống |
| Case thừa | label `change:<change.key>` mà không còn trong testplan | — | ORPHAN: **không tự xoá**, hỏi user đổi status Deprecated |
| Test cycle | `change=<key>; run_id=<id>;` trong description, cycle nằm ở `folder_run`, tên bắt đầu `[Dev verify]` | CREATE `[Dev verify] Round <n>: <title>` (n đếm cả cycle tạo tay link cùng Bug) | REUSE: chỉ thêm result còn thiếu |
| Ảnh/file | tên file trong danh sách attachment hiện có | upload | bỏ qua |

Hệ quả: **`id` của case trong testplan là khoá — không đổi sau lần push đầu.** Đổi tên hiển thị thì
sửa `name`, giữ `id`. Search testrun của Zephyr Server chỉ lọc được `projectKey` + `folder`, nên
marker phải nằm trong description.

## Theo từng tình huống phát triển

| Tình huống | Làm gì | Kết quả trên Zephyr |
|---|---|---|
| Lần đầu sau khi fix + test xong | `/mr-ticket` (đã có Bug ở bước tạo MR) → `plan` → `apply` | N case Draft link Bug, cycle Round 1 |
| Review bắt sửa code, test lại unit + staging | cập nhật testplan nếu điều kiện đổi, chạy lại test → `apply` | case chỉ UPDATE phần đổi; cycle **Round 2** (run_id mới) |
| `apply` đứt giữa chừng / lỡ chạy 2 lần | chạy lại y nguyên | REUSE cycle cùng run_id, chỉ bù result + ảnh thiếu (lượt chỉ có unit: run_id = `unit-<hash junit>`) |
| Bổ sung case vào Round đang có (vd thêm case `[UI]` sau case API) | thêm case vào testplan, chạy riêng, giữ `run_id` của lượt chính trong result.json mới → `apply --result <file mới>` | CREATE case mới + thêm result vào cycle cũ; result cũ không bị ghi đè |
| Thêm điều kiện mới (review chỉ ra case thiếu) | thêm vào `conditions` + case mới | CREATE đúng case đó |
| Bỏ điều kiện (đổi thiết kế) | xoá khỏi testplan | ORPHAN → hỏi user |
| Ticket cũ tạo tay chưa có label | thêm `key: BSS-Txxxx` (hoặc `keys: {osp: …, vmw: …}`) | adopt + gắn label, không tạo bản mới |
| Có case Fail / Blocked / chưa chạy | sửa hoặc ghi rõ lý do | `apply` từ chối, trừ khi `--allow-weak-run` |
| Dọn dữ liệu staging chưa sạch (`dirty`) | dọn tay xong chạy lại | từ chối, trừ khi `--allow-dirty` |

Cycle = một **lượt chạy** (một commit, một môi trường). Mỗi lần code đổi rồi test lại là một Round
mới; đó là lịch sử QC muốn thấy, không phải trùng.

## Rubric (validate) — thứ QC hay trả lại

FAIL chặn `plan`/`apply`, WEAK chỉ cảnh báo:

- Mỗi điều kiện trong `conditions` có ít nhất 1 case `covers` nó; case nào không `covers` gì là thừa.
- `objective`, `precondition`, step có `expected` **quan sát được**. `TBD`, "thành công", "như mong
  đợi" bị FAIL.
- Case API phải nêu HTTP status ở ít nhất 1 step (WEAK).
- Case tạo dữ liệu (`creates: true`) phải có `postcondition` → thành step cuối "Dọn dữ liệu test".
- Change ảnh hưởng nhiều platform (`change.platforms`) thì mỗi case phải chạy đủ, hoặc ghi
  `platform_skip_reason`.
- Case unit (`kind: unit`) phải liệt kê nodeid pytest, trạng thái lấy từ junit. Có `--junit` mà
  nodeid không khớp testcase nào (hay gặp: thiếu `::TênClass::`, đường dẫn đổi giữa nhánh) → dừng.
- Tên theo mẫu QC `<Tính năng> | <Khu vực> | <Hành vi>` (WEAK).

Label gắn tự động theo quy ước QC: `type:*`, `platform:*`, `src:ai`, cộng `verify:dev` để phân biệt
với lượt QC. Cycle luôn ghi "Dev tự verify, chưa qua QC" — **không bao giờ ghi là QC đã test.**

## Schema testplan

Xem `references/testplan.md` (đủ trường + ví dụ). Bản rút gọn:

```yaml
change:
  key: sg-port-profile            # slug cố định cho cả bộ
  project: BSS
  title: "SG rule: chặn port profile không hợp lệ"
  bug: BSS-12345                  # key từ /mr-ticket (find/create tự ghi vào đây)
  mrs: ["!101", "!102"]
  platforms: [osp, vmw]
  folder_case: /Compute/Network/Security Groups
  folder_run: /Compute/Sec group
conditions:
  - {id: C1, technique: EP, desc: "port profile không tồn tại → 400"}
cases:
  - id: pp-unknown-create
    name: "Security Group | Rule | Tạo rule với port profile không tồn tại bị từ chối (400)"
    covers: [C1]
    technique: EP
    type: negative
    test_type: API
    platform: [osp, vmw]          # mặc định tách 1 case / platform như QC; platform_mode: combined để gộp
    objective: "..."
    precondition: ["..."]
    steps:
      - {action: "POST .../update với port = UUID ngẫu nhiên", expected: "HTTP 400 ...; số rule không đổi"}
```

## Map kết quả

- `result.json` (từ `/stg-e2e`): `case` = `<id>@<platform>` (hoặc `<id>` nếu combined), step `index`
  0-based khớp `steps`, `"post"` = step dọn dữ liệu. Ảnh trong `evidence` của step → gắn vào đúng step;
  `attachments` của case → gắn vào result; `attachments` cấp run → gắn vào cycle.
- `junit.xml`: case unit Pass khi mọi nodeid Pass, Fail nếu có 1 cái Fail, còn lại Not Executed.
  Bằng chứng red/green khai ở `evidence:` của case unit.

## Bẫy đã gặp

- REST search của Jira Server với Bearer token có thể báo "project does not exist" → dùng Basic
  (`JIRA_USERNAME` + `JIRA_API_TOKEN`).
- `Test Type` không có "Unit" → case unit dùng `test_type: Regression`, label `unit-test` tự gắn.
- Zephyr Server không có trường postcondition → script biến nó thành step cuối.
- Đổi tên cycle: `PUT rest/atm/1.0/testrun/<key>` luôn 500. Dùng API nội bộ
  `GET rest/tests/1.0/testrun/<key>?fields=id,name` rồi `PUT rest/tests/1.0/testrun/<id>` body `{"id","name"}`.
- Cycle unit-only tạo trước 09/12/2026 mang `run_id=unit-only;` (bản cũ ghi lệch với run_id dò tìm)
  → lượt sau không REUSE được mà tạo Round mới; đúng lịch sử, không cần sửa tay.
- Upload ảnh là multipart: `testresult/<id>/attachments`, `testresult/<id>/step/<idx>/attachments`,
  `testrun/<key>/attachments`.
