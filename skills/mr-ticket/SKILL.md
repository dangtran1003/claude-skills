---
name: mr-ticket
description: >
  Trước khi tạo/merge MR: tìm xem thay đổi đã có ticket Jira chưa (key trong MR/branch/commit, ticket
  servicedesk nguồn, ticket trùng nội dung), hỏi user dùng lại hay tạo mới, soạn Bug theo mẫu chuẩn
  (Triệu chứng / Vị trí code / Nguyên nhân / Tác động / Cách sửa), tạo sau khi user duyệt, rồi gắn link
  hai chiều ticket ↔ mọi MR port (master/staging/dev). Không tạo trùng. Dùng khi user nói "tạo MR",
  "MR này có ticket chưa", "tạo ticket cho fix này", "gắn ticket vào MR",
  "ticket jira cho MR". Trigger - /mr-ticket.
  SKIP khi chỉ đọc/comment ticket có sẵn (dùng MCP Jira) hoặc ticket SRM change go-live.
---

# mr-ticket — mỗi fix có đúng một ticket, gắn đủ mọi MR

```
 MR / branch / commit / testplan
          │
          ▼
   mrt.py find ──► ĐÃ CÓ ──────────────► link (dry-run → user duyệt → --apply)
          │        HỎI USER ─┐
          │        ĐỀ XUẤT ──┼──► AskUserQuestion: dùng ticket X / tạo Bug mới / không cần
          │        TUỲ CHỌN ─┘                     │
          ▼                                         ▼ tạo mới
   (không làm gì)                ticket.yaml theo mẫu → mrt.py create (lint + chống trùng, dry-run)
                                 → user duyệt bản nháp → create --apply --testplan → link --apply
```

Script `scripts/mrt.py` (stdlib + PyYAML). Credential ở `.env` cạnh SKILL.md, xem `.env.example`.

## Khi nào chạy

- **Ngay trước khi tạo MR** (bước 7 của `/bss-flow`), để `/mr-description` có sẵn key Jira.
- Khi MR đã có nhưng chưa thấy ticket, hoặc user hỏi "MR này có ticket chưa".
- Trước `/zephyr-push`: testplan cần `change.bug`.

## 1. Tìm

```bash
M=~/.claude/skills/mr-ticket/scripts/mrt.py
python3 $M find --mr 'group/project!123' --keywords "port profile|security group rule" [--testplan testplan.yaml]
python3 $M find --target master --keywords "..."      # chưa có MR: đọc branch + commit từ merge-base
```

Script gom key từ: tiêu đề/description/nhánh của MR **và các MR port cùng fix** (cùng tác giả, cùng
tiêu đề, nhánh nguồn chỉ khác hậu tố `-stg`/`-stg-compute`), commit message, `change.bug` trong
testplan. Key thuộc `TICKET_ALT_PROJECTS` (vd ISD) tra ở Jira thứ hai (servicedesk). Sau đó tìm thêm
theo nội dung (`text ~`) trong `TICKET_SEARCH_PROJECTS` và label `change-<key>`.

`--keywords`: 1–3 cụm ngắn, đặc trưng (tên tài nguyên + triệu chứng), phân cách `|`. Tiêu đề MR
nguyên câu thường quá hẹp.

Kết luận của script:

| Kết luận | Nghĩa | Làm tiếp |
|---|---|---|
| ĐÃ CÓ | key trong project chính đã nằm trong MR/branch/commit | `link` cho MR còn thiếu |
| HỎI USER | có ticket trùng nội dung | đọc kỹ từng ứng viên, hỏi user |
| ĐỀ XUẤT TẠO MỚI | MR vào nhánh bắt buộc (`TICKET_REQUIRED_BRANCHES`) mà chưa có | hỏi user, gợi ý tạo |
| TUỲ CHỌN | MR chỉ vào nhánh dev | nhắc một dòng, không ép |

