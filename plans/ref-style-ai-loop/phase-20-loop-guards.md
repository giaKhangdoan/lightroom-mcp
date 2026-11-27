# Phase 20 — Luật vòng lặp: trần thời gian/vòng, giới hạn bước, giảm nửa, chững, vòng tốt nhất, góp ý

**Cần người dùng:** CÓ (smoke `-m lr` ngắn).

## Objective

Ngăn Codex lặp mãi, dao động hay làm quá tay (bài học PhotoArtAgent/RetouchLLM), bằng luật **do server đo và áp**, còn quyết định chỉnh gì vẫn là của Codex: trần thời gian cứng, trần vòng, giới hạn bước theo slider mỗi vòng, giảm nửa bước khi đổi chiều, khoá độ sáng, trần 25 slider/4 mask, gợi ý dừng khi chững, giữ và khôi phục được vòng tốt nhất. Thêm vòng góp ý của người dùng trong **cùng phiên** (kể cả khi người dùng đã chỉnh tay) để `revert_last` vẫn về ảnh gốc.

## Stories covered

US1, US2 (góp ý), US3 (vòng vi phạm da không được chọn là tốt nhất), US5 (revert sau hai giai đoạn và chỉnh tay).

## Scenarios covered

S6, S7, S11.

## Việc người dùng phải làm

- Catalog thử; chạy `pytest server/tests/test_style_loop.py -m lr -q`; không chạm LR khi chạy, trừ bước test nhắc chỉnh tay một slider và xoá tay một AI mask.

## Tasks

1. `server/src/lr_style_mcp/server.py` — luật chỉ áp khi phiên của ảnh là **phiên sống** (`live_style` của phase 18: có `style`, `status == 'open'` **và** `now − style.last_compare_at < 30 phút`). Quá hạn → không luật, phiên vẫn hoàn tác được; ghim ảnh của phase 18 hết hạn cùng lúc (cùng hàm `live_style`). Đường `match_style` không đổi. Mọi tool `style_*` đi qua `selected()` + `check_style_pin` (phase 18).
   - **Giới hạn bước mỗi vòng** (thay đổi cộng dồn của một slider giữa hai lần `style_compare`), hằng số ở một bảng: Temp ±10 (incremental; RAW ±400 K quy theo mired), Tint ±8, `ColorGrade*/SplitToning*` Sat ±10 và Hue ±20, Balance ±20, `Saturation`/`Vibrance` ±10, HSL mỗi kênh ±15, Contrast/Highlights/Shadows/Whites/Blacks ±10; local mask: Exposure ±0,3, còn lại ±15. Vượt → `STEP_LIMIT` kèm `allowed: {key: [lo, hi]}`, không ghi gì.
   - **Miễn cho mask mới:** lần `mask_set` đầu tiên trên một mask được tạo trong **cùng vòng** không bị giới hạn bước (vẫn theo biên của `LOCAL_PARAMS`); các lần sau theo giới hạn.
   - **Giảm nửa khi đổi chiều:** nếu thay đổi vòng này của một slider ngược dấu thay đổi vòng trước, giới hạn = min(giới hạn, |thay đổi vòng trước| / 2) (sàn = 1 step).
   - **Độ sáng:** `Exposure2012` bị từ chối (`BRIGHTNESS_LOCKED`) trừ khi `style.brightness == 'match'` (đặt ở `style_compare` vòng 0 hoặc qua `style_feedback`, chỉ khi người dùng yêu cầu).
   - **Trần:** ≤ 25 slider toàn ảnh trong `written_keys` của phiên (`TOO_MANY_SLIDERS`); ≤ 4 mask (`MASK_LIMIT`, `mask_budget` của phase 17, gồm `add_light`).
   - **Trần thời gian (cứng):** `elapsed_s` của giai đoạn ≥ 570 → lệnh ghi (`lr_set_settings`, `mask_*`, `add_light`, `style_draft`) trả `ROUND_LIMIT`; `style_compare` vẫn chạy và trả `stop_suggested: 'time'`. Từ 510 s: `stop_suggested: 'time'`.
   - **Trần vòng:** mềm `SOFT_ROUNDS` = floor(540 / thời gian một vòng đo ở phase 18), kẹp [6, 12], mặc định 10 nếu chưa đo (hằng số ghi nguồn số đo) → `stop_suggested: 'round_cap'`; cứng = mềm + 2 → `ROUND_LIMIT` cho lệnh ghi.
   - `ROUND_LIMIT` hết khi có `style_feedback` (giai đoạn mới).
   - **Chững:** hai vòng liền `chroma_de` toàn ảnh và `zone_distance` đều cải thiện < 2% và < 0,3 → `stop_suggested: 'plateau'`.
   - **Vòng tốt nhất:** `best_round` = `zone_distance` nhỏ nhất trong các vòng của giai đoạn có `skin_ok` (S7). `style_compare` vòng ≥ 1 điền `stop_suggested`, `best_round`, `caps_hint` (chỉ slider đang bị giảm nửa).
