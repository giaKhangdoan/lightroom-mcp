# Phase 07 — `match_style` và `revert_last` (toàn ảnh) trên Lightroom thật

**Cần người dùng:** Có (xem "Việc người dùng phải làm").

## Objective

Nối lõi `match.py` với Lightroom qua `bridge.py` thành tool `match_style(reference_path, brightness="keep"|"match", time_budget_s=45)` (FR-07, FR-08), và tool `revert_last(confirm=false)` (FR-13) cho **thông số toàn ảnh**, với các bảo vệ dữ liệu: file phiên trên đĩa trước mọi lệnh ghi, Snapshot, chặn đổi ảnh giữa phiên, kết thúc gọn khi bị huỷ. Khôi phục mask thuộc phase 08.

## Stories covered

US1, US2, US6 (phần toàn ảnh).

## Scenarios covered

#1, #2, #3, #4, #7, #11, #12, #17, #24, #25, #29, #35.

## Việc người dùng phải làm

- Catalog thử, GPU bật, XMP auto-write tắt; thoát/mở lại LR sau mỗi lần sửa plugin.
- Chọn **đúng một ảnh**, đóng mọi hộp thoại, **không chạm LR** trong lúc `match_style` chạy (trừ bước test đổi ảnh khi test yêu cầu).
- Chuẩn bị 2–3 cặp ảnh, trong đó có "nắng vàng" và "tuyết/rừng"; một lần thoát LR giữa các bước theo hướng dẫn test (kiểm khôi phục sau restart).

## Tasks

1. `session.py`:
   - File phiên `%LOCALAPPDATA%\lr-style-mcp\sessions\{sha1(catalog_path)[:8]}-{photo_uuid}-{timestamp}.json`: `{catalog_path, photo_id (uuid), file_name, started_at, start_settings (toàn bộ getDevelopSettings), snapshot_id|null, written_keys[], last_written_settings, status: open|done|reverted, report}`. Ghi bằng file tạm + `fsync` + `os.replace` (không bao giờ có file nửa vời).
   - Phiên khoá theo **catalog path + photo uuid**. `match_style` luôn mở phiên mới. Tool ghi khác (`lr_set_settings`, `mask_*`, `add_light`) gắn vào phiên mới nhất (`open` hoặc `done`) của cùng catalog + ảnh **chỉ khi** settings hiện tại bằng `last_written_settings` trong dung sai (step/2, bỏ key dao động); lệch (người dùng đã chỉnh tay) hoặc không có phiên → mở phiên mới (cùng bước ghi file + snapshot như dưới). Phiên hết gắn được khi `revert_last` chạy xong hoặc khi `match_style` mới mở phiên khác.
   - Mỗi lệnh ghi thêm key vào `written_keys` và cập nhật `last_written_settings` từ readback.
   - Dọn file phiên cũ hơn 30 ngày lúc khởi động.
