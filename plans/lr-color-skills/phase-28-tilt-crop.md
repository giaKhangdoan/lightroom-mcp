# Phase 28 — Đo nghiêng và cân bằng (CropAngle / PerspectiveUpright)

**Cần người dùng:** CÓ — 3 ảnh nghiêng thử + góc đúng đo bằng công cụ Straighten của LR; smoke ghi/revert.

## Objective

Server đo độ nghiêng của ảnh cần chỉnh (numpy) ở vòng 0 và trong `photo_qc`; Codex xác nhận bằng mắt, đề xuất trong thẻ duyệt; sau duyệt áp `CropAngle` (hoặc Upright Level/Auto) rồi `style_compare(restart=true)` (D2); bảng tương ứng đã duyệt được ánh xạ lại theo `key` (26b), Codex khớp lại im lặng các dòng `decisions_unmatched`, **không dừng lần hai**. Crop bố cục chỉ đề xuất bằng lời, áp khi người dùng duyệt.

## Stories / FR covered

US "cân bằng/crop" (P2); FR-15.

## Việc người dùng phải làm

- Chọn 3 ảnh nghiêng của mình (bản sao, ≥ 1 ảnh có đường thẳng đứng kiến trúc, ≥ 1 ảnh có chân trời), đo góc đúng bằng Straighten tool của LR (ghi số, rồi **Reset** crop), ghi vào `eval/tilt_cases.json` (`{photo, truth_deg}`).
- Chạy (hoặc để agent chạy) `pytest server/tests/test_tilt.py -m lr -q`: ảnh được xoay rồi revert; nhìn LR: ảnh thẳng sau xoay, không viền trắng; sau revert về như cũ.

## Tasks

1. `server/src/lr_style_mcp/style.py` — `measure_tilt(lab)` (hàm thuần): Sobel trên L của render 1024 (`scipy.ndimage.sobel`), histogram hướng có trọng số độ lớn trong ±10° quanh dọc/ngang (bin 0,1°), median có trọng số; `confidence` = tỉ lệ năng lượng cạnh trong dải; trả `{deg, confidence, axis}` hoặc `None` khi `confidence` dưới ngưỡng (hằng số, chỉnh trên ảnh tổng hợp + 3 ca thật).
2. `server/src/lr_style_mcp/server.py`: `style_compare` vòng 0 và `photo_qc` trả `tilt` (dùng render 1024 sẵn có của vòng 0; `photo_qc` render 1024 chỉ khi cần đo nghiêng — tham số `tilt=true`).
3. Theo S2 của phase 23:
   - **GO:** `plugin/StyleMatch.lrplugin/keys.json` thêm `CropAngle` (−45..45, step 0,01) và `PerspectiveUpright` (0..5, step 1) theo đúng dấu/tên S2 đo; `server/tests/data/keys-toy.json` cập nhật; `step_size` không giới hạn hai key này. Trong phiên style: chỉ ghi được **sau duyệt** (cổng 26b) và **trước mọi ghi khác của giai đoạn**; ghi xong server đặt `state['needs_restart'] = True` → mọi tool ghi khác trả `INVALID_ARGUMENT` + hint "call style_compare(restart=true) after rotating" tới khi restart (xoay làm hỏng bản đồ vùng và nhãn chi tiết).
   - **NO-GO:** không thêm key; `tilt` chỉ để đề xuất, skill nhắc người dùng tự xoay rồi Codex `restart=true`.
4. Fake plugin (`server/tests/fake_plugin.py`): nhận hai key mới (chỉ lưu giá trị; `toy_render` xoay ảnh theo `CropAngle` bằng `scipy.ndimage.rotate` để test đo lại ≈ 0).
5. `README.md`: mục cân bằng; mã lỗi mới nếu có.
6. Test `server/tests/test_tilt.py` (mới):
   - Ảnh tổng hợp có cột dọc và chân trời xoay {−3, −1, −0,5, 0, +0,7, +2}° → |sai số| ≤ 0,2°; ảnh nhiễu không cạnh → `None`.
   - Fake: vòng 0 có `tilt`; ghi `CropAngle` trước duyệt → `NEEDS_APPROVAL`; sau duyệt, trước ghi khác → ok; ghi `lr_set_settings` khác khi `needs_restart` → `INVALID_ARGUMENT`; sau `style_compare(restart=true)`: `approved` giữ, danh sách `elements` mới có cùng tập `key` cho chi tiết > 5% diện tích, `decisions` ánh xạ lại ≥ 90%, ghi được.
   - Fake (SC3): sau xoay + restart + vài ghi, `revert_last` khôi phục `CropAngle`, slider, mask 100%.
   - `-m lr`: đọc `eval/tilt_cases.json`, đo 3 ảnh → |sai số| ≤ 0,5° trên 3/3; ghi `CropAngle = −deg` (theo dấu S2), render, đo lại |nghiêng| ≤ 0,3°; revert 100%.

## Files / modules

- `server/src/lr_style_mcp/{style.py, server.py}`
- `plugin/StyleMatch.lrplugin/keys.json`, `server/tests/data/keys-toy.json`, `server/tests/fake_plugin.py`
- `server/tests/test_tilt.py` (mới), `eval/tilt_cases.json` (mới, người dùng điền)
- `README.md`

## Dependencies

Phase 23 (S2). Phase 25b (`photo_qc`, hàm QC của 25a) cho đường ngoài phiên style. Phase 26b (cổng duyệt, khớp lại `decisions` theo `key`).

## Acceptance criteria

- [ ] `pytest server/tests/test_tilt.py -q` xanh: sai số ≤ 0,2° trên 6 góc tổng hợp, `None` cho ảnh không cạnh.
- [ ] `-m lr`: sai số ≤ 0,5° trên 3/3 ảnh nghiêng thật (spec US P2); sau xoay nghiêng còn ≤ 0,3°; sau xoay + `restart=true` vòng 0 chạy được; revert 100% (SC3).
- [ ] `pytest server/tests -q` xanh.
- [ ] Đo nghiêng thêm ≤ 100 ms cho render 1024 (đo trong test).

## Risks / open questions

- Ảnh không có đường thẳng (chân dung nền mờ) → `None`, không đề xuất.
- Ống kính góc rộng: đường dọc hội tụ → median lệch; Upright Auto tốt hơn CropAngle — skill chọn theo `axis` và nhìn ảnh.
- `CropAngle` có thể không tự thu crop (S2) → viền trắng; nếu vậy phase chỉ đề xuất (nhánh NO-GO).
