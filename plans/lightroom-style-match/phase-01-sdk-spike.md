# Phase 01 — Spike FR-00 trên Lightroom Classic thật

**Cần người dùng:** CÓ (xem "Việc người dùng phải làm"). Agent viết code, chạy script Python từ shell, ghi `spike.md`.

## Objective

Đo trên máy người dùng các giả định SDK mà các phase sau dựa vào, và ghi ra `plans/lightroom-style-match/spike.md` với bảng quyết định D1–D10 (GO/NO-GO, số đo, phase bị ảnh hưởng). Phase 04 bắt đầu khi `spike.md` có D3, D8, D9, D10; phase 07 cần thêm D2; phase 08 cần D1 và D6; phase 05/09 cần D4.

## Stories covered

US3 (D4), US4 (D6), US5 (D1), US6 (D3), US7 (D4). Gián tiếp US1 (D2, D7, D8).

## Scenarios covered

#2 (D3), #6 (D8), #8 (allowlist catalog), #10 (D10 temp Unicode), #18 (D10 Smart Preview), #19 (D4), #20 (D1, D6), #31 (D5).

## Việc người dùng phải làm

1. Bật GPU acceleration (Preferences → Performance) trước khi đo D2.
2. Tạo catalog thử `E:\lr-test\StyleMatchTest.lrcat`, trong Catalog Settings → Metadata **tắt "Automatically write changes into XMP"**.
3. Tải trước các model AI masking (mở Masking, tạo thử Select Sky một lần bằng tay để LR tải model).
4. Import **bản sao** ảnh (danh sách ở task 2). Trên một bản sao RAW, **vẽ tay một Sky mask và một Radial Gradient** để làm ảnh thử D3 (hoặc chạy D3 sau D6/D1 trên ảnh do spike tạo).
5. Cài plugin (Plug-in Manager → Add → `plugin\StyleMatch.lrplugin`). **Sau mỗi lần sửa plugin: thoát và mở lại LR**, không dùng "Reload Plug-in".
6. Khi script yêu cầu: chọn **đúng một ảnh**, không bấm gì trong LR trong lúc script đang chạy; đóng mọi hộp thoại đang mở trước khi chạy; bấm OK nếu LR bật hộp thoại.
7. Nhìn panel Masking và vị trí gradient khi được hỏi; chạy Codex và Gemini với `spike/mcp_image_probe.py`, chép câu trả lời.
8. Mở một catalog khác (bất kỳ, ví dụ catalog trống mới) cho test allowlist.

## Tasks

1. `git init` ở `E:\lightroom-mcp`, `.gitignore` (`spike/out/`, `__pycache__/`, `.venv/`, `*.jpg` tạm), commit đầu chỉ có `plans/`. **Task này mở khoá phase 02 ngay.**
2. Danh sách ảnh trong catalog thử: 1 RAW ~24 MP có trời; 1 JPEG; 1 ảnh không có trời (trong nhà); 1 ảnh đã crop + 1 ảnh dọc (portrait orientation); 1 RAW đã build Smart Preview rồi đổi tên thư mục gốc cho offline; 1 bản sao RAW có Sky mask + Radial vẽ tay (D3).
3. Plugin tối thiểu đặt **đúng chỗ cuối cùng** `plugin/StyleMatch.lrplugin/` (để phase 04 làm cứng tiếp, không viết lại):
   - `Info.lua` (`LrSdkVersion = 8.0`, `LrForceInitPlugin = true`, một menu item để eager load);
   - `Json.lua` (encode/decode, escape ký tự điều khiển và UTF-8, số encode bằng `%.17g`);
   - `Bridge.lua`: 2 `LrSocket` (`receive` 58790 / `send` 58791), một dòng JSON có `id` mỗi message, `postAsyncTaskWithContext`, `reconnect` khi `timeout`, bind lại socket gửi khi có client mới, generation counter; **guard catalog**: `ping` trả `catalog:getPath()`; mọi lệnh ghi (kể cả lệnh apply của spike) trả `CATALOG_NOT_ALLOWED` nếu path không có trong `%APPDATA%\lr-style-mcp\allowed_catalogs.json`; file thiếu thì plugin tạo với đúng một dòng `E:\lr-test\StyleMatchTest.lrcat`;
   - `Spike.lua`: các lệnh chỉ dùng cho spike (dump settings, apply, export, snapshot, mask, gradient, version). Mọi lệnh ghi đi qua guard. File này **xoá ở phase 04**.
