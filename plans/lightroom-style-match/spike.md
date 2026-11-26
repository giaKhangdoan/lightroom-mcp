# Hướng dẫn chạy spike Lightroom

**Lưu ý (quan sát 2026-11-25, LrC 13.0.1):** dù có `LrForceInitPlugin = true`, plugin KHÔNG tự khởi động khi mở Lightroom; `bridge.json` chỉ được tạo sau khi bấm **Library → Plug-in Extras → Style Match Spike** (hoặc mở Plug-in Manager). Mỗi lần mở lại Lightroom (đổi catalog, restart trong D3/D6) phải bấm menu này trước khi chạy script. Phase 04 phải sửa (so với ToneRelay: LrSdkVersion 5.0, có LrPluginInfoProvider).

Chạy `netstat -ano | findstr 5879`; hai cổng 58790/58791 phải hiện địa chỉ 127.0.0.1.

Chỉ dùng bản sao ảnh trong catalog thử `E:\lr-test\StyleMatchTest.lrcat`. Bật GPU, tắt **Automatically write changes into XMP**, tải model Sky bằng cách tạo mask thủ công, cài `plugin\StyleMatch.lrplugin`, rồi thoát và mở lại Lightroom. Mỗi lần sửa plugin phải khởi động lại Lightroom. Chọn đúng một ảnh, đóng hộp thoại trước khi chạy; bấm OK nếu Lightroom hiện hộp thoại trong lúc đo. Chạy lệnh bằng `.venv\Scripts\python.exe spike\run_spike.py <lệnh>`. Kết quả JSONL và ảnh xuất nằm trong `spike/out/`; ghi đường dẫn catalog từ ping cho từng lần đo.

1. **Guard:** mở catalog khác, chọn ảnh bản sao, chạy `guard`; xác nhận `CATALOG_NOT_ALLOWED` và diff rỗng. Mở lại catalog thử và chạy lại để xác nhận lệnh ghi hoạt động.
2. **D10:** chạy `d10`, lần lượt chọn RAW offline có Smart Preview và ảnh offline không có Smart Preview. Ghi lỗi thực tế, kết quả đường dẫn temp tiếng Việt, ping và chuỗi 100 KB. Khởi động lại client ba lần; thử client thứ hai khi client đầu đang có request và ghi kết quả cả hai.
3. **D9:** chạy `d9`, lần lượt chọn RAW/JPEG mặc định và đã chỉnh, rồi ảnh dùng Process Version cũ; dùng bản sao để thử step và curve. So sánh các key thiếu, dao động, readback và UUID.
4. **D2:** chọn RAW khoảng 24 MP, chạy `d2`, đặt Library Loupe hoặc Develop Loupe khi được nhắc. Ghi median/p95 cho mỗi kích thước, thời gian apply, finalize và kết quả thử tái sử dụng export session.
5. **D8:** chọn RAW bản sao, chạy `d8`, kiểm tra baseline và 10 cặp render +2/0 cùng L* trung bình; ghi số cặp mới.
6. **D7:** chọn một ảnh, chạy `d7`, giữ nguyên chỉnh sửa; ghi ΔL/Δa/Δb trung bình và p99 của 10 cặp.
7. **D5:** chọn ảnh bản sao trong Develop, chạy `d5`; đếm bước History sau từng kiểu ghi, có và không có nhóm.
8. **D3:** chọn ảnh có Sky mask và Radial Gradient, chạy `d3`; thay đổi ảnh khi được nhắc, quan sát mask và thông báo AI sau khôi phục tại Library và Develop. Lưu snapshot ID, khởi động lại Lightroom rồi chạy `d3 --resume SNAPSHOT_ID`; ghi diff và trạng thái mask.
9. **D6:** chọn RAW có trời, chạy `d6`; quan sát panel, tên và ID của subject/sky/background; sau đó chọn ảnh trong nhà. Ghi hộp thoại và thời gian. Sau restart, chọn lại ảnh đầu và chạy `d6 --resume` để so sánh ID.
10. **D1:** chọn ảnh có AI mask, chạy `d1`; quan sát sau hai lần ghi lại, xem tool radial có xuất hiện. Thử geometry radial và linear tại (0.25, 0.25) trên ảnh thường, ảnh crop và ảnh dọc; lưu render, đo tâm và sai số phần trăm. Ghi NO-GO nếu không thử được.
11. **D4:** cấu hình Codex và Gemini chạy `.venv\Scripts\python.exe spike\mcp_image_probe.py` như MCP stdio server. Ghi `codex --version`, `gemini --version`; ở mỗi client gọi tool `split_image` và hỏi “ảnh bên trái màu gì?”, chép câu trả lời.

