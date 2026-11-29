# Phase 32 — Cài skill, định tuyến qua `instructions` MCP, rút gọn rulebook

**Cần người dùng:** CÓ (chạy script cài, dán tay dòng tắt skill nếu muốn, thử 3 câu lệnh trên Codex không gõ `$`, một lượt chạy thử có bấm giờ trên p1).

## Objective

Cài bộ skill vào `~/.codex/skills/` và làm cho Codex **chắc chắn** dùng chúng dù catalog > 300 skill (Codex chỉ hiện tên, bỏ description): `instructions` của MCP server (luôn trong ngữ cảnh) trỏ tới đường dẫn `SKILL.md` theo loại yêu cầu; `rulebook.md` + `REF_STYLE_WORKFLOW` rút gọn thành bản dự phòng cho client không có skill. Kết quả vòng 0 **luôn** có một dòng "Follow `<abs>/SKILL.md`; STOP for approval before any write". Cuối phase: một lượt chạy thử thật trên p1 có bấm giờ từng tool để kiểm ngân sách 10 phút trước E2E.

## Stories / FR covered

US "chép phong cách" (tự chọn đúng skill); FR-01 (cài đặt), FR-09.

## Việc người dùng phải làm

- Chạy `powershell -File scripts/install-skills.ps1`; đọc các dòng `[[skills.config]] … enabled = false` script in ra (ToneRelay, skill trùng) và **tự dán** vào `~/.codex/config.toml` nếu đồng ý (script không ghi file này). Tắt plugin Ponytail trong Codex nếu còn tự nạp (bài học phase 21 lần 3).
- Khởi động lại Codex (đóng hẳn tiến trình MCP server cũ).
- Trên Codex, ở 3 phiên mới, gõ **không có `$`**: (1) "chép phong cách ảnh `E:/lr-test/refs/14.jpg` sang ảnh đang chọn"; (2) "sửa ảnh này, ảnh bị đục"; (3) sau (1): "nền nhạt quá". Ghi Codex đã đọc file `SKILL.md` nào (Codex hiện lời gọi đọc file) → `eval/results.md`. Với (1), (2) dừng ở điểm duyệt rồi yêu cầu hoàn tác.
- **Chạy thử có bấm giờ (p1):** đặt biến môi trường `LRSM_TIMING_LOG=E:\lr-test	iming-p1.jsonl` cho server trong config Codex, khởi động lại Codex, chạy trọn "chép phong cách" p1 (duyệt thật, chọn A hoặc B), ghi giờ bắt đầu/kết thúc chờ duyệt; cuối cùng hoàn tác. Gửi file JSONL + % ngữ cảnh còn lại.

## Tasks

