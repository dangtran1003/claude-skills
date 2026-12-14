# claude-skills

Bộ skill Claude Code dùng cho việc phát triển BSS portal — từ lúc thấy triệu chứng lỗi đến lúc MR có
đủ tài liệu. Dùng trọn gói theo luồng, hoặc nhặt từng skill lẻ.

## Cài

### Cách 1 — plugin (khuyên dùng, có cập nhật tự động)

Trong Claude Code:

```
/plugin marketplace add dangtran1003/claude-skills
/plugin install bss-flow@dangtran1003-claude-skills
/plugin install watcher@dangtran1003-claude-skills     # mỗi skill là một plugin, cài cái cần
```

Cập nhật:
- **Tự động**: `/plugin` → Marketplaces → `dangtran1003-claude-skills` → bật auto-update (marketplace
  ngoài Anthropic mặc định tắt). Bật rồi thì mỗi lần mở Claude Code tự kéo bản mới.
- **Tay**: `claude plugin marketplace update dangtran1003-claude-skills` rồi
  `claude plugin update <skill>@dangtran1003-claude-skills`, mở lại phiên.

Không đặt `version` nên mỗi commit lên `main` là một bản mới.

### Cách 2 — symlink (để sửa skill)

```bash
git clone https://github.com/dangtran1003/claude-skills.git
cd claude-skills
./install.sh                    # cài tất cả (symlink vào ~/.claude/skills/)
./install.sh bss-flow watcher   # hoặc chỉ vài cái
```

Symlink nên `git pull` là có bản mới. Muốn copy hẳn thì `COPY=1 ./install.sh`. Đã cài plugin thì
đừng symlink cùng skill đó (trùng tên).

### Credential

Skill nào cần credential sẽ có `.env.example`. Điền vào `~/.config/claude-skills/<skill>/.env` —
**ngoài** thư mục skill, vì update plugin thay cả thư mục (`.env` để trong đó sẽ mất):

```bash
mkdir -p ~/.config/claude-skills/watcher
cp skills/watcher/.env.example ~/.config/claude-skills/watcher/.env   # cài plugin: lấy file mẫu trên GitHub
chmod 600 ~/.config/claude-skills/watcher/.env && $EDITOR ~/.config/claude-skills/watcher/.env
```

Bản cũ `skills/<skill>/.env` (cài symlink) vẫn được đọc nếu chưa có file trong `~/.config`. Đừng commit `.env`.

### Thêm skill mới

Thêm một mục vào `.claude-plugin/marketplace.json` (`name`, `source: ./skills/<tên>`, `description`)
rồi `claude plugin validate .`. Script trong skill đọc credential theo thứ tự
`~/.config/claude-skills/<tên>/.env` → `.env` cạnh SKILL.md; SKILL.md gọi script qua
`${CLAUDE_SKILL_DIR}/scripts/...`, không ghi cứng `~/.claude/skills/...`.

## Luồng chính

**`/bss-flow`** — cái khung nối mọi thứ lại: observability → định vị code → trace → verify → fix →
MR → tài liệu → xác minh sau deploy.

Phần đáng giá không phải các bước, mà là **các gate giữa các bước**. Mỗi gate sinh ra từ một lần
hỏng thật:

- Xác nhận đúng branch trước khi đọc code — `staging-compute` là **DEV**, `staging` mới là staging
- Trace trọn call-chain kể cả method gọi ngầm bên trong, đừng sửa theo cái nhìn thấy ở task-level
- Check cả OSP lẫn VMW trước khi chốt mọi thay đổi đụng infra/boundary/sync
- Grep hết consumer BE + FE khi đổi giá trị dữ liệu, hoặc đổi timing/nullability của nó
- Copy đúng format canonical khi ghi vào cột đã có writer khác (lệch format hỏng **im lặng**)
- Sau deploy verify mọi pod/worker chạy code đó đã lên bản mới, không chỉ API pod
- Dựng test matrix (điều kiện cần chứng minh) trước khi viết test; bỏ fix chạy lại thì test phải đỏ
- Tìm ticket có sẵn và hỏi trước khi tạo MR; một fix một ticket, gắn đủ mọi MR port
- Test staging + test case Zephyr đọc chung một `testplan.yaml`, nên sửa code bao lần cũng không trùng case

`CLAUDE.md.example` là bản rút gọn các quy tắc luôn-áp-dụng, copy vào `CLAUDE.md` của repo bạn.

## Danh sách skill

