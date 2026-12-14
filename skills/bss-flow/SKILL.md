---
name: bss-flow
description: >
  Luồng chuẩn từ dấu hiệu lỗi đến MR đã có tài liệu cho BSS portal — observability → định vị code →
  verify → test matrix + TDD → fix (kèm validate vào/ra RFC-0008 §13) → MR → wiki/BDR/KB → xác minh sau deploy → test staging → push
  test case/cycle Zephyr. Dùng khi user đưa một trace SigNoz, một issue
  Sentry, một ticket ISD, một alert, hoặc chỉ mô tả triệu chứng ("VM không có SG", "API trả 500",
  "khách báo mất firewall rule") và muốn đi tới tận cùng chứ không chỉ đọc log. Cũng dùng khi user nói
  "điều tra vụ này", "trace cái này xem sao", "fix rồi tạo MR luôn", "làm nốt tài liệu", "viết test
  cho fix này", "đủ case chưa", "test staging rồi đẩy testcase".
  Trigger - /bss-flow, "điều tra", "trace rồi fix".
---

# BSS Flow — từ triệu chứng đến MR có tài liệu

Skill này là **cái khung**, không phải cái thay thế. Mỗi bước gọi tiếp skill lẻ tương ứng
(`/watcher`, `/signoz-trace`, `/grafana`, `/mr-description`, `/mr-review-doc`,
`/issue-discovery-report`, `/isd-kb`, `/mr-ticket`, `/stg-e2e`, `/zephyr-push`) — các skill đó dùng riêng vẫn chạy độc lập được.

Giá trị nằm ở **các cổng chặn (gate)** giữa các bước. Mỗi gate dưới đây sinh ra từ một lần hỏng thật.
Bỏ gate là lặp lại đúng lỗi cũ.

```
  ISD ticket ─┐
  Sentry     ─┼─► 1.CHỨNG CỨ ─► 2.ĐỊNH VỊ ─► 3.TRACE ─► 4.GATE A–D ─► 5.TEST MATRIX → TDD
  SigNoz     ─┤                    ▲                                          │  + Gate V validate
             │                    │                                          │  (testplan.yaml)
  Alert/mô tả ┘                    └──── chưa đủ bằng chứng thì quay lại ─────┤
                                                                             ▼
        8.TÀI LIỆU ◄─ 7.TICKET + MR + DESCRIPTION ◄─ 6.LINT + TEST + ĐÚNG BRANCH ◄────┘
            │
            ▼
        9.SAU DEPLOY (mọi pod/worker) ─► 10.TEST STAGING (/stg-e2e) ─► 11.PUSH ZEPHYR (/zephyr-push)
                                               ▲                              │
                                               └── review bắt sửa code: Round mới ┘
```

`testplan.yaml` sinh ở bước 5 là sợi chỉ xuyên suốt: unit test phủ gì, staging chạy gì, Zephyr có
case nào đều đọc từ một file đó — nên sửa code bao nhiêu lần cũng không đẻ thêm case trùng.

---

## 1. Thu chứng cứ — chọn đúng công cụ theo câu hỏi

Đừng mở cả ba. Mỗi nguồn trả lời một loại câu hỏi khác nhau:

| Cần biết | Công cụ | Ghi chú |
|---|---|---|
| Stacktrace, payload thật, user nào, IP thật | `/watcher` (Sentry) | XFF/Userid chỉ có ở Sentry, retention 30 ngày |
| Luồng đi qua service nào, chậm ở span nào, lỗi phát sinh ở đâu | `/signoz-trace <trace_id>` | Ground truth của "chậm" nằm ở traces, không phải dashboard đếm log |
| CPU/RAM/pod/MySQL/Kong, alert đang firing | `/grafana` | Dùng khi nghi hạ tầng chứ không phải code |
| Trạng thái nghiệp vụ, khách báo gì, ai đang giữ ticket | MCP `servicedesk-fci` | |
| Dữ liệu thật trong DB portal | Query trực tiếp | Dùng để **chứng minh**, không phải để đoán |

