# Thiết kế test cho một thay đổi — đủ case, không trùng, không sai

TDD chỉ đảm bảo "code làm đúng cái test nói". Nó không đảm bảo test nói **đủ**. Phần thiếu nằm ở
bước trước khi viết test: liệt kê điều kiện cần chứng minh. File này là bước đó.

## 1. Rút điều kiện (test matrix)

Nguồn, theo thứ tự:

1. **Diff.** Mỗi nhánh mới hoặc đổi (`if`, `raise`, `return` sớm, `try/except`, filter query) là ít
   nhất 1 điều kiện. Mỗi filter trong query (vd `vpc_id ==`, `is_deleted == 0`) là 1 điều kiện riêng:
   bỏ filter nào thì phải có test đỏ.
2. **Bug gốc.** Input thật gây lỗi (từ trace/Sentry) là 1 điều kiện, dùng đúng shape của nó.
3. **Checklist cloud** dưới đây, chỉ lấy dòng áp dụng được.

Mỗi điều kiện ghi kỹ thuật dùng để tìm ra nó:

| Kỹ thuật | Dùng khi | Ví dụ |
|---|---|---|
| EP (phân vùng tương đương) | input chia được thành nhóm hợp lệ / không hợp lệ | id tồn tại / không tồn tại / sai định dạng / của VPC khác |
| BVA (giá trị biên) | có giới hạn số, độ dài, quota | size = min, max, max+1; tên 100 vs 101 ký tự với cột String(100) |
| Decision table | nhiều điều kiện kết hợp quyết định kết quả | port = profile/customize/all × create/update |
| State transition | tài nguyên có vòng đời | CREATING → ACTIVE → DELETING → đã xoá; thao tác ở từng trạng thái |
| Error guessing | chỗ hay vỡ đã biết | `None.attr`, `str(None)`, double submit, retry Celery |
| Regression | luồng cũ đi chung code | consumer khác: UI, Terraform, sync, billing |

### Checklist cloud (portal IaaS)

- **Platform:** code rẽ nhánh OSP/VMW → mỗi nhánh một điều kiện. Shape trả về của SDK khác nhau
  (object vs dict, `.hex` vs urn).
- **Sở hữu / phạm vi:** tài nguyên của chính VPC · của VPC khác cùng org · của org khác · đã xoá mềm
  · không tồn tại · id sai định dạng (không phải UUID → dễ thành 500).
- **Trạng thái:** thao tác khi tài nguyên đang CREATING / UPDATING / ERROR / DELETING; row tồn tại
  nhưng field còn NULL (chưa sync).
- **Async / task:** task chạy lại (redelivery), worker chết giữa chừng, timeout hạ tầng, batch lỗi
  một phần (1 trong N rule fail thì N-1 cái kia ra sao).
- **Lặp lại:** gửi cùng request 2 lần; trùng phần tử trong cùng request; đua với sync.
- **Giới hạn:** quota, độ dài cột, số phần tử tối đa.
- **Quyền:** role không đủ quyền, user không thuộc VPC.
- **Consumer khác:** UI đọc giá trị đó, Terraform provider, sync định kỳ, billing.

## 2. Đối chiếu test có sẵn — chống trùng, chống thừa

Trước khi viết test mới cho một điều kiện:

```bash
grep -rn "def test_" <thư mục test của module> | grep -i <từ khoá>
grep -rln "<TênHàm>\|<tên endpoint>" --include="test_*.py" .
```

- Điều kiện đã có test xanh phủ đúng → ghi tên test đó vào matrix, **không viết thêm**.
- Chỉ khác input → thêm dòng vào `@pytest.mark.parametrize` của test cũ, đừng copy hàm.
- Test cũ phủ sai (assert lỏng) → sửa test cũ, ghi rõ trong MR.
- Test mới không trỏ tới điều kiện nào trong matrix → thừa, bỏ.

## 3. Red → green, và chứng minh test có răng

1. Viết test cho điều kiện chưa phủ. Chạy → **đỏ đúng lý do**: assert về kết quả (HTTP, message,
   exception), không phải `ImportError` hay fixture lỗi.
2. Viết code tối thiểu cho xanh.
3. **Bỏ fix, chạy lại** — bằng chứng chính của unit test:

   ```bash
   git worktree add /tmp/redcheck <commit-trước-fix>
   cp <các file test mới> /tmp/redcheck/<cùng đường dẫn>
   (cd /tmp/redcheck && pytest <các file test mới> -q) | tee red.txt   # test reject phải FAILED
   git worktree remove --force /tmp/redcheck
   pytest <các file test mới> -q | tee green.txt                         # trên code có fix: PASSED
   ```

   Test đáng lẽ đỏ mà vẫn xanh khi bỏ fix → test sai (mock che mất logic, assert không chạm tới nhánh).
   Render `red.txt`/`green.txt` thành ảnh làm bằng chứng cho case unit trên Zephyr.

4. **Tuỳ chọn, cho logic validate/quyền:** mutation test trên file đổi
   (mutmut, đặt `paths_to_mutate` = file đổi trong `[tool.mutmut]`/`setup.cfg`, rồi `mutmut run`).
   Mutant sống sót ở dòng mới sửa = điều kiện chưa có test.

## 4. Test đúng — gate F

- Assert **kết quả quan sát được**: giá trị trả về, exception + message, HTTP + error_code, row DB,
  tham số gọi xuống boundary. `assert_called()` đơn thuần không chứng minh gì.
- Không mock chính unit đang test. Mock ở boundary hạ tầng, với **shape trả về thật của từng
  platform** (copy từ response thật/fixture có sẵn, đừng tự bịa dict).
- Một test, một điều kiện. Tên `test_<hành động>_<điều kiện>_<kết quả>`, vd
  `test_create_rule_with_deleted_port_profile_is_rejected`.
- Không phụ thuộc thứ tự chạy, giờ thật, mạng thật.
- Không assert trên giá trị chính test vừa set (test tautology).

## 5. Đủ — gate G

- Mỗi điều kiện trong matrix có ít nhất 1 test (unit) hoặc 1 case staging `covers` nó.
- Coverage dòng đổi đạt ngưỡng gate của repo:
  `pytest --cov=<pkg> --cov-report=xml && diff-cover coverage.xml --compare-branch=origin/master --fail-under=<ngưỡng Sonar>`.
- Bước "bỏ fix" ở mục 3 đã chạy và có log.

## 6. Chia việc unit vs staging

| Unit | Staging (`/stg-e2e`) |
|---|---|
| Mọi nhánh, mọi biên, mọi filter | Hành vi người dùng thấy, **mỗi platform** |
| Chạy mỗi lần sửa code | Chạy sau khi deploy staging, mỗi lần code đổi là một Round |
| Mock boundary | Hạ tầng thật, dữ liệu thật, phải dọn |
| | + 1 luồng hợp lệ chống chặn nhầm (regression) |
| | + consumer khác nếu đụng: UI, Terraform |

Không lặp toàn bộ unit lên staging. Staging chứng minh những gì unit **không thể**: tích hợp thật,
hạ tầng thật, UI thật, cả hai platform.

## 7. Ghi ra testplan.yaml

Matrix + case viết thẳng vào `testplan.yaml` (schema ở skill `/zephyr-push`, `references/testplan.md`):
`conditions` = matrix, mỗi case `covers` điều kiện nó chứng minh, case unit liệt kê nodeid.
`zpush.py validate testplan.yaml` in ra ma trận điều kiện → case và chặn chỗ thiếu.
