# Phase 18 — Tool mới `style_compare`: vòng 0 + ảnh đích đóng băng + ghim ảnh, các vòng sau bảng gọn

**Cần người dùng:** CÓ (smoke `-m lr` + một lần đo token và thời gian vòng trong Codex).

## Objective

Thêm tool **`style_compare`** trả cho Codex đúng thứ cần để quyết định (FR-01..04): ở vòng 0 mở phiên mới (vòng 0 lại trên cùng ảnh do người dùng yêu cầu thì dùng lại cùng file phiên), lấy vùng của hai ảnh, **đóng băng ảnh đích**, **ghim ảnh** của phiên, trả phân tích gọn; ở các vòng sau chỉ trả bảng chênh lệch gọn + ảnh ghép ba khung có dải màu và gam. Chỉnh tay của người dùng giữa các vòng được nhận vào cùng phiên (`adopt_drift`). `compare`, `WORKFLOW` cũ và test của chúng **không đổi**; `match_style` chỉ thêm `check_style_pin`.

## Stories covered

US4, US1, US3 (hue da mỗi vòng, danh sách ngoài gam), US5 (vòng 0 trong phiên mới, hoàn tác được).

## Scenarios covered

S1 + S12 (ghim ảnh: ghi lên ảnh B → `TARGET_CHANGED`), S7 (hue da mỗi vòng), S9 (`style_compare` ≤ 15 s với 4 mask).

## Việc người dùng phải làm

- Catalog thử, chọn đúng một ảnh có người; `LRSM_REF_DIR`.
- Chạy `pytest server/tests/test_style_compare.py -m lr -q`; không chạm LR ~30 s ở vòng 0, **trừ** bài ghim ảnh (test nhắc chọn ảnh khác rồi chọn lại).
- Trong Codex: gọi `style_compare` vòng 0 và vòng 1 trên một cặp; ghi vào `eval/results.md` mục "ref-style token": token usage hai lượt, và **thời gian thực của một vòng đầy đủ** (từ lúc Codex gọi `style_compare` vòng 1 tới lúc gọi `style_compare` vòng 2, gồm lượt suy nghĩ + chỉnh). Số này đặt trần vòng mềm ở phase 20.

## Tasks

1. `server/src/lr_style_mcp/imaging.py`: hàm **mới** `compose_panels(arrays, strips=None, inset=None)`: N khung cùng chiều cao, vạch ngăn xám trung tính 8 px, dài nhất ≤ 1024; dải màu tỉ lệ diện tích dưới mỗi khung (cao ~24 px); ô gam a*b* nhỏ (~120 px) ở góc khung ảnh mẫu: đa giác bao gam ảnh mẫu + điểm màu ngoài gam của ảnh hiện tại. JPEG `subsampling=0`, chất lượng 80 → 70, **thu nhỏ trước khi xuống dưới 70**, ≤ 200 KB. `compose_side_by_side` giữ nguyên.
2. `server/src/lr_style_mcp/session.py`:
   - `latest_style_open(catalog_path, photo_id=None)`: **lọc trước** (thêm lọc `photo_id` khi có) các phiên trong catalog có `style` và `status == 'open'`, **rồi** lấy `started_at` lớn nhất (không lấy phiên mới nhất rồi mới lọc — một phiên `match_style`/mask không-style mới hơn không được che phiên phong cách); trả `(path, data)` hoặc `None`. Viết theo kiểu `latest_in_catalog` (trả thêm `path`).
   - `live_style(data, now)`: `True` khi có `style`, `status == 'open'` và `now − style.last_compare_at < 30 phút`. Một hàm duy nhất cho ghim ảnh (phase này) và luật vòng lặp (phase 20). **Chỉ** dùng để gác ghim và luật, **không** dùng để chọn phiên.
   - `cleanup()`: xoá thêm `<session>.style.npz`, `<session>.regions.npz` cùng tuổi với file phiên (30 ngày).
