# Phase 11 — Spike R1–R4 trên Lightroom Classic 13.0.1 thật

**Cần người dùng:** CÓ (người dùng chạy toàn bộ; Codex chỉ viết mã probe + script).

## Objective

Trả lời bằng số đo bốn câu hỏi SDK mà các phase 14–17 dựa vào, trước khi viết code thật: thông số local nào của mask đọc/ghi được (R1), import ảnh mẫu + collection có an toàn không (R2), tạm đổi ảnh chọn rồi khôi phục có đúng và nhanh không (R3), bản đồ vùng bằng AI mask có đủ tốt và đủ nhanh không (R4). Kết quả là `plans/ref-style-ai-loop/spike.md` có bảng R1–R4, mỗi dòng có số đo và GO/NO-GO.

## Stories covered

Nền cho US3 (thông số local), US4 (vùng của ảnh mẫu), US5 (mask của tool trên ảnh người dùng).

## Scenarios covered

S1 (kill script giữa chừng khi đang chọn ảnh mẫu), S2 (ảnh mẫu về đúng trạng thái import), S4 (catalog ngoài allowlist), S9 (thời gian), S10 (trễ commit), S12 (người dùng bấm giữa chừng).

## Việc người dùng phải làm

- Catalog thử `E:\lr-test\StyleMatchTest.lrcat` (trong allowlist), XMP auto-write TẮT, GPU bật, model AI mask đã tải; một catalog thứ hai **không** trong allowlist cho bài guard R2.
- Cài plugin đã sửa, **thoát và mở lại LR**, bấm Library → Plug-in Extras nếu plugin không tự nghe (`netstat -ano | findstr 5879`).
- Đặt `14.jpg`, `13.jpg`, một ảnh phong cảnh không người, một ảnh trong nhà không trời vào một thư mục và chạy với `--refs <thư mục>`.
- Chọn đúng một ảnh của mình (bản sao) trước mỗi lệnh; không chạm LR khi script chạy, trừ bước R3 yêu cầu bấm thử; bấm OK nếu hiện hộp thoại "No sky detected" và ghi lại.
- Nhìn các alpha map PNG trong `spike/out/r4/` và chấm OK/kém cho từng ảnh; nhìn panel Masking ở R1 xem giá trị hiện đúng không.
- Chép số đo + nhận xét vào `spike.md` (hoặc dán output cho agent ghi).

## Tasks

1. `plugin/StyleMatch.lrplugin/Masks.lua`: lệnh `local_probe(photo_id, mask_id, params)`: với mỗi tên `local_*` trong `params`: kiểm hàm, gọi `controller.getRange(p)` nếu có (pcall), đặt lần lượt min, max, một giá trị lẻ (vd. 12.5), đọc `getValue` sau mỗi lần, cuối cùng đặt về giá trị ban đầu. Trả `{param: {range, readbacks, restored}}`. Đi qua `selected()` như các lệnh mask khác (allowlist, Develop, đúng ảnh).
2. `plugin/StyleMatch.lrplugin/Refs.lua` (mới, nạp từ `Commands.lua` như `Masks.lua`) — phiên bản đầu của lệnh thật:
   - `ref_import(path)`: `catalog:findPhotoByPath(path)` → có thì trả uuid (`reused=true`); không thì `addPhoto(path)` trong `h.write` (allowlist, không kiểm target), `createCollection('Style Match – references', nil, true)` + `addPhotos`. Trả `{photo_id, reused, collection_created, ms}`. Không đổi selection.
   - `select_photo(photo_id)`: lưu trong biến module Lua: `getActiveSources()`, `getTargetPhoto()`, `getTargetPhotos()`, module hiện tại; `setActiveSources({collection})`; `setSelectedPhotos(photo, {})` thử lại tới khi `getTargetPhoto()` đúng uuid (≤ 5 s); `ensureDevelop`. Trả `ms`.
   - `selection_restore()`: khôi phục source, selection, module từ biến module; kiểm `getTargetPhoto()` uuid == uuid đã lưu (≤ 3 s). Trả `{restored, ms}`.