4. `spike/run_spike.py`: client socket Python tối giản, chạy từng thí nghiệm theo tên (`python spike/run_spike.py timing`), in kết quả JSON và lưu render vào `spike/out/`.
5. Thí nghiệm (mỗi thí nghiệm ghi số đo vào `spike.md`):
   - **Guard:** mở catalog khác → gửi apply → `CATALOG_NOT_ALLOWED`, settings không đổi; quay lại catalog thử → apply chạy.
   - **D10** `LrApplication.versionTable()`; ping round-trip; dòng JSON 100 KB đi nguyên vẹn; kill/khởi động lại script Python 3 lần, plugin tự phục hồi không cần restart LR; **client thứ hai nối khi client một đang có request chạy dở: chuyện gì xảy ra** (client một có bị ảnh hưởng không; client hai bị từ chối kết nối, treo, hay plugin gửi được `BUSY`); export vào thư mục temp có tên tiếng Việt (`%TEMP%\lr-style-mcp\Ảnh thử\`); export ảnh offline có Smart Preview và ảnh offline không có Smart Preview (ghi thông báo lỗi thật).
   - **D9** dump `getDevelopSettings()` cho RAW và JPEG ở mặc định và sau khi chỉnh: danh sách key thật (2012, `IncrementalTemperature`, định dạng curve); **key nào vắng khi ở mặc định** (→ bảng mặc định); **bước (step) của từng key** (đặt giá trị lẻ như 12.37, đọc lại xem bị làm tròn tới đâu); `ToneCurvePV2012` có áp khi thiếu `ToneCurveName2012` không; key nào tự đổi giữa hai lần đọc liền nhau (danh sách "dao động"); các chuỗi `ProcessVersion` thấy được trên ảnh mới và ảnh PV cũ (tạo bằng cách đổi PV trong Calibration panel trên bản sao) → danh sách PV chấp nhận; `catalog:findPhotoByUuid` có tồn tại và tìm đúng ảnh theo `getRawMetadata("uuid")` trên bản này không.
   - **D2/a** thời gian export 512 px và 1024 px của RAW 24 MP, 20 lần mỗi cỡ, GPU bật, đo **khi LR đang ở Library (chế độ Loupe) và khi ở Develop loupe**: median, p95 mỗi trường hợp; thử dùng lại một export session có nhanh hơn không; thời gian một `applyDevelopSettings` 12 key + đọc lại. **`finalize_p95`** = p95 của một `applyDevelopSettings` ~25 key + đọc lại + `switchToModule` về Develop không poll (20 lần). Ghi trạng thái "Automatically write changes into XMP" (phải là tắt).
   - **D8/b** áp Exposure +2 → thoát write gate → đọc lại tới khi khớp → export ngay → L trung bình của JPEG có đổi không. Lặp 10 lần, xen kẽ +2/0.
   - **D7** cùng thông số render hai lần (10 cặp): ΔL, Δa, Δb trung bình và p99 theo pixel (tham khảo; phase 06 đo lại bằng dấu vân tay).
   - **D5/e** số bước History sau 1 lần `applyDevelopSettings` 12 key, sau 12 lần `setValue` có và không có mẹo `setTrackingDelay`/`setMultipleAdjustmentThreshold`.
   - **D3/f** trên ảnh thử D3: tạo snapshot (trong `withWriteAccessDo`) → đổi mọi thứ → `applyDevelopSnapshot` → diff `getDevelopSettings()` từng trường (trừ key dao động). Thử từ Library và từ Develop. **Thoát và mở lại LR, khôi phục bằng `snapshot_id` đã lưu** từ trước khi restart. AI mask có hiện lại không, có nhắc "Update AI settings" không.
   - **D6/c** `createNewMask("aiSelection", subtype)` cho subject, sky, background: thời gian lần đầu và lần hai; tìm mask mới bằng diff `getAllMasks()`; đặt `local_Exposure`, `local_Temperature` qua `selectMask` + `setValue`, panel có hiện không (người dùng nhìn); chạy sky trên ảnh không có trời, ghi hành vi (modal? plugin bị chặn bao lâu?); có đặt tên mask được không; **`mask_id` có giữ nguyên sau khi sang Library rồi vào lại Develop, và sau khi restart LR không**.
   - **D1/d** (d1) `createNewMask("radialGradient")` có thêm tool mà không cần kéo chuột không; (d2) ghi lại `MaskGroupBasedCorrections` **không đổi gì** trên ảnh có AI mask, AI mask còn render đúng không; lặp lại d2 sau khi mảng đã đi **một vòng JSON đầy đủ** (plugin → `run_spike.py` decode/encode → plugin), rồi diff mảng đọc lại với mảng gốc từng trường; (d3) thêm radial tại tâm (0.25, 0.25) qua `applyDevelopSettings`, đo vị trí trên render (sai số ≤ 5% cạnh ảnh); (d4) lặp d3 trên ảnh đã crop và ảnh dọc. Linear gradient: lặp d3 với `Mask/Gradient`.
   - **D4/g** `spike/mcp_image_probe.py`: MCP server tối giản (`mcp>=2.3,<3`, `MCPServer`) một tool trả JPEG nửa trái đỏ, nửa phải xanh. Người dùng hỏi trong Codex và Gemini "ảnh bên trái màu gì". Ghi `codex --version`, `gemini --version`, câu trả lời.
6. Viết `spike.md`: bảng D1–D10 theo mẫu `| ID | Đo được | Kết luận | Phase đổi theo |`, kèm phần "Quyết định" nêu rõ:
   - `add_light`: P1 hay P2;
   - `t_eval` median/p95 (số tệ hơn giữa Library Loupe và Develop) và `finalize_p95` → `n_free` mặc định; Develop chậm hơn Library > 30% thì vòng lặp chạy ở Library;
   - đường hoàn tác toàn ảnh: snapshot hay JSON; mask: snapshot, ghi lại mảng, hay chỉ xoá mask của tool;
   - mỗi client: trả ảnh hay trả đường dẫn;
   - kind mask nào P1, kind nào `UNSUPPORTED`; định danh mask bằng id hay tên `AI-…`;
   - bảng step + bảng mặc định + danh sách PV chấp nhận (dạng JSON dán được vào code phase 04).

## Files / modules

- `.gitignore`, `plugin/StyleMatch.lrplugin/{Info.lua, Json.lua, Bridge.lua, Spike.lua}`
- `spike/run_spike.py`, `spike/mcp_image_probe.py`, `spike/out/` (gitignored)
- `plans/lightroom-style-match/spike.md`

## Dependencies

Không. Task 1 phải xong trước phase 02.

## Acceptance criteria

- [ ] `git log` có commit đầu; `spike/out/` không bị track.
- [ ] Mở catalog khác → lệnh apply của spike trả `CATALOG_NOT_ALLOWED`, `getDevelopSettings()` trước/sau giống hệt; trên catalog thử lệnh chạy.
- [ ] `spike.md` có đủ 10 dòng D1–D10, mỗi dòng có **số đo** (thời gian, số bước, sai số %, có/không) và kết luận GO/NO-GO; không dòng nào để "chưa thử" trừ khi ghi lý do và phase nào chịu hậu quả.
- [ ] D2 có median và p95 từ ≥ 20 lần đo mỗi cỡ, ở cả Library (Loupe) và Develop; có `t_eval_p95` và `finalize_p95`; ghi XMP auto-write = tắt.
- [ ] D10 ghi hành vi khi client thứ hai nối lúc có request đang chạy, và client một có bị ảnh hưởng không.
- [ ] D8 có kết quả 10/10 lần (hoặc ghi số lần preview cũ).
- [ ] D3 liệt kê từng trường lệch sau khi khôi phục, cả trước và sau restart LR (rỗng = khớp 100%).
- [ ] D9 có bảng step cho mọi key sẽ ghi, danh sách key vắng ở mặc định kèm giá trị mặc định, danh sách PV chấp nhận, và có/không `findPhotoByUuid`.
- [ ] D6 ghi có/không giữ `mask_id` qua rời Develop và qua restart LR.
- [ ] D1 d2 có diff của cả lần ghi lại trực tiếp và lần ghi lại sau vòng JSON qua `run_spike.py`.
- [ ] D1 có ảnh render chứng minh vị trí gradient và sai số đo được cho cả ảnh crop và ảnh dọc, hoặc lý do NO-GO.
- [ ] D4 ghi phiên bản hai client và câu trả lời của model.
- [ ] `spike.md` ghi `catalog_path` mà `ping` trả cho từng thí nghiệm.

## Risks / open questions

- Hộp thoại modal có thể treo script: mọi request trong `run_spike.py` có timeout 60 s, in hướng dẫn "bấm OK trong Lightroom".
- Nếu phiên bản thật ≥ 15.6 thì bằng chứng gradient mạnh hơn, nhưng vẫn phải đo d2–d4.
- Nếu `findPhotoByUuid` không có trên 13.x: dừng và báo người dùng. Không có đường dự phòng nào khác.
- Nếu D2 p95 > 3 s: ghi rõ, plan.md rủi ro #2 áp dụng: mặc định `time_budget_s` thành 90 s (người dùng đã duyệt 2026-11-25).
- `Spike.lua` là code bỏ đi; không dùng lại hàm của nó ngoài `Bridge.lua`/`Json.lua`.
