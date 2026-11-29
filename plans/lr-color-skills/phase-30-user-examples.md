# Phase 30 — Thư viện ví dụ của người dùng (collection "Style Match – examples")

**Cần người dùng:** CÓ (tạo collection 3–5 ảnh; chạy smoke).

## Objective

Skill học cách người dùng xử lý da và chủ thể từ chính ảnh họ đã chỉnh và thấy đẹp: tool đọc thông số Lightroom của các ảnh trong collection "Style Match – examples" và render trước/sau (chỉ đọc, D3), cache theo thông số. **Ngoài đường chạy mỗi phiên:** tool chỉ chạy khi người dùng yêu cầu ("học ví dụ của tôi") hoặc khi collection đổi; tool ghi một **bản tóm tắt chữ** (`examples-summary.md`) và skill `lr-style-copy` chỉ đọc bản tóm tắt này (không gọi tool, không ảnh) ở bước chủ thể.

## Stories / FR covered

US "da tự nhiên" (P1); FR-17.

## Việc người dùng phải làm

- Trong catalog thử, tạo collection **"Style Match – examples"** và thêm 3–5 ảnh đã chỉnh mà mình thấy đẹp (có người, ưu tiên ảnh mà da/chủ thể xử lý đúng ý); ghi vào `eval/results.md` ảnh nào là RAW (RAW sẽ không có "trước", D3).
- Chạy (hoặc để agent chạy) `pytest server/tests/test_examples.py -m lr -q`; nhìn ảnh ghép ví dụ lưu ở `spike/out/lr-color/examples.jpg`: đúng ảnh, đúng trước/sau; thông số develop của các ảnh ví dụ **không đổi** (test tự so).

## Tasks

1. `plugin/StyleMatch.lrplugin/Refs.lua`:
   - `examples_list()`: tìm collection theo tên (không tạo), trả `[{photo_id, path, file_format, settings}]` (`getDevelopSettings`, chỉ đọc); không có collection → `EXAMPLES_NOT_FOUND`.
   - `example_render(photo_id, out_dir, long_edge)`: kiểm ảnh thuộc collection, export JPEG như `render_preview` nhưng **không yêu cầu ảnh đang chọn** (không đổi selection, không vào Develop); ngoài collection → `NOT_AN_EXAMPLE`.
2. `server/src/lr_style_mcp/server.py` — tool `style_examples(refresh: bool = False)`:
   - `examples_list` → với mỗi ảnh: thông số khác mặc định gọn (WB, Basic, HSL, Grading, Calibration, tên/số mask và thông số local khác 0, đặc biệt mask People/da); ảnh "sau" từ `example_render`; ảnh "trước" = file gốc khi `file_format` không phải RAW/DNG (đọc bằng `load_image`), RAW → `before: null`.
   - Cache `%LOCALAPPDATA%\lr-style-mcp\examples\<photo_id>-<sha1 thông số>.jpg` + `.json`; `refresh=true` bỏ cache.
   - Trả JSON ≤ 3.000 ký tự + **một** ảnh ghép (mỗi ví dụ một hàng trước | sau, ≤ 200 KB).
   - Ghi `%LOCALAPPDATA%\lr-style-mcp\examples\examples-summary.md` (≤ 4.000 ký tự, tiếng Anh): mỗi ví dụ vài dòng — cách xử lý da/chủ thể (mask People nào, Temp/Tint/Sat/Exposure local, HSL Orange/Red, Calibration), mức độ; đường dẫn file in trong kết quả. Skill đọc file này nếu có (31a).
   - Không cần phiên style; không ghi gì vào catalog; **không** qua cổng duyệt/ghim (chỉ đọc) nhưng vẫn giữ `operation_lock`.
3. Fake plugin: `examples_list`, `example_render` (2 ảnh tổng hợp, 1 "RAW").
4. `README.md`: cách tạo collection, tool `style_examples`, mã lỗi `EXAMPLES_NOT_FOUND`, `NOT_AN_EXAMPLE`; `pytest server/tests/test_readme.py -q`.
5. Test `server/tests/test_examples.py` (mới):
   - Fake: 2 ví dụ → 2 hàng, RAW `before: null`; lần 2 không gọi `example_render` (cache); `refresh=true` gọi lại; JSON ≤ 3.000 ký tự; ảnh ≤ 200 KB.
   - Fake: collection thiếu → `EXAMPLES_NOT_FOUND`; `example_render` ảnh ngoài collection → `NOT_AN_EXAMPLE`.
   - Fake: `examples-summary.md` được ghi, ≤ 4.000 ký tự, có một mục cho mỗi ví dụ.
   - Fake (SC5): đang có phiên style sống ghim ảnh A, người dùng chọn A → `style_examples` chạy được, không lệnh ghi nào tới plugin, ảnh đang chọn vẫn A, ghim còn (`lr_set_settings` trên ảnh B vẫn `TARGET_CHANGED`).
   - `-m lr`: `get_settings` mỗi ảnh ví dụ trước/sau tool khớp 100%; ảnh đang chọn không đổi; lần đầu ≤ 15 s cho 5 ảnh, lần sau ≤ 1 s; chạy khi có phiên style đang ghim (SC5): phiên/ghim không đổi.

## Files / modules

- `plugin/StyleMatch.lrplugin/Refs.lua`
- `server/src/lr_style_mcp/server.py`
- `server/tests/{fake_plugin.py, test_examples.py (mới)}`
- `README.md`

## Dependencies

Phase 23b (đường chọn ảnh/collection đã sửa). Không phụ thuộc phase server khác.

## Acceptance criteria

- [ ] `pytest server/tests/test_examples.py server/tests/test_readme.py -q` xanh.
- [ ] `pytest server/tests -q` xanh.
- [ ] `-m lr`: thông số ảnh ví dụ không đổi (100% key), ảnh đang chọn không đổi, lần đầu ≤ 15 s/5 ảnh, cache ≤ 1 s; SC5 đạt.
- [ ] `examples-summary.md` tồn tại sau lần chạy thật, người dùng đọc và xác nhận đúng cách mình xử lý da (ghi `eval/results.md`).

## Risks / open questions

- RAW không có "trước" (D3) → skill học từ thông số + ảnh sau; nếu người dùng muốn "trước" của RAW thì tự export một bản JPEG trước khi chỉnh và đặt cạnh (ngoài phạm vi tool).
- Ảnh ví dụ khác ánh sáng/cảnh với ảnh đang chỉnh → skill chỉ học cách xử lý da/chủ thể (mức, công cụ), không chép số.
