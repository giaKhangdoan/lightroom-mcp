# Phase 04 — Plugin Lua lõi (StyleMatch.lrplugin)

**Cần người dùng:** Có, cho smoke test cuối phase (xem "Việc người dùng phải làm").

## Objective

Làm cứng plugin từ khung spike thành bản dùng thật: cầu nối an toàn (token, allowlist catalog, cổng dự phòng, `BUSY` cho client thứ hai), và các lệnh toàn ảnh FR-01/FR-02/FR-03 với chặn sai ảnh. Plugin nhỏ: khoảng 6 file, không chép cấu trúc Automaat.

## Stories covered

US1, US3, US6 (nền tảng ghi/đọc/render/snapshot).

## Scenarios covered

#1, #5, #6, #8, #10, #16, #18, #21, #24 (plugin `BUSY`), #34 (helper Develop dùng ở phase 08).

## Việc người dùng phải làm

- Thoát và mở lại LR sau mỗi lần sửa plugin (không dùng "Reload Plug-in").
- Mở catalog thử; khi script yêu cầu: chọn đúng một ảnh, chọn hai ảnh, bỏ chọn hết, đổi sang ảnh khác, mở một catalog khác; không chạm LR khi script đang chạy; đóng mọi hộp thoại trước khi chạy.

## Giao thức (cố định ở phase này, phase 05 viết fake plugin theo đúng bảng)

- Mỗi message là một dòng JSON UTF-8 kết thúc `\n`, số encode `%.17g`. Request `{id, token, cmd, args}`; response `{id, ok, result}` hoặc `{id, ok:false, error:{code, message, hint}}`.
- File cầu nối `%APPDATA%\lr-style-mcp\bridge.json` (qua `LrPathUtils.getStandardFilePath("appData")`): `{recv_port, send_port, token, plugin_version, started_at}`. Token mới (`LrUUID`) mỗi lần plugin khởi động. Cạnh nó là `allowed_catalogs.json` (danh sách path catalog được phép ghi).
- `photo_id` = `photo:getRawMetadata("uuid")`. Plugin **không cache** đối tượng ảnh: mỗi lệnh tra lại bằng `catalog:findPhotoByUuid(photo_id)`.

| cmd | args | result | lỗi |
|---|---|---|---|
| `ping` | — | `lr_version, plugin_version, has_mask_api, catalog_path, catalog_allowed, keys` (nội dung `keys.json`) | — |
| `get_selected_photo` | — | `photo_id, file_name, is_raw, process_version, crop, orientation, source_missing, has_smart_preview` | `NO_PHOTO`, `MULTIPLE_PHOTOS` |
| `get_settings` | `photo_id` | toàn bộ `getDevelopSettings()` | `PHOTO_NOT_FOUND` |
| `set_settings` | `photo_id, settings, history_name, finalize?` | `applied[], failed[{key,reason}], clamped[{key,from,to}], readback` | `CATALOG_NOT_ALLOWED`, `TARGET_CHANGED`, `PHOTO_NOT_FOUND`, `WRITE_TIMEOUT`, `READBACK_TIMEOUT`; theo key: `UNKNOWN_KEY`, `WRONG_KEY_FAMILY` |
| `render_preview` | `photo_id, long_edge, out_dir` | `path, ms` | `TARGET_CHANGED`, `SOURCE_MISSING`, `EXPORT_FAILED` |
| `snapshot_create` | `photo_id, name` | `snapshot_id` | `CATALOG_NOT_ALLOWED`, `SNAPSHOT_FAILED` |
| `snapshot_restore` | `photo_id, snapshot_id` | `readback` | `CATALOG_NOT_ALLOWED`, `SNAPSHOT_NOT_FOUND` |
| mọi lệnh | token sai/thiếu | — | `UNAUTHORIZED` |
| mọi lệnh | client mới nối khi đang có request | — | `BUSY` hoặc lỗi kết nối (theo D10) |

## Tasks

