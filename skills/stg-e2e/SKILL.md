---
name: stg-e2e
description: >
  Dựng và chạy test E2E (API + UI) trên môi trường staging cloud từ testplan.yaml, mỗi step ghi lại
  request/response thật, trace id, ảnh UI, rồi sinh result.json + evidence/ để /zephyr-push đẩy lên
  test cycle. Có sẵn các gate riêng cho domain cloud: chặn host prod, tài nguyên async phải chờ trạng
  thái cuối, dọn dữ liệu bắt buộc có verify, chạy đủ OSP lẫn VMW. Dùng khi user nói "test trên
  staging", "verify staging sau khi merge", "chạy test case staging", "chụp bằng chứng test",
  "test lại sau khi sửa". Trigger - /stg-e2e.
  SKIP khi chỉ chạy unit test local (dùng pytest thẳng) hoặc test trên prod.
---

# stg-e2e — chạy test staging có bằng chứng

```
testplan.yaml ─► viết test pytest (1 hàm = 1 case × 1 platform)
                    │  fixture: e2e · api · cleanup · (page của pytest-playwright)
                    ▼
               pytest --e2e-out out ─► out/result.json + out/evidence/*.png
                    ▼
               render_evidence.py out ─► ảnh API (request/response/trace thật)
                    ▼
               /zephyr-push plan → user duyệt → apply
```

## Chọn công cụ

- **Runner: pytest + plugin `scripts/e2e.py` của skill này.** Test là code nên chạy lại được y hệt
  sau mỗi lần sửa code, có fixture dọn dữ liệu chạy cả khi fail, và mỗi step ghi lại HTTP thật.
  Agent bấm tay qua MCP browser thì không lặp lại được và không ra được bằng chứng ổn định.
- **UI: Playwright Python** (`pip install pytest-playwright`, fixture `page`), chụp bằng `e2e.shot`.
- **Dò selector UI lúc viết test:** cài skill chính chủ của Microsoft
  `npx skills add microsoft/playwright-cli` (hoặc `/plugin marketplace add microsoft/playwright-cli`).
  Dùng để khám phá trang, rồi chép selector vào test pytest. Không dùng nó làm runner.

## Cài một lần

```bash
mkdir -p ~/.config/claude-skills/stg-e2e && cp "${CLAUDE_SKILL_DIR}/.env.example" ~/.config/claude-skills/stg-e2e/.env   # điền giá trị
pip install pytest pytest-playwright pyyaml && playwright install chromium
```

Thư mục làm việc cho mỗi thay đổi (giữ lâu dài, không để trong repo sản phẩm):

```
~/e2e/<change.key>/
  testplan.yaml          # nguồn chung với /zephyr-push
  conftest.py            # pytest_plugins = ["e2e"] + fixture dữ liệu (VPC/SG test)
  test_<change_key>.py
  out/                   # mỗi lượt chạy ghi đè; zephyr-push đọc ở đây
```

Chạy:

```bash
set -a; . ~/.config/claude-skills/stg-e2e/.env 2>/dev/null || . "${CLAUDE_SKILL_DIR}/.env"; set +a
export E2E_COMMIT=<commit đang chạy trên staging>     # bắt buộc, xem Gate 1
PYTHONPATH=${CLAUDE_SKILL_DIR}/scripts pytest -q --e2e-out out
python3 ${CLAUDE_SKILL_DIR}/scripts/render_evidence.py out
```

## Viết test

```python
import pytest

@pytest.mark.parametrize("plat", ["osp", "vmw"])
def test_pp_unknown_create(e2e, api, cleanup, sg_of, plat):
    vpc, sg = sg_of(plat)
    e2e.case("pp-unknown-create", plat)                # id trong testplan; platform → "<id>@<plat>"
    before = api.get(f"/v1/vmware/vpc/{vpc}/security-group/{sg}", record=False).body["item"]["rules"]

    with e2e.step(0, "create_rules với port profile không tồn tại"):   # index = vị trí trong steps
        r = api.post(f"/v1/vmware/vpc/{vpc}/security-group/{sg}/update", {...})
        assert r.status == 400, r
        assert r.message == "Port profile not exist. Please check again!", r
        after = api.get(f"/v1/vmware/vpc/{vpc}/security-group/{sg}").body["item"]["rules"]
        assert len(after) == len(before), "số rule thay đổi"
```

Case có tạo dữ liệu thì đăng ký dọn **ngay sau khi tạo**, kèm hàm verify:

```python
    with e2e.step(0, "tạo rule hợp lệ"):
        r = api.post(...)
        assert r.status == 200, r
        cleanup.add("xoá rule e2e", lambda: delete_rules(api, vpc, sg, DESC),
                    verify=lambda: not mine(api, vpc, sg, DESC))
        e2e.wait_until(lambda: all_realized(api, vpc, sg, DESC), timeout=180, what="rule REALIZED")
```

UI: viết thành **case riêng** `[UI] …` (xem Gate 10 và `references/console-ui.md`):

```python
    with e2e.step(0, "Trang SG › Actions › Edit: thêm rule HTTPS"):
        e2e.fe_capture(page, ["/security-group/"], cap)   # ghi request FE + X-TRACE-ID vào step
        ...; e2e.shot(page, "0_form", full_page=False)
        cap.clear(); page.get_by_role("button", name="Update").click()
        e2e.pw_wait(page, lambda: cap, 120, what="FE gửi update")  # không dùng wait_until/sleep ở đây
        e2e.shot(page, "0_after")
```

Trạng thái: `AssertionError` trong step → **Fail**; exception khác (502, timeout mạng, fixture hỏng) →
**Blocked**; cleanup lỗi hoặc verify không qua → step `post` Fail và cả lượt bị đánh **dirty**
(zephyr-push từ chối push tới khi dọn xong).

