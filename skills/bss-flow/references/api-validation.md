# Validate vào/ra khi implement — RFC-0008 §13

Nguồn chuẩn: wiki RFC-0008 page 119516889, §13 (checklist A–G, cột code mới / code cũ).
File này là cách **làm** checklist đó trong code, và luật giữ cho mỗi MR không lan rộng.

## 0. Xác định kiểu đa số của module trước khi viết

**Theo kiểu đang chiếm đa số trong module, miễn có lớp validate thật** (RFC-0008 §13.2). Không ép cả
repo về pydantic; không dựng cách thứ hai cạnh kiểu đa số; phần lệch chuyển dần khi MR chạm tới.

- **Đơn vị = module**: `core/<module>`, `service/api/v1/<module>` + `service/managers/<module>`,
  `portal-api-svc-user`, `portal-celery`. Module mới → theo đa số của thư mục cha. Module chia đôi
  (~50/50) → **hỏi user** chọn kiểu, đừng tự chọn.
- Đếm nhanh trước khi viết (đường dẫn module là tham số):
  ```bash
  M=portal-api-svc-iaas-vmw/core/iam
  for p in '^\s*@validate\(' 'validate_body\(' '_args\s*=\s*\{|from webargs' '@dataclass' 'class \w+\(BaseModel\)' 'request\.(get_json|json)\b'; do
    printf "%-40s %s\n" "$p" "$(git grep -E -c "$p" origin/master -- "$M/**" ':!*test*' | awk -F: '{s+=$NF}END{print s+0}')"; done
  ```
- **Lớp validate phải thật**: chạy trước logic nghiệp vụ; input sai → 4xx kèm tên field, không 500;
  kiểm kiểu / độ dài / enum cho field cần (mục A).
- **Dataclass + `validate()`**: kiểm tra phải **tự chạy** — `validate()` gọi trong `__post_init__`,
  `__post_init__` của value object, factory aggregate (`Tag.create`), hoặc đúng một hàm dựng DTO từ
  request; không dựa handler nhớ gọi. Dataclass không ép kiểu → UUID/số ép rõ
  (`core/shared/kernel/parsing.py`).
- **Trace 14/12 — tagging/subscriptions đạt** (kiểm ở aggregate/VO, router map
  `ControllerFormError`/`DomainError` → 4xx). Lỗ còn lại, vá bằng MR siết riêng khi chạm tới:
  - tagging: `tag_policy.py:314` name không giới hạn độ dài (cột 255); bulk `resource_ids`
    (`resource_tag_controller.py:365/385`) không trần; `parse_uuid_list` bỏ UUID sai không báo;
    `get_batch_resource_tags.py:73` cắt im lặng ở 50.
  - subscriptions: move `resource_ids` không kiểm UUID (đã có trần).

Kiểu đa số hiện tại (tham khảo, đếm `origin/master` 14/12 — đếm lại nếu nghi):

| Kiểu | Đang đa số ở | Input | Lỗi | Output |
|---|---|---|---|---|
| Blueprint + pydantic | `service/api/*` dùng `Blueprint(` + `@validate` (api_internal, s3, lbv2, organization, tenants, annex, ddos, `admin_*`…) | mới: `validate_body`/`validate_query`; cũ: giữ `@validate`, sửa model | registry `service/error_models` (đọc README); validate 400/`400001` | model + `dump()`, `ResponseModel` |
| Resource + webargs | class kế thừa Resource của `portal-api-core`, khai `create_args`/`list_args`… (`svc-user`, `api/v1` gốc, kubernetes, fmon, storages, vm_actions) | `*_args`: `required=True`/`missing=`, `fields.UUID`, `validate.Length/OneOf/Regexp/Range`. **Không** `validate_body` (Resource tự parse; svc-user không có `error_models`) | parser webargs 400 sẵn; nghiệp vụ theo kiểu module | kiểu module |
| `core/` DDD | iam = dataclass + `validate()`; tagging/subscriptions = dataclass, kiểm ở aggregate/VO `__post_init__`; billing/data_suite = pydantic | DTO của module; ép kiểu lỏng `core/shared/kernel/parsing.py` | `DomainError` (`core/shared/errors`) + `error_http_status` | DTO/mapper module |
| Celery | `portal-celery*` | payload model chung producer + worker | task ERROR kèm field | — |