1. Xoá `Spike.lua`. `Init.lua` khởi động `Bridge` bằng `postAsyncTaskWithContext`; `Info.lua` giữ một menu item ("Style Match: status").
2. `Bridge.lua`:
   - Cổng gốc 58790/58791. Cổng bị chiếm → thử tối đa 5 cặp kế tiếp; ghi cặp đang dùng vào `bridge.json` (#21). Không có cách đổi cổng nào khác.
   - Kiểm token mọi request (#8). Chỉ `LrSocket` (chỉ localhost).
   - **Guard catalog** (giữ từ phase 01): mọi lệnh ghi kiểm `catalog:getPath()` có trong `allowed_catalogs.json` (so không phân biệt hoa/thường, chuẩn hoá `\`), nếu không → `CATALOG_NOT_ALLOWED`.
   - Một client tại một thời điểm: client mới nối khi đang có request chưa trả → không cắt request đang chạy (#24). Hành vi với client mới theo D10: nếu plugin gửi được thì trả `BUSY`; nếu `LrSocket` chỉ cho từ chối/không nhận kết nối thì để vậy, server đổi lỗi kết nối thành `LR_BUSY`.
   - Giữ các cách chữa của spike: bind lại socket gửi khi client mới nối (khi rảnh), generation counter, `reconnect` khi `timeout`, `LrTasks.pcall` bọc mọi handler (lỗi Lua → response lỗi, không làm chết cầu nối).
3. `Commands.lua`:
   - **Tra ảnh:** mọi lệnh có `photo_id` gọi `findPhotoByUuid`; không thấy → `PHOTO_NOT_FOUND`.
   - **Chặn sai ảnh (#1):** lệnh ghi/render kiểm ảnh vẫn là ảnh được chọn (`getTargetPhoto()` cùng uuid); khác → `TARGET_CHANGED`. `finalize=true` **chỉ** bỏ kiểm "còn được chọn"; ảnh vẫn tra bằng uuid, guard catalog vẫn áp.
   - **`get_selected_photo`:** kiểm `#getTargetPhotos()`: 0 → `NO_PHOTO`, > 1 → `MULTIPLE_PHOTOS`.
   - **`set_settings`:**
     - **Allowlist key** = key có trong bảng biên `plugin/StyleMatch.lrplugin/keys.json` (lấy từ spike D9: min, max, step, mặc định, họ RAW/non-RAW; kèm `accepted_pv`). Plugin đọc file này lúc khởi động và trả nguyên trong `ping`, để server không giữ bản sao. Key ngoài bảng → `failed` với `UNKNOWN_KEY`, không bao giờ được ghi. `MaskGroupBasedCorrections` không nằm trong bảng; chỉ các lệnh nội bộ ở phase 08 mới ghi được nó.
     - Ngoài biên → cắt và báo `clamped`. RAW dùng `Temperature` (K)/`Tint`, non-RAW dùng `IncrementalTemperature`/`IncrementalTint`; sai họ → `WRONG_KEY_FAMILY` cho key đó (#16).
     - Một `withWriteAccessDo(history_name, fn, {timeout=5})` gọi `applyDevelopSettings`. Thoát gate rồi đọc lại mỗi 0,1 s tới khi mọi key khớp **trong dung sai step/2** (key dạng mảng như `ToneCurvePV2012`: so từng phần tử, mỗi phần tử dung sai step/2), timeout 3 s (#6). Báo `applied`/`failed` theo kết quả đọc lại thật (#5).
   - **`render_preview`:** `LrExportSession` với bộ thiết lập trong `research-sdk.md` Q4 (sRGB, JPEG 0.85, longEdge, không sharpening, không watermark, metadata tối thiểu, `LR_collisionHandling="overwrite"`, tên file duy nhất). Không giữ read access qua export. Ảnh offline: có Smart Preview thì export (nếu D10 cho phép), không có → `SOURCE_MISSING` (#18). Thư mục ra có ký tự Unicode vẫn chạy (#10).
   - **Snapshot:** `createDevelopSnapshot` trong write gate, tên có timestamp để không trùng; `applyDevelopSnapshot` theo `snapshot_id` (từ module mà D3 xác nhận chạy được; nếu cần Develop thì gọi helper ở task 4).
4. Helper `ensureDevelop(photo)`: `switchToModule("develop")` nếu đang ở module khác, chờ tới khi Develop hiển thị đúng ảnh (poll 0,1 s, timeout 5 s). Dùng cho snapshot (nếu D3 cần) và cho mask ở phase 08 (#34).
5. `spike/run_spike.py verify-plugin`: chạy lần lượt mọi dòng nghiệm thu bên dưới, in `PASS/FAIL` từng dòng, dừng để nhắc người dùng thao tác khi cần. Phase 05 chuyển các dòng này vào `server/tests/test_bridge.py` chạy được với `pytest -m lr`.

## Nhánh theo spike

- **D8:** nếu đọc lại khớp mà vẫn có preview cũ → thêm bước so mtime/kích thước file export với lần trước và render lại tối đa 1 lần; ghi `stale_retry` trong result. Nếu D8 10/10 sạch → không thêm gì.
- **D9:** bảng key/biên/step lấy đúng từ dump; nếu `ToneCurvePV2012` cần `ToneCurveName2012="Custom"` thì plugin tự thêm. `findPhotoByUuid` là điều kiện bắt buộc (phase 01 đã dừng nếu thiếu).
- **D10:** nếu export Smart Preview không chạy được khi offline → luôn trả `SOURCE_MISSING` cho ảnh offline.
- **D3:** nếu `applyDevelopSnapshot` chỉ chạy trong Develop → `snapshot_restore` gọi `ensureDevelop` trước.
- Phase này **không** chờ D1/D2/D4/D6.

## Files / modules

- `plugin/StyleMatch.lrplugin/{Info.lua, Init.lua, Bridge.lua, Json.lua, Commands.lua, keys.json}` (xoá `Spike.lua`)
- `spike/run_spike.py` (lệnh `verify-plugin`)

## Dependencies

Phase 01 (`spike.md` có D3, D8, D9, D10).

## Acceptance criteria

Kiểm bằng `python spike/run_spike.py verify-plugin` trên catalog thử:
- [ ] Mở catalog khác → `ping` trả `catalog_allowed: false`; `set_settings` và `snapshot_create` trả `CATALOG_NOT_ALLOWED`, settings không đổi.
- [ ] Request không token hoặc sai token → `UNAUTHORIZED`, `getDevelopSettings()` trước/sau giống hệt (#8).
- [ ] Chiếm cổng 58790 bằng một socket khác trước khi mở LR → plugin bind 58792/58793 và `bridge.json` ghi đúng cổng (#21).
- [ ] Không chọn ảnh → `NO_PHOTO`; chọn 2 ảnh → `MULTIPLE_PHOTOS`.
- [ ] Chọn ảnh B sau khi lấy `photo_id` của ảnh A → `set_settings(A)` trả `TARGET_CHANGED`, ảnh B không đổi; `set_settings(A, finalize=true)` chỉ đổi ảnh A (#1).
- [ ] `set_settings` 30 key trong đó 1 key không có trong bảng → `applied` 29, `failed` 1 (`UNKNOWN_KEY`), key đó không xuất hiện trong readback (#5). `MaskGroupBasedCorrections` gửi qua `set_settings` → `UNKNOWN_KEY`.
- [ ] JPEG + `Temperature=5500` → `WRONG_KEY_FAMILY`; `IncrementalTemperature=150` → `clamped` về 100 (#16).
- [ ] Exposure +2 → `set_settings` trả sau khi đọc lại khớp → `render_preview` ngay → L trung bình JPEG đổi, 10/10 lần (#6).
- [ ] Ảnh offline không Smart Preview → `SOURCE_MISSING` với hint (#18).
- [ ] Export vào `%TEMP%\lr-style-mcp\Ảnh thử\` thành công (#10).
- [ ] `snapshot_create` → đổi 10 key → `snapshot_restore` → readback khớp 100% trường trong dung sai step/2 (trừ key dao động D9).
- [ ] Client thứ hai nối khi client một đang chờ một `render_preview` → client một vẫn nhận kết quả đúng; client hai nhận `BUSY` hoặc lỗi kết nối (đúng như D10 ghi) (#24).
- [ ] Một handler ném lỗi Lua → response `ok:false`, lệnh kế tiếp vẫn chạy.
- [ ] Kill client Python 3 lần liên tiếp → lần nối thứ 4 vẫn `ping` được, không restart LR.

## Risks / open questions

- `getTargetPhoto()` trả ảnh "most selected" kể cả khi chọn nhiều; vì vậy kiểm `#getTargetPhotos()` riêng.
- Lựa chọn rỗng làm `getTargetPhotos()` trả cả filmstrip; `NO_PHOTO` dựa vào `getTargetPhoto() == nil`.
- Nếu chép nguyên đoạn nào từ Automaat (MIT) → thêm vào `NOTICE`.
