# Phase 23 — Spike trên Lightroom Classic 13.0.1 thật (S1–S7)

**Cần người dùng:** CÓ (người dùng chạy toàn bộ; agent chỉ viết probe + script).

## Objective

Trả lời bằng số đo các câu hỏi mà phase 23b, 25a, 28, 29a, 29b, 30, 33 dựa vào, trước khi viết code thật. Kết quả: `plans/lr-color-skills/spike.md` có bảng S1–S7, mỗi dòng có số đo, GO/NO-GO và phase rẽ nhánh (xem `plan.md` mục "Cổng quyết định").

## Stories / FR covered

Nền cho FR-12 (S1, S4), FR-13 (S5, S7), FR-15 (S2), NFR thời gian (S3), FR-17 (S6), FR-08/13/16 ngưỡng (S7). US "da tự nhiên", "cân bằng/crop", "chép phong cách" (p5 chạy được).

## Việc người dùng phải làm

- Catalog thử `E:\lr-test\StyleMatchTest.lrcat`, XMP auto-write tắt, GPU bật, model AI mask đã tải. Cài plugin mới, **thoát và mở lại LR**.
- **S1:** trên d14_1 (bản sao), tạo một mask Brush/Linear, **vẽ tay** một curve kênh Đỏ và kênh Xanh lam trong panel Curve của mask → chạy `python spike/lr_color_spike.py s1 dump` → script ghi entry mask; rồi chạy `s1 write` (ghi lại curve khác qua `masks_write`) và nhìn panel: curve có đổi đúng không, ảnh có đổi màu không (chụp màn hình gửi lại).
- **S2:** chọn một ảnh nghiêng (bản sao), chạy `s2`; nhìn LR sau mỗi bước script nhắc (CropAngle +2, −2, PerspectiveUpright 1..5, revert) và ghi: ảnh xoay chiều nào, crop có tự thu không (viền trắng?), Upright có tác dụng không.
- **S3:** chọn d14_1, chạy `s3` (tự tạo 4/6/8/10 mask, đo, tự revert); không chạm LR.
- **S4:** chạy `s4` trên d14_1 và trên ảnh của p2 (`d14_2.jpg`); nhìn overlay mask trong LR: vùng chọn có phải "toàn ảnh trừ người" không; chấm OK/kém.
- **S5:** chạy `s5` trên d14_1 (mask People da mặt) và p2 (`mask_range` da trong Subject); không chạm LR.
- **S6:** đặt `IMG_6431.png` và `p09_IMG_6420.png` như phase 22, chọn ảnh p5, chạy `s6`; gửi file log plugin (`%LOCALAPPDATA%\lr-style-mcp\` hoặc log Lua) nếu lỗi.
- **S7:** kiểm `%LOCALAPPDATA%\lr-style-mcp\sessions\` còn file phiên phase 22 (p1–p4); chạy `s7` (áp thông số vòng cuối, render, đo, revert) — cần chọn đúng ảnh khi script nhắc.
- Chép số đo vào `spike.md` (hoặc dán output cho agent ghi). Mỗi bước kết thúc bằng revert; nếu ảnh không về như cũ → báo ngay.

## Tasks

1. `spike/lr_color_spike.py` (mới, theo mẫu `spike/run_spike.py`: dùng `Bridge`, ghi JSONL vào `spike/out/lr-color/`, ghi `catalog_path` từ `ping`). Subcommand:
   - `s1 dump|write`: `get_settings` → in entry `MaskGroupBasedCorrections` của mask mới nhất (mọi key không phải 0/mặc định, đặc biệt key chứa `Curve`); `write`: chép entry, thay mảng curve kênh Đỏ bằng S nhẹ, ghi qua lệnh `masks_write` (đường đã có), đọc lại sau `stable_settings`, so khớp.
   - `s2`: mở phiên thường (`open_session` qua `lr_set_settings` của server, để có snapshot), ghi `CropAngle` = +2, −2 (thêm tạm hai key vào bản sao `keys.json` của spike, không sửa file thật), `PerspectiveUpright` = 1..5; mỗi bước `get_settings` (ghi `CropLeft/Right/Top/Bottom`, `UprightVersion`, key `Perspective*`), render 512 lưu PNG; gọi `add_light` linear tâm (0,5; 0,5) sau CropAngle +2 rồi đo vị trí gradient trên render; cuối `revert_last(confirm=true)` (người dùng đã đồng ý khi chạy spike) và so `get_settings` với lúc đầu.
   - `s3`: với N ∈ {4, 6, 8, 10}: tạo N mask (Subject, 2 People part qua `mask_person`, 2 `mask_range`, còn lại linear/radial) có thông số khác 0; đo thời gian `masks_write`, `render_preview` 1024, `get_settings`; 3 lượt mỗi N; ghi kích thước JSON `MaskGroupBasedCorrections`; revert.
   - `s4`: một lần `masks_write` tạo mask gồm thành phần toàn ảnh (radial/linear phủ hết, theo `gradient_component` đã có) + Subject trừ (`MaskBlendMode 1`, `MaskValue 0`) + `local_Exposure −4`; render, tính alpha như `region_alpha`, lưu PNG; đo % diện tích người bị phủ (so alpha Subject riêng). Thử thêm phương án Subject `MaskInverted`. Revert.
   - `s5`: mask da (People `facial_skin`+`body_skin` hoặc `mask_range` da `within` Subject); lần lượt local Temp ±20, Tint ±20, Saturation −20, Exposure +0,2 (mỗi lần một thông số); render; đo median ΔL, Δa*, Δb*, ΔC trên `_skin(start_lab) ∩ subject` → bảng gain (đơn vị Lab trên 1 đơn vị slider). **Độ phủ:** với mask `mask_range` da, đo diện tích vùng chọn thực (cách đo của `mask_range`, `local_Exposure −4`) trước và sau khi đặt Temperature/IncrementalTemperature toàn ảnh +20 → % thay đổi độ phủ. Revert.
   - `s6`: gọi `style_compare` vòng 0 như phase 22 cho p5 với log chi tiết từng bước `region_render` (`timings_ms`, `selected.error`); ghi `fileFormat`, collection, active source trước/sau.
   - `s7`: đọc file phiên phase 22 theo `photo` trong `eval/ref_pairs.json`; lấy `settings` vòng cuối (gồm `MaskGroupBasedCorrections`); áp lên ảnh (phiên mới), render 512, gọi hàm đo của phase 25a nếu đã có (nếu chưa: lưu `start_lab`/`final_lab` `.npy` để phase 25a đo lại offline) → `spike/out/lr-color/s7/<pair>.npz`; revert.
2. `spike/test_lr_color_spike.py`: test CLI không cần LR cho s1–s7 (parse tham số, fake bridge, JSONL đúng cấu trúc, s7 đọc file phiên mẫu).
3. `plugin/StyleMatch.lrplugin/Refs.lua`: chỉ thêm log chi tiết nhánh `SELECTION_FAILED` (`selected.error`, số lần thử, `getTargetPhoto` cuối) nếu chưa có — không đổi hành vi.
4. `plans/lr-color-skills/spike.md`: hướng dẫn chạy + bảng S1–S7 để điền (cột: số đo, GO/NO-GO, phase rẽ nhánh, ghi chú người dùng).
5. S6 chỉ tái hiện và ghi log; việc sửa nằm ở phase `phase-23b-p5-selection-fix`.

## Files / modules

- `spike/lr_color_spike.py` (mới), `spike/test_lr_color_spike.py` (mới)
- `plugin/StyleMatch.lrplugin/Refs.lua` (chỉ log)
- `plans/lr-color-skills/spike.md` (mới)

## Dependencies

Không. S7 dùng được hàm đo của phase 25a nếu đã có; nếu chưa thì lưu mảng để đo sau.

## Acceptance criteria

- [ ] `pytest spike/test_lr_color_spike.py -q` xanh.
- [ ] `spike.md` có 7 dòng S1–S7, mỗi dòng có ít nhất một số đo (thời gian ms, độ, ΔLab, % diện tích) và GO/NO-GO.
- [ ] S1: ghi rõ tên key curve kênh trong mask (hoặc "không có"); `write` khớp readback 100% điểm curve.
- [ ] S2: dấu của `CropAngle` (+ = xoay chiều nào), có/không tự thu crop, Upright 1..5 có tác dụng không cần key khác (có/không); sau revert `get_settings` khớp lúc đầu 100% key.
- [ ] S3: bảng thời gian trung vị (3 lượt) cho N = 4/6/8/10; đề xuất `MASK_LIMIT` = N lớn nhất có render + `masks_write` + `get_settings` ≤ 15 s.
- [ ] S4: % người bị phủ ≤ 5% và % nền được phủ ≥ 90% trên d14_1 → GO; ghi số cho p2.
- [ ] S5: bảng gain 4 thông số × 2 ảnh, mỗi ô có median ΔL/Δa*/Δb*/ΔC; % đổi độ phủ `mask_range` da sau Temp +20 toàn ảnh (số cho cả 2 ảnh).
- [ ] S6: tái hiện được (có log nguyên nhân) hoặc không tái hiện trong 3 lượt.
- [ ] S7: số đo cho ≥ 2 cặp (ít nhất p2) hoặc ghi "file phiên đã bị xoá".
- [ ] Sau mọi subcommand: ảnh về đúng trạng thái đầu (người dùng xác nhận, `get_settings` so khớp trong JSONL).

## Risks / open questions

- Curve kênh trong mask có thể chỉ lưu dạng mà SDK không đọc (`getDevelopSettings` thiếu key) → S1 NO-GO, phase 29a bỏ phần curve.
- `CropAngle` qua `applyDevelopSettings` có thể không cập nhật crop như công cụ Straighten → ghi rõ để phase 28 chọn chỉ đề xuất.
- File phiên phase 22 có thể đã bị `session.cleanup` xoá → S7 NO-GO, ngưỡng chỉnh ở phase 33 trên p1/p2 (phase 25a ghi "không có dữ liệu S7").