**Gate 1 — verify time window.** Trước khi kết luận "không có log", xác nhận cửa sổ thời gian có
phủ đúng trace. Đã từng phải rút lại kết luận vì quét sai khung giờ. Với SigNoz: `groupBy` là bắt
buộc, field thưa trong groupBy làm rớt kết quả âm thầm.

**Gate 2 — chưa có data/trace thật thì chưa được gọi là "root cause".** Nêu giả thuyết thì nói rõ
là giả thuyết. Bẫy hay gặp: 10 tenant ID trùng nhau trong `IN (...)` vẫn chỉ trả 1 dòng — đừng vội
kết luận "chỉ có 1 tenant bị".

---

## 2. Định vị code

Bốn repo hay phải mở cùng lúc: BE chính, FE người dùng, và hai repo dùng chung
(model/shared + client hạ tầng) nằm trên `PYTHONPATH` chứ không phải package cài sẵn — grep thiếu
hai repo này là tưởng hàm không tồn tại.

Project ID GitLab tra bằng API, token đọc từ file riêng ngoài repo (`~/.gl_token` hoặc biến
`$GITLAB_TOKEN`). Dùng GitNexus index để đi call-chain nếu repo đã được index.

**Gate 3 — XÁC NHẬN BRANCH TRƯỚC KHI ĐỌC CODE.** Đây là gate bị vi phạm nhiều nhất:

- `staging-compute` là **DEV**, không phải staging. `staging` mới là staging.
- Hậu tố service tương ứng: `-stg-compute` (dev) vs `-stg` (staging).
- Hai môi trường mang **state khác nhau** → phải grep xác nhận trước khi cherry-pick.
- Controller có cả `v1` lẫn `v2`. Xác nhận version nào đang thực sự phục vụ endpoint đó, đừng mặc
  định bản mới nhất.

Liệt kê đúng endpoint + đúng file + đúng branch rồi mới bắt đầu phân tích.

---

## 3. Trace trọn call-chain

Đi đủ `task → controller → manager → boundary`, **gồm cả những gì method gọi ngầm bên trong**.

Ví dụ thật: một controller apply security group tự gọi luôn bước sync ở bên trong thân hàm — đó mới
là chỗ ngốn gần hết thời gian, không phải lệnh sync nhìn thấy ở task-level. Tối ưu lệnh sync ở
task-level là sửa nhầm chỗ, đo lại vẫn chậm y nguyên.

Với mỗi bước định đụng vào, tự hỏi:
- Bước này tồn tại để làm gì?
- Bỏ hoặc đổi thứ tự nó thì vỡ invariant nào?

Cấu trúc hiện tại **có thể là cố ý theo design**. Ví dụ sync-sau-apply tồn tại để DB phản ánh kết quả
thật và set `ACTIVE`/`ERROR`. Đừng đảo thứ tự chỉ vì đọc bề mặt thấy "thừa". Xác nhận bằng đọc code.

---

## 4. Ba gate bắt buộc trước khi chốt fix

### Gate A — Dual-platform OSP vs VMW
Bắt buộc khi fix đụng: gọi infra API, dùng SDK, boundary, sync, task.

- Boundary/method khác nhau theo platform; nhiều method **no-op hoặc rẽ nhánh** theo platform
  (vd hàm sync-một-phần no-op với platform B → phải fallback full sync, nếu không thì im lặng không sync gì).
- Verify return type / param / signature SDK **đúng cho từng platform**: sai arity, truyền nhầm param,
  `.id` trên `None`, endpoint khác nhau.
- Đã gây incident thật vì chỉ test một platform. Đọc code **cả hai nhánh** rồi mới sửa.

### Gate B — Đổi GIÁ TRỊ dữ liệu (type, enum, status, classification, schema)
Trước khi đổi một giá trị, liệt kê **mọi nơi đọc/diễn giải** giá trị đó, cả BE lẫn FE:

- **FE** hay gate action / filter / sort theo giá trị đó (nút chỉ hiện khi `type == LOCAL`). Đổi giá
  trị BE ghi ra có thể ẩn nút hoặc lệch filter mà nhìn ở BE không thấy gì.
