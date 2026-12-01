# Phase 23b — Sửa `SELECTION_FAILED` của p5 (vòng 0 trên ảnh mẫu PNG)

**Cần người dùng:** CÓ (chạy lại vòng 0 của p5 trên LR thật).

## Objective

Ở phase 22, p5 (`IMG_6431.png` → `p09_IMG_6420.png`) không có phiên style vì `style_compare` vòng 0 trả `SELECTION_FAILED` khi chuyển sang ảnh mẫu; Codex lùi về `match_style`. Phase này sửa nguyên nhân gốc theo workflow `fix` (root-cause gate trước khi sửa, test hồi quy sau), dựa trên log S6 của phase 23. **Cổng:** vòng 0 của p5 chạy sạch một lần trên LR thật.

## Stories / FR covered

US "chép phong cách" (P1: cặp p5 phải chạy được để chấm 5 cặp); nền cho FR-17 (cùng đường chọn ảnh/collection).

## Việc người dùng phải làm

- Gửi log S6 (phase 23) nếu chưa gửi.
- Sau khi agent sửa: cài plugin mới, **thoát và mở lại LR**, chọn `p09_IMG_6420.png`, chạy `pytest server/tests/test_region_render.py -m lr -k p5 -q` (hoặc nhờ Codex gọi `style_compare` vòng 0 với `IMG_6431.png`); không chạm LR khi chạy; xác nhận ảnh đang chọn sau khi xong vẫn là ảnh của mình; rồi yêu cầu hoàn tác.

## Tasks

1. Chạy skill `fix` với bằng chứng S6: ghi giả thuyết (vd. định dạng PNG/tên file, `findPhotoByPath` không khớp đường dẫn chuẩn hoá, collection chưa có ảnh khi `setActiveSources`, thời gian chờ `getTargetPhoto` ≤ 5 s không đủ) và xác nhận/bác bỏ từng cái bằng log trước khi sửa.
2. Sửa tại gốc trong `plugin/StyleMatch.lrplugin/Refs.lua` (`select_photo`/`ref_import`) hoặc `server/src/lr_style_mcp/refs.py` (`ref_copy`, chuẩn hoá đường dẫn) — chỉ chỗ có bằng chứng.
3. Test hồi quy: `server/tests/fake_plugin.py` tái hiện điều kiện gây lỗi (vd. ảnh mẫu PNG, đường dẫn khác hoa/thường, collection trễ); `server/tests/test_region_render.py` hoặc `test_refs.py` có test fail trước sửa, xanh sau sửa.
4. Mã lỗi/README chỉ đổi nếu hành vi người dùng thấy đổi.

## Files / modules

- `plugin/StyleMatch.lrplugin/Refs.lua` và/hoặc `server/src/lr_style_mcp/refs.py`
- `server/tests/{fake_plugin.py, test_region_render.py hoặc test_refs.py}`

## Dependencies

Phase 23 (S6). Chặn phase 30 và 33.

## Acceptance criteria

- [x] Ghi chú root cause (1–3 dòng, có dẫn log S6) trong `plans/lr-color-skills/spike.md` dòng S6.
- [x] Test hồi quy mới fail trên code cũ (agent ghi lại output) và xanh sau sửa; `pytest server/tests -q` xanh.
- [x] **Cổng:** trên LR thật, vòng 0 của p5 chạy sạch một lần (không `SELECTION_FAILED`, `restored: true`, ảnh đang chọn đúng ảnh người dùng); `revert_last` 100%.

## Kết quả nghiệm thu (2026-12-01)

- Root cause có log S6 và test Lua production đỏ→xanh; xem dòng S6 và mục phase 23b trong `spike.md`.
- Full suite: 455 passed, 1 fail tốc độ analyze (194,97 ms > 150 ms); chạy lại riêng 1 passed,
  giữ nguyên ngưỡng theo AGENTS.md. Kiểm tra tập trung trước chốt: 68 passed (7,43 s),
  gồm Lua, ba ranh giới timestamp hoàn tác, lifecycle và test tốc độ analyze.
- LR thật, plugin 0.5.19: `test_real_p5_round_zero` → 1 passed, 4 deselected (42,06 s);
  vòng 0 sạch, `restored=true`, `revert_last` settings/masks 100%, differences rỗng,
  `selection_ok=true`, `exact=true`; người dùng xác nhận vẫn chọn đúng p5.
- Composite `spike/out/lr-color/p5-round0.jpg` đã được xem: đủ ba khung mẫu/hiện tại/đích,
  dải màu và biểu đồ gamut. Đây là nghiệm thu luồng vòng 0/hoàn tác, không chấm chất lượng phối màu.
- Test hồi quy dùng `spike/test_refs_diagnostics.py` chạy trực tiếp Lua, thay mở rộng fake Python
  vốn không thực thi logic selection Lua. Thêm sửa tối thiểu blocker timestamp trùng ở `revert_last`
  và hồi quy ranh giới vì blocker này làm hỏng tiêu chí hoàn tác 100% của phase.

## Risks / open questions

- Nếu S6 không tái hiện được trong 3 lượt: ghi "không tái hiện", thêm log lâu dài ở nhánh lỗi, cổng vẫn là một lượt p5 chạy sạch.