3. `server/src/lr_style_mcp/server.py`:
   - **Ghim ảnh (C1, N1):** hàm `check_style_pin(info, photo)`: `found = session.latest_style_open(catalog)`; có, **`live_style(found)`**, và `style_photo_id != photo['photo_id']` → `BridgeError('TARGET_CHANGED', hint=f"Đang có phiên chép phong cách trên ảnh {file_name}; chọn lại ảnh đó, hoặc hoàn tác / bắt đầu lại khi người dùng yêu cầu")`. Phiên không còn sống (> 30 phút từ `style_compare` cuối) → không chặn. Gọi ngay sau `selected()` trong mọi tool ghi (`lr_set_settings`, `match_style` — đã đi qua `selected(timeout=...)` từ phase 15, `mask_create/set/delete`, `add_light`, `style_*`) và trong `style_compare` (trừ vòng 0 với `restart=true`). `revert_last` thành công đặt `status='reverted'` (đã có) → gỡ ghim.
   - **`adopt_drift(path, data, current)` (N2):** `diff = session.differences(current, data['last_written_settings'], bridge.keys)`; key toàn ảnh trong `diff` thêm vào `written_keys` (giá trị gốc đã có trong `start_settings`); `MaskGroupBasedCorrections` trong `diff` → `masks_touched=True`; `last_written_settings = current`; `save_session` cùng file. Dùng ở:
     - `lr_set_settings`: nếu `latest_style_open(catalog, photo_id)` có phiên (**bất kể tuổi**, không xét `live_style`) → dùng phiên đó (`adopt_drift` khi lệch) **thay vì** `session.latest` + `open_session`; không có → giữ đường cũ.
     - `mask_session` (mọi `mask_*`, `add_light`): cùng quy tắc, trước nhánh gắn phiên cũ / `open_session` hiện có.
     - `style_feedback` (phase 20) sau `confirm=true`.
   - Tool **`style_compare(reference_path, regions=['subject'], detail=False, restart=False, brightness='keep')`** (giữ `operation_lock` toàn bộ):
     - `regions` ⊂ {`subject`, `sky`}, `brightness ∈ {keep, match}`; sai → `INVALID_ARGUMENT`.
     - Phiên hiện hành = `latest_style_open(catalog, photo_id)` **bất kể tuổi** (`adopt_drift` nếu settings lệch). Cùng `ref_sha1` và `restart=false` → tiếp tục phiên đó (vòng ≥ 1), đặt `last_compare_at = now` (phiên sống lại, bật lại ghim và luật). Có phiên của ảnh này nhưng `ref_sha1` khác và `restart=false` → `INVALID_ARGUMENT` + hint "đang có phiên với ảnh mẫu khác; chỉ `restart=true` khi người dùng yêu cầu".
     - **Vòng 0** (không có phiên hiện hành, hoặc `restart=true` — chỉ khi người dùng yêu cầu, mô tả tool nói rõ):
       - Ảnh này không có phiên phong cách mở nào → **luôn `open_session`** (snapshot + file phiên mới, `status='open'`; không bao giờ `mask_session`). Nếu `restart=true` và phiên phong cách đang mở thuộc **ảnh khác** → phiên đó chuyển `status='done'` (trạng thái có sẵn: không còn ghim, `revert_last` vẫn tìm thấy qua `session.latest`).
       - `restart=true` và có phiên phong cách mở (bất kể tuổi) của **chính ảnh này** (N5) → **dùng lại cùng file phiên**: `adopt_drift` nếu lệch; giữ `start_settings`, `written_keys`, `tool_masks`, `snapshot_id`; trước khi xoá, đọc các mask vùng cũ (`style.region_mask_ids`) và ghi lại thông số local khác 0 của từng mask (Codex có thể đã chỉnh trên đó); xoá qua đường owned (`mask_delete` + `stable_settings`, bỏ khỏi `tool_masks`); xoá `.style.npz`/`.regions.npz` cũ; chỉ đặt lại `data['style']`. Kết quả vòng 0 có `deleted_region_masks: [{mask_id, kind, params: {tên: giá trị ≠ 0}}]`.
       - Sau đó → `ensure_reference` (15) → `reference_regions` (17) → `user_regions` (17) → render hiện tại 512 → `style.measure` hai ảnh → `target.build_target` → lưu `<session>.style.npz` (Lab render vòng 0, alpha, ảnh đích) → `data['style'] = {style_photo_id, ref_sha1, ref_path, regions, brightness, round: 0, stage: 1, started_at, last_compare_at, rounds: []}`.
     - **Vòng ≥ 1:** render hiện tại → `style.measure` (vùng từ `current_regions`) → so với ảnh đích đã đóng băng; `round += 1`; `last_compare_at = now`.
     - Mỗi vòng ghi vào `data['style']['rounds']`: `{round, stage, t, chroma_de (theo vùng), zone_distance, skin_hue, skin_ok, median_l_shift, settings (written_keys + MaskGroupBasedCorrections)}` (`zone_distance` = trung bình có trọng số diện tích của |Δa*b*| tâm ô giữa hiện tại và ảnh đích trên các ô `valid`).
     - **Vòng ≥ 1 (≤ ~2.000 ký tự JSON):** `round`, `elapsed_s`; mỗi vùng × vùng sáng: `dab` (hiện tại − đích), `chroma_ratio`; `chroma_de` theo vùng + thay đổi so với vòng trước; `skin {hue, start, ok}` (ok = 45–55° hoặc không xa hơn lúc đầu quá 4°); tối đa 3 dòng ngoài gam; `median_l_shift`; `masks k/4`; `sliders k/25`; chỗ cho `stop_suggested`/`best_round`/`caps_hint` (phase 20 điền).
     - **Vòng 0 (≤ ~3.500 ký tự JSON, không tính bộ luật):** như trên + 8 màu bảng màu mỗi ảnh (rút gọn: hue, chroma, %), danh sách ngoài gam đầy đủ (≤ 6), `confidence` vùng, `target_info` (ô fallback, % cắt gam). `zone_stats` đầy đủ, bảng màu đầy đủ, gam 24 số chỉ khi `detail=true`.
     - Ảnh: `compose_panels([ref, current, target], strips=[palette_ref, palette_cur, palette_target], inset=gamut)`.
     - Ảnh mẫu có vùng trung tính hay không đều chạy được (không phụ thuộc `_estimate_tints`).
     - Lỗi ở bước vùng không làm hỏng vòng 0: trả kết quả với `confidence: none` và lý do.
