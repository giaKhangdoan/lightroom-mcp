# Phase 16 — Lệnh plugin `region_render` (tạm chọn ảnh mẫu, mask, render, dọn, khôi phục)

**Cần người dùng:** CÓ (smoke `-m lr`, gồm bài lỗi tiêm và bài bấm giữa chừng).

## Objective

Một lệnh plugin duy nhất tạo các render cần cho bản đồ vùng (FR-02), cho cả ảnh mẫu (cần tạm chọn) và ảnh người dùng (đã được chọn). Mọi bước khôi phục — xoá mask trên ảnh mẫu, xoá mask của chính lần chạy trên ảnh người dùng khi lỗi, chọn lại ảnh người dùng — chạy trong `pcall`/finally phía Lua, nên server chết hay lỗi giữa chừng vẫn không để LR ở trạng thái sai. Lớp chặn "người dùng đã chọn ảnh B" nằm ở phase 18 (ghim ảnh), không ở đây.

## Stories covered

US4 (vùng ảnh mẫu), US5 (mask trên ảnh người dùng luôn hoàn tác được).

## Scenarios covered

S1, S2, S10, S12 (phần khôi phục; phần chặn ghi lên ảnh B ở phase 18).

## Việc người dùng phải làm

- Thoát/mở lại LR sau khi cập nhật plugin; catalog thử; chọn đúng một ảnh của mình; `LRSM_REF_DIR` có `14.jpg`, `13.jpg`.
- Chạy `pytest server/tests/test_region_render.py -m lr -q`; không chạm LR trong lúc chạy, **trừ** bài `click` (test nhắc bấm một ảnh khác khi LR đang ở ảnh mẫu).
- Bấm OK nếu hiện "No sky detected"; ghi thời gian các bài.

## Tasks

1. `plugin/StyleMatch.lrplugin/Refs.lua`: `region_render(photo_id, user_photo_id, regions, keep_masks, out_dir, long_edge=512, fail_after=nil)`:
   - **Nhánh ảnh mẫu** (`photo_id ~= user_photo_id`): ảnh người dùng phải đang là target (không thì `TARGET_CHANGED`); lưu source/selection/module (logic `select_photo` của spike), chọn ảnh mẫu, `ensureDevelop`.
     - Trước render (H4): ảnh mẫu phải **không có mask**; có (`MaskGroupBasedCorrections` không rỗng) → xoá bằng phần trong của `commands.masks_write` với `replace = {}`, kiểm rỗng; không xoá được → `REF_RESTORE_FAILED`.
   - Render nền (gọi thẳng hàm render của `Commands.lua`, không qua dispatcher).
   - Mỗi `kind` trong `regions` (`subject`, `sky`): tạo mask (dùng chung thân `mask_create` — tách thành hàm cục bộ dùng được từ `Refs.lua`, không chép), ghi id vào danh sách `created`, `setValue('local_Exposure', -4)`, **chờ develop settings đổi so với trước và ổn định hai lần đọc** (≤ 8 s, như `stable_settings` phía server), render, rồi `setValue(..., 0)` và chờ commit lại. `NO_DETECTION` cho một kind → `detected[kind]=false`, tiếp kind sau. Mọi ghi mảng mask (xoá trước render, dọn) đi qua phần trong của `commands.masks_write` (có rollback + readback), không `applyDevelopSettings` thô.
   - **Dọn (finally):**
     - Ảnh mẫu: xoá mọi mask (`masks_write` replace `{}`), kiểm **"không còn mask"** (không so với settings trước); còn → `REF_RESTORE_FAILED`.
     - Ảnh người dùng: thành công + `keep_masks=true` → giữ mask (Exposure đã về 0). **Có lỗi** → xoá các mask trong `created` của lần chạy này (H3); lỗi trả về luôn kèm `created_mask_ids` và `remaining_mask_ids` (mask chưa xoá được) trong payload lỗi.
     - Selection (chỉ khi đã đổi): khôi phục source, selection, module; kiểm `getTargetPhoto()` uuid == `user_photo_id` (≤ 3 s, thử lại); sai → `SELECTION_RESTORE_FAILED` kèm hint "Chọn lại ảnh của bạn trong Lightroom".
   - `fail_after ∈ {'select', 'mask', 'render'}`: ném lỗi giả ở bước đó (dùng cho test S1 và H3); mọi đường lỗi vẫn chạy finally.
   - Trả `{renders: {base, subject?, sky?}, detected, mask_ids, timings_ms, restored: true}`.
   - **Nhánh R4 = NO-GO:** không render, không `-4 EV`; lệnh chỉ còn nhánh ảnh người dùng: tạo mask làm việc theo `regions`, trả `mask_ids` (finally H3 giữ nguyên). Nhánh ảnh mẫu trả `UNSUPPORTED`.
   - **Nhánh R3 = NO-GO:** nhánh ảnh mẫu trả `UNSUPPORTED`; phase 17 dùng ô toàn ảnh cho ảnh mẫu.
