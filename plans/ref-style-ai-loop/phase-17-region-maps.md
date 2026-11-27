# Phase 17 — Bản đồ vùng phía server: alpha, cache ảnh mẫu, mask vùng của ảnh người dùng

**Cần người dùng:** CÓ (smoke `-m lr`).

## Objective

Biến các render của `region_render` thành bản đồ vùng mềm (alpha) cho cả hai ảnh, kèm độ tin cậy (FR-02). Ảnh mẫu: cache theo sha1 nên chỉ tốn thời gian một lần. Ảnh người dùng: mask Subject (+ Sky) được tạo **một lần ở vòng 0**, trong phiên mà caller (phase 18) vừa mở, ghi vào `tool_masks` và giữ làm mask làm việc, tính vào trần ≤ 4 mask. Vùng không được tính lại giữa phiên.

## Stories covered

US4, US5 (mask vùng nằm trong phiên, revert xoá được), US1.

## Scenarios covered

S3 (lần hai dùng cache), S5 (không phát hiện subject/sky), S9 (trần 4 mask).

## Việc người dùng phải làm

- Catalog thử, chọn đúng một ảnh có người; `LRSM_REF_DIR` có `14.jpg`, `13.jpg`.
- Chạy `pytest server/tests/test_region_maps.py -m lr -q`; không chạm LR khi chạy.
- Nhìn các alpha PNG lưu trong `%TEMP%\lr-style-mcp\debug\` (chỉ khi `LRSM_DEBUG_REGIONS=1`) và xác nhận hợp lý.

## Tasks

1. `server/src/lr_style_mcp/refs.py`: `reference_regions(sha1, ref_photo_id, user_photo_id, regions)` (docstring: caller giữ `operation_lock`):
   - Cache `refs_dir()/<sha1>-<kinds sắp xếp>.npz` gồm alpha mỗi kind (512 px), `confidence`, `detected`. Có cache → trả luôn, không gọi plugin (S3).
   - Không có: `render_regions(ref, user, regions, keep_masks=False)` → `style.region_alpha(base, masked)` mỗi kind → lưu npz (file tạm + `os.replace`) → xoá file render.
   - Kind không phát hiện → không có alpha, `confidence[kind] = 'none'`.
   - R2/R3 NO-GO, import lỗi, hoặc `UNSUPPORTED` → trả `None` (ô toàn ảnh) kèm lý do, không làm hỏng vòng 0.
2. `server/src/lr_style_mcp/server.py`: `user_regions(photo, session_path, data, regions)` (docstring: caller giữ `operation_lock`; caller là `style_compare` vòng 0 và đưa vào phiên của vòng 0 — phiên mới từ `open_session`, hoặc cùng file phiên khi người dùng yêu cầu vòng 0 lại trên cùng ảnh (phase 18, mask vùng cũ đã được xoá) — hàm này **không** gọi `mask_session` và không tự chọn phiên):
   - **Trần ≤ 4 mask** qua một hàm `mask_budget(data, adding)` = `len(tool_masks)` + số mask sắp thêm; vượt → `MASK_LIMIT`. Cùng hàm áp cho `mask_create` và **`add_light`** khi phiên hiện tại là phiên phong cách.
   - Đánh dấu `masks_touched=True`, lưu file phiên **trước** lệnh (như `mask_operation`); gọi `render_regions(user, user, regions, keep_masks=True)`; thành công → thêm `mask_ids` vào `tool_masks`. Lỗi có `created_mask_ids`/`remaining_mask_ids` (phase 16) → thêm `remaining_mask_ids` vào `tool_masks` rồi mới trả lỗi (mask sót luôn hoàn tác được). `stable_settings` → `last_written_settings`; lưu file phiên.
   - Alpha của ảnh người dùng tính **một lần** và lưu `<session>.regions.npz` cạnh file phiên, kèm `region_mask_ids`. Không có khoá crop, không tính lại.
   - Hàm `current_regions(data)` cho các vòng sau: đọc npz; nếu một id trong `region_mask_ids` không còn trong `tool_masks` (Codex đã xoá mask vùng) → trả `None` + `confidence: 'none'` + `hint: 'region masks changed; start a new round 0 (restart=true) if regions are needed'`.
   - **Nhánh R4 = NO-GO:** `region_render` chỉ tạo mask làm việc; không render, không alpha, không npz; số đo dùng `regions=None` cho cả hai ảnh; `reference_regions` luôn trả `None`.
3. `server/tests/fake_plugin.py`: đếm số lần `region_render` để kiểm cache.
4. `server/tests/test_region_maps.py`:
   - S3: gọi `reference_regions` hai lần (lần hai với tên file khác, cùng bytes) → plugin nhận `region_render` đúng một lần.
   - Alpha từ fake khớp mask giả: IoU (ngưỡng 0,5) ≥ 0,9.
   - S5: fake `NO_DETECTION` cho subject → `confidence.subject='none'`; `style.region_weights` với dict rỗng → vùng `all`, không lỗi.
   - S9: phiên có 3 `tool_masks` + yêu cầu `['subject','sky']` → `MASK_LIMIT`, fake không nhận `region_render`; phiên phong cách có 4 mask → `add_light` và `mask_create` → `MASK_LIMIT`.
   - Phiên: sau `user_regions`, file phiên có `tool_masks` = mask_ids, `masks_touched=True`, `last_written_settings` = lần đọc ổn định; `revert_last` (fake) xoá đúng các mask này.
   - H3: fake lỗi sau khi tạo mask và xoá thất bại → id nằm trong `tool_masks`; `revert_last` xoá được.
   - Xoá mask vùng sau vòng 0 → `current_regions` trả `None` + hint, không gọi plugin.
   - `-m lr`: `14.jpg` lần đầu ≤ 15 s, lần hai ≤ 1 s; ảnh người dùng subject ≤ 10 s; mask có trong panel; `revert_last` sau đó khôi phục 100% slider + mask.
5. `README.md`: mã `MASK_LIMIT`; ghi rõ `add_light` tính vào trần 4 mask trong phiên phong cách.

## Files / modules

- `server/src/lr_style_mcp/{refs.py, server.py}`
- `server/tests/{fake_plugin.py, test_region_maps.py}`
- `README.md`

## Dependencies

Phase 12 (`region_alpha`, `region_weights`), phase 16 (`region_render`).

## Acceptance criteria

- [ ] `pytest server/tests/test_region_maps.py -q` xanh (S3, S5, S9, phiên, H3, mask vùng bị xoá).
- [ ] `pytest server/tests/test_region_maps.py -m lr -q` xanh trên LrC 13.0.1 (thời gian như trên, revert 100%).
- [ ] `pytest server/tests -q` xanh; `test_readme.py` xanh.

## Risks / open questions

- Cache ảnh mẫu không biết LR đổi model AI mask; chấp nhận (xoá thư mục `refs` để làm lại, ghi README).
- Người dùng crop lại giữa phiên → alpha vòng 0 lệch hình; chấp nhận (bộ luật dặn không crop giữa phiên; vòng 0 mới nếu cần).