Các mẫu D2 gồm cả `t_eval` (apply, readback, export và phân tích fingerprint) cho mỗi module.
D2 và `t_eval` bao gồm thời gian `apply` đọc toàn bộ settings một lần trước khi ghi.
D9 đo white balance RAW và các key incremental trên JPEG; range không đọc được được giữ rỗng.
D9 báo step là khoảng cách nhỏ nhất quan sát được giữa các giá trị đọc lại.
D8 xuất baseline trước khi đếm số lần L* đổi theo hướng mong đợi. D1 lưu crop và orientation;
với `CropAngle` khác 0, sai số để trống và cần đánh giá bằng render. `displayed_point` giả định
crop nằm trong hệ tọa độ ảnh gốc; đây là giả thuyết chính phép thử này cần kiểm tra.

## Kết quả

| ID | Đo được | Kết luận | Phase đổi theo |
|---|---|---|---|
| Guard | Catalog thử `E:\lr-test\StyleMatchTest\StyleMatchTest.lrcat`: apply chạy (16–40 ms, `Exposure2012` +0.37 đọc lại khớp). Catalog `E:\lr-test\Khac\Khac.lrcat`: `CATALOG_NOT_ALLOWED`. LrC 13.0.1 (build 202310121438). Ghi chú cho D9: ProcessVersion hiện tại = "15.4"; JPEG có sẵn `IncrementalTemperature/Tint` = 0; RAW có `Temperature`/`Tint` (5000/18 khi As Shot) và key `Look`. | GO | 04 (guard giữ nguyên) |
| D1 | (d1) `createNewMask("radialGradient")` **không** thêm tool nếu không kéo chuột → không dùng LrDevelopController cho gradient. (d2) Ghi lại `MaskGroupBasedCorrections` không đổi gì: trực tiếp → diff rỗng; **sau vòng JSON** → diff rỗng; Sky AI mask vẫn đúng, không hộp thoại. Lần chạy đầu lỗi `Assertion failed: packed` do Json.lua gắn metatable vào mảng; đã sửa (commit 42ff8ea, bỏ metatable trước khi ghi). (d3/d4) Ghi radial (Left/Right/Top/Bottom 0.15–0.35) và linear (FullX 0.15 → ZeroX 0.35) bằng `applyDevelopSettings`: LR lưu được (thêm `Flipped: true` cho radial). **Toạ độ nằm trong khung cảm biến gốc chưa crop/xoay**: ảnh DA → hiện ở (0.25, 0.75), đo (0.248, 0.766), sai 1,6%; ảnh BC → (0.75, 0.25), đo (0.750, 0.250), sai ~0%; ảnh crop (L .225 T .264 R .718 B .483) → điểm nằm ngay ngoài mép trên, chỉ thấy một phần, khớp. Linear: dải hiệu ứng đúng phía trên cả 3 ảnh (ảnh `spike-d1-gradients.jpg`). Script không tự tính vị trí mong đợi vì `orientation` của get_selected_photo trả nil (lấy từ settings thì có). | **GO: `add_light` giữ P1.** Phase 08 đổi toạ độ hiển thị → khung cảm biến bằng crop (L/T/R/B, CropAngle) và orientation (AB, BC, DA, …; đã kiểm DA, BC, AB+crop); chỉ append entry mới; mask revert có thể ghi lại mảng (d2 an toàn). Chưa kiểm: CropAngle ≠ 0. | 08 (add_light P1, phép đổi toạ độ), 07/08 (revert mask bằng ghi lại mảng hoặc snapshot) |
| D2 | RAW 24 MP (CR2), GPU bật, XMP auto-write **tắt**. Export 512: Library median 1016 / p95 1095 ms; Develop median 1035 / p95 1066 ms. Export 1024 ≈ như 512 (median 1021–1037 ms) → thời gian bị chặn bởi bước chờ nội bộ ~0,5 s của `waitForRender` (mẫu dồn về 500 hoặc 1000 ms). apply 12 key: median 274 / p95 330 ms; apply 25 key: median 1164 / p95 1396 ms. **t_eval** (apply + readback + export 512 + analyze): Library median 1430 / p95 1603 ms; Develop median 1446 / p95 1606 ms → Develop **không** chậm hơn Library. `finalize_p95` không có số đo riêng; lấy p95 apply 25 key = 1,40 s làm ước lượng. Dùng lại export session: trả về file cũ ngay (0 ms), **không render lại** → không dùng được. | GO: t_eval p95 = 1,61 s → `n_free` = 8, `time_budget_s` giữ 45 s (≈ 24 lần đánh giá ≥ 22). Không cần `switch_module` sang Library. | 03 (n_free 8, t_eval 1,61 s), 06/07 (`t_eval_p95`=1.61, `finalize_p95`≈1.40), 05 (view/compare dùng 1024, cùng giá) |
| D3 | Ảnh `07` (Sky AI mask + Radial). Snapshot tạo trong write gate. Khôi phục khi đang ở **Library**: **không có tác dụng** (`Exposure2012` 1.66 vẫn còn). Khôi phục khi ở **Develop**: diff rỗng → **100%**, kể cả mask Radial đã xoá. **Sau khi thoát/mở lại LR**, khôi phục bằng `snapshot_id` đã lưu (ở Develop): diff rỗng, Sky + Radial quay lại, **không** có thông báo "Update AI settings". | GO có điều kiện: snapshot khôi phục 100% (toàn ảnh + mask, cả sau restart) **chỉ khi ở Develop**. `switch_module` không đáng tin khi LR không được focus (D9) → hoàn tác toàn ảnh dùng JSON (`written_keys` qua applyDevelopSettings, chạy ở mọi module); hoàn tác mask dùng snapshot và **yêu cầu LR đang ở Develop** (không phải thì trả `NEEDS_DEVELOP` kèm hướng dẫn bấm D). | 04 (snapshot_restore kiểm module), 07 (revert toàn ảnh = JSON), 08 (mask = snapshot ở Develop) |
| D4 | Codex CLI **0.171.0** (model GPT-6-Luna) gọi `lrprobe.split_image` → "Returned image", trả lời **"Nửa bên trái ảnh màu đỏ"** (đúng). Gemini: **không kiểm** — người dùng không dùng Gemini. | GO cho Codex: `view_current`/`compare` trả image content trực tiếp, không cần fallback đường dẫn. Gemini chuyển sang tuỳ chọn (không còn tiêu chí bắt buộc). | 05 (trả ảnh), 09 (README chỉ Codex; Gemini tuỳ chọn) |
| D5 | Ảnh `02` trong Develop, History ban đầu 17 bước. 1 lần `applyDevelopSettings` 12 key → 18 (**+1 bước**). 12 lần `setValue` không gộp → +2 bước; có gộp (`setTrackingDelay`/`setMultipleAdjustmentThreshold`) → +3 bước (gộp không giúp gì). (Người chạy ghi "18" là tổng và "2"/"3" là phần tăng; cách đọc này hợp lý nhưng không chắc chắn tuyệt đối.) | GO: mỗi lần đánh giá thêm 1 bước History → một phiên `match_style` (~24 lần đánh giá + 1 lần chốt) để lại khoảng **25 bước**. Không có API xoá; ghi vào README. | 07 (đặt `history_name`), 09 (README) |
| D6 | Ảnh `01` ở Develop. `createNewMask("aiSelection", …)` tạo được **subject, sky, background** (background báo `Subtype: "object"`, `MaskSubCategoryID: 22`); tìm mask mới bằng diff `getAllMasks()` OK. Thời gian: subject 1,7 / 1,8 s, sky 1,9 / 2,2 s, background 2,5 / 1,8 s (lần đầu / lần hai; model AI đã tải sẵn). `local_Exposure` = 1 và `local_Temperature` = 10 đặt qua selectMask + setValue hiện đúng trong panel. Tên mask do LR tự đặt ("Mask N"); SDK **không** có cách đặt tên. `mask_id` giữ nguyên khi chuyển Library → Develop và **sau khi restart LR** (`same: true`). Sky trên ảnh trong nhà `03`: không tạo mask, lệnh chờ tới timeout **~40 s** rồi trả rỗng. | GO: subject/sky/background là P1; định danh mask bằng **ID** (không dùng tên `AI-…`). Timeout tạo mask nên ~10 s sau lần đầu (đo 1,7–2,5 s), trả `NO_DETECTION`. | 08 (kinds P1, ID, timeout 10 s, `NO_DETECTION`) |
| D7 | 10 cặp render cùng thông số trên `01`: ΔL/Δa/Δb trung bình **0,0** và p99 **0,0** theo từng pixel. Render hoàn toàn tất định. | GO: không có nhiễu render → DFO-LS `objfun_has_noise=False`, bước probe chỉ cần vượt làm tròn slider (step D9). | 03, 06 (noise = 0; T5 vẫn giữ làm biên an toàn) |
| D8 | 20 lần xen kẽ Exposure +2 / 0 trên RAW `01`: L* trung bình luôn 63,07 (+2) và 38,51 (0), đổi đúng hướng **10/10 cặp** (`fresh_count` = 10). Export ~1,03 s mỗi lần. | GO: đọc lại khớp rồi export ngay là đủ, **không** cần so mtime hay render lại. | 04 (bỏ nhánh `stale_retry`) |
| D9 | Không key nào vắng ở ảnh mặc định (getDevelopSettings trả đủ key) → bảng mặc định = dump ảnh mặc định. Không key dao động giữa 2 lần đọc. `findPhotoByUuid` OK. PV hiện tại "15.4", PV cũ thấy "10.0". RAW: `Temperature` 2000–50000 (step 1), `Tint` −150…150; JPEG: `IncrementalTemperature/Tint` (range suy ra ±100). Step khi ở Develop: Exposure2012 0.01, Temperature 1, còn lại 1. **Ngoài Develop, applyDevelopSettings lưu nguyên số lẻ (1.23)**; trong Develop bị làm tròn → plugin phải làm tròn theo step trước khi ghi. Thiếu đo: step JPEG; một số key ghi "suy ra" trong bảng. Ghi lỗi: lệnh `switch_module` báo OK nhưng LR không chuyển sang Develop khi cửa sổ không focus. | GO (bảng key bên dưới) | 04 (keys.json, làm tròn trước khi ghi, PV chấp nhận = ["15.4"], switch_module cần kiểm lại) |
| D10 | Ping round-trip 32 ms; dòng 100 KB nguyên vẹn. Client 2 nối khi client 1 đang export 1024: client 1 nhận kết quả bình thường (1038 ms), client 2 **timeout ở handshake** (không nhận được `BUSY`). Kill client đột ngột 3 lần liên tiếp: lần nối 1 và 3 timeout handshake (5 s), lần 2 OK; ping sau đó OK (plugin tự phục hồi). Export vào `%TEMP%\lr-style-mcp\Ảnh thử\` OK (512 ms). Offline có Smart Preview: export OK (507 ms). Offline không Smart Preview: lỗi `The file could not be found.` | GO, kèm điều kiện: (1) client thứ hai → server map timeout handshake thành `LR_BUSY`; (2) sau khi client chết đột ngột, handshake có thể trượt vài giây → cửa sổ handshake phía server ~15 s và thử lại; (3) ảnh offline có Smart Preview export được, không có → `SOURCE_MISSING`. | 04 (map lỗi "could not be found" → `SOURCE_MISSING`), 05 (handshake ~15 s + retry, `LR_BUSY`) |

## Quyết định

- **`add_light`: P1** (D1 GO trên LrC 13.0.1). Toạ độ ghi trong khung cảm biến gốc; phase 08 đổi từ khung hiển thị bằng crop + orientation. Chưa kiểm CropAngle ≠ 0.
- **Ngân sách:** `t_eval` median 1,45 s / p95 1,61 s (Develop, số tệ hơn); Library không nhanh hơn → không chuyển module. `finalize_p95` ≈ 1,40 s (ước lượng = p95 apply 25 key). `n_free` = 8, `time_budget_s` = 45 s (≈ 24 lần đánh giá).
- **Nhiễu render:** 0 (D7) → `objfun_has_noise=False`. Preview luôn mới sau readback (D8) → không cần retry.
- **Hoàn tác:** toàn ảnh bằng JSON (`written_keys`, applyDevelopSettings, mọi module). Mask: snapshot (100% kể cả sau restart, **chỉ ở Develop**) hoặc ghi lại mảng `MaskGroupBasedCorrections` (an toàn theo D1 d2).
- **Client:** Codex trả ảnh trực tiếp (D4). Gemini không dùng → tuỳ chọn.
- **Mask kind P1:** subject, sky, background (background = `Subtype "object"`). `people` → `UNSUPPORTED`. Định danh mask bằng **ID** (giữ qua restart); không đặt tên được. Timeout tạo mask ~10 s → `NO_DETECTION` (sky trên ảnh trong nhà treo ~40 s).
- **Bảng key/step/mặc định:** xem "Bảng key D9" bên dưới; PV chấp nhận `["15.4"]`; mọi key luôn có mặt ở mặc định; plugin phải làm tròn theo step trước khi ghi.
- **Việc phase 04 phải sửa từ spike:** (1) plugin không tự khởi động khi mở LR (phải bấm Plug-in Extras); (2) `switch_module` báo OK nhưng không chuyển khi LR không focus; (3) `get_selected_photo` trả `orientation` nil (đọc từ settings); (4) Json.lua: không để metatable lọt vào dữ liệu ghi; (5) lỗi "could not be found" → `SOURCE_MISSING`; (6) phía server: handshake ~15 s + retry, client thứ hai → `LR_BUSY`.

## Bảng key D9 (cho keys.json phase 04)

```json
{
 "process_versions_accepted": [
  "15.4"
 ],
 "process_versions_old_seen": [
  "10.0"
 ],
 "keys": {
  "Blacks2012": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "Clarity2012": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "ColorGradeBlending": {
   "min": 0,
   "max": 100,
   "step": 1,
   "default": 50,
   "source": "suy ra",
   "format": "both"
  },
  "ColorGradeGlobalHue": {
   "min": 0,
   "max": 360,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "ColorGradeGlobalLum": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "ColorGradeGlobalSat": {
   "min": 0,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "ColorGradeHighlightLum": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "both"
  },
  "ColorGradeMidtoneHue": {
   "min": 0,
   "max": 360,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "ColorGradeMidtoneLum": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "ColorGradeMidtoneSat": {
   "min": 0,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "ColorGradeShadowLum": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "Contrast2012": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "Dehaze": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "Exposure2012": {
   "min": -5,
   "max": 5,
   "step": 0.01,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "Highlights2012": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "HueAdjustmentAqua": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "HueAdjustmentBlue": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "HueAdjustmentGreen": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "HueAdjustmentMagenta": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "HueAdjustmentOrange": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "HueAdjustmentPurple": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "HueAdjustmentRed": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "HueAdjustmentYellow": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "IncrementalTemperature": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "jpeg"
  },
  "IncrementalTint": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "jpeg"
  },
  "LuminanceAdjustmentAqua": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "both"
  },
  "LuminanceAdjustmentBlue": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "both"
  },
  "LuminanceAdjustmentGreen": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "both"
  },
  "LuminanceAdjustmentMagenta": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "both"
  },
  "LuminanceAdjustmentOrange": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "both"
  },
  "LuminanceAdjustmentPurple": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "both"
  },
  "LuminanceAdjustmentRed": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "both"
  },
  "LuminanceAdjustmentYellow": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "both"
  },
  "Saturation": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "SaturationAdjustmentAqua": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "SaturationAdjustmentBlue": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "SaturationAdjustmentGreen": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "SaturationAdjustmentMagenta": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "both"
  },
  "SaturationAdjustmentOrange": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "SaturationAdjustmentPurple": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "suy ra",
   "format": "both"
  },
  "SaturationAdjustmentRed": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "SaturationAdjustmentYellow": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "Shadows2012": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "SplitToningBalance": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "SplitToningHighlightHue": {
   "min": 0,
   "max": 360,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "SplitToningHighlightSaturation": {
   "min": 0,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "SplitToningShadowHue": {
   "min": 0,
   "max": 360,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "SplitToningShadowSaturation": {
   "min": 0,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "Temperature": {
   "min": 2000,
   "max": 50000,
   "step": 1,
   "default": 5000,
   "source": "đo",
   "format": "raw"
  },
  "Texture": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "Tint": {
   "min": -150,
   "max": 150,
   "step": 1,
   "default": 18,
   "source": "đo",
   "format": "raw"
  },
  "Vibrance": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  },
  "Whites2012": {
   "min": -100,
   "max": 100,
   "step": 1,
   "default": 0,
   "source": "đo",
   "format": "both"
  }
 }
}
```

## Phase 04 – kiểm trên Lightroom thật (2026-11-26)

`verify-plugin` đạt 15/16 dòng. Ghi chú:
- **Auto-start:** lần chạy thứ 2, plugin bind cổng 21 s sau khi LR mở, có vẻ đã tự khởi động nhờ `LrPluginInfoProvider` + `LrShutdownPlugin`. Người dùng chưa xác nhận có bấm menu hay không, nên chưa chắc chắn.
- **Readiness của LrSocket:** LR không báo socket sẵn sàng khi chưa có client. Plugin nhận cặp cổng nếu sau ~1,5 s không có "failed to open".
- **Lệnh chồng nhau trên cùng một client:** xử lý bằng hàng đợi FIFO, không trả BUSY.
- **Handshake sau khi client ngắt:** cần cửa sổ ~15 s và thử lại (phía server, phase 05).
- **has_smart_preview:** LrC 13 không có metadata này (luôn null). Smart Preview của ảnh thử 08 bị mất sau khi thư mục được nối lại rồi đổi tên, nên dòng kiểm xuất từ Smart Preview không đo được. Spike D10 đã chứng minh xuất từ Smart Preview chạy được.