2. `server/src/lr_style_mcp/server.py`: hàm nội bộ `render_regions(photo_id, user_photo_id, regions, keep_masks)` gọi `bridge.call('region_render', ..., timeout=60)`. Docstring: **caller phải đang giữ `operation_lock`** (hàm không tự lấy khoá); không phải tool MCP. `user_photo_id` luôn lấy từ `selected()` của caller, nên ảnh mẫu không bao giờ là `user_photo_id` (`REFERENCE_PHOTO` của phase 15). Lỗi có `created_mask_ids`/`remaining_mask_ids` → trả lên cho caller (phase 17 ghi vào `tool_masks`).
3. `server/tests/fake_plugin.py`: fake `region_render` sinh render tổng hợp (ảnh nền + bản −4 EV trong vùng mask giả), mô phỏng trễ commit 2 s (render trước commit = không hiệu ứng), `fail_after` cho cả hai nhánh, `NO_DETECTION` cho sky, mask sẵn có trên ảnh mẫu, trạng thái selection của fake.
4. `server/tests/test_region_render.py`:
   - S10 (fake): trễ commit 2 s → render mask khác render nền trong vùng mask.
   - S1 (fake, nhánh ảnh mẫu): `fail_after` mỗi bước → sau lỗi, fake đang chọn ảnh người dùng; ảnh mẫu không còn mask; không lệnh ghi nào trong lần chạy chạm ảnh thứ ba.
   - H3 (fake, nhánh ảnh người dùng): `fail_after='render'` sau khi tạo subject → mask đó bị xoá, payload lỗi có `created_mask_ids`; giả lập xoá thất bại → `remaining_mask_ids` chứa id.
   - S2/H4 (fake): ảnh mẫu có sẵn 1 mask → trước render bị xoá; sau thành công ảnh mẫu không còn mask.
   - Sky `NO_DETECTION` → `detected.sky=false`, vẫn trả subject.
   - Ảnh người dùng `keep_masks=true` → `mask_ids` trả về, Exposure mask = 0.
   - `-m lr` (LR thật): `14.jpg` và `13.jpg` (đã import qua phase 15) → render đủ, tổng ≤ 15 s mỗi ảnh mẫu (hoặc mức R4 ghi lại), ảnh mẫu sau không còn mask, ảnh chọn sau = ảnh người dùng, lặp 5 lần 5/5; `fail_after='mask'` nhánh ảnh mẫu → ảnh chọn sau = ảnh người dùng (S1); `fail_after='render'` nhánh ảnh người dùng → không còn mask thừa trong panel; bài `click` (người dùng bấm ảnh B giữa chừng) → khôi phục đúng hoặc `SELECTION_RESTORE_FAILED`, và trong lần chạy không có ghi nào lên ảnh B (chặn ghi sau đó: phase 18); ảnh người dùng `regions=['subject']` ≤ 10 s, mask còn trong panel với Exposure 0.
5. `README.md`: mã lỗi `SELECTION_RESTORE_FAILED`, `REF_RESTORE_FAILED` (nếu phase 11 chưa thêm); dặn không chạm LR khoảng 15 s ở lần `style_compare` đầu với ảnh mẫu mới.

## Files / modules

- `plugin/StyleMatch.lrplugin/{Refs.lua, Masks.lua (tách thân mask_create và phần trong masks_write thành hàm dùng chung), Commands.lua (tách hàm render nếu cần)}`
- `server/src/lr_style_mcp/server.py` (`render_regions`)
- `server/tests/{fake_plugin.py, test_region_render.py}`
- `README.md`

## Dependencies

Phase 11 (R3, R4), phase 15 (`ref_import`, `selected()` có `REFERENCE_PHOTO`).

## Acceptance criteria

- [ ] `pytest server/tests/test_region_render.py -q` xanh (S1, S2/H4, S10, H3, NO_DETECTION, keep_masks).
- [ ] `pytest server/tests/test_region_render.py -m lr -q` xanh trên LrC 13.0.1 (5/5 lần, lỗi tiêm hai nhánh, bài bấm, thời gian ≤ mức R4).
- [ ] `pytest server/tests -q` (toàn bộ fake) xanh; `test_readme.py` xanh.

## Risks / open questions

- Mỗi `setValue` thêm bước History trên ảnh người dùng (+2–3 mỗi mask); chấp nhận, ghi README.
- Request 60 s vượt timeout mặc định của bridge; chỉ lệnh này dùng timeout dài. Codex `tool_timeout_sec = 120` đủ.
- Nếu người dùng bấm ảnh B và khôi phục "thành công" theo uuid nhưng LR đổi filter/sort của grid: chỉ ảnh hưởng hiển thị; R3 ghi lại.
