# Phase 14 — Mở rộng thông số local của mask theo spike R1

**Cần người dùng:** CÓ (smoke `-m lr` ngắn).

## Objective

Cho `mask_set` nhận mọi thông số local mà R1 chứng minh đọc/ghi được trên LrC 13.0.1 (FR-06), ưu tiên Hue, Whites/Blacks, phủ màu (ToningHue/ToningSaturation), Texture, Amount, với biên và step thật từ spike. Thông số R1 NO-GO thì không thêm.

## Stories covered

US3 (công cụ hoà chủ thể: giảm rực, ngả màu, phủ nhẹ).

## Scenarios covered

Không có CRITICAL/HIGH trực tiếp (hỗ trợ S7: chỉnh chủ thể có kiểm soát).

## Việc người dùng phải làm

- Thoát/mở lại LR sau khi cập nhật plugin; catalog thử; chọn đúng một ảnh có người.
- Chạy `pytest server/tests/test_masks.py -m lr -q -k local_params`; nhìn panel Masking xác nhận giá trị hiện đúng.

## Tasks

1. `server/src/lr_style_mcp/server.py` `LOCAL_PARAMS`: thêm các tham số R1 = GO với tên thân thiện → tên SDK + biên thật, dự kiến: `Hue → local_Hue`, `Whites → local_Whites`, `Blacks → local_Blacks`, `Texture → local_Texture`, `ColorHue → local_ToningHue`, `ColorSaturation → local_ToningSaturation`, `Amount → local_Amount`. Biên lấy từ `spike.md` R1 (không đoán). `number_in` đã có kiểm biên; giữ "ngoài biên → lỗi, không cắt ngầm".
2. `plugin/StyleMatch.lrplugin/Masks.lua` `mask_set`: bảng `limits` đổi từ "giá trị tuyệt đối tối đa" sang `{min, max, step}` theo R1 (vd. `local_ToningHue` có thể là 0–360, `local_Amount` có thể 0–200); `differs()` dùng step từ bảng thay vì "0,01 cho exposure, còn lại 1".
3. `server/tests/fake_plugin.py`: fake `mask_set` nhận cùng bảng (đọc từ một chỗ chung nếu fake đang chép bảng, tránh hai bản lệch nhau).
4. `server/tests/test_masks.py`:
   - Fake: mỗi tham số mới nhận giá trị trong biên, trả `values`; giá trị ngoài biên (min − 1, max + 1, NaN, bool) → lỗi, fake không nhận lệnh; tên lạ → lỗi.
   - Fake: tham số có step lẻ (theo R1) đọc lại khớp trong step/2.
   - `-m lr` (`local_params`): tạo mask subject, đặt mỗi tham số mới một giá trị khác 0 trong biên, đọc lại khớp; settings ổn định sau `stable_settings`; xoá mask; ≤ 20 s cả bài.
5. `README.md`: bảng tham số mask cập nhật (tên, biên, ý nghĩa ngắn).

## Files / modules

- `server/src/lr_style_mcp/server.py` (`LOCAL_PARAMS`)
- `plugin/StyleMatch.lrplugin/Masks.lua` (`mask_set`)
- `server/tests/{fake_plugin.py, test_masks.py}`
- `README.md`

## Dependencies

Phase 11 (R1). Độc lập với 12/13/15.

## Acceptance criteria

- [ ] `pytest server/tests/test_masks.py -q` xanh (fake, gồm ca biên/step mới).
- [ ] `pytest server/tests/test_masks.py -m lr -q -k local_params` xanh trên LrC 13.0.1; người dùng xác nhận giá trị hiện đúng trong panel.
- [ ] Chỉ tham số R1 = GO có trong `LOCAL_PARAMS`; mỗi tham số có biên trích từ `spike.md`.
- [ ] `pytest server/tests/test_readme.py -q` xanh.

## Risks / open questions

- `local_Hue` có thể có thang khác UI (±30° hay ±100). Biên/step phải lấy từ R1; nếu getRange không đọc được và readback không rõ → NO-GO, không thêm.
- `local_Amount` có thể chỉ áp cho mask đang chọn và đổi mọi thông số theo tỉ lệ; chỉ thêm nếu R1 cho thấy readback ổn định.