- **BE khác** cũng query riêng giá trị đó: billing, quota, terraform, reconcile, sync. Phân biệt
  consumer đọc từ **cột DB** (bị ảnh hưởng) với consumer tính lại từ **hạ tầng** (không ảnh hưởng).
- Từng relabel giá trị type của một loại tài nguyên chỉ nhìn phía ghi → FE mất nút thao tác và lệch
  bộ lọc, vì FE gate action theo đúng giá trị đó.

### Gate C — Đổi LIFECYCLE/timing/nullability (tạo row sớm hơn, pre-insert cột NULL, đổi thứ tự ghi)
Đổi **khi nào / hình dạng** producer ghi data là mở ra **trạng thái transient mới**
(row tồn tại nhưng field NULL, `CREATING`, chưa sync). Reader cũ giả định invariant cũ sẽ vỡ.

Reader thiếu guard là code cũ của họ, **nhưng regression vẫn tính là của mình** vì sửa producer làm
nó lộ ra. Grep mọi reader và verify nó sống sót ở trạng thái transient, không chỉ trạng thái cuối.

Các shape lỗi hay gặp:
- chained access `None.attr` → `AttributeError`
- `str(None)` → chuỗi rác `"None"`, không crash nhưng sai data
- pydantic field bắt buộc nhận `None` → `ValidationError`
- row NULL lọt vào outer-join (inner-join thì lọc mất nó)
- required-field `name` fallback thiếu `or ""`

Fix thường nằm ở phía **consumer** (thêm null-guard) chứ không đảo design producer, nếu
NULL-cho-tới-khi-sync là chủ đích. Guard mới phải là điều kiện **luôn đúng** ở mọi input mà code cũ
không crash → trạng thái bình thường output y hệt.

### Gate D (khi thêm writer vào cột đã có writer khác) — copy đúng format canonical
Đừng nhớ datamodel, **hãy grep**. Trước khi ghi vào cột đã có path khác ghi (sync, boundary platform
khác, cron reconcile), grep mọi writer + reader của **đúng cột đó**:

- Convention repo: mỗi bảng có **cặp id** — `id` là PK nội bộ (`UUIDType()`, lưu binary) vs
  `<entity>_id` là id hạ tầng (`String`). Xác định đúng cột, đừng đoán theo tên.
- Format id hạ tầng khác nhau theo platform và **chỉ giữ bằng convention, không có constraint**:
  OSP dùng `uuid.UUID(x).hex` (không gạch), VMW dùng urn `urn:vcloud:...`. Copy từ writer sẵn có.
- Check reader match kiểu gì: `== / in_ / notin_` (exact string → **miss âm thầm**) vs bọc
  `uuid.UUID()` (tha cả hai dạng → bug ẩn, chạy đúng nên không ai phát hiện).
- Hậu quả lệch format là **im lặng**: `notin_` coi row là "đã xoá trên infra" → soft-delete oan;
  lookup miss → sync INSERT row trùng; activity log gắn thiếu resource.

---

## 5. Test matrix → TDD → code

TDD chỉ đảm bảo code làm đúng cái test nói, không đảm bảo test nói **đủ**. Nên trước khi viết test:
dựng test matrix theo `references/test-design.md`.

1. **Rút điều kiện** từ diff (mỗi nhánh/filter mới là 1 điều kiện), từ input thật của bug, và
   checklist cloud (platform, sở hữu/VPC khác/đã xoá, trạng thái transient, async/retry, lặp lại,
   giới hạn, quyền, consumer khác). Ghi kỹ thuật tìm ra nó (EP/BVA/decision table/state transition).
   Mục validate nào áp ở Gate V thì thêm điều kiện G1–G4 + replay payload thật vào matrix.
2. **Đối chiếu test có sẵn** trước khi viết: điều kiện đã có test → ghi tên vào matrix, không viết
   thêm; chỉ khác input → thêm dòng `parametrize` vào test cũ. Test không trỏ tới điều kiện nào là thừa.
3. **Red đúng lý do** → **green tối thiểu**.
4. **Bỏ fix chạy lại** (worktree ở commit trước fix + chép test mới vào): test reject phải đỏ, test
   happy path vẫn xanh. Lưu log `red.txt`/`green.txt` làm bằng chứng.