2. Tool `style_restore_round(round)`:
   - Lấy `settings` của vòng k trong `style.rounds`. Mỗi key trong `written_keys` hiện tại: có trong vòng k → giá trị vòng k; **được ghi lần đầu sau vòng k** → giá trị trong `start_settings` (hoặc mặc định của bảng key, như `revert_last`). Ghi qua `journaled_set`.
   - Mảng mask: `masks_write replace` = `MaskGroupBasedCorrections` của vòng k (đường revert đã có, đã chứng minh trên LR) → **`stable_settings`** → `last_written_settings`; `tool_masks` = id tool còn trong mảng (mask AI đã bị xoá sau vòng k được thêm lại với id cũ của nó trong mảng).
   - Không hợp lệ → `INVALID_ARGUMENT`. **Miễn** giới hạn bước, trần thời gian và trần vòng (quay về trạng thái đã đo là đường thoát khi hết ngân sách); vẫn qua ghim ảnh và trần 4 mask.
3. Tool `style_feedback(note, strength=None, brightness=None, confirm=False)`: chỉ gọi khi người dùng đã góp ý (mô tả tool nói rõ).
   - Phiên = `latest_style_open(catalog, photo_id)` của ảnh đang chọn **bất kể tuổi** (góp ý thường đến sau khi người dùng xem ảnh lâu hơn 30 phút); không có → `NO_STYLE_SESSION`. Tiếp tục đúng phiên đó và đặt `last_compare_at = now` (phiên sống lại, bật lại ghim và luật).
   - **Phát hiện chỉnh tay (H5):** `session.differences(current, last_written_settings)` không rỗng (người dùng đã chỉnh trong LR) và `confirm=false` → `NEEDS_CONFIRM` kèm `fields`. `confirm=true` (sau khi người dùng xác nhận) → cùng file phiên: key toàn ảnh bị đổi tay thêm vào `written_keys` (giá trị gốc đã có trong `start_settings`), mảng mask đổi → `masks_touched=True`, `last_written_settings = current`.
   - `stage += 1`, `round` về 0 cho giai đoạn mới (giữ `rounds` cũ, đánh dấu stage), xoá lịch sử đổi chiều, đặt lại đồng hồ giai đoạn, ghi `note`.
   - `strength` (0,2–1,0) → dựng lại ảnh đích từ Lab vòng 0 đã lưu; không thì giữ ảnh đích. `brightness ∈ {keep, match}` → cập nhật `style.brightness` (người dùng có thể mở khoá độ sáng).
   - Phần nhận chỉnh tay dùng helper `adopt_drift` của phase 18 (không viết lại).
   - **Cùng file phiên** → `revert_last` vẫn về `start_settings` và xoá mọi `tool_masks` của mọi giai đoạn.
