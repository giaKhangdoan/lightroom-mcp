# Phase 08 — Mask AI, vệt sáng và khôi phục mask (`mask_*`, `add_light`, revert mask)

**Cần người dùng:** CÓ (xem "Việc người dùng phải làm").

## Objective

Cho AI tạo và chỉnh mask theo vùng (FR-09) và, nếu spike cho phép, thêm Radial/Linear Gradient có toạ độ (FR-10). Mở rộng `revert_last` để khôi phục cả mask (phần mask của US6). Phần nào SDK không làm được trả `UNSUPPORTED` có giải thích, không làm treo plugin.

## Stories covered

US4, US5 (có điều kiện), US6 (phần mask).

## Scenarios covered

#1, #20, #24, #26, #28, #34.

## Việc người dùng phải làm

- Model AI masking đã tải (phase 01); catalog thử; thoát/mở lại LR sau mỗi lần sửa plugin.
- Chọn đúng một ảnh; đóng mọi hộp thoại trước khi chạy; bấm OK nếu LR bật "No sky detected".
- Nhìn panel Masking và vị trí gradient trên ảnh khi test hỏi; một lần thoát/mở lại LR giữa phiên theo hướng dẫn test.

## Tasks

1. `plugin/StyleMatch.lrplugin/Masks.lua`, các lệnh (đều có `photo_id` tra bằng `findPhotoByUuid`, đều qua guard catalog và token, đều gọi `ensureDevelop` từ phase 04, #34):
   - `mask_create(photo_id, kind)`: `kind ∈ {subject, sky, background}`; `people` → `UNSUPPORTED` (ghi đè spec #8). Kiểm hàm SDK tồn tại (`createNewMask`, `getAllMasks`, `selectMask`). Diff `getAllMasks()` trước/sau, poll 0,25 s tới 30 s. Không có mask mới → `NO_DETECTION` với hint "bấm OK trong Lightroom nếu có hộp thoại". Trả `mask_id` (và tên nếu đặt được).
   - `mask_set(photo_id, mask_id, params)`: chỉ nhận Exposure, Contrast, Highlights, Shadows, Temp, Tint, Saturation, Clarity, Dehaze → `local_*`; Exposure ±4, còn lại ±100 (Temp/Tint là ±100, không phải Kelvin); ngoài biên → lỗi, không cắt ngầm. `selectTool("masking")` + `selectMask` + `setValue`, đọc lại bằng `getValue`.
   - `mask_list(photo_id)`: mọi mask (kể cả của người dùng, #26) với `mask_id`, loại, tên.
   - `mask_delete(photo_id, mask_id)`: plugin chỉ xoá; server chỉ cho xoá mask có trong danh sách mask do tool tạo của phiên → mask khác `NOT_OWNED`.
   - Lệnh nội bộ `masks_write(photo_id, {append: entry} | {replace: corrections})` (chỉ khi D1 d2 GO, kể cả d2 sau vòng JSON): `append` → plugin tự đọc mảng hiện tại, nối entry mới **trong Lua** rồi ghi (mảng cũ không đi qua Python); `replace` → ghi cả mảng, chỉ revert dùng. Sau ghi: poll `getDevelopSettings` 3 s, lệch → ghi lại mảng cũ (giữ trong Lua) và trả `GRADIENT_WRITE_FAILED`. Không có tool MCP nào gửi thẳng vào lệnh này; chỉ `add_light` (`append`) và revert mask (`replace`) gọi nó.
2. Tool MCP tương ứng trong `server.py`, đi qua khoá (`BUSY`, #24) và phiên (phase 07: gắn phiên còn mở/done của cùng catalog + ảnh chỉ khi settings hiện tại khớp `last_written_settings`, nếu không thì mở phiên mới kèm snapshot). Sau mỗi lệnh ghi mask: **poll tới khi settings ổn định** (hai lần đọc liền nhau giống nhau, timeout 8 s), rồi đọc lại toàn bộ settings → cập nhật `last_written_settings`; thêm mask vào `tool_masks` của file phiên.
3. `add_light(kind, x, y, size|angle, feather, exposure, temp, tint)`: kiểm schema ở server **trước** khi gửi: `kind ∈ {radial, linear}`, `x, y ∈ [0,1]`, `feather ∈ [0,100]`, `exposure ∈ [-4,4]`, `temp, tint ∈ [-100,100]`; sai → lỗi schema, không cắt biên (#28). Phần còn lại theo nhánh D1.
4. **Revert mask** (mở rộng `revert_last` phase 07): sau khi khôi phục toàn ảnh, xử lý mask theo nhánh D3/D1 dưới đây; báo `masks_restored: 100% | partial` và danh sách khác biệt.

## Nhánh theo spike

- **D6 theo từng kind:** kind nào spike tạo được + đặt được local params → P1. Kind nào không → `mask_create` trả `UNSUPPORTED` cho kind đó. Cả ba đều không được → US4 xuống P2, phase này chỉ còn task 3–4.
- **D6 định danh mask:** `mask_id` giữ nguyên qua rời Develop và restart LR → `tool_masks` lưu id. Không giữ được → đặt tên `AI-{kind}-{n}` khi tạo và khớp mask theo tên (#26); nếu cũng không đặt được tên → `mask_delete`/revert chỉ dùng được trong cùng lần mở LR, ghi rõ trong README.
- **D6 thời gian:** lần đầu ≤ 30 s, lần sau ≤ 5 s là mục tiêu. Lần đầu > 30 s → timeout request mask nâng lên mức đo được + 10 s, ghi README.
- **D1 = GO (d1–d4 đạt trên 13.x):** `add_light` đổi toạ độ từ khung ảnh đã crop sang khung gốc (crop + `CropAngle` + orientation); server dựng **chỉ entry mới** (giá trị local theo thang lưu, ví dụ `LocalExposure2012 = exposure/4`) và gọi `masks_write(photo_id, {append: entry})`; mọi entry cũ được plugin giữ nguyên.
- **D1 = NO-GO:** không có `masks_write`. Tool `add_light` vẫn đăng ký, kiểm schema như trên, rồi trả `UNSUPPORTED` kèm mô tả bằng lời gradient cần vẽ tay (loại, vị trí %, kích thước, thông số) để AI hướng dẫn người dùng. US5 ghi là P2 trong README.
- **Revert mask — D3 = GO cho mask:** snapshot của phase 07 đã khôi phục mask; chỉ kiểm lại mảng mask khớp `start_settings`.
- **Revert mask — D3 = NO-GO, D1 d2 = GO (cả sau vòng JSON):** `masks_write(photo_id, {replace: start_settings.MaskGroupBasedCorrections})`.
- **Revert mask — cả hai NO-GO:** `mask_delete` từng mask trong `tool_masks`, báo `masks_restored: partial` (chỉnh của tool lên mask có sẵn của người dùng không hoàn tác được); tiêu chí US6 phần mask hạ xuống mức này (người dùng đã chấp nhận 2026-11-25), ghi trong `spike.md`.

## Files / modules

- `plugin/StyleMatch.lrplugin/{Masks.lua, Commands.lua (đăng ký lệnh)}`
- `server/src/lr_style_mcp/{server.py, session.py}`
- `server/tests/{fake_plugin.py (thêm mask), test_masks.py}`

## Dependencies

Phase 07 (phiên, khoá, revert toàn ảnh). Spike D1, D3, D6.

## Acceptance criteria

`pytest server/tests/test_masks.py -q` (fake):
- [ ] `add_light(x=1.5)`, `feather=-1`, `kind="spot"` → lỗi schema, fake không nhận lệnh nào (#28).
- [ ] `mask_create("people")` → `UNSUPPORTED`; kind không hỗ trợ theo D6 → `UNSUPPORTED` có giải thích (#20).
- [ ] Đổi ảnh đang chọn trước `mask_set` → `TARGET_CHANGED`, mask của ảnh mới không đổi (#1).
- [ ] `catalog_not_allowed` → `mask_create`, `mask_set`, `add_light` đều trả `CATALOG_NOT_ALLOWED`.
- [ ] `mask_delete` trên mask không có trong `tool_masks` → `NOT_OWNED`.
- [ ] Ảnh có 20 mask sẵn → `mask_list` trả đủ 21 sau khi tạo 1, mask mới nằm trong `tool_masks` (#26).
- [ ] Sau `mask_set`, file phiên có `last_written_settings` bằng lần đọc lại toàn bộ sau khi ổn định.
- [ ] Không có đường nào từ tool MCP gửi `MaskGroupBasedCorrections` ngoài `add_light` và revert (test: quét lệnh fake nhận được qua mọi tool); `add_light` chỉ gửi `{append: entry}`, không bao giờ gửi cả mảng.

`pytest server/tests/test_masks.py -m lr -q` (LR thật, catalog thử):
- [ ] Subject, Sky, Background (các kind GO theo D6) tạo được và hiện trong panel Masking; `mask_set` Exposure/Temp/Saturation hiện đúng giá trị trong panel (US4).
- [ ] Lần tạo mask thứ hai trong phiên ≤ 5 s; lần đầu ≤ 30 s (hoặc mức D6 ghi lại).
- [ ] Sky trên ảnh không có trời → trả `NO_DETECTION` trong ≤ 35 s, plugin vẫn nhận lệnh sau khi người dùng bấm OK.
- [ ] Chỉ khi D1 = GO: `add_light(radial, x=0.25, y=0.25)` trên ảnh thường, ảnh crop và ảnh dọc → tâm gradient đo trên render lệch ≤ 5% cạnh ảnh; AI mask có sẵn vẫn render đúng (US5).
- [ ] `match_style` → `mask_create` + `mask_set` (+ `add_light` nếu GO) → thoát/mở lại LR → `revert_last` → toàn ảnh khớp 100% và mask khớp `start_settings` (hoặc đúng mức `partial` đã duyệt), 3/3 lần.
- [ ] `compare` sau mỗi lệnh mask/light ≤ 5 s (NFR).

## Risks / open questions

- Gọi add/subtract mask có thể đóng panel Masking khi tool chưa commit; phase này không dùng add/subtract.
- Ghi `MaskGroupBasedCorrections` là thao tác nguy hiểm nhất của dự án (có thể làm hỏng mask người dùng). Chỉ bật khi D1 GO, luôn có rollback, và luôn có phiên + snapshot trước đó.