5. Ghi matrix + case vào `testplan.yaml` (schema ở `/zephyr-push`), chạy
   `zpush.py validate testplan.yaml` → không còn điều kiện nào chưa có case.

**Gate F — test đúng:** assert kết quả quan sát được (trả về, exception + message, HTTP + error_code,
row DB, tham số gọi boundary), không chỉ `assert_called`; không mock chính unit đang test; mock
boundary bằng shape trả về thật **của từng platform**; một test một điều kiện.

**Gate G — test đủ:** mọi điều kiện có test/case; coverage dòng đổi đạt ngưỡng gate của repo
(`diff-cover`); bước bỏ-fix đã chạy.

**Gate V — validate vào/ra (RFC-0008 §13), làm cùng lúc với fix, không phải soát sau.**
Đọc `references/api-validation.md` rồi:

0. Xác định **kiểu đang chiếm đa số trong module** (pydantic / webargs / dataclass + `validate()`)
   và theo kiểu đó — không ép pydantic cả repo, không dựng lớp mới; lớp validate phải tự chạy
   (dataclass gọi `validate()` trong `__post_init__`). Module chia đôi → hỏi user.
1. Route/task **mới** → làm đủ A–G (input, phân quyền theo tài nguyên, ghi DB, gọi ra ngoài,
   output, Celery); họ Blueprint theo mẫu !8021.
2. Route **cũ** → chỉ đường code MR chạm tới, chỉ mục mức Bắt buộc / Dòng mình sửa. Mục "MR siết
   riêng" (max_length, forbid, enum, trần page_size, output model, shape lỗi) **không** làm kèm fix:
   ghi vào "Chưa siết" của MR, làm MR riêng theo §5 của file đó (đối chiếu consumer → shadow → bật).
3. **Ngân sách:** phần validate không lớn hơn phần fix, không chạm thêm file ngoài file fix (trừ
   `schemas.py` + test), không sửa hàm dùng chung. Vượt → dừng, hỏi user tách MR.
4. Route cũ đổi input: test **replay 5–20 `request_body` thật** từ SigNoz (cả OSP + VMW) phải pass.

Mục đích là áp dần qua từng MR bình thường mà không làm vỡ client đang chạy — siết nhầm một route
có Terraform/FKE gọi là lỗi của mình dù code cũ của họ gửi thừa field.

Khi viết code:

- **Bám đúng scope.** Không sửa bug không liên quan, không đổi behavior kèm theo. Thấy vấn đề ngoài
  scope thì ghi lại và sinh BDR ở bước 8, đừng sửa lẫn vào MR này.
- **Comment tối đa 1 dòng**, chỉ cho chỗ thực sự khó, nội dung là **WHY** chứ không mô tả lại code.
  Cần 2 dòng nghĩa là chưa chắt — viết lại hoặc bỏ. Docstring cũng 1 dòng.
- Bối cảnh, số liệu, lịch sử bug thuộc về **commit message / MR description**, không phải trong code.

## 6. Lint + test trước khi push

```bash
# BE — portal-api
black --version          # phải là 22.3.0
flake8 --version         # phải là 3.9.2 (Python 3.9)
source .venv/bin/activate
PYTHONPATH=../portal-api-core:../fptcloud-api pytest

# FE — portal-ui
NODE_ENV=test npx jest   # THIẾU NODE_ENV=test sẽ fail giả hàng loạt
```

Sai version black là fail lint CI dù code đúng. Luôn chạy test khi vừa resolve conflict.

Xuất junit cho bước 11: `pytest <test của change> --junitxml=junit.xml`. Coverage dòng đổi:
`pytest --cov=<pkg> --cov-report=xml && diff-cover coverage.xml --compare-branch=origin/master --fail-under=<ngưỡng>`.

**Gate E — đúng branch trước mọi commit/revert/cherry-pick:**
```bash
git branch --show-current
```
Đã từng commit nhầm branch. Với `merge --squash` cẩn thận bị kéo commit lạ từ master vào staging.

## 7. Ticket → MR + description

**Gate H — ticket trước MR.** Gọi `/mr-ticket` trước khi tạo MR (hoặc ngay khi MR vừa tạo):