4. `server/tests/test_style_loop.py` (fake):
   - S6: `lr_set_settings` Temp +25 trong một vòng → `STEP_LIMIT` (allowed ±10); +8 rồi vòng sau −8 → vòng sau giới hạn còn ±4 → −8 bị từ chối, −4 qua.
   - Mask tạo trong vòng này: `mask_set` Saturation −40 lần đầu qua; lần hai −40 → `STEP_LIMIT`.
   - Trần thời gian: giả đồng hồ 575 s → `lr_set_settings` `ROUND_LIMIT`, `style_compare` vẫn trả kết quả với `stop_suggested='time'`; sau `style_feedback` ghi được lại.
   - Trần vòng: `SOFT_ROUNDS` từ thời gian vòng giả 60 s → 9; vòng 11 → `ROUND_LIMIT`.
   - Chững: ba vòng `chroma_de` 5,0 → 4,95 → 4,93 → `stop_suggested='plateau'`.
   - S7: vòng có `zone_distance` nhỏ nhất nhưng `skin_ok=false` không phải `best_round`.
   - `style_restore_round(k)` khi đồng hồ giả 600 s và vòng vượt trần cứng → vẫn chạy (không `ROUND_LIMIT`).
   - `style_restore_round(k)`: key ghi lần đầu ở vòng k+1 trở về `start_settings`; mảng mask = vòng k; mask bị xoá sau vòng k có lại trong `tool_masks`; `last_written_settings` = lần đọc ổn định sau `masks_write`.
   - `Exposure2012` → `BRIGHTNESS_LOCKED`; `style_feedback(brightness='match')` → qua (vẫn theo giới hạn bước, Exposure ±0,3).
   - 26 slider khác nhau → `TOO_MANY_SLIDERS`.
   - Quá 30 phút từ `style_compare` cuối → `lr_set_settings` Temp +25 qua (luật không áp), phiên vẫn hoàn tác được.
   - **H5:** người dùng chỉnh tay Vibrance +20 (fake) → `style_feedback` → `NEEDS_CONFIRM` có `Vibrance`; `confirm=true` → `revert_last(confirm=true)` → mọi slider = `start_settings` (kể cả Vibrance), không còn mask của tool.
   - **Góp ý sau 30 phút:** vòng 0 → vòng 1 → đồng hồ giả +45 phút → người dùng chỉnh tay Vibrance +20 (fake) → `style_feedback(confirm=true)` → `style_compare` (cùng ảnh mẫu) → **cùng file phiên** (không file phiên mới, không `region_render`, ảnh đích giữ nguyên), vòng tiếp theo của giai đoạn mới chứ không phải vòng 0 mới, `Vibrance` trong `written_keys` → `revert_last(confirm=true)` → mọi slider = `start_settings` 100%, không còn mask tool.
   - S11: vòng 0 → chỉnh → mask_create → `style_feedback` → chỉnh → mask_create → `revert_last(confirm=true)` → slider 100% = `start_settings`, không còn mask nào của tool.
   - Phiên `match_style` (không có `style`) không bị luật nào ở trên chặn (test cũ xanh).
   - `-m lr`: chuỗi S11 trên LR thật (một cặp, 2 mask, một chỉnh tay của người dùng + `style_feedback(confirm=true)`) → `revert_last` 100% slider + mask; `style_restore_round(1)` khớp settings vòng 1, kể cả khi một AI mask có ở vòng 1 đã bị xoá sau đó (mask hiện lại trong panel).
5. `README.md`: mã `STEP_LIMIT`, `ROUND_LIMIT`, `BRIGHTNESS_LOCKED`, `TOO_MANY_SLIDERS`; tool `style_restore_round`, `style_feedback`.

## Files / modules

- `server/src/lr_style_mcp/{server.py, session.py (chỉ nếu cần hàm đọc/ghi style)}`
- `server/tests/test_style_loop.py`
- `README.md`

## Dependencies

Phase 18 (và số đo thời gian vòng ở `eval/results.md`). Phase 19 nếu người dùng duyệt (để `style_draft` cũng theo `ROUND_LIMIT`); không duyệt thì bỏ ca liên quan.

## Acceptance criteria

- [ ] `pytest server/tests/test_style_loop.py -q` xanh (S6, S7, S11, H5, trần thời gian/vòng, restore round, các mã lỗi).
- [ ] `pytest server/tests -q` (toàn bộ fake) xanh, kể cả `test_session.py`, `test_masks.py` cũ.
- [ ] `pytest server/tests/test_style_loop.py -m lr -q` xanh (S11 có chỉnh tay + restore round có mask AI đã xoá, trên LR thật).
- [ ] `SOFT_ROUNDS` trong code ghi nguồn số đo (phase 18) hoặc ghi "mặc định 10, chưa đo".

## Risks / open questions

- Giới hạn bước quá chặt làm Codex tốn vòng; số chỉnh ở phase 22 trên cặp tune, ghi lý do.
- Codex có thể gọi `style_feedback` khi người dùng chưa góp ý để thoát `ROUND_LIMIT`; mô tả tool + bộ luật cấm, phase 21/22 kiểm trong E2E.
- `masks_write replace` thêm lại AI mask đã xoá dựa trên việc LR chấp nhận lại entry cũ (đã chứng minh cho revert ở phase 08); `-m lr` kiểm lại.