2. `match_style` trong `server.py`, theo thứ tự (dừng ở bước nào lỗi thì không có `set` nào sau đó):
   1. Kiểm `time_budget_s ∈ [10, 100]`, sai → `INVALID_ARGUMENT`. Ghi `t0`. **Deadline nội bộ** = `t0 + time_budget_s − (finalize_p95 + 1 s)`. `finalize_p95` và `t_eval_p95` của D2 đọc từ `gains-pv6.json` (`finalize_p95` = một `set_settings` + đọc lại + `switch_module` về module cũ nếu nhánh D2 dùng nó). Request trong vòng lặp có timeout = min(mặc định, deadline − now). `t_eval` truyền cho `match()` = max(`t_eval_p95` của D2, `t_eval` lớn nhất đã thấy trong phiên này).
   2. Lấy khoá (`BUSY` nếu đang chạy, #24). `ping` → `catalog_path`; `get_selected_photo` → `photo_id`; PV không thuộc danh sách chấp nhận → `OLD_PROCESS_VERSION` (#17); `SOURCE_MISSING` → dừng.
   3. Đọc + kiểm ảnh mẫu, tính dấu vân tay mẫu, đọc XMP `crs:` (lỗi file mẫu → dừng trước mọi ghi).
   4. Đọc `start_settings`; **ghi file phiên**. Ghi lỗi (đĩa đầy, quyền) → `RECOVERY_WRITE_FAILED`, không chỉnh (#29, #2).
   5. **Bước 0a:** `snapshot_create("StyleMatch {timestamp}")` → lưu `snapshot_id`. Lỗi → tiếp tục chỉ khi file phiên đã ghi (fallback JSON, #2), báo `snapshot: false`.
   6. Chạy `match()` với `user_start = start_settings`, `keys` = bảng `keys` mà `ping` trả, `evaluate` = `set_settings(photo_id, history_name="Style match")` → `render_preview(512)` → fingerprint; callback `on_eval` cập nhật `written_keys` + `last_written_settings` vào file phiên sau **mỗi** lần đánh giá. Không gửi `MaskGroupBasedCorrections` (mask có sẵn giữ nguyên, #11). Khởi điểm là trạng thái hiện tại, không reset (#11).
   7. **Kết thúc (luôn chạy, kể cả `TARGET_CHANGED`, lỗi export, huỷ):** chạy trong `anyio.CancelScope(shield=True)` với timeout = min(mặc định, `t0 + time_budget_s − now`) (luôn ≥ `finalize_p95 + 1 s` nhờ deadline nội bộ); mỗi request trong finalize dùng cùng công thức timeout đó: áp best-so-far bằng `set_settings(photo_id, best, history_name="Style match (kết quả)", finalize=true)` nếu khác trạng thái hiện tại → cập nhật file phiên (`status: done`, `report`) → xoá preview tạm (FR-15) → nhả khoá. Huỷ thì re-raise sau scope (#7). `TARGET_CHANGED` → không có lệnh nào tới ảnh mới (#1). Lỗi export giữa chừng → dừng, áp best (#29).
   8. Báo cáo (FR-08): thông số đổi trước → sau (đánh dấu thông số người dùng có sẵn bị ghi đè, #11), khoảng cách từng thành phần, số lần đánh giá, thời gian, lý do dừng, `snapshot`, tông vùng sáng mẫu/kết quả kèm độ tin cậy (#12), `brightness_limit_hit` (#35), slider chạm biên, **số slider tool đổi so với `start_settings`**.
3. `lr_status` hiển thị phiên gần nhất (trạng thái, lý do dừng) để lệnh sau biết phiên trước kết thúc thế nào (#7). Không lấy khoá.
4. `revert_last(confirm=false)` (toàn ảnh):
   1. Tìm phiên mới nhất còn gắn được của **catalog đang mở + ảnh đang chọn**; không có → `NO_SESSION`. Kiểm `catalog_path` + `photo_id` (uuid); lệch → `TARGET_CHANGED`. `file_name` chỉ để hiển thị trong thông báo, không dùng để so.
   2. Đọc settings hiện tại, so với `last_written_settings` (dung sai step/2, bỏ key dao động D9). Khác và `confirm=false` → `NEEDS_CONFIRM` kèm danh sách trường khác, không đổi gì (#4). Mô tả tool ghi rõ: **chỉ truyền `confirm=true` sau khi người dùng đồng ý rõ ràng**.
   3. Khôi phục theo nhánh D3 (bên dưới), rồi đọc lại và so từng trường toàn ảnh với `start_settings`. Trả `restored: 100%` hoặc danh sách trường lệch. `status: reverted`.
   4. Chạy được sau khi khởi động lại server hoặc Lightroom, vì mọi thứ cần thiết nằm trong file phiên + catalog (#3).
5. Tests `test_session.py` (backend fake mặc định, `-m lr` trên plugin thật).

## Nhánh theo spike

- **D3 = GO cho thông số toàn ảnh (kể cả sau restart LR):** khôi phục bằng `snapshot_restore(snapshot_id)` đã lưu trong file phiên. Không có `snapshot_id` → JSON.
- **D3 = NO-GO, hoặc không có snapshot:** JSON: `set_settings` chỉ với các key trong `written_keys`, giá trị lấy từ `start_settings`; key vắng trong `start_settings` (vì đang ở mặc định) lấy từ bảng mặc định `keys.json`.
- **D2 (`t_eval`):** đặt `n_free` theo quy tắc phase 03. Develop chậm hơn Library (Loupe) > 30% → thêm lệnh plugin nhỏ `switch_module(name)`; `match_style` chuyển sang Library trước vòng lặp và trả về module cũ ở bước kết thúc **không poll chờ** (thời gian của lệnh này nằm trong `finalize_p95` mà D2 đo). p95 > 3 s → mặc định `time_budget_s = 90` (người dùng đã duyệt 2026-11-25; vẫn dưới `tool_timeout_sec = 120` của Codex trong README), tiêu chí tốc độ đổi thành ≤ 90 s.
- **D5:** tên History "Style match" cho vòng lặp, "Style match (kết quả)" cho lần áp cuối.

## Files / modules

- `server/src/lr_style_mcp/{session.py, server.py}`
- `plugin/StyleMatch.lrplugin/Commands.lua` (chỉ khi nhánh D2 cần `switch_module`)
- `server/tests/{test_session.py, fake_plugin.py}` (thêm cờ nếu thiếu)

## Dependencies

Phase 03, 05, 06.

## Acceptance criteria

`pytest server/tests/test_session.py -q` (fake):
- [ ] `switch_target_after_n=10` → phiên dừng với `TARGET_CHANGED`; `lr_status` gọi lúc đó báo ảnh B đang chọn; finalize xong, log của fake cho thấy **không có `set_settings` nào** với ảnh B, ảnh A ở bộ thông số best (#1).
- [ ] `snapshot_fails` + file phiên ghi được → chạy, báo `snapshot: false`; `snapshot_fails` + thư mục phiên không ghi được → `RECOVERY_WRITE_FAILED`, 0 lệnh `set` (#2, #29).
- [ ] Kill tiến trình server giữa phiên (subprocess), khởi động lại → `revert_last` → readback khớp `start_settings` 100% trường toàn ảnh (#3).
- [ ] Chỉnh tay 1 slider trên fake sau phiên → `revert_last()` trả `NEEDS_CONFIRM`, settings không đổi; `revert_last(confirm=true)` → khôi phục 100% (#4).
- [ ] Revert JSON: phiên chỉ ghi 5 key, trong đó 1 key vắng ở `start_settings` → chỉ 5 key đó được gửi, key vắng nhận giá trị mặc định; key người dùng khác không bị chạm.
- [ ] Phiên của catalog khác, hoặc ảnh khác (uuid khác) cùng tên file → `revert_last` không tìm thấy phiên của ảnh đang chọn / trả `TARGET_CHANGED`, không ghi gì.
- [ ] Huỷ bằng `notifications/cancelled` thật trên một MCP client session (subprocess stdio) giữa phiên → sau ≤ 2 s không còn lệnh nào tới fake, best đã áp, file phiên `status: done`, lý do dừng `cancelled` (#7).
- [ ] Ảnh có sẵn HSL + 2 mask → báo cáo liệt kê đúng thông số bị ghi đè; mảng mask trước/sau giống hệt; số slider tool đổi đếm riêng với slider người dùng đã có (#11).
- [ ] `export_fails` ở lần render thứ 5 → dừng, best đã áp, lý do `export_failed` (#29).
- [ ] `render_delay_s=3` → tổng thời gian tool (từ gọi tới trả) **≤ 45 s**, lý do `time_budget` (#25).
- [ ] Vòng lặp kết thúc đúng tại deadline nội bộ (fake chỉnh `render_delay_s` để lần đánh giá cuối xong sát deadline) → best vẫn được áp, tổng ≤ 45 s.
- [ ] `t_eval` thấy trong phiên lớn hơn D2 p95 (fake chậm dần) → `match()` nhận số lớn hơn, không lần đánh giá nào vượt deadline.
- [ ] Người dùng chỉnh tay sau `match_style`, rồi gọi `mask_set` → mở **phiên mới** (snapshot mới), phiên cũ không bị gắn.
- [ ] `time_budget_s=5` hoặc `200` → `INVALID_ARGUMENT`, 0 lệnh `set`.
- [ ] `mask_set` (hoặc `lr_set_settings`) gọi khi `match_style` đang chạy → `BUSY` (#24).
- [ ] Sau mỗi lần đánh giá, file phiên trên đĩa có `last_written_settings` bằng readback của lần đó.
- [ ] Báo cáo luôn có tông vùng sáng (a\*, b\* bin 75; bin 90 chỉ báo kèm độ tin cậy, theo quyết định T1) của mẫu và kết quả, kèm độ tin cậy (#12); ảnh PV cũ → `OLD_PROCESS_VERSION`, 0 lệnh `set` (#17).
- [ ] T4 chạy lại qua fake plugin + `match_style` thật, với `LRSM_GAINS=server/tests/data/gains-toy.json` (biến môi trường duy nhất để đổi file hệ số; mặc định `calibration/gains-pv6.json`): b\* vùng sáng ±3; median L đổi ≤ 5 với `keep`.

`pytest server/tests/test_session.py -m lr -q` (LR thật, catalog thử):
- [ ] `match_style` trên RAW 24 MP xong ≤ 45 s, slider đổi trong Develop, báo cáo có khoảng cách trước/sau (US1).
- [ ] `revert_last` sau đó → so từng trường toàn ảnh với `start_settings`: khớp 100% trong dung sai step/2, 3/3 lần; một trong ba lần thực hiện sau khi thoát/mở lại LR.
- [ ] Thư mục preview tạm `%TEMP%\lr-style-mcp\` rỗng sau phiên (FR-15).

## Risks / open questions

- `finalize=true` là lối đi duy nhất ghi vào ảnh không được chọn; chỉ dùng ở bước kết thúc và có test riêng.
- Codex ngắt ở 60 s nếu người dùng không đặt `tool_timeout_sec`; deadline nội bộ đã trừ finalize nên tool trả trong `time_budget_s`.
- History dồn ~30 bước mỗi phiên (D5); không có API xoá, chỉ ghi README.
