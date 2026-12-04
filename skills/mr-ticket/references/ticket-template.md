# Mẫu ticket Bug (ticket.yaml)

Ticket đọc được không cần mở code: người đọc là lead, QC, ops. Mỗi câu phải đúng theo chứng cứ; chỗ
nào là suy luận thì nói là suy luận.

```yaml
project: BSS
type: Bug
change_key: sg-port-profile          # trùng change.key của testplan → label change-sg-port-profile
summary: "[Unify Portal][iaas-vmware] <người dùng thấy gì> → <hậu quả>"
assignee: ""                         # trống = BUG_ASSIGNEE trong .env
labels: []
description: |
  h3. Triệu chứng
  <Môi trường, thời điểm UTC, endpoint/task, mã lỗi người dùng thấy.>
  <Trace id / Sentry issue / số lần / số user — số liệu thật, ghi nguồn.>
  <Ticket khách nếu có: ISD-xxxxx.>

  h3. Vị trí code (<repo>)
  * {{path/to/file.py:123}} {{func()}}: <làm gì sai>.
  * <đã xác minh trên nhánh/commit nào>

  h3. Nguyên nhân
  <Một đoạn. Ghi rõ "đã xác minh bằng ..." hoặc "suy luận, chưa đối chiếu DB".>

  h3. Tác động
  <Ai bị, bao nhiêu, dữ liệu gì sai, có tự hết không. Platform nào (OSP/VMW).>

  h3. Cách sửa
  <Hướng sửa 1–3 gạch. MR: !A (master), !B (staging), !C (dev) — điền sau khi tạo MR.>
  <Test: link test cycle sau khi /zephyr-push.>
```

## Quy tắc wiki markup (Jira Server)

| Muốn | Viết | Đừng viết |
|---|---|---|
| tên hàm, path, field, id | `{{vpc_id}}` | `vpc_id` trần (dấu `_` thành in nghiêng), `{vpc_id}` (thành macro) |
| placeholder trong URL | `<vpc_id>` hoặc `{{<vpc_id>}}` | `{vpc_id}` |
| tiêu đề mục | `h3. Triệu chứng` | `### Triệu chứng` |
| danh sách | `* a` / `# 1` | `- a` |
| khối code/log | `{code}...{code}` hoặc `{noformat}...{noformat}` | ba dấu backtick |
| link | `[text|https://...]` | `[text](https://...)` |

## Summary

`[<Sản phẩm>][<service>] <triệu chứng người dùng thấy> → <hậu quả kỹ thuật>`, ví dụ:

- `[Unify Portal][iaas-vmware] Thêm/sửa rule SG nhận port profile không tồn tại → rule PENDING mồ côi, worker nổ None.destination_ports`
- `[Unify Portal][iaas-vmware] Input sai / vpc_id không tồn tại trả 500 thay vì 400/404`

Không dùng tên MR (`fix(sg): ...`) làm summary: summary mô tả **vấn đề**, MR mô tả **cách sửa**.