1. `mrt.py find` tìm key trong MR/branch/commit, MR port sang nhánh khác, ticket servicedesk nguồn,
   ticket trùng nội dung.
2. **Hỏi user** dùng lại ticket nào / tạo Bug mới / không cần. Không tự chọn.
3. Tạo mới thì soạn theo mẫu (Triệu chứng / Vị trí code / Nguyên nhân / Tác động / Cách sửa) từ chứng
   cứ bước 1–4, đưa bản nháp duyệt rồi mới `create --apply --testplan testplan.yaml`.
4. `link <KEY> --mr ...` gắn ticket ↔ **mọi** MR port (dry-run → duyệt → `--apply`). Port thêm nhánh
   sau thì chạy lại `link`.

Rồi gọi `/mr-description` (đã có key Jira để dẫn). Cấu trúc chuẩn:
vì sao (N bug/gap gốc) → sơ đồ data-flow → thay đổi theo mảng → API/luồng bị ảnh hưởng →
**dual-platform OSP vs VMW** (bắt buộc nếu đụng infra/boundary) → bảng test case (mới / xoá kèm lý do /
phủ theo rủi ro) → lưu ý review. Bảng test lấy từ `conditions` trong `testplan.yaml`, đừng viết lại
từ trí nhớ.

Số liệu test thì đếm bằng script so set `def test_\w+` giữa `origin/master:<path>` và `<branch>:<path>`,
đừng đếm tay.

## 8. Tài liệu (tuỳ việc, không phải lúc nào cũng cần)

| Tình huống | Skill |
|---|---|
| Cần trang review cho người ngoài đọc hiểu | `/mr-review-doc` → $WIKI_URL |
| Phát hiện bug/missing case **ngoài scope** | `/issue-discovery-report` → BDR `.docx` |
| Việc xuất phát từ ticket ISD | `/isd-kb` → viết KB, gắn link, đẩy ticket Resolve → KB Update → W/A for KB → W/A FOR CLOSE |

Confluence `$WIKI_URL`: MCP write đang hỏng → dùng `PUT` REST, convert markdown sang storage format,
escape placeholder dạng `<...>`, validate XHTML trước khi đẩy. Diagram thì embed PNG qua REST, đừng
dùng mermaid macro hay upload attachment qua MCP (hay fail render).

## 9. Sau deploy — verify đủ mọi nơi

Một fix chỉ có hiệu lực ở process đã deploy. Cùng một hàm thường chạy ở nhiều deployable.

- Xác định code vừa sửa chạy **in-process** (API pod) hay **enqueue task** chạy ở **worker nào**.
  Endpoint khác nhau có thể đi process khác nhau cho cùng một logic.
- Celery task chạy ở service worker riêng (Consumer spans), **không** ở service API — tìm span ở
  đúng service, đừng tìm ở API rồi kết luận "không có log".
- Triệu chứng deploy thiếu: đường này đã fix, đường kia vẫn lỗi (sync in-process ra đúng, sync async ở
  worker chưa deploy vẫn ra sai) → dễ tưởng nhầm còn bug code. Cảnh giác rolling-deploy, pod cũ/mới lẫn lộn.

## 10. Test staging — `/stg-e2e`

Chỉ chạy khi bước 9 đã xác nhận staging chạy đúng commit có fix (ghi vào `E2E_COMMIT`).
Viết test pytest từ các case `staging` trong `testplan.yaml`, mỗi hàm = 1 case × 1 platform, rồi
chạy ra `result.json` + ảnh. Gate quan trọng nhất của domain cloud: chặn host prod, chạy đủ OSP lẫn
VMW, assert cả trạng thái qua GET chứ không chỉ HTTP, chờ async tới trạng thái cuối, dọn dữ liệu có
verify (chưa sạch thì lượt chạy bị đánh dirty). Chi tiết trong skill.

## 11. Push test case + test cycle — `/zephyr-push`

```bash
zpush.py plan  testplan.yaml --junit junit.xml --result out/result.json   # đưa bảng cho user duyệt
zpush.py apply testplan.yaml --junit junit.xml --result out/result.json
```