## Gate cho domain cloud

1. **Đúng bản đang chạy.** Trước khi chạy, xác nhận staging đã deploy commit chứa fix ở **mọi**
   deployable chạy code đó (API pod và worker theo queue). Ghi commit vào `E2E_COMMIT`; nó vào
   run_id và description cycle. Chạy trên bản cũ thì Pass/Fail đều vô nghĩa.
2. **Không bao giờ prod.** `E2E_ALLOWED_HOSTS` chỉ chứa host staging; plugin dừng ngay nếu
   `E2E_API_BASE` lệch. Chỉ dùng VPC/tài khoản test của mình, không dò tài nguyên khách.
3. **Mọi platform bị ảnh hưởng.** `parametrize("plat", ...)` theo `change.platforms`. Code rẽ nhánh
   OSP/VMW nên endpoint, id (`.hex` vs urn), trạng thái trung gian khác nhau; sai một bên là incident.
4. **Assert 3 lớp, không chỉ HTTP.** (a) HTTP + `error_code`/message, (b) trạng thái qua GET
   (số rule, status, không có row PENDING/CREATING mồ côi), (c) khi cần, trạng thái thật trên hạ tầng.
   HTTP 200 mà DB/hạ tầng không đổi là bug kinh điển của luồng async.
5. **Async thì chờ trạng thái cuối, không sleep.** `e2e.wait_until(..., timeout, what=...)` tới
   ACTIVE/REALIZED/ERROR. Hết timeout là Fail có mô tả, không phải "chắc chưa kịp".
6. **Dọn bắt buộc, có verify.** `cleanup.add(desc, fn, verify)` ngay sau khi tạo. Tên/description
   tài nguyên test có tiền tố riêng (vd `<user>-e2e-<ngày>`) để dọn tay được khi script chết.
7. **UI: khẳng định tiền điều kiện trước thao tác phá.** Ví dụ form Edit phải nạp đủ rule cũ (so số
   dòng với API) trước khi bấm Update, nếu không một lần Update có thể xoá hết rule. Chọn ngữ cảnh
   (VPC/project đang chọn) qua UI như người dùng, đừng tin URL. Không lưu lại storage_state sau khi
   chạy (form có thể đã lưu nháp vào localStorage).
8. **Chạy lại được.** Test không phụ thuộc thứ tự, không phụ thuộc dữ liệu lượt trước; lượt nào
   cũng tự tạo, tự dọn.
9. **Bằng chứng thật.** Ảnh API do `render_evidence.py` dựng từ request/response thật script nhận
   được và ghi rõ điều đó trên ảnh; trace id lấy từ header `X-TRACE-ID`. Token/password/secret trong
   body bị che `***`. Không chế ảnh, không sửa số liệu.
10. **Mỗi kịch bản 2 case: API và `[UI]`.** Case API chứng minh hợp đồng API + trace; case `[UI]` bấm
    thật trên console như người dùng (form trước khi bấm, sau khi bấm, màn kết quả), kèm request FE
    thật gửi đi. Console không đi qua code đã sửa thì case UI tạo qua API rồi kiểm kết quả trên
    console (danh sách, Activity log). Chỉ có ảnh dựng từ API là chưa đủ bằng chứng.

## result.json (đầu ra)

```json
{"run_id": "20261204T1440Z-3ba271a", "env": "Staging", "commit": "3ba271adb1", "dirty": false,
 "results": [{"case": "pp-unknown-create@vmw", "status": "Pass", "comment": "",
   "steps": [{"index": 0, "status": "Pass", "comment": "POST 400 trace 646df06b…",
              "http": [{"method": "POST", "path": "...", "request": {}, "status": 400, "response": {}, "trace_id": "...", "ms": 401}],
              "evidence": ["evidence/pp-unknown-create_vmw_s0_api.png"]},
             {"index": "post", "status": "Pass", "comment": "đạt đã dọn: ..."}]}],
 "attachments": ["result.json"]}
```

`index` khớp vị trí step trong testplan (0-based); `"post"` map vào step dọn dữ liệu cuối cùng.

## Bẫy đã gặp

- Chromium của Playwright không khớp version → `render_evidence.py` tự lấy bản đã cài mới nhất trong
  `~/.cache/ms-playwright`; muốn chỉ định thì đặt `E2E_CHROMIUM`.
- Chờ FE bằng `time.sleep`/`wait_until` thì `page.on("response")` không bắn → dùng `e2e.pw_wait`.
- Chạy cả bộ mất 30+ phút → sửa xong chỉ chạy lại case hỏng (`-k`) ra thư mục out khác rồi gộp
  `results` theo case trước khi đẩy; giữ `run_id` của lượt chính để zephyr-push REUSE cycle.
- Vừa POWERED_ON chưa chắc đã có row disk ROOT (sync trễ) → `wait_until` row ROOT trước khi dùng.
- Xoá VM ngay khi vCD còn reconfigure (vừa thêm disk) → "Can't power off", VM kẹt DELETING; chờ
  task trước xong rồi mới xoá, kiểm dọn bằng GET riêng.
- Lỗi sẵn có trên môi trường (không phải của fix) chặn một bước → ghi **Blocked** kèm trace + nguyên
  nhân, không ghi Fail; vẫn chạy platform còn lại để tách bạch.
- Header trace của gateway có thể khác tên; plugin đọc `X-TRACE-ID`, rồi `traceparent`.
- Script nền chết im lặng giữa chừng → luôn kiểm lại bằng GET riêng rằng dữ liệu test đã sạch.
