# Phase 29a — Mask môi trường một lệnh, ngân sách mask mới, curve kênh trong mask (nếu S1 GO)

**Cần người dùng:** CÓ (smoke trên LR thật; chất lượng mask chỉ kiểm được trên LR vì `toy_render` bỏ qua mask).

## Objective

Cho Codex công cụ đưa phong cách lên **môi trường** mà không chạm chủ thể (FR-12) và đủ mask để làm việc đó:
- `mask_environment`: một lệnh tạo mask "toàn ảnh trừ người", **dùng lại thành phần Subject của vòng 0** làm phần trừ (không dò AI lại).
- Ngân sách: mask vùng **không thông số** (Subject vòng 0) không tính; `MASK_LIMIT` theo S3 (D8).
- Curve theo kênh trong mask nếu S1 GO.
- Nhánh S3 NO-GO (giữ 4 mask): màu chi tiết đi qua **HSL toàn ảnh chỉ dải không có da** (Green/Aqua/Blue/Purple/Magenta), `mask_range` chỉ cho chi tiết quan trọng nhất.

## Stories / FR covered

US "so từng chi tiết" (P1); FR-12.

## Việc người dùng phải làm

- Thoát/mở lại LR nếu phase sửa Lua (curve kênh).
- Để agent chạy `pytest server/tests/test_env_masks.py -m lr -q` trên d14_1 và ảnh p2: nhìn overlay `mask_environment` trong LR (người không bị phủ); chấm OK/kém mỗi ảnh vào `eval/results.md`. Không chạm LR khi chạy.

## Tasks

1. `server/src/lr_style_mcp/server.py` — ngân sách:
   - Hằng `MASK_LIMIT` (giá trị D8 từ S3; mặc định 4 nếu S3 chưa có) thay số 4 cứng ở `mask_budget`, `check_mask_budget`, chuỗi `masks: n/…` của `style_compare`.
   - Đếm: mask trong `tool_masks` **có ít nhất một thông số local khác mặc định** (Amount 100 coi là mặc định); mask vùng của vòng 0 (`region_mask_ids`) không thông số không tính, tính khi Codex `mask_set` lên nó.
2. Tool `mask_environment(params: dict | None = None)`: một `masks_write` tạo mask gồm thành phần phủ toàn ảnh (`gradient_component` sẵn có) + bản sao thành phần Subject của mask vùng vòng 0 làm phần trừ (`MaskBlendMode 1`, `MaskValue 0`, theo S4; không có mask vùng → tạo Subject mới; S4 NO-GO → Subject `MaskInverted`). `params` như `mask_set` (miễn giới hạn bước lần đầu như M8 cũ). Đi qua `mask_session` (journal, `tool_masks`, ghim ảnh, cổng duyệt 26b, ngân sách).
3. Nếu **S1 GO**: `LOCAL_PARAMS` + `mask_set` nhận curve kênh (tên key đúng S1) dạng mảng điểm như `ToneCurvePV2012` (tăng dần, 0..255, ≥ 2 điểm); `plugin/StyleMatch.lrplugin/Masks.lua` ghi/đọc qua `masks_write`; `delete_region_masks` liệt kê curve khác mặc định. **S1 NO-GO:** bỏ bước này.
4. Fake plugin: `masks_write` nhận thành phần trừ + curve kênh (lưu, readback).
5. `README.md`: `mask_environment`, `MASK_LIMIT`, cách đếm ngân sách. Bảng ngân sách cho skill nằm ở `tool-map.md` (phase 31a) — phase này cung cấp số.
6. Test `server/tests/test_env_masks.py` (mới) + `test_masks.py`:
   - Fake: `mask_environment` tạo 1 mask, 2 thành phần, thành phần 2 là bản sao Subject vòng 0 (`MaskBlendMode 1`, `MaskValue 0`), vào `tool_masks`; trước duyệt → `NEEDS_APPROVAL`; `revert_last` xoá 100%.
   - Fake ngân sách: vòng 0 (mask Subject không thông số) + `mask_person` 2 phần + `mask_environment` + `mask_range` → đếm = 4 (không tính Subject); thêm một mask khi đã đủ `MASK_LIMIT` → `MASK_LIMIT`; `mask_set` lên mask Subject vòng 0 → đếm tăng 1.
   - Fake: curve kênh — mảng không tăng → `INVALID_ARGUMENT`; hợp lệ → readback khớp (chỉ khi S1 GO).
   - `-m lr` (d14_1, p2): người bị phủ ≤ 5%, nền phủ ≥ 90% (đo bằng `local_Exposure −4` như S4); một vòng `style_compare` với `MASK_LIMIT` mask có thông số ≤ 15 s; revert 100%.

## Files / modules

- `server/src/lr_style_mcp/server.py`
- `plugin/StyleMatch.lrplugin/Masks.lua` (curve kênh, nếu S1 GO)
- `server/tests/{fake_plugin.py, test_env_masks.py (mới), test_masks.py}`
- `README.md`

## Dependencies

Phase 23 (S1, S3, S4), phase 26 (chi tiết, `sample_xy`), phase 26b (cổng duyệt).

## Acceptance criteria

- [ ] `pytest server/tests/test_env_masks.py server/tests/test_masks.py -q` xanh; `pytest server/tests -q` xanh.
- [ ] `-m lr` d14_1: người bị phủ ≤ 5%, nền phủ ≥ 90%; p2 có số + người dùng chấm.
- [ ] `-m lr`: `style_compare` vòng ≥ 1 ≤ 15 s với `MASK_LIMIT` mask có thông số.

## Risks / open questions

- Subject của LR ôm đồ vật cầm tay → môi trường hụt; Codex bổ sung bằng `mask_range`.
- Bản sao thành phần Subject có thể cần `MaskDigest` riêng (bài học `mask_person`) → S4 quyết; NO-GO thì tạo Subject mới (tốn thêm ~8 s).
