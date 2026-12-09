# Case [UI] trên console staging

Mỗi kịch bản staging có **2 case**: case API (gọi endpoint, assert HTTP + trạng thái + trace) và case
`[UI] …` thao tác thật trên console như người dùng, có ảnh từng bước. Hai case cùng `test_type: E2E`,
khác tiền tố `[UI]` trong `name`. Nếu console không đi qua đoạn code đã sửa (vd fix nằm ở API
Terraform), case UI tạo dữ liệu qua API rồi **quan sát** kết quả trên console (danh sách, Activity log).

## Khung một case UI

```python
def test_x_ui(e2e, api, ui, cleanup, plat):
    e2e.case("x-ui-stg", plat)
    cap = []
    with e2e.step(0, "Trang <...> › <nút>: <thao tác>"):
        ctx, pg = ui.open_vpc(plat)                 # context mới, đã chọn tenant + VPC test
        e2e.fe_capture(pg, ["<chuỗi trong URL API>"], cap)
        try:
            pg.goto(ui.url(plat, "<path trang>")); pg.wait_for_timeout(12000)
            pg.get_by_role("button", name="<nút mở form>").click()
            dg = pg.locator("[role=dialog]:visible").last
            ...                                     # điền form
            e2e.shot(pg, "0_form", full_page=False) # ảnh form trước khi bấm
            cap.clear()                             # bỏ request phụ (check quota...) lúc mở form
            dg.get_by_role("button", name="<nút submit>").click()
            e2e.pw_wait(pg, lambda: cap, 120, what="FE gửi request")
            assert all(c["status"] < 400 for c in cap), cap
            e2e.shot(pg, "0_submitted", full_page=False)
        finally:
            ctx.close()
    # step sau: chờ trạng thái cuối qua API (e2e.wait_until), mở lại trang, chụp màn kết quả,
    # đọc trace của request FE (cap[i]["trace_id"]) trên SigNoz như case API.
```

`fe_capture` ghi request FE (khác GET) kèm `X-TRACE-ID` vào step → `render_evidence.py` dựng ảnh
request/response như case API. Chờ FE bằng `e2e.pw_wait`, **không** `e2e.wait_until`/`time.sleep`:
sleep chặn vòng lặp của Playwright nên sự kiện response không tới, chờ bao lâu cũng rỗng.

## Fixture `ui` (mẫu)

```python
class Ui:
    def __init__(self, pw):
        self.b = pw.chromium.launch(headless=True)
        ctx = self.b.new_context(viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
        pg = ctx.new_page()
        # đăng nhập SSO bằng tài khoản test (đọc từ file env ngoài repo), chờ rời trang SSO
        self.state = ctx.storage_state()            # chỉ giữ trong RAM, không ghi file
        ctx.close()

    def open_vpc(self, plat):
        ctx = self.b.new_context(viewport={"width": 1440, "height": 900}, ignore_https_errors=True, storage_state=self.state)
        pg = ctx.new_page()
        # 1. đổi tenant ở header nếu đang khác tenant test
        # 2. ô chọn VPC: gõ tên VPC test, mở đúng project chứa nó, bấm
        # 3. assert localStorage giữ đúng VPC id trước khi thao tác
        return ctx, pg
```

Mỗi thao tác dùng context mới từ `storage_state` lúc vừa đăng nhập để không mang form nháp
(localStorage) từ lượt trước.

## Bẫy đã gặp

- Tenant mặc định sau đăng nhập có thể không phải tenant test → đổi tenant qua header trước khi chọn VPC.
- Ô chọn VPC nhóm theo project; VPC nằm trong project khác thì phải bấm tên project trước.
- Dropdown chọn security group hiện tên **không có hậu tố ngẫu nhiên** (`-xxxxxxxx`) như API trả →
  bỏ hậu tố trước khi tìm, click theo text chứ không theo `role=option`.
- Menu/modal: lấy `[role=menu]:visible` / `[role=dialog]:visible` `.last` — DOM giữ bản ẩn của lần mở trước.
- Escape không luôn đóng modal; mở trang lại (`goto`) giữa các thao tác thay vì đóng modal.
- Trang chi tiết VM có lúc chưa render nút `Actions` ở lần tải đầu → `reload` và đợi lại.
- Mở trang danh sách có thể tự gọi API `…/sync` → lọc khỏi `fe_capture` trừ khi đó là thứ cần test.
- Bấm "tạo" ở 2 tab gần như cùng lúc là cách thật để thử tranh lock/race từ UI.
