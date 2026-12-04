---
name: teams-token
description: "Lấy access token Microsoft 365 (Graph, Teams chat, Outlook, SharePoint…) từ phiên Teams web của chính bạn, không cần app registration hay admin consent: đăng nhập 1 lần qua cửa sổ Chromium, token tự làm mới headless. Dùng khi user cần gọi Graph/Teams API mà ms365 MCP không đăng nhập được hoặc thiếu quyền, nói \"lấy token Teams\", \"token Graph\", \"đọc chat Teams bằng API\", \"skypetoken\", /teams-token. SKIP khi đã có MCP M365 hoạt động đủ quyền, hoặc cần token cho tài khoản khác ngoài tài khoản đang đăng nhập."
argument-hint: "[login | refresh | status | get <aud> | skype]"
---

# Token Microsoft 365 từ phiên Teams web

Script `scripts/teams_token.py` (đường dẫn tuyệt đối từ base directory của skill), gọi là `$T`:

```
python3 $T login        # lần đầu / khi phiên hết hạn: mở Chromium, user tự đăng nhập (cả MFA)
python3 $T status       # audience, hạn, scope — KHÔNG in token
python3 $T refresh      # làm mới headless bằng phiên đã lưu (~1 phút)
python3 $T get graph    # in token ra stdout, chỉ dùng bên trong $(...)
python3 $T skype        # JSON {skypetoken, chat_service} để đọc chat
```

Alias của `get`: `graph`, `spaces`, `ic3`, `outlook`, `substrate`, `sharepoint`, hoặc truyền audience đầy đủ. `get` tự refresh khi token còn dưới 2 phút.

## Cách hoạt động

Playwright mở `teams.microsoft.com` bằng profile lưu ở `~/.teams-cli/profile`, nghe mọi request mà Teams web gửi đi và giữ header `Authorization: Bearer` theo `aud` của JWT. Token lưu ở `~/.teams-cli/tokens.json` (quyền 600). Đổi thư mục bằng biến `TEAMS_TOKEN_HOME`.

## Chuẩn bị (lần đầu)

1. `pip install --user playwright requests && python3 -m playwright install chromium`.
2. Chạy `login` **ở background** (chờ tối đa 5 phút), báo user: một cửa sổ Chromium sẽ hiện ra, đăng nhập Teams như thường rồi đợi tới khi thấy danh sách chat, script tự đóng. Cần GUI: Linux desktop, hoặc WSL có WSLg (`echo $DISPLAY` khác rỗng).
3. Máy ra internet qua proxy thì đặt `HTTPS_PROXY` trước khi chạy.

## Những điều cần biết

- **Graph token của Teams web có `ChatMessage.Send` nhưng KHÔNG có `Chat.Read`**, nên `GET /me/chats` trả 403. Đọc chat theo cách Teams web làm: `skype` → header `Authentication: skypetoken=<…>` gọi `<chat_service>/v1/users/ME/conversations[/<id>/messages]?view=msnp24Equivalent`. Đây là API nội bộ, có thể đổi không báo trước.
- Ảnh trong tin nhắn (`asyncgw…/views/imgo`, `asm.skype.com`) tải bằng header `Authorization: skype_token <skypetoken>`.
- **Refresh ẩn chỉ chắc chắn với token chat/mail** (`spaces` ~22h, `ic3`, `outlook`, `sharepoint`): Teams web luôn gọi chúng khi tải. Token `graph` (~1h) chỉ xuất hiện khi màn hình dùng Graph tải, nên refresh ẩn thường KHÔNG lấy lại được — khi hết hạn phải chạy `login`. `get`/`token()` không bao giờ trả token hết hạn: hết hạn thì báo lỗi, không trả bản cũ.
- Xem scope thật bằng `status` trước khi gọi API; thiếu scope là do client Teams web, không xin thêm được.

## Bảo mật

- Token có toàn quyền trên tài khoản M365 của user (mail, file, chat). **Không** in token vào hội thoại, không `cat tokens.json`, không ghi vào log hay gửi ra ngoài máy. Dùng `$(python3 $T get graph)` ngay trong lệnh, đừng gọi `get` trần.
- Chỉ dùng cho tài khoản của chính người đang chạy, và kiểm tra chính sách công ty trước khi dùng.
- Gửi tin, xoá, sửa dữ liệu bằng token này là hành động thay mặt user: luôn hỏi user trước.