1. `scripts/install-skills.ps1` (mới):
   - Chép `skills/lr-style-copy`, `lr-photo-fix`, `lr-feedback-tweak`, `lr-shared` vào `$HOME\.codex\skills\` (ghi đè chỉ các thư mục `lr-*`); chép `docs/color-knowledge/*.md` vào `lr-shared\knowledge\`; sửa `knowledge-index.md` bản cài trỏ tới `knowledge\`.
   - Quét `$HOME\.codex\skills`, `$HOME\.agents\skills`: in dòng `[[skills.config]]` + `path = '<…\SKILL.md>'` + `enabled = false` cho skill tên chứa `tonerelay` hoặc trùng tên `lr-*`; **không ghi** `config.toml` (test kiểm).
   - In đường dẫn đã cài + số ký tự mỗi `SKILL.md`.
   - Tham số `-Dest` để test cài vào thư mục tạm.
2. `server/src/lr_style_mcp/server.py`:
   - Hàm `skill_routes(home)`: với mỗi skill có `SKILL.md` ở `home/.codex/skills/<tên>/` → dòng định tuyến "Lightroom style copy from a reference → first read `<abs path>`" (tương tự photo fix, feedback). Biến môi trường `LRSM_SKILLS_DIR` ghi đè (test).
   - `instructions` = định tuyến (nếu có) + `MINIMAL_WORKFLOW` (bản rút gọn `WORKFLOW` + `REF_STYLE_WORKFLOW`, ≤ 1.500 ký tự, giữ nguyên câu `confirm=true`).
   - `style_compare` vòng 0: **luôn** thêm dòng `Follow <abs>/lr-style-copy/SKILL.md; STOP for approval before any write` (không có skill: `STOP for approval before any write` + `RULEBOOK` rút gọn); có skill → không gửi `RULEBOOK`.
   - Log thời gian: khi có `LRSM_TIMING_LOG`, mỗi tool MCP ghi một dòng JSONL `{tool, start, seconds, ok}` (một wrapper nhỏ quanh đăng ký tool; không có biến → không làm gì).
3. `server/src/lr_style_mcp/rulebook.md`: rút gọn ≤ 4.000 ký tự (bản dự phòng: thứ tự bước, luật da, cờ QC, không chỉnh nhỏ); nội dung đầy đủ đã chuyển sang `lr-shared/references/`.
4. `README.md`: mục "Bộ skill Codex": cài, dòng tắt skill tự dán, khởi động lại Codex, 3 câu lệnh mẫu, gọi tay `$lr-style-copy` khi cần.
5. Test:
   - `server/tests/test_install_skills.py` (mới, chạy `powershell -File … -Dest <tmp>` bằng `subprocess`, skip nếu không có PowerShell): thư mục đích có 3 skill + `lr-shared/knowledge/*.md`; một `config.toml` giả trong `-Dest` giữ nguyên byte; stdout có `enabled = false` cho skill giả tên `tonerelay-lightroom`.
   - `server/tests/test_server_tools.py` / `test_readme.py`: cập nhật `test_workflow_is_exposed_everywhere` theo `MINIMAL_WORKFLOW`; với `LRSM_SKILLS_DIR` có 3 skill → `instructions` chứa 3 đường dẫn tuyệt đối; không có → không chứa đường dẫn, vẫn có câu `confirm=true`.
   - `style_compare` vòng 0 có skill → không có `RULEBOOK` trong output; không có skill → có.
   - `rulebook.md` ≤ 4.000 ký tự.
   - Vòng 0 (fake) có đúng một dòng chứa `STOP for approval before any write` trong cả hai trường hợp có/không có skill; có skill → dòng chứa đường dẫn tuyệt đối tồn tại.
   - `LRSM_TIMING_LOG` (tmp): sau 2 lời gọi tool fake có 2 dòng JSONL hợp lệ; không đặt biến → không tạo file.
6. `eval/run_eval.py timing <jsonl>`: bảng thời gian theo tool (số lần, tổng, trung vị, max) + tổng trừ khoảng chờ duyệt (khoảng giữa vòng 0 và `style_feedback` duyệt) → `eval/results.md`.

## Files / modules

- `scripts/install-skills.ps1` (mới)
- `server/src/lr_style_mcp/{server.py, rulebook.md}`
- `eval/run_eval.py` (`timing`), `server/tests/test_eval.py`
- `server/tests/{test_install_skills.py (mới), test_server_tools.py, test_readme.py, test_style_loop.py}`
- `README.md`, `eval/results.md`

## Dependencies

Phase 31a, 31b.

## Acceptance criteria

- [ ] `pytest server/tests/test_install_skills.py server/tests/test_server_tools.py server/tests/test_readme.py -q` xanh; `config.toml` giả không đổi byte.
- [ ] `pytest server/tests -q` xanh.
- [ ] Codex: 3/3 câu lệnh không `$` đọc đúng `SKILL.md` (ghi trong `eval/results.md`); (1) và (2) dừng đúng một lần trước khi ghi.
- [ ] Chạy thử p1: bảng thời gian theo tool trong `eval/results.md`; tổng không tính chờ duyệt ≤ 10 phút và ≤ 9 vòng. Vượt → ghi bước tốn nhất và sửa skill/ngân sách **trước** phase 33 (không nới tiêu chí).

## Risks / open questions

- Codex vẫn có thể bỏ qua dòng định tuyến → dự phòng gõ `$lr-style-copy`; ghi tỉ lệ thật ở phase 33; cổng duyệt phía server (26b) vẫn giữ điểm dừng.
- Đường dẫn chứa ký tự Việt/khoảng trắng → dùng đường dẫn tuyệt đối trong backtick, test với thư mục có khoảng trắng.
