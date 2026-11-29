# Phase 25b — Tool `photo_qc` ngoài phiên style (cho `lr-photo-fix`)

**Cần người dùng:** smoke `-m lr` (một ảnh của mình).

## Objective

`lr-photo-fix` không có ảnh mẫu nên không có phiên style. Tool đo nhẹ `photo_qc` lưu baseline ở lần gọi đầu rồi trả cờ QC (cùng hàm của 25a) so với baseline, để Codex chứng minh "chủ thể không tối hơn, không mờ hơn lúc đầu".

## Stories / FR covered

US "sửa ảnh" (P1); FR-03, FR-08.

## Việc người dùng phải làm

- Chọn một ảnh đục/tối của mình (bản sao); để agent chạy `pytest server/tests/test_photo_qc.py -m lr -q` (gọi `photo_qc` hai lần, giữa hai lần Exposure −0,5, rồi revert); xác nhận `subject_darker` bật ở lần hai và ảnh về như cũ.

## Tasks

1. `server/src/lr_style_mcp/server.py` — tool `photo_qc(reset: bool = False, tilt: bool = False)`:
   - Render 512 ảnh đang chọn (qua `selected()`, `operation_lock`, `check_style_pin`).
   - Lần đầu cho ảnh (không có baseline trong phiên thường mở mới nhất của ảnh) hoặc `reset=true` → mở phiên thường nếu chưa có (`open_session`, snapshot), tạo mask Subject đo đạc không thông số (đường `user_regions`), lưu `start_lab` + alpha vào `<session>.qc.npz`; trả `baseline: created` + số đo lúc đầu.
   - Các lần sau → `qc_masks`/`skin_flags`/`neutral_cast`/`measure_subject_qc` của 25a so với baseline; trả `qc_blocking`, `qc_advisory`, `subject: {median_l_shift, local_contrast_ratio, darker, softer}`.
   - `tilt=true` → thêm `tilt` (hàm của phase 28; chưa có thì bỏ qua khoá này).
   - JSON ≤ 1.200 ký tự, không ảnh.
2. `README.md`: tool `photo_qc`.
3. Test `server/tests/test_photo_qc.py` (mới):
   - Fake: lần 1 `baseline: created`; lần 2 sau `lr_set_settings({'Exposure2012': -0.5})` (toy_render có Exposure) → `subject.darker: true`, `subject_darker` trong `qc_blocking`; `reset=true` → baseline mới, cờ tắt; `revert_last` gỡ mask đo + slider 100%.
   - Fake: ảnh đang chọn là ảnh mẫu → `REFERENCE_PHOTO`; phiên style của ảnh khác đang ghim → `TARGET_CHANGED`.
   - `-m lr`: như mục người dùng.

## Files / modules

- `server/src/lr_style_mcp/server.py`
- `server/tests/test_photo_qc.py` (mới)
- `README.md`

## Dependencies

Phase 25a.

## Acceptance criteria

- [ ] `pytest server/tests/test_photo_qc.py -q` xanh; `pytest server/tests -q` xanh.
- [ ] `-m lr`: `subject_darker` bật sau Exposure −0,5, tắt sau revert; revert 100%; một lần gọi ≤ 5 s.

## Risks / open questions

- Mask Subject đo đạc là một lần ghi trước điểm dừng của `lr-photo-fix` — không thông số, coi là đo đạc (QĐ của plan), `revert_last` gỡ.
