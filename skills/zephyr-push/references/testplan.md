# testplan.yaml — schema

Một file cho một thay đổi (một bug / một feature, có thể nhiều MR). Là nguồn duy nhất cho: unit test
phủ gì, staging chạy gì, Zephyr có case nào. Lưu cạnh test staging (vd `~/e2e/<change.key>/`).

## change

| Trường | Bắt buộc | Ý nghĩa |
|---|---|---|
| `key` | ✓ | slug cố định, vào label `change:<key>` và `tc:<key>.<id>` — không đổi sau lần push đầu |
| `project` | ✓ | project Jira (vd `BSS`) |
| `title` | ✓ | tên ngắn, thành tên cycle `[Dev verify] Round n: <title>` |
| `bug` | | key Bug để link — lấy từ `/mr-ticket` (find/create ghi vào đây) |
| `mrs` | | danh sách MR, ghi vào description cycle |
| `platforms` | | platform mà change ảnh hưởng, vd `[osp, vmw]` — rubric bắt case phủ đủ |
| `folder_case` | ✓ | folder test case, theo folder QC đang dùng cho tính năng đó |
| `folder_run` | ✓ | folder test cycle |

## conditions — test matrix

Mỗi phần tử là **một điều kiện cần chứng minh**, không phải một test. Rút từ diff (mỗi nhánh mới/đổi)
và checklist trong `/bss-flow` (references/test-design.md).

```yaml
conditions:
  - {id: C1, technique: EP, desc: "create_rules, port = UUID không có trong DB → 400"}
  - {id: C4, technique: state-transition, desc: "port profile đã xoá (is_deleted) → 400"}
  - {id: C8, technique: regression, desc: "Terraform tạo/xoá rule không bị ảnh hưởng"}
```

`technique`: `EP`, `BVA`, `decision-table`, `state-transition`, `error-guessing`, `use-case`, `regression`.

## cases

| Trường | Bắt buộc | Ý nghĩa |
|---|---|---|
| `id` | ✓ | slug, khoá chống trùng |
| `name` | ✓ | `<Tính năng> \| <Khu vực> \| <Hành vi>`; có thể chứa `{platform}` |
| `covers` | ✓ | danh sách id điều kiện |
| `objective` | ✓ | case chứng minh điều gì, vì sao quan trọng |
| `precondition` | ✓ | list, mỗi dòng một điều kiện chạy được (môi trường, tài nguyên, cách lấy id) |
| `steps` | ✓ | list `{action, expected, data?}`; `steps_osp` / `steps_vmw` ghi đè theo platform |
| `technique` | | như trên |
| `type` | | `positive` / `negative` / `security` / `regression` / `boundary` → label `type:*` |
| `test_type` | | trường Zephyr `Test Type` (API, Positive, Negative, Security, Regression, E2E…) |
| `priority` | | High / Medium / Low |
| `platform` | | list; mặc định mỗi platform một case Zephyr (`<id>@osp`, `<id>@vmw`) |
| `platform_mode` | | `combined` → một case phủ mọi platform (step ghi `[OSP]`, `[VMW]`) |
| `platform_skip_reason` | | bắt buộc nếu `platform` thiếu so với `change.platforms` |
| `creates` | | `true` nếu case tạo dữ liệu → bắt buộc `postcondition` |
| `postcondition` / `postcondition_expected` | | thành step cuối "Dọn dữ liệu test" |
| `staging` | | `false` nếu không chạy staging (case unit, hoặc chỉ review) |
| `kind` | | `unit` → trạng thái lấy từ junit |
| `unit` | | nodeid pytest (đường dẫn tính từ gốc repo) |
| `evidence` | | file đính kèm cho case unit (log red/green đã render PNG) |
| `key` / `keys` | | ghim case Zephyr có sẵn: `key: BSS-T1` hoặc `keys: {osp: BSS-T1, vmw: BSS-T2}` |
| `labels`, `links`, `folder` | | thêm label / issue link / ghi đè folder |

## Ví dụ đủ

```yaml
change:
  key: sg-port-profile
  project: BSS
  title: "SG rule: chặn port profile không hợp lệ khi tạo/sửa rule"
  bug: BSS-12345
  mrs: ["!101", "!102", "!103"]
  platforms: [osp, vmw]
  folder_case: /Compute/Network/Security Groups
  folder_run: /Compute/Sec group

conditions:
  - {id: C1, technique: EP, desc: "create_rules, port = UUID không có trong DB → 400"}
  - {id: C2, technique: EP, desc: "create_rules, port không phải UUID → 400, không 500"}
  - {id: C3, technique: EP, desc: "port profile thuộc VPC khác → 400"}
  - {id: C4, technique: state-transition, desc: "port profile đã xoá → 400"}
  - {id: C6, technique: EP, desc: "profile hợp lệ cùng VPC → tạo/sửa được"}

cases:
  - id: pp-unknown-create
    name: "Security Group | Rule | Tạo rule với port profile không tồn tại bị từ chối (400)"
    covers: [C1]
    technique: EP
    type: negative
    test_type: API
    priority: High
    platform: [osp, vmw]
    objective: "Chặn port profile id không tồn tại; trước fix API trả 200 và ghi rule PENDING mồ côi."
    precondition:
      - "Staging đã deploy commit có fix (kiểm image tag API + worker)."
      - "VPC test + SG test của platform; lấy số rule hiện tại N qua GET SG."
    steps:
      - action: "POST /vpc/{{vpc}}/security-group/{{sg}}/update, create_rules port = UUID ngẫu nhiên"
        expected: "HTTP 400, message \"Port profile not exist. Please check again!\"; GET SG vẫn N rule, không rule PENDING mới"

  - id: pp-valid-and-customize
    name: "Security Group | Rule | Port profile hợp lệ cùng VPC và customize vẫn tạo được"
    covers: [C6]
    technique: regression
    type: positive
    test_type: Positive
    platform: [osp, vmw]
    creates: true
    objective: "Chống chặn nhầm request hợp lệ."
    precondition: ["Như trên; PROFILE_OWN = profile HTTPS của chính VPC."]
    steps:
      - action: "create_rules: port = PROFILE_OWN và port = customize 41399"
        expected: "HTTP 200; trong 60s cả 2 rule REALIZED"
    postcondition: "xoá 2 rule vừa tạo"
    postcondition_expected: "GET SG còn đúng N rule"

  - id: pp-unit
    name: "Security Group | Rule | Unit test validate port profile"
    covers: [C1, C2, C3, C4, C6]
    kind: unit
    staging: false
    technique: decision-table
    type: regression
    test_type: Regression
    objective: "Mọi nhánh của hàm validate có unit test; bỏ fix thì test reject đỏ."
    precondition: ["Commit có fix, venv đúng version CI."]
    unit:
      - svc/service/managers/firewall_manager/tests/test_validate_port_profile.py::test_unknown_profile_rejected
      - svc/service/managers/firewall_manager/tests/test_validate_port_profile.py::test_deleted_profile_rejected
    evidence: [evidence/unit_green.png, evidence/unit_red_without_fix.png]
    steps:
      - {action: "pytest các test trên", expected: "Tất cả PASSED"}
      - {action: "Trả file đã sửa về bản trước fix, chạy lại", expected: "Test reject FAILED, test happy path PASSED"}
```