3. `spike/run_spike.py`: thêm subcommand `r1`, `r2`, `r3`, `r4` (theo mẫu `d1`…`d10`, ghi JSONL vào `spike/out/`, ghi `catalog_path` từ `ping` mỗi lần đo):
   - `r1`: tạo một mask subject trên ảnh đang chọn, `local_probe` 8 tham số, rồi `get_settings` → diff entry `MaskGroupBasedCorrections` (key lưu + thang) sau khi ổn định (chờ settings đổi như `stable_settings`); xoá mask.
   - `r2`: chép một ảnh mẫu vào thư mục tạm của spike với tên sha1, `ref_import` hai lần (lần hai phải `reused`), đổi tên bản gốc rồi chép lại cùng sha1 → vẫn `reused`; ghi selection/active source trước/sau, kiểm có file `.xmp` cạnh bản sao. Chế độ `--guard`: chạy trên catalog ngoài allowlist → mong `CATALOG_NOT_ALLOWED`, người dùng xác nhận số ảnh không đổi.
   - `r3`: 10 lần `select_photo(ref)` → `selection_restore()`, đo thời gian, kiểm ảnh chọn sau mỗi lần. Chế độ `--kill`: gọi `select_photo` rồi thoát script (không restore), người dùng ghi LR đang chọn gì; chạy `selection_restore` ở lần chạy tiếp để xem biến module còn không. Chế độ `--click`: script nhắc người dùng bấm ảnh khác trong lúc đang ở ảnh mẫu; ghi kết quả restore.
   - `r4`: với mỗi ảnh trong `--refs` và với ảnh người dùng: `select_photo` (ảnh mẫu) → render 512 nền → `mask_create subject` (và `sky`) → `mask_set local_Exposure=-4` → chờ settings đổi + ổn định → render → `mask_set 0` → xoá mask → kiểm ảnh mẫu không còn mask + ghi diff develop settings với lúc đầu → `selection_restore`. Tính alpha theo research §2 (tự chuẩn hoá d/P95 theo ~10 bin L nền, lấp L<3 bằng `distance_transform_edt`), lưu PNG alpha + số: diện tích, tỉ lệ mơ hồ (alpha ∈ [0,2; 0,8]), tỉ lệ phải lấp, thời gian từng bước, số bước History (người dùng đếm hoặc ghi "không đếm"). Hàm alpha ở đây là bản thô của spike; phase 12 viết bản thật có test.
4. `spike/test_run_spike.py`: test CLI không cần LR cho `r1`–`r4` (parse tham số, fake bridge trả kết quả cố định, JSONL đúng cấu trúc).
5. `plans/ref-style-ai-loop/spike.md`: hướng dẫn chạy (theo kiểu `spike/README.md`) + bảng R1–R4 để điền.
6. `README.md`: thêm dòng vào bảng mã lỗi cho mọi mã lỗi Lua mới của `local_probe`/`Refs.lua` (vd. `REF_IMPORT_FAILED`, `SELECTION_RESTORE_FAILED`), rồi chạy `pytest server/tests/test_readme.py -q`.

## Files / modules

- `plugin/StyleMatch.lrplugin/{Masks.lua, Refs.lua (mới), Commands.lua (nạp Refs)}`
- `spike/{run_spike.py, test_run_spike.py}`
- `README.md` (bảng mã lỗi)
- `plans/ref-style-ai-loop/spike.md`

## Dependencies

Không. Chạy song song với 12–13.

## Acceptance criteria

- [ ] `pytest spike -q` xanh (CLI r1–r4 với fake bridge).
- [ ] `pytest server/tests/test_readme.py -q` xanh (mã lỗi Lua mới có trong README).
- [ ] `spike.md` R1: đủ 8 tham số, mỗi tham số có range (hoặc "không đọc được"), readback min/max/lẻ, step quan sát, key lưu + thang, hiện trong panel (người dùng xác nhận), GO/NO-GO.
- [ ] `spike.md` R2: `addPhoto` ms; lần hai và bản đổi tên đều `reused` (không có ảnh mới trong catalog); collection tồn tại đúng một cái; selection/active source trước = sau; có/không XMP sidecar; guard `CATALOG_NOT_ALLOWED` và số ảnh catalog không đổi.
- [ ] `spike.md` R3: median/p95 thời gian chọn + khôi phục trên 10 lần, khôi phục đúng 10/10; kết quả `--kill` (LR đang chọn ảnh gì, biến module còn sau lần chạy sau không); kết quả `--click`.
- [ ] `spike.md` R4: với mỗi ảnh: thời gian từng bước và tổng (mục tiêu ảnh mẫu ≤ 15 s, ảnh người dùng ≤ 10 s), trễ commit đo được, chấm OK/kém của người dùng cho alpha subject/sky, hành vi khi không có trời (có hộp thoại không, mất bao lâu), ảnh mẫu sau dọn không còn mask (S2; ghi kèm diff develop settings nếu có key khác đổi), số bước History.
- [ ] Mỗi dòng R1–R4 có GO/NO-GO và phase rẽ nhánh (14/15/16/17) như bảng trong `plan.md`.

## Risks / open questions

- `setActiveSources` có thể làm LR nhảy grid/filmstrip khiến người dùng khó chịu; R3 ghi lại cảm nhận của người dùng.
- `addPhoto` có thể kích hoạt "Previous Import" hoặc mở hộp thoại; nếu có hộp thoại → R2 NO-GO, dùng nhánh dự phòng không vùng ảnh mẫu.
- Ảnh xám/ảnh nhỏ có thể không ra mask; ghi lại, không chặn.
