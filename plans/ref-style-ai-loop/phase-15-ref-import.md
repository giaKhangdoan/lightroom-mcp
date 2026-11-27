# Phase 15 — Bản sao hash, import ảnh mẫu, chặn ghi vào ảnh mẫu

**Cần người dùng:** CÓ (smoke `-m lr`).

## Objective

Đưa ảnh mẫu vào catalog đúng một lần mỗi nội dung (FR-02): server chép thành bản sao đặt tên theo sha1, plugin import vào collection "Style Match – references" và dùng lại các lần sau. Ảnh mẫu không bao giờ là đích của tool ghi: kiểm **một chỗ**, trong hàm `selected()` của server (`REFERENCE_PHOTO`). Nếu R2 = NO-GO, phase này chỉ còn phần bản sao hash + guard và trả `UNSUPPORTED` cho import (nhánh không vùng ảnh mẫu).

## Stories covered

US4 (nền: vùng của ảnh mẫu), US5 (không ghi nhầm ảnh mẫu).

## Scenarios covered

S1 (không tool ghi nào nhắm ảnh mẫu), S3 (import trùng), S4 (catalog ngoài allowlist; nửa XMP là rủi ro còn lại được chấp nhận).

## Việc người dùng phải làm

- Thoát/mở lại LR sau khi cập nhật plugin; catalog thử; chọn đúng một ảnh của mình.
- Chạy `pytest server/tests/test_refs.py -m lr -q`; khi test nhắc, mở catalog ngoài allowlist rồi mở lại catalog thử; khi test nhắc, chọn ảnh mẫu trong collection rồi chọn lại ảnh của mình.
- Nhìn collection "Style Match – references" trong Library sau test: đúng một ảnh mỗi ảnh mẫu.

## Tasks

1. `server/src/lr_style_mcp/refs.py` (mới, nhỏ):
   - `refs_dir()` = `%LOCALAPPDATA%\lr-style-mcp\refs` (theo kiểu `session.directory()`).
   - `ref_copy(path) -> (sha1, copy_path)`: sha1 của bytes gốc; nếu `<sha1>.jpg` chưa có: mở bằng đường đã có trong `imaging.load_image` (ICC → sRGB, `exif_transpose`) nhưng **độ phân giải gốc**; lưu JPEG q95 `subsampling=0`, không EXIF orientation, ghi qua file tạm rồi `os.replace`. Lỗi đọc → mã `REF_*` đã có.
   - `is_reference(path)`: `path` rỗng/`None` (ảnh không có đường dẫn) → `False`; còn lại so tiền tố `refs_dir()` không phân biệt hoa thường, sau `os.path.normcase(os.path.abspath(...))`.
2. `plugin/StyleMatch.lrplugin/Refs.lua` (từ spike 11): hoàn thiện `ref_import(path, refs_dir)`: `path` phải nằm trong `refs_dir` (so tiền tố không phân biệt hoa thường) → không thì `INVALID_ARGUMENT`; `findPhotoByPath` → dùng lại (và thêm lại vào collection nếu người dùng đã gỡ khỏi collection); không thì `addPhoto` trong `h.write` (allowlist trước mọi ghi); `createCollection(..., nil, true)` + `addPhotos`; trả `{photo_id, reused}`. Không đổi selection. Lỗi addPhoto → `REF_IMPORT_FAILED` kèm thông điệp LR. **Không** có guard ảnh mẫu phía Lua.
3. `plugin/StyleMatch.lrplugin/Commands.lua` `get_selected_photo`: trả thêm `path = sourcePath` (đã có biến này).
4. `server/src/lr_style_mcp/server.py`:
   - `selected(timeout=None)` (hàm duy nhất lấy ảnh đang chọn; thêm tham số `timeout` truyền xuống `bridge.call`): `refs.is_reference(photo.get('path'))` → `BridgeError('REFERENCE_PHOTO', hint='Chọn ảnh của bạn, không chọn ảnh trong collection Style Match – references')`. `match_style` hiện gọi thẳng `bridge.call('get_selected_photo', timeout=...)` (server.py ~dòng 301) → **đổi sang `selected(timeout=...)`** (phase 18 thêm `check_style_pin` ngay sau). Sau phase này mọi tool ghi (`lr_set_settings`, `match_style`, `mask_*`, `add_light`, `revert_last`) và tool đọc đều lấy ảnh qua `selected()`; grep `get_selected_photo` trong `server.py` chỉ còn trong `selected()`. Không thêm kiểm ở chỗ khác.
   - `ensure_reference(path) -> (sha1, ref_photo_id)` = `ref_copy` + ping kiểm `catalog_allowed` (`CATALOG_NOT_ALLOWED` khi không) + `ref_import`. Docstring: caller giữ `operation_lock`.