4. `server/tests/test_style_compare.py` (fake):
   - Vòng 0 → phiên **mới** có `style`, `status='open'`, `style_photo_id`; dù đã có phiên `match_style`/mask cũ khớp settings của ảnh này thì vẫn tạo file phiên mới (H6); file `.style.npz` tồn tại; `tool_masks` có mask subject.
   - Vòng 1 → không gọi `region_render` lần nữa, `round=1`, ảnh đích giống vòng 0 (đóng băng).
   - **N3:** phiên phong cách mở của ảnh A + một phiên `match_style` (không `style`) mới hơn trên cùng ảnh A → `latest_style_open` trả phiên phong cách; ghim vẫn hoạt động.
   - Phiên của A quá 30 phút, chọn lại A → `style_compare` cùng ảnh mẫu tiếp phiên cũ (không file phiên mới, không `region_render`), `last_compare_at` mới → chọn B → `lr_set_settings` trả `TARGET_CHANGED` (ghim bật lại).
   - **N1:** phiên phong cách trên A, đồng hồ giả +31 phút từ `style_compare` cuối, chọn B → `lr_set_settings` thành công trên B (phiên riêng của B); trước mốc 30 phút thì `TARGET_CHANGED`.
   - **N2:** giữa vòng 1 và 2 người dùng chỉnh tay Vibrance +20 trên A (fake) → `lr_set_settings` (Temp) → **cùng file phiên** (không có file phiên mới), `Vibrance` trong `written_keys` → `revert_last(confirm=true)` → mọi slider = `start_settings` 100%, không còn mask tool. Tương tự với `mask_create` sau khi người dùng chỉnh tay.
   - **N5:** `restart=true` trên chính ảnh A sau vài vòng chỉnh (Saturation −20 trên mask subject) → cùng file phiên, `start_settings` không đổi, mask vùng cũ bị xoá (fake nhận `mask_delete`), kết quả có `deleted_region_masks` với `{Saturation: -20}`, mask vùng mới trong `tool_masks`, `round=0`; `revert_last(confirm=true)` → về ảnh gốc 100%, không còn mask tool. Ảnh mẫu khác trên A khi phiên sống và `restart=false` → `INVALID_ARGUMENT`.
   - `match_style` trên B trong lúc phiên A sống → `TARGET_CHANGED` (đi qua `selected()` + `check_style_pin`).
   - **C1:** vòng 0 trên ảnh A → fake chọn ảnh B → `lr_set_settings`, `mask_create`, `add_light`, `match_style`, `style_compare` (không restart) đều trả `TARGET_CHANGED` có hint tên ảnh A; settings và mask của B không đổi (fake không nhận lệnh ghi nào cho B). Chọn lại A → ghi được. `revert_last` trên A → chọn B → ghi được (ghim đã gỡ). `style_compare(restart=true)` trên B → phiên A `done` (vẫn `revert_last` được khi chọn lại A), phiên B mở.
   - Kích thước JSON vòng ≥ 1 ≤ 2.000 ký tự; vòng 0 (không tính bộ luật) ≤ 3.500 ký tự; `detail=true` có `zone_stats`.
   - Ảnh ghép ≤ 200 KB, ≤ 1024 px, 3 khung; JPEG 4:4:4 (kiểm qua `JpegImagePlugin.get_sampling`).
   - Ảnh mẫu không có pixel trung tính (cảnh tổng hợp toàn màu đậm) → vẫn trả số đo + bảng màu + ảnh đích (US4).
   - `skin.ok=false` khi hue da của render giả bị đẩy 10° ra ngoài 45–55°.
   - `regions=['people']`, `brightness='dark'` → `INVALID_ARGUMENT`.
   - `session.cleanup` xoá cả `.style.npz`/`.regions.npz` quá hạn.
   - `test_server_tools.py`, `test_readme.py::test_workflow_is_exposed_everywhere` vẫn xanh **không sửa**.
   - `-m lr`: vòng 0 lần đầu với `14.jpg` ≤ 45 s, với ảnh mẫu đã cache ≤ 25 s; vòng ≥ 1 ≤ 15 s với 4 mask trên ảnh (S9); bài ghim ảnh: người dùng chọn ảnh B → `lr_set_settings` trả `TARGET_CHANGED`, B không đổi (người dùng xác nhận trong panel); người dùng xác nhận ba khung + dải màu nhìn rõ.