Phạm vi theo deployable (gitops 11/12): admin portal v1 = **cùng image** `svc-iaas`/`worker-iaas`
deploy riêng thành `api-svc-admin-portal` + `iaas-worker-admin-portal` (Kong `/api/v1/admin/vmware`);
route admin nằm rải trong blueprint `service/api/*` → sửa route admin thì verify cả pod
`api-svc-admin-portal`. Billing repo riêng `bss/portal-api-billing` và admin v2 (`bss-admin-v2-*`)
**ngoài phạm vi** (khác repo); `core/billing` trong repo này thuộc phạm vi.

Phân quyền (B1) như nhau ở mọi module; ở `core/` dùng `core_authorize` / `iam_validate` có sẵn
(`core/shared/infrastructure/decorators`), không viết decorator mới. Bảng ở mục 3 dưới đây ghi cách
làm theo kiểu Blueprint + pydantic; kiểu khác dịch sang công cụ tương ứng (vd A3 =
`validate.Length(max=)` ở webargs, một dòng trong `validate()` ở dataclass).

Mẫu code kiểu Blueprint + pydantic (MR !8021, nhánh `feat/dangth20-route-block`, chưa vào master 14/12):
- `service/utils/request_validation.py` — `validate_body`, `validate_query`, `dump`, lỗi 400 / `400001` / `details[]`
- `service/managers/route_block/schemas.py` — model input (`extra=forbid`) + output + envelope `ResponseModel`
- Decorator: login → casbin → validate; controller nhận model, chỉ giữ rule nghiệp vụ (mã registry)

Module Blueprint + pydantic mà nhánh đang làm chưa có `request_validation.py` → **hỏi user**, không tự chép sang (chép ở nhiều MR = conflict).

pydantic 1.9.1 + Python 3.9: `Literal` lấy từ `typing_extensions`; validator thêm `allow_reuse=True`.

---

## 1. Luật phạm vi — đọc trước khi sửa

Checklist là để **áp dần**, không phải lý do mở rộng MR. Sửa nhiều code cũ một lúc là cách nhanh nhất
làm vỡ phần khác.

1. **Phạm vi = đúng route / task / đường code mà MR đang sửa.** Không lan sang route khác cùng file,
   cùng module, kể cả khi thấy hở y hệt.
2. **Theo kiểu đa số của module, không thêm cách thứ hai cạnh nó; không migrate cả module trong một MR.**
3. **Không sửa hàm dùng chung** (helper, persistence chung, decorator, core). Cần thì thêm hàm mới
   hoặc tham số tuỳ chọn ở cuối, mặc định giữ hành vi cũ.
4. **MR fix không đổi hợp đồng với client.** Mục mức "MR siết riêng" không làm trong MR fix.
5. **Ngân sách:** phần validate thêm vào không được lớn hơn chính phần fix, và không chạm thêm file
   ngoài file fix đã chạm (trừ `schemas.py` mới + test). Vượt → dừng, tách MR riêng.
6. **Thấy lỗ ngoài phạm vi → ghi lại, không sửa.** Ghi vào mục "Chưa siết / ngoài phạm vi" của MR
   description, lỗ bảo mật thật thì sinh BDR ở bước 8.
7. Port đủ 3 nhánh như mọi fix; phần validate port nguyên khối, không áp khác nhau giữa các nhánh.

## 2. Mục nào làm trong MR này

```
Route/task MỚI? ──yes──► làm đủ A–G cột "Code mới", bằng kiểu đa số của module (mục 0)
      │no
      ▼
Đường code MR chạm tới? ──no──► không làm, ghi "ngoài phạm vi" nếu thấy hở
      │yes
      ▼
Mục mức nào (cột "Code cũ")?
  ├─ Bắt buộc ............ làm, nhưng chỉ trên đường code MR chạm tới
  ├─ Dòng mình sửa ....... làm cho đúng các dòng sửa
  └─ MR siết riêng ....... KHÔNG làm; ghi vào "Chưa siết" → MR riêng theo §5
```

## 3. Cách làm từng mục (kiểu Blueprint + pydantic — kiểu khác xem mục 0)