5. `server/tests/fake_plugin.py`: `ref_import` (bảng đường dẫn → uuid, collection, `catalog_not_allowed`), `get_selected_photo` trả `path`.
6. `server/tests/test_refs.py`:
   - S3: cùng bytes, hai tên file khác nhau → một sha1, một bản sao, fake nhận `ref_import` trả `reused=true` lần hai; số ảnh trong fake catalog không tăng.
   - S4: `catalog_not_allowed` → `ensure_reference` trả `CATALOG_NOT_ALLOWED`, fake không có ảnh/collection mới.
   - S1: fake chọn ảnh có `path` trong `refs_dir()` rồi gọi `lr_set_settings`, `mask_create`, `match_style`, `add_light` → `REFERENCE_PHOTO`, fake không nhận lệnh ghi nào.
   - `is_reference` đúng với khác hoa thường và dấu `/` vs `\`; `is_reference(None)` và `is_reference('')` → `False` (fake trả ảnh không có `path` → tool chạy bình thường).
   - `match_style` khi fake chọn ảnh mẫu → `REFERENCE_PHOTO` (chứng minh đã đi qua `selected()`).
   - Bản sao: ảnh PNG có ICC Display P3 + EXIF orientation 6 → bản sao là JPEG sRGB đã xoay, kích thước = gốc xoay; đường dẫn tiếng Việt OK.
   - `ref_import` với path ngoài thư mục refs → `INVALID_ARGUMENT`.
   - `-m lr`: import `14.jpg` hai lần (lần hai bằng tên khác) → một ảnh trong collection; selection trước = sau; trên catalog ngoài allowlist → `CATALOG_NOT_ALLOWED`; chọn ảnh mẫu trong LR rồi `lr_set_settings` → `REFERENCE_PHOTO`.
7. `README.md`: mục "Ảnh mẫu trong catalog": vì sao ở lại, cách dọn (collection → Ctrl+A → Remove from Catalog), thư mục `%LOCALAPPDATA%\lr-style-mcp\refs` lớn dần theo số ảnh mẫu (xoá được khi đã gỡ ảnh khỏi catalog; xoá thì lần sau import lại và tính lại vùng); nhắc tắt XMP auto-write (không kiểm được qua SDK); mã lỗi `REFERENCE_PHOTO`, `REF_IMPORT_FAILED`.

## Files / modules

- `server/src/lr_style_mcp/{refs.py (mới), server.py}`
- `plugin/StyleMatch.lrplugin/{Refs.lua, Commands.lua (get_selected_photo trả path)}`
- `server/tests/{fake_plugin.py, test_refs.py}`
- `README.md`

## Dependencies

Phase 11 (R2). Có thể làm song song với 14.

## Acceptance criteria

- [ ] `pytest server/tests/test_refs.py -q` xanh (S1, S3, S4, `is_reference`, bản sao, path ngoài refs).
- [ ] `pytest server/tests/test_refs.py -m lr -q` xanh trên LrC 13.0.1; collection có đúng một ảnh mỗi ảnh mẫu (người dùng xác nhận).
- [ ] `pytest server/tests -q` (toàn bộ fake) xanh; `test_readme.py` xanh với mã lỗi mới.

## Risks / open questions

- `findPhotoByPath` có thể phân biệt hoa thường khác Windows (Automaat ghi nhận lỗi va chạm hoa thường); bản sao luôn tên sha1 chữ thường nên tránh được.
- Người dùng tự chép ảnh vào thư mục `refs` rồi import: cũng bị coi là ảnh mẫu (`REFERENCE_PHOTO`); chấp nhận, ghi README.