5. `README.md`: tool `style_compare` (tham số, ghim ảnh và cách gỡ), mã `TARGET_CHANGED` thêm nghĩa "có phiên phong cách trên ảnh khác".

## Files / modules

- `server/src/lr_style_mcp/{imaging.py, session.py, server.py}`
- `server/tests/{test_style_compare.py, test_imaging.py (compose_panels)}`
- `README.md`, `eval/results.md` (mục token + thời gian vòng)

## Dependencies

Phase 13 (ảnh đích), 17 (vùng + mask người dùng).

## Acceptance criteria

- [ ] `pytest server/tests/test_style_compare.py server/tests/test_imaging.py -q` xanh (gồm C1, H6, kích thước JSON).
- [ ] `pytest server/tests -q` toàn bộ fake xanh, `test_server_tools.py` và `test_readme.py` không bị sửa.
- [ ] `pytest server/tests/test_style_compare.py -m lr -q` xanh (thời gian như trên, bài ghim ảnh).
- [ ] `eval/results.md` có token usage vòng 0/1 và thời gian thực một vòng trong Codex; vòng 1 (văn bản + ảnh) không vượt ~4k token theo số Codex báo, nếu vượt thì giảm cạnh ảnh ghép (768) và ghi lại.

## Risks / open questions

- Ghim ảnh có thể chặn người dùng làm việc khác khi phiên bỏ dở; hint nói rõ cách gỡ (hoàn tác, hoặc vòng 0 mới khi người dùng yêu cầu).
- Vòng 0 làm nhiều việc (import, mask, render): lỗi ở bước vùng chỉ hạ `confidence`, không làm hỏng cả lượt.