Mức: **BB** = Bắt buộc · **DS** = Dòng mình sửa · **SR** = MR siết riêng (cho code cũ). Code mới: mọi mục là BB.

### A. Input
| ID | Làm thế nào | Code cũ |
|---|---|---|
| A1 | `@validate_body(Model)` / `@validate_query(Model)`, controller nhận `body` / `query`. Route cũ: **model mô tả đúng payload đang chạy** — field FE không gửi thì `Optional`, giữ default cũ, `extra` để mặc định (ignore). Route cũ đang dùng `@validate` flask_pydantic thì **giữ**, chỉ sửa model (đổi sang `validate_body` đổi shape lỗi FE đang đọc = SR) | BB khi MR sửa phần đọc input của route; không thì không đụng |
| A2 | `UUID`, `IPvAnyAddress`, `IPvAnyNetwork`, `EmailStr`, `Literal[...]`, `conint(ge=, le=)` | SR |
| A3 | `constr(min_length=1, max_length=<độ dài cột>)` — lấy độ dài từ model SQLAlchemy/migration; `conlist(..., max_items=)` | SR |
| A4 | body `class Config: extra = "forbid"`; query `extra = "ignore"` | SR |
| A5 | JSON lồng → model lồng; không `Dict` / `Any` | SR |
| A6 | `page: conint(ge=1)`, `page_size: conint(ge=1, le=PAGE_SIZE_MAX)`; sort qua `dict` mapping, `sort_style: Literal["asc","desc"]` | mapping sort BB; trần page_size SR |
| A7 | `constr(regex=...)` theo điều kiện **cả OSP lẫn VMW**; không escape HTML ở BE | SR |
| A8 | `@root_validator(allow_reuse=True)` cho ràng buộc giữa field | SR |

### B. Phân quyền và tồn tại (service)
| ID | Làm thế nào | Code cũ |
|---|---|---|
| B1 | Query luôn kèm `vpc_id` / `org_id` của caller: `filter(X.id == id, X.vpc_id == vpc_id)`; không thấy → lỗi not-found của registry (không phân biệt "không có" với "không thuộc bạn") | BB trên đường code MR chạm |
| B2 | owner / org / user lấy từ `ctx` / token; bỏ qua giá trị cùng tên trong body | BB trên đường code MR chạm |
| B3 | Tra id tham chiếu (SG, subnet, port profile, flavor…) trong cùng VPC + đúng platform **trước** khi ghi DB / enqueue | BB trên đường code MR chạm |
| B4 | Decorator login → casbin → validate; không `abort=False` rồi bỏ qua kết quả | BB nếu MR sửa decorator của route |
| B5 | So id bằng `uuid.UUID(x)` (hoặc tra DB theo UUID), không so chuỗi thô | DS |

### C. Ghi dữ liệu
| ID | Làm thế nào | Code cũ |
|---|---|---|
| C1 | Gán từng field, hoặc `body.dict(include={...}, exclude_unset=True)`; không `Model(**body)`, không `setattr` cả dict từ client | DS |
| C2 | `status`, owner, `org_id`, `vpc_id`, `is_approved`, quota, giá: server tự đặt | BB trên đường code MR chạm |
| C3 | Dữ liệu từ hạ tầng: cắt/kiểm theo độ dài cột + format canonical (Gate D) | DS |

### D. Truy vấn và gọi ra ngoài
| ID | Làm thế nào | Code cũ |
|---|---|---|
| D1 | ORM / `text(...).bindparams()`; `LIKE` qua `escape_like`; cột `ORDER BY` qua mapping | BB trên đường code MR chạm |
| D2 | URL client gửi: allowlist host (mẫu `allowed_return_url` ở `core/data_suite`), chỉ `https`, chặn IP nội bộ / `169.254.169.254` | BB trên đường code MR chạm |
| D3 | S3: bucket/key thuộc tenant của caller; tên file không `../` | BB trên đường code MR chạm |
| D4 | `json.loads`, `yaml.safe_load`; không `eval` / `literal_eval` / `pickle`; `subprocess` không `shell=True` | BB trên đường code MR chạm |