- Case khớp theo label `tc:<change>.<id>` → sửa code rồi push lại chỉ UPDATE phần đổi, không tạo mới.
- Mỗi lượt test staging (run_id = thời điểm + commit) là một cycle `[Dev verify] Round n`; push lại
  cùng lượt thì REUSE, chỉ bù result/ảnh thiếu.
- Case không còn trong testplan → ORPHAN, hỏi user, không tự xoá.
- Luôn ghi "Dev tự verify, chưa qua QC". Không bao giờ ghi là QC đã test.

---

## Checklist rút gọn

```
[ ] Time window phủ đúng trace, chưa kết luận "không có log" quá sớm
[ ] Có data/trace thật rồi mới gọi là root cause
[ ] Đúng branch (staging-compute = DEV!) + đúng version controller v1/v2
[ ] Trace trọn call-chain, kể cả method gọi ngầm bên trong
[ ] Gate A: đọc cả nhánh OSP lẫn VMW
[ ] Gate B: grep hết consumer FE + BE nếu đổi giá trị dữ liệu
[ ] Gate C: grep hết reader nếu đổi timing/nullability
[ ] Gate D: copy đúng format canonical nếu ghi vào cột đã có writer khác
[ ] Test matrix đủ điều kiện (diff + bug + checklist cloud), đối chiếu test có sẵn trước khi viết
[ ] Red đúng lý do → green; bỏ fix chạy lại thì test reject đỏ (có log)
[ ] Gate F: assert kết quả quan sát được, mock boundary đúng shape từng platform
[ ] Gate G: diff-cover đạt ngưỡng, `zpush.py validate` không còn FAIL
[ ] Gate V: theo kiểu đa số của module, lớp validate tự chạy; route mới đủ A–G; route cũ chỉ BB/DS trên đường code chạm tới, SR ghi "Chưa siết"; replay payload thật pass
[ ] Bám scope, comment tối đa 1 dòng
[ ] black 22.3.0 + flake8 3.9.2 + pytest (FE: NODE_ENV=test)
[ ] git branch --show-current trước khi commit
[ ] /mr-ticket: đã tìm ticket, user chọn dùng lại/tạo mới, link đủ mọi MR port
[ ] MR description đủ mục, có bảng test
[ ] Sau deploy: mọi pod/worker chạy code đó đã lên bản mới
[ ] /stg-e2e: đúng commit, cả OSP + VMW, dọn sạch (không dirty), ảnh + trace đủ
[ ] /zephyr-push: `plan` cho user duyệt rồi mới `apply`; ghi "Dev verify"
```

## Bẫy đã gặp thật

| Bẫy | Hậu quả |
|---|---|
| Sửa sync ở task-level, bỏ qua sync gọi ngầm trong controller | Fix không có tác dụng, đo lại vẫn chậm |
| Relabel giá trị type chỉ nhìn phía ghi | FE mất nút thao tác, lệch bộ lọc |
| Pre-insert row sớm với cột NULL | Consumer cũ crash `None.attr`, ghi chuỗi `"None"`, ValidationError |
| Ghi id hạ tầng lệch format so với writer sẵn có | Hỏng im lặng, phải mở thêm nhiều MR sửa lại |
| Chỉ test một platform | Sai arity/param → incident |
| Nhầm `staging-compute` là staging | Phân tích sai môi trường, phải redirect |
| Chỉ deploy API pod, quên celery worker | Hành vi không nhất quán giữa hai đường |
| Viết test theo trí nhớ, không có matrix | Thiếu case (vd profile đã xoá, Terraform), QC trả lại |
| Test mock luôn hàm đang test | Xanh cả khi bỏ fix → không chứng minh gì |
| Test UI bấm Update khi form Edit chưa nạp đủ rule cũ | Một lần Update xoá sạch rule của SG |
| Tạo test case/cycle bằng script dùng một lần | Chạy lại sinh case trùng; mỗi lần sửa code phải dọn tay |
| Siết validate (forbid, max_length, đổi shape lỗi) kèm luôn trong MR fix | Client đang gửi thừa field / chuỗi dài bị 400; FE đọc shape lỗi cũ vỡ; rollback kéo theo cả fix |
