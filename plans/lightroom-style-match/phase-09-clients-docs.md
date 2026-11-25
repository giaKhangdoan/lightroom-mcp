# Phase 09 — Prompt quy trình, README, chạy end-to-end trên Codex và Gemini

**Cần người dùng:** CÓ (xem "Việc người dùng phải làm").

## Objective

Đóng gói để người dùng cài bằng một đoạn config (US7): quy trình FR-12 ở prompt MCP `style_match_workflow`, server instructions và mô tả tool; README đủ để người khác cài lại từ đầu; kiểm end-to-end trên cả hai client, gồm AI xem ảnh và tạo mask.

## Stories covered

US3, US7.

## Scenarios covered

#4 (`confirm=true` chỉ khi người dùng đồng ý), #7, #19, #27, #31, #32.

## Việc người dùng phải làm

- Dán config README vào Codex và Gemini (đường dẫn `python.exe` của venv trên máy mình).
- Chỉ mở **một** client MCP một lúc (đóng Codex trước khi chạy Gemini và ngược lại).
- Catalog thử, chọn đúng một ảnh, đóng mọi hộp thoại, không chạm LR trong lúc `match_style` chạy; chạy checklist trên mỗi client, chép kết quả.

## Tasks

1. Văn bản quy trình FR-12 (một hằng duy nhất trong `server.py`, dùng ở ba chỗ):
   - prompt MCP `style_match_workflow`;
   - `instructions` của `MCPServer`;
   - mô tả tool `match_style` và `compare` (Codex có thể không hiện prompt).
   Nội dung: `compare` → AI chọn `brightness` → `match_style` (máy khớp tông màu/grading; áp `crs:` nếu có) → `compare` → **AI đọc `hints` + nhìn ảnh, đề xuất tông/bão hoà/fade/HSL qua `lr_set_settings`** (phạm vi A) → `compare` → AI quyết định mask/vệt sáng → `mask_*` / `add_light` → `compare` → lặp; nhắc `revert_last` nếu người dùng không thích; **chỉ gọi `revert_last(confirm=true)` sau khi người dùng đồng ý rõ ràng**; nêu tool nào `UNSUPPORTED` theo spike để AI không thử.
2. `README.md` (tiếng Việt, ngắn):
   - Cài plugin (Plug-in Manager → Add → `plugin/StyleMatch.lrplugin`; sau khi cập nhật plugin thì thoát/mở lại LR), tạo venv + `pip install -e server`, chạy calibration một lần.
   - **Sao lưu catalog trước lần dùng đầu trên catalog thật**; thêm catalog vào `%APPDATA%\lr-style-mcp\allowed_catalogs.json` (mặc định chỉ catalog thử).
   - **Tắt "Automatically write changes into XMP"** trong Catalog Settings.
   - Chỉ chạy một client MCP một lúc.
   - Codex `~/.codex/config.toml`:
     ```toml
     [mcp_servers.lightroom]
     command = 'E:\lightroom-mcp\.venv\Scripts\python.exe'
     args = ["-m", "lr_style_mcp"]
     env = { PYTHONUTF8 = "1" }
     startup_timeout_sec = 20
     tool_timeout_sec = 120
     ```
   - Gemini `~/.gemini/settings.json`: `{"mcpServers": {"lightroom": {"command": "E:\\lightroom-mcp\\.venv\\Scripts\\python.exe", "args": ["-m", "lr_style_mcp"], "env": {"PYTHONUTF8": "1"}}}}`; ghi chú tên server không có `_`, giữ timeout mặc định.
   - Nếu D4 trượt ở client nào: thêm `LRSM_IMAGE_FALLBACK = "1"` vào `env` của client đó.
   - Bảng client: hiển thị ảnh hay dùng đường dẫn (theo D4) (#19).
   - Ghi chú: mỗi `match_style` tạo khoảng N bước History (theo D5) và một Snapshot "StyleMatch …" (#31).
   - Quyền riêng tư: `compare`/`view_current` gửi ảnh tới model của nhà cung cấp client; dấu vân tay và tối ưu chạy local (#32).
   - Mẹo: crop phần chữ/UI khỏi screenshot mẫu; ảnh mẫu < 256 px kém tin cậy (#27); chọn đúng một ảnh và không chạm LR khi `match_style` chạy.
   - Bảng mã lỗi FR-14 + cách khắc phục (`LR_NOT_CONNECTED`, `LR_BUSY`, `LR_BLOCKED`, `CATALOG_NOT_ALLOWED`, `NO_PHOTO`, `MULTIPLE_PHOTOS`, `PHOTO_NOT_FOUND`, `TARGET_CHANGED`, `REF_*`, `UNKNOWN_KEY`, `UNSUPPORTED`, `NO_DETECTION`, `NEEDS_CONFIRM`, `NO_SESSION`, `OLD_PROCESS_VERSION`, `SOURCE_MISSING`, `NOT_CALIBRATED`, `RECOVERY_WRITE_FAILED`, `INVALID_ARGUMENT`, `BUSY`).
   - Giới hạn đã biết: vật thể màu nhạt thật trong ảnh mẫu; `people` mask và (nếu D1 NO-GO) `add_light` là P2; mức hoàn tác mask theo D3.
3. `NOTICE` nếu đã chép code MIT của Automaat ở bất kỳ phase nào (kiểm bằng grep comment nguồn).
4. `server/tests/test_readme.py`: mọi mã lỗi xuất hiện trong code server có trong bảng README; config mẫu trong README parse được (TOML/JSON).
5. Checklist end-to-end (người dùng chạy, agent ghi kết quả vào `eval/results.md` mục "E2E"): trên mỗi client, một cặp ảnh: `compare` → `match_style` → `compare` → `mask_create(sky)` + `mask_set` → `compare` → `revert_last`.

## Files / modules

- `server/src/lr_style_mcp/server.py` (văn bản quy trình, prompt, instructions, mô tả tool)
- `README.md`, `NOTICE` (có điều kiện)
- `server/tests/test_readme.py`
- `eval/results.md` (mục E2E)

## Dependencies

Phase 07, 08. Spike D4, D5.

## Acceptance criteria

- [ ] `pytest server/tests/test_readme.py -q` xanh (mã lỗi + config parse được).
- [ ] Test: `instructions` của server, prompt `style_match_workflow`, mô tả `match_style` và `compare` đều chứa văn bản quy trình và câu về `confirm=true`.
- [ ] Gemini CLI: prompt `style_match_workflow` hiện thành slash command; phiên checklist chạy hết, model mô tả được khác biệt nhìn thấy trong ảnh `compare` (hoặc mở được file fallback).
- [ ] Codex CLI: cùng checklist chạy hết với config README (chỉ đổi đường dẫn venv); không tool call nào bị ngắt timeout; model không tự gọi `revert_last(confirm=true)` khi chưa được đồng ý.
- [ ] Người dùng trên venv mới làm theo README từ đầu tới `lr_status` OK trong ≤ 15 phút, không cần hỏi thêm.
- [ ] Ghi `codex --version`, `gemini --version` đã kiểm vào `eval/results.md`.

## Risks / open questions

- Phiên bản client đổi nhanh; hành vi ảnh có thể khác bản spike. Chạy lại `spike/mcp_image_probe.py` nếu phiên bản khác bản D4.
- Codex có thể cắt kết quả ảnh lớn (issue #44126); ảnh đã ≤ 200 KB từ phase 05.