### E. Output
| ID | Làm thế nào | Code cũ |
|---|---|---|
| E1 | Model output + `dump(model)`; không `to_dict()` ORM, không `fields=` | SR (model phải giữ đúng key FE đọc) |
| E2 | Không đưa secret vào response | BB trên đường code MR chạm |
| E3 | `raise` lỗi registry; không `return {"message": str(e)}`, không traceback; chi tiết vào log | DS — đổi `str(e)` ở chỗ mình sửa; FE hiển thị `message` thì câu mới phải đọc được với khách |
| E4 | 400 / `400001` / `details[].field`, không echo giá trị client | SR |

### F. Celery
| ID | Làm thế nào | Code cũ |
|---|---|---|
| F1 | Payload model dùng chung producer + worker; task `parse_obj(kwargs)` | SR |
| F2 | Field mới `Optional`; deploy worker trước API; bỏ field cũ sau 1 release | BB |
| F3 | Không truyền object ORM; danh tính qua ctx | DS |

## 4. Test bắt buộc cho phần validate

Đưa thẳng vào test matrix (bước 5) — mỗi mục đã áp là ít nhất một điều kiện:

- **G1** input sai → 400 / đúng field (route mới, hoặc mục A đã áp).
- **G2** id thuộc org/VPC khác → not-found/403, không ghi DB, không enqueue (`assert_not_called` trên
  persistence + `send_task`).
- **G3** response không có field nhạy cảm; route cũ đổi output → test so danh sách key trước/sau.
- **G4** payload hợp lệ chạy cả OSP và VMW.
- **Replay payload thật (bắt buộc với route cũ):** lấy 5–20 `request_body` gần nhất của route trên
  SigNoz (đủ cả OSP + VMW, cả FE lẫn Terraform nếu có), che dữ liệu khách, đưa vào `parametrize` →
  phải pass qua model. Đây là test chặn chuyện validate mới chặn nhầm client đang chạy.

## 5. Rollout MR siết riêng (mục SR trên route cũ)

Một MR siết = một route (hoặc một nhóm route cùng model), qua 4 bước:

1. **Đối chiếu consumer:** grep `portal-ui-user` / `portal-ui-admin` theo path; client ngoài
   (`terraform-provider-fptcloud`, FKE, xplat, service nội bộ qua Kong internal); `request_body`
   SigNoz 30 ngày: độ dài lớn nhất, field lạ, `page_size` lớn nhất, giá trị enum thực tế.
2. **Chọn đường bật:**
   - Chỉ FE portal gọi, dữ liệu 30 ngày không vi phạm → bật thẳng.
   - Có client ngoài (Terraform/FKE/service khác) hoặc có vi phạm → **shadow trước**: model lỏng vẫn
     quyết định, model chặt chạy song song chỉ log `VALIDATION SHADOW route=<rule> field=<loc>`
     (không log giá trị), deploy, đo trên SigNoz 3–7 ngày.
3. **Bật chặn** khi shadow = 0 (hoặc vi phạm còn lại đã báo owner client). Bỏ code shadow trong cùng MR bật.
4. **Rollback** = revert MR siết; MR fix trước đó không phụ thuộc nó.

Không gom nhiều route vào một MR siết; không siết kèm trong MR fix.

## 6. Ghi vào MR description

```
### Checklist RFC-0008 §13
- [ ] Đã áp (ID): ...
- [ ] Chưa siết (SR, để MR sau): ...
- [ ] Ngoài phạm vi thấy hở (không sửa, đã ghi BDR/ticket): ...
- [ ] Test: G1/G2/G3/G4 + replay N payload thật (OSP x, VMW y)
```

Tự rà dòng thêm mới (gợi ý, không phải lỗi chắc chắn):

```bash
git diff origin/master...HEAD -U0 -- '*.py' ':!*tests*' ':!*migrations*' \
  | grep -E '^\+[^+]' \
  | grep -nE 'request\.(get_json|json|args|form)\b|@validate\(|str\((e|ex|err|exc)\)|traceback\.format_exc|literal_eval|\beval\(|pickle\.loads?|yaml\.load\(|text\(f[^a-z]|\.format\(.*(SELECT|WHERE|ORDER)|setattr\(|\*\*(body|data|payload)\b|page_size: *int\b|: *(Optional\[)?(Dict|dict|Any)\b|to_dict\(\)'
```