Ticket servicedesk (ISD) tìm thấy chỉ là **nguồn** (khách báo); vẫn cần ticket trong project dev
nếu quy trình đòi, và đưa key ISD vào description ticket mới. "Ticket đang mở của bạn" in ra để tham
khảo (Epic/Task cha), **không** tính là trùng.

## 2. Hỏi user — luôn hỏi, không tự chọn

Đọc summary các ứng viên, tự đánh giá cái nào thật sự cùng vấn đề, rồi hỏi bằng AskUserQuestion:

- `Dùng <KEY>: <summary ngắn>` — tối đa 2 ứng viên khớp nhất (đánh "(Recommended)" nếu chắc)
- `Tạo Bug mới` — đánh Recommended khi kết luận ĐỀ XUẤT TẠO MỚI
- `Không cần ticket` — vd MR chỉ là chore/doc

Câu hỏi phải tự đứng được: nêu MR nào, nhánh nào, đã tìm thấy gì.

## 3. Tạo mới

Viết `ticket.yaml` theo `references/ticket-template.md`, lấy nội dung từ chứng cứ đã thu ở các bước
điều tra (trace, Sentry, số liệu, path:line đã xác minh). Rồi:

```bash
python3 $M create ticket.yaml                              # lint + chống trùng + in bản nháp
python3 $M create ticket.yaml --apply --testplan testplan.yaml   # sau khi user duyệt bản nháp
```

- **Đưa nguyên bản nháp (summary + description) cho user duyệt trước `--apply`.** Ticket là thứ
  lead/QC/ops đọc.
- Lint chặn: thiếu mục bắt buộc (`TICKET_REQUIRED_SECTIONS`), `{tên}` trần (Jira hiểu là macro),
  summary sai mẫu (`TICKET_SUMMARY_REGEX`). Cảnh báo `_` ngoài `{{ }}` (bị in nghiêng).
- Chống trùng trước khi tạo: label `change-<change_key>` và summary y hệt trong 30 ngày. Không kiểm
  được (JQL lỗi) thì **dừng**, không tạo mù.
- Không gắn label của bot (vd `ops-bot`): ticket do dev tạo.
- `--testplan` ghi key vào `change.bug` để `/zephyr-push` link test case.

## 4. Gắn link ticket ↔ MR

```bash
python3 $M link BSS-123 --mr 'group/project!123'            # dry-run: liệt kê MR + MR port, thiếu gì
python3 $M link BSS-123 --mr 'group/project!123' --apply --testplan testplan.yaml
```

Với mỗi MR (kể cả MR port tự tìm thấy): thêm remote link trên ticket (khoá = URL MR, không trùng)
và chèn dòng `Jira: [BSS-123](...)` lên đầu description MR nếu chưa có key. Sửa description MR là
thứ reviewer nhìn thấy → hỏi user trước `--apply`. `--no-siblings` nếu chỉ muốn đúng MR đã nêu.

## Quy tắc

- Một fix = một ticket, dù có 3 MR port. Port thêm nhánh sau thì chạy lại `link`.
- Không tự chuyển trạng thái ticket, không tự assign người khác.
- Không tạo ticket cho thay đổi chỉ vào nhánh dev, trừ khi user muốn.
- Ticket SRM (change go-live) là quy trình khác, không thuộc skill này.
- Key trong MR mà Jira không tra được → báo rõ (sai key / không có quyền / Jira khác), đừng coi là
  "chưa có ticket".

## Bẫy đã gặp

- Jira Server: JQL qua REST với Bearer token có thể báo "project does not exist" → dùng Basic
  (`JIRA_USERNAME` + `JIRA_API_TOKEN`). Servicedesk dùng personal token (Bearer) → `JIRA_ALT_*`.
- `summary ~ "[Prefix][svc] ..."` lỗi 400 vì ký tự Lucene → script đã lọc ký tự đặc biệt.
- Kết quả `text ~` là khớp mờ: luôn đọc summary trước khi coi là trùng.