### Điều tra
| Skill | Làm gì | Cần credential |
|---|---|---|
| `bss-flow` | Khung luồng đầy đủ + các gate | — |
| `signoz-trace` | Phân tích 1 trace SigNoz theo ID (full hoặc partial) → bug report | `SIGNOZ_API_KEY` |
| `watcher` | Sentry self-hosted: issue, stacktrace, payload, so sánh tuần | `WATCHER_TOKEN` |
| `grafana` | Dashboard, PromQL, LogQL (Loki), alert đang firing | `GRAFANA_TOKEN` |
| `signoz-weekly` | Quét tuần SigNoz + code pattern, flag regression so tuần trước | `SIGNOZ_API_KEY` |
| `signoz-monthly` | Audit tháng, refresh BDR, tìm bottleneck mới | `SIGNOZ_API_KEY` |

### MR & review
| Skill | Làm gì | Cần credential |
|---|---|---|
| `mr-description` | Description MR chuẩn: vì sao → sơ đồ → thay đổi → API ảnh hưởng → dual-platform → bảng test | GitLab token (`$GITLAB_TOKEN` hoặc `~/.gl_token`) |
| `mr-review-doc` | Trang review cho người ngoài đọc hiểu, publish lên Confluence | `WIKI_USER`/`WIKI_PASS` |
| `review-pr` | Trang HTML review + sơ đồ C4 cho diff hiện tại, chạy offline | — |
| `verify-feature-code` | Đối chiếu tài liệu feature BA với code thật → gap report có mức độ | — |

### Test & QC
| Skill | Làm gì | Cần credential |
|---|---|---|
| `stg-e2e` | Chạy test API + UI trên staging bằng pytest, mỗi step ghi request/response/trace/ảnh → `result.json`; chặn host prod, bắt dọn dữ liệu | `E2E_TOKEN_FILE` (token tài khoản test) |
| `mr-ticket` | Trước khi tạo MR: tìm ticket đã có (MR/branch/commit/MR port/servicedesk/trùng nội dung), hỏi dùng lại hay tạo Bug mới theo mẫu, gắn link ticket ↔ mọi MR | `JIRA_*`, `GITLAB_TOKEN` |
| `zephyr-push` | `testplan.yaml` + junit + result → test case + test cycle Zephyr Scale (Server), có rubric; chạy lại không tạo trùng | `JIRA_USERNAME`/`JIRA_API_TOKEN` |

### Tài liệu
| Skill | Làm gì | Cần credential |
|---|---|---|
| `issue-discovery-report` | Sinh BDR `.docx` 11 mục cho bug/missing case ngoài scope | — |
| `isd-kb` | Ticket ISD → viết KB lên wiki → gắn link → đẩy ticket sang W/A FOR CLOSE | `ISD_TOKEN`, `WIKI_PASS` |
| `codebase-doc` | Scan routes → `docs/ROUTE_LIST.md`, sinh doc module + sequence diagram | — |
| `docsmith-v2` | Pipeline docs đầy đủ: intake → fetch → draft → screenshot → dịch → deploy Docusaurus | tuỳ nguồn |
| `generate-short-video` | Video walkthrough UI ~40s có thuyết minh tiếng Việt (Playwright + gTTS + ffmpeg) | — |

### Tiện ích
| Skill | Làm gì | Cần credential |
|---|---|---|
| `teams-token` | Lấy access token Microsoft 365 (Graph / Teams chat / Outlook…) từ phiên Teams web của chính bạn, không cần app registration hay admin consent; token tự làm mới | đăng nhập Teams 1 lần (Playwright) |

## Dùng lẻ

Mọi skill chạy độc lập được, không bắt buộc đi kèm `bss-flow`. Hai cái hay được dùng riêng nhất là
`/mr-description` và `/review-pr` — chỉ cần repo git, không cần credential gì.

## Repo này đã được lược bỏ gì

Nội dung public không kèm bất kỳ giá trị hạ tầng nào. Đã thay bằng biến môi trường hoặc để trống:

- Hostname, IP và port của SigNoz / Sentry / Grafana / Confluence / Jira / GitLab
- Token, API key, mật khẩu — không file `.env` nào trong repo, `.gitignore` chặn sẵn
- ID trang Confluence, ID project GitLab, UID datasource Grafana
- Đường dẫn máy cá nhân, email, tên tài khoản

Phương pháp, các gate và toàn bộ checklist thì giữ nguyên. Muốn chạy thật thì điền `.env` theo
`.env.example` của từng skill — giá trị nội bộ hỏi người trong team, đừng commit lại lên đây.

## Ghi chú

- Các skill `gitnexus-*` không nằm trong repo này vì đến từ nguồn khác; cài riêng từ marketplace.
- Skill viết bằng tiếng Việt vì team dùng tiếng Việt. Nội dung kỹ thuật (tên hàm, cột, lệnh) giữ nguyên.
