# Plan: Lightroom Style Match MCP

Mode: hard
Risk: high-risk — writes to user's Lightroom catalog; partly-undocumented SDK

**Date:** 2026-11-25 (rev 2 sau red-team, xem mục "Review rev 2" cuối file)
**Spec:** `plans/lightroom-style-match/spec.md` (rev 2; tiêu chí "Slider gọn" sửa theo review #11)
**Inputs:** `research-sdk.md`, `research-algorithm.md`, `research-automaat.md`, `scenarios.md` (các file research ghi đè spec ở chỗ mâu thuẫn, xem mục "Ghi đè spec")
**Test flag:** mặc định (không `--tdd`)
**Project root:** `E:\lightroom-mcp` (rule 3: cwd; chưa có git, phase 01 chạy `git init`)

---

## Tổng quan

MCP server Python (stdio) nói chuyện với một plugin Lua **tự viết, nhỏ** trong Lightroom Classic qua 2 `LrSocket`. Server đo "dấu vân tay phong cách" của ảnh mẫu, rồi tự kéo slider toàn ảnh bằng vòng lặp đo–chỉnh (DFO-LS) trên preview xuất bằng `LrExportSession`. AI client (Codex, Gemini) nhìn ảnh ghép (mẫu | hiện tại) để quyết định độ sáng, mask, vệt sáng.

Hai luồng làm việc song song:
- **Luồng A (không cần Lightroom):** phase 02 → 03. Dấu vân tay, toy renderer, harness tổng hợp, bộ tối ưu. Test hoàn toàn bằng pytest.
- **Luồng B (cần Lightroom):** phase 01 (spike) → 04 → 05. Plugin, cầu nối socket, MCP tools cơ bản.
- Hai luồng gặp nhau ở phase 06 (calibration thật) và 07 (`match_style` thật).

## Cấu trúc thư mục dự kiến

```
E:\lightroom-mcp\
  plugin/StyleMatch.lrplugin/   Info.lua, Init.lua, Bridge.lua, Json.lua, Commands.lua, Masks.lua
  server/                        pyproject.toml, src/lr_style_mcp/, tests/
    src/lr_style_mcp/            __main__.py, server.py, bridge.py, imaging.py, fingerprint.py,
                                 match.py, calibrate.py, session.py
    tests/                       conftest.py, fake_plugin.py, toy_render.py, scenes.py, test_*.py
  calibration/                   make_chart.py, chart.tif, gains-pv6.json
  spike/                         run_spike.py, mcp_image_probe.py, out/ (gitignored)
  eval/                          pairs.json, run_eval.py, results.md
  README.md, NOTICE (chỉ khi chép nguyên đoạn code MIT của Automaat)

%APPDATA%\lr-style-mcp\          bridge.json (cổng + token), allowed_catalogs.json (allowlist catalog)
%LOCALAPPDATA%\lr-style-mcp\     sessions\ (file phiên khôi phục)
```

Phụ thuộc runtime: `numpy`, `scipy`, `Pillow`, `DFO-LS>=1.6` (kéo theo pandas), `mcp>=2.3,<3`. Dev: `pytest`. Không OpenCV, không scikit-image, không colour-science.

**Test trên Lightroom thật** dùng lại chính các file pytest, chạy với `pytest -m lr` (backend = plugin thật thay cho fake plugin). Không có `-m lr` thì `conftest.py` bắt buộc `LRSM_BRIDGE_FILE` nằm trong `tmp_path`, nên test thường không bao giờ chạm plugin thật.

## Stories (P1 trong spec)

| ID | Story | Phase |
|---|---|---|
| US1 | `match_style` tự kéo slider toàn ảnh, ≤ 45 giây, báo khoảng cách trước/sau | 03, 06, 07, 10 |
| US2 | Không ám màu, không copy độ sáng cảnh (cặp nắng vàng, cặp tuyết/rừng) | 02, 03, 07, 10 |
| US3 | AI nhìn ảnh mẫu và ảnh đang chỉnh cạnh nhau (`compare`, `view_current`); AI mô tả đúng khác biệt ≥ 4/5 cặp | 01, 05, 09, 10 |
| US4 | Mask theo vùng (Subject/Sky/Background) + thông số local | 01, 08 |
| US5 | `add_light` Radial/Linear có toạ độ (**có điều kiện**, theo spike D1) | 01, 08 |
| US6 | `revert_last` hoàn tác cả phiên, khớp 100% từng trường (toàn ảnh ở 07, mask ở 08) | 01, 07, 08, 10 |
| US7 | Cài bằng một đoạn config cho Codex và Gemini, chạy end-to-end | 01, 09, 10 |

P2/P3 trong spec không có phase nào. `people` mask chuyển xuống P2 (xem ghi đè #8).

## Phase index

| Phase | Tên | Phụ thuộc | Luồng | Cần người dùng chạy Lightroom |
|---|---|---|---|---|
| `phase-01-sdk-spike` | Spike FR-00 trên LrC thật, ra `spike.md` có quyết định GO/NO-GO | — | B | **Có** |
| `phase-02-fingerprint-harness` | Đọc ảnh, Lab, dấu vân tay, khoảng cách, đọc XMP `crs:`, toy renderer, test T1/T2 | 01 (chỉ task `git init`) | A | Không |
| `phase-03-match-engine` | Khởi tạo bằng công thức, DFO-LS, phạt, điều kiện dừng, deadline, test T3–T5 | 02 | A | Không |
| `phase-04-plugin-core` | Plugin Lua: cầu nối, token, allowlist catalog, get/set/render/snapshot, chặn sai ảnh | 01 (D3, D8, D9, D10) | B | Có (smoke) |
| `phase-05-server-bridge` | Client socket Python, fake plugin, MCP tools đọc/xem/so sánh, khoá `BUSY` | 02, 04 | B | Có (smoke) |
| `phase-06-calibration` | Calibration trên chart trong LrC thật, `gains-pv6.json`, đo nhiễu, chạy lại T5 | 03, 05 | A+B | **Có** |
| `phase-07-match-session` | `match_style` + `revert_last` (toàn ảnh): snapshot, file phiên trên đĩa, `TARGET_CHANGED`, `NEEDS_CONFIRM` | 03, 05, 06 | A+B | Có |
| `phase-08-masks-and-light` | `mask_*`, `add_light`, khôi phục mask khi revert (rẽ nhánh theo D1/D3/D6) | 07; spike D1, D6 | B | **Có** |
| `phase-09-clients-docs` | Prompt + server instructions, README, config Codex/Gemini, e2e trên hai client | 07, 08 | — | **Có** |
| `phase-10-evaluation` | Bộ 10 cặp (5 tinh chỉnh / 5 chấm), mốc cách cũ, chấm mù, tiêu chí thành công | 09 | — | **Có** |

Thứ tự gợi ý: 01 (người dùng chạy) song song với 02 → 03; khi `spike.md` có D3/D8/D9/D10 thì 04 → 05; rồi 06 → 07 → 08 → 09 → 10. D1/D6 chỉ chặn phase 08.

## Cổng quyết định từ spike (phase 01 → các phase sau)

`spike.md` phải có bảng D1–D10, mỗi dòng có số đo, kết luận GO/NO-GO và phase nào đổi theo:

| ID | Câu hỏi | Phase rẽ nhánh |
|---|---|---|
| D1 | Ghi toạ độ gradient trên 13.x (d1–d4) được không, có làm hỏng AI mask không | 08 (`add_light` P1 hay P2; khôi phục mask bằng ghi lại mảng) |
| D2 | `t_eval` = set + verify + render 512 + analyze (median, p95), đo ở **cả Library (Loupe) và Develop loupe**, dùng số tệ hơn; `finalize_p95`; trạng thái "Automatically write changes into XMP" | 03 (mặc định `n_free`), 06 (lưu số vào `gains-pv6.json`), 07 (deadline, module cho vòng lặp) |
| D3 | Snapshot có khôi phục 100% trường, cả mask, từ Library và Develop, và theo `snapshot_id` đã lưu sau khi restart LR | 07 (khôi phục toàn ảnh), 08 (khôi phục mask) |
| D4 | Codex / Gemini có cho model thấy ảnh không | 05, 09 (ảnh hay đường dẫn file) |
| D5 | Số bước History mỗi lần `applyDevelopSettings` | 07 (tên History), 09 (README) |
| D6 | Tạo AI mask Subject/Sky/Background, đặt local params, thời gian lần đầu/lần sau, hành vi khi không có trời, đặt tên mask được không, `mask_id` còn nguyên sau khi rời/vào lại Develop và sau restart LR không | 08 |
| D7 | Nhiễu render theo pixel (tham khảo; phase 06 đo lại bằng dấu vân tay) | 06 |
| D8 | Đọc lại khớp rồi export ngay có luôn ra preview mới không (10/10) | 04 (chiến lược chống preview cũ) |
| D9 | Tên key thật cho RAW và JPEG, **bước (step) của từng key**, key nào vắng khi ở mặc định, `ToneCurveName2012`, key dao động, các chuỗi `ProcessVersion` được chấp nhận, `catalog:findPhotoByUuid` có trên 13.x | 04, 05, 07 |
| D10 | Môi trường: phiên bản LrC, export bằng Smart Preview khi ảnh offline, temp path Unicode, socket sau 3 lần kill client, dòng JSON 100 KB, client thứ hai nối khi đang có request | 04, 05 (`BUSY` hay lỗi kết nối) |

## Ghi đè spec (do research, scenarios hoặc review)

1. **FR-05a/b, vùng sáng tối và tông vùng:** bỏ "3 vùng theo L đã chuẩn hoá median" và "trung bình X% pixel chroma thấp nhất". Thay bằng **6 bin mềm (Gaussian σ=8) tại L\* = 15/30/45/60/75/90 trên L thật**; mỗi bin lấy hạt giống là trung bình 15% pixel chroma thấp nhất, rồi **mean-shift** (bandwidth 4 Δab, ≤ 10 vòng) tìm tâm cụm trung tính, kèm điểm tin cậy; bin không tin cậy (< 3% hoặc < 300 pixel) bị loại. Lý do: mô phỏng trong `research-algorithm.md` §0 cho thấy cách của spec chỉ bắt được 10–70% độ ám màu thật, làm hỏng chính cặp test "nắng vàng". Chuẩn hoá median L chỉ còn dùng cho đặc trưng tông (c). Báo cáo vẫn gộp thành tối/giữa/sáng cho người đọc.
2. **FR-05c:** độ dốc tương phản giữa giữ nhưng **trọng số thấp (0.3)**, vì nó phụ thuộc dải động của cảnh.
3. **FR-05e:** thêm **L trung bình của từng dải** (trọng số 0.25), vì HSL của Lightroom có slider Luminance. Màng dải: tam giác mềm theo hue; tâm dải lấy từ calibration (phase 06), không lấy giá trị danh nghĩa.
4. **FR-07 Bước 0b (mới):** nếu ảnh mẫu có XMP `crs:` nhúng sẵn thì đọc HSL, Color Grading, Tone Curve, Vibrance, Saturation làm điểm khởi đầu. Bước 0 của spec (Snapshot) giữ nguyên là 0a.
5. **FR-07 Bước 1 "tính bằng công thức":** công thức cần hệ số "slider đổi 1 đơn vị thì dấu vân tay đổi bao nhiêu", mà không công thức nào cho sẵn. Thêm **calibration một lần trên chart thử, lưu JSON** (phase 06). Các slider cục bộ (Highlights, Shadows, Whites, Blacks) vẫn đo trong phiên; hệ số Temp/Tint lấy từ **một probe trong phiên**, tính vào ngân sách. Bước 1 bỏ qua slider có giá trị dự kiến < 5 đơn vị hoặc residual dải dưới mức nhiễu, xếp hạng theo độ cải thiện dự kiến và có trần số slider.
6. **FR-07 Bước 2 "Gauss-Newton, ≤ 12 lần render thử":** dùng **DFO-LS** (Gauss-Newton với Jacobian nội suy trong trust region) thay vì tự viết. Không dùng `scipy.optimize.least_squares(jac='2-point')` vì nó ước lượng lại Jacobian mỗi vòng. Phạt độ phức tạp = residual Tikhonov √λ·(x − x_user_start)/range (neo vào trạng thái đầu phiên của người dùng, không neo vào 0 hay điểm khởi tạo); "số slider bị động đến" xử lý bằng **chọn tập tham số tự do** trước vòng lặp (≤ 8 nếu ngân sách hẹp). Biên = [x0 ± 70% dải] ∩ dải hợp lệ, luôn chứa x0. Temperature RAW tối ưu theo **mired**. Dấu vân tay dùng màng mềm ở mọi chỗ để sai phân hữu hạn không nhảy.
7. **FR-01/FR-02, đường ghi:** thông số toàn ảnh ghi bằng `photo:applyDevelopSettings` (key có hậu tố 2012; ảnh không phải RAW dùng `IncrementalTemperature`/`IncrementalTint`, không bao giờ gửi cả hai họ key), đọc lại bằng `photo:getDevelopSettings()`, so với dung sai step/2. Chỉ key có trong bảng biên mới được ghi (`UNKNOWN_KEY` cho key khác). `MaskGroupBasedCorrections` không bao giờ đi qua `lr_set_settings`. `LrDevelopController` chỉ dùng cho mask. Vì vậy "tự chuyển sang Develop" (FR-02) chỉ áp dụng cho lệnh mask.
8. **FR-09:** bỏ `people` khỏi P1 (SDK mở hộp chọn người; Automaat chỉ hỗ trợ trên 15.6+), trả `UNSUPPORTED`. NFR "mỗi lệnh mask ≤ 5 giây" nới thành **≤ 30 giây cho AI mask đầu tiên trong phiên** (model AI phải nạp). Hộp thoại "No sky detected" chặn plugin: timeout phía server + lỗi FR-14 bảo người dùng bấm OK.
9. **FR-10 / FR-00d:** toạ độ gradient chỉ ghi được qua cấu trúc `MaskGroupBasedCorrections` không có tài liệu, chỉ được chứng minh trên LrC 15.6/16.0. Mặc định kỳ vọng là **P2** trừ khi spike D1 GO trên máy người dùng. Toạ độ spec "theo ảnh đã crop" cần đổi sang khung ảnh gốc theo crop và orientation.
10. **FR-03:** render bằng `LrExportSession` ra file tạm, truyền **đường dẫn** qua socket (không base64, không `requestJpegThumbnail`), luôn đặt `LR_collisionHandling="overwrite"` để không bật hộp thoại.
11. **FR-01, cổng và an toàn:** không dùng 58763/58764 (trùng Automaat và MIDI2LR). Mặc định **58790/58791**, thử dải cổng kế tiếp nếu bị chiếm, ghi cổng + token ra `bridge.json` cho server đọc (không có biến môi trường đổi cổng). Plugin từ chối mọi lệnh ghi khi catalog đang mở không nằm trong `allowed_catalogs.json` (`CATALOG_NOT_ALLOWED`). Ảnh định danh bằng `uuid` và tra lại bằng `catalog:findPhotoByUuid` mỗi lệnh (scenarios #1, #8, #21; review #1, #3).
12. **FR-13 + scenarios #2, #3:** ngoài Snapshot, server **luôn ghi file phiên JSON trên đĩa** (toàn bộ develop settings trước phiên) trước lệnh ghi đầu tiên. Không ghi được file này thì không chỉnh gì. Phiên khoá theo catalog path + photo uuid. Khôi phục bằng JSON chỉ ghi lại các `written_keys` của phiên.
13. **README (FR-04, US7):** Codex `tool_timeout_sec = 120` (mặc định 60 không đủ cho AI mask đầu tiên hoặc export nguội), `startup_timeout_sec = 20`. Gemini: tên server **không có dấu gạch dưới** (`lightroom`), giữ timeout mặc định 600000 ms. Cả hai dùng **đường dẫn tuyệt đối tới `python.exe` của venv** và `PYTHONUTF8=1`.
14. **Python MCP SDK:** `mcp` 2.x đã đổi `FastMCP` → `MCPServer` (`from mcp.server.mcpserver import MCPServer, Image`). Pin `mcp>=2.3,<3`. Không dùng gói `fastmcp`. Log ra stderr. Quy trình FR-12 nằm ở cả prompt, server instructions và mô tả tool `match_style`/`compare` (Codex có thể không hiện prompt).
15. **Môi trường:** máy có Python 3.11.9 → numpy 2.4.x, scipy 1.17.x (bản mới nhất cần 3.12). Không pin bản mới nhất.
16. **Lightroom version:** spec giả định 2024 (13.x). Spike ghi phiên bản thật bằng `LrApplication.versionTable()`; mask API kiểm tra bằng sự tồn tại của hàm, không theo số phiên bản.
17. **Success Criteria "Slider gọn" (review #11, đã sửa trong spec.md):** "≤ 25 slider khác mặc định" đổi thành **"≤ 25 slider bị tool thay đổi so với trạng thái đầu phiên của người dùng, và không slider nào chạm biên"**. Lý do: ảnh người dùng đã chỉnh sẵn có thể đã vượt 25 slider khác mặc định trước khi tool chạm vào.
18. **Availability (NFR):** không heartbeat khi rảnh; server nối ở tool call đầu tiên, nối lại khi lỗi. Chỉ chạy **một client MCP một lúc**; client mới nối khi đang có request nhận `LR_BUSY` (từ `BUSY` của plugin hoặc lỗi kết nối, theo D10).

## Ma trận phủ scenarios CRITICAL và HIGH

| # | Mức | Phase (tiêu chí nghiệm thu) |
|---|---|---|
| 1 | CRITICAL | 04 (plugin từ chối sai ảnh, tra bằng uuid), 07 (phiên dừng `TARGET_CHANGED`, finalize chỉ đổi ảnh A), 08 (lệnh mask kèm `photo_id`) |
| 2 | CRITICAL | 01 (D3), 07 (snapshot lỗi → JSON; cả hai lỗi → không `set`) |
| 3 | CRITICAL | 07 (kill server giữa phiên → khởi động lại → `revert_last` khớp 100%) |
| 4 | CRITICAL | 07 (`NEEDS_CONFIRM`; `confirm=true` chỉ sau khi người dùng đồng ý) |
| 5 | HIGH | 04 (báo key áp/thất bại, `UNKNOWN_KEY`), 05 (trạng thái theo kết quả đọc lại) |
| 6 | HIGH | 01 (D8), 04 (đọc lại tới khi khớp, timeout 3 s), 05 (fake plugin trả trễ) |
| 7 | HIGH | 07 (huỷ bằng `notifications/cancelled` thật → finalize có shield), 09 (timeout trong README) |
| 8 | HIGH | 04 (token, allowlist catalog), 05 (lệnh không token bị từ chối) |
| 9 | HIGH | 02 (từng loại file mẫu) |
| 10 | HIGH | 01 (D10 temp Unicode), 02 (đường dẫn mẫu Unicode), 05 (UTF-8 qua socket) |
| 11 | HIGH | 07 (bắt đầu từ trạng thái hiện tại, giữ mask, báo thông số bị ghi đè, phạt neo vào trạng thái người dùng) |
| 12 | HIGH | 07 (báo cáo có tông vùng sáng), 10 (cặp tường be ghi nhận, không tính điểm) |
| 13 | HIGH | 02 (T1 ám mạnh), 03 (closed-loop ám mạnh) |
| 14 | HIGH | 02 (loại dải), 03 (HSL của dải bị loại không đổi) |
| 15 | HIGH | 03 (không slider chạm biên, ≤ 25 slider bị đổi), 10 |
| 16 | HIGH | 04 (họ key theo loại ảnh), 05 (fake JPEG, Temp=5500 bị cắt/từ chối có báo) |
| 17 | HIGH | 05 (`OLD_PROCESS_VERSION` theo danh sách D9), 07 (không chạy match) |
| 18 | HIGH | 01 (D10 Smart Preview), 04 (lỗi `SOURCE_MISSING`) |
| 19 | HIGH | 01 (D4), 05 (fallback đường dẫn nếu D4 trượt), 09 (bảng hỗ trợ client) |
| 20 | HIGH | 01 (D1, D6), 08 (`UNSUPPORTED`) |
| 21 | HIGH | 04 (dải cổng + `bridge.json`), 05 (cổng bị chiếm vẫn kết nối) |
| 24 | HIGH | 04 (client thứ hai bị từ chối, client một không ảnh hưởng), 05 (khoá, `BUSY`), 07 (`mask_set` khi `match_style` chạy) |
| 29 | HIGH | 07 (ghi file phiên lỗi → không chạy; export lỗi → dừng, áp tốt nhất) |

MEDIUM/LOW cũng được gắn vào phase khi rẻ: #22, #23, #30, #33 (05); #25, #35 (03, 07); #26, #28 (08); #27 (02); #31, #32 (01, 09); #34 (08).

## An toàn dữ liệu (áp cho mọi phase có Lightroom)

- **Allowlist catalog (review #1):** `ping` trả `catalog:getPath()`. Mọi lệnh ghi (`set_settings`, `snapshot_*`, mask, gradient, lệnh apply của spike) trả `CATALOG_NOT_ALLOWED` nếu catalog đang mở không có trong `%APPDATA%\lr-style-mcp\allowed_catalogs.json`. Mặc định file chỉ có `E:\lr-test\StyleMatchTest.lrcat`. Guard nằm trong `Bridge.lua` từ phase 01.
- Phase 01–09 chạy trên **catalog thử** chứa bản sao ảnh. Phase 10 người dùng chỉ thêm catalog thật vào allowlist **sau khi ghi đường dẫn bản sao lưu catalog vào `eval/results.md`**.
- "Automatically write changes into XMP" phải **TẮT** trong catalog thử (phase 01) và catalog thật (phase 10), để tool không ghi sidecar cạnh file gốc.
- Test thường (`pytest` không `-m lr`) không thể chạm plugin thật: `conftest.py` kiểm `LRSM_BRIDGE_FILE` nằm trong `tmp_path`.
- Plugin chỉ ghi vào ảnh có `uuid` khớp; không bao giờ ghi file gốc; không xoá ảnh, không xoá history.

## Rủi ro (xếp hạng)

1. **Toạ độ gradient không ghi được trên 13.x, hoặc ghi lại mảng mask làm hỏng AI mask.** → `add_light` xuống P2 (D1). Không chặn phần còn lại.
2. **Export chậm (> 1,5 s mỗi render 512).** → ít vòng lặp. Giảm thiểu: hệ số calibration cho khởi tạo, ≤ 8 tham số tự do, chạy vòng lặp ở module nhanh hơn (D2). Nếu `t_eval` p95 > 3 s thì 45 giây không đủ: mặc định `time_budget_s` = 90 s (người dùng đã duyệt 2026-11-25).
3. **Dấu vân tay không khớp cảm nhận của mắt người.** Giảm thiểu: harness T2, tinh chỉnh trọng số trên 5 cặp tune, chấm mù bằng mắt là thước đo cuối (phase 10).
4. **Ghi nhầm catalog thật trong lúc phát triển.** Giảm thiểu: allowlist catalog trong plugin, `conftest.py` guard, XMP auto-write tắt.
5. **Hộp thoại modal chặn plugin** (không có trời, collision, cập nhật AI). Giảm thiểu: timeout mỗi request, lỗi FR-14 có hướng dẫn, `LR_collisionHandling`.
6. **Snapshot không khôi phục mask 100%.** → toàn ảnh khôi phục bằng JSON (phase 07); mask theo nhánh D1/D3 ở phase 08, người dùng đã chấp nhận hoàn tác mask `partial` (2026-11-25): toàn ảnh 100%, xoá mask do tool tạo, không đụng mask của người dùng.
7. **Socket nửa mở trên Windows** khi client MCP khởi động lại. Giảm thiểu: bind lại socket gửi khi có client mới, generation counter, `BUSY` khi có request đang chạy, một client một lúc.
8. **Toy renderer khác Lightroom.** Harness chỉ chứng minh logic; trọng số chỉ tinh chỉnh trên ảnh thật.
9. **Calibration không chuyển được giữa ảnh/profile.** Phase 06 đo; nếu lệch thì các slider đó chuyển vào vòng đo trong phiên.

## Không làm (ponytail)

- Không fork Automaat (người dùng quyết định), không TypeScript, không HTTP transport.
- Grey-pixel (Grayness Index) thay mean-shift: A/B phase 02 trên harness trung thực, grey-pixel thắng (1.24/2.17 Δab so với 3.17/3.76).
- Không T6 (FiveK) — tuỳ chọn, bỏ.
- Không tool nào ngoài danh sách FR-04/FR-09/FR-10/FR-11 (thêm duy nhất prompt FR-12).
- Không biến môi trường đổi cổng, không heartbeat khi rảnh, không timeout Gemini tuỳ chỉnh.
- Không tự xoá history, không virtual copy.

## Review rev 2 (red-team, verdict BLOCK → đã áp dụng)

| # | Finding | Trạng thái | Áp dụng ở |
|---|---|---|---|
| 1 | Allowlist catalog, `CATALOG_NOT_ALLOWED`, `LRSM_BRIDGE_FILE` + `conftest.py` | ACCEPTED | plan, 01, 04, 05, 08, 10 |
| 2 | Phiên khoá theo catalog path + photo uuid; `confirm=true` chỉ khi người dùng đồng ý | ACCEPTED | 07, 09 |
| 3 | Không cache ảnh; `findPhotoByUuid` mỗi lệnh; `finalize` chỉ bỏ kiểm "còn được chọn" | ACCEPTED | 01, 04, 07 |
| 4 | Finalize trong `anyio.CancelScope(shield=True)` + timeout 10 s; test huỷ bằng `notifications/cancelled` thật | ACCEPTED | 07 |
| 5 | Toán deadline, không bắt đầu lần đánh giá không kịp, timeout request ≤ thời gian còn lại, `time_budget_s ∈ [10,100]`, ≤ 45 s | ACCEPTED | 03, 05, 07 |
| 6 | D9 ghi step + key vắng ở mặc định; làm tròn theo step; dung sai step/2; bảng mặc định; `%.17g` | ACCEPTED | 01, 04, 05, 07 |
| 7 | Allowlist key, `UNKNOWN_KEY`; `MaskGroupBasedCorrections` chỉ qua đường nội bộ; revert JSON chỉ `written_keys` | ACCEPTED | 04, 05, 07, 08 |
| 8 | Phiên còn gắn được tới khi revert hoặc `match_style` mới; poll sau ghi mask; cập nhật `last_written_settings` mỗi lần đánh giá | ACCEPTED | 07, 08 |
| 9 | Bỏ heartbeat khi rảnh; plugin `BUSY` cho client mới; README một client; test hai server giả | ACCEPTED | 04, 05, 09 |
| 10 | Tắt "Automatically write changes into XMP" | ACCEPTED | 01, 09, 10 |
| 11 | Phạt neo x_user_start; Bước 1 bỏ slider nhỏ, xếp hạng, có trần; tiêu chí ≤ 25 chỉ đếm slider tool đổi | ACCEPTED (modified) — ảnh đã chỉnh sẵn có thể vượt 25 slider trước khi tool chạy, nên chỉ đếm phần tool đổi; spec.md đã sửa | spec, plan, 03, 07, 10 |
| 12 | Phase 10 ghi mô tả của AI từ `compare` đầu tiên, người dùng chấm ≥ 4/5 (US3) | ACCEPTED | 10, feature_list |
| 13 | D2 đo ở Library và Develop; Develop chậm hơn 30% → vòng lặp chạy ở Library | ACCEPTED | 01, 07 |
| 14 | Revert phase 07 chỉ toàn ảnh; khôi phục/xoá mask chuyển sang 08 | ACCEPTED | 07, 08 |
| 15 | Bỏ nhánh D7 ở 03; phase 06 render hai lần trực tiếp và chạy lại T5 ở mức nhiễu đo được | ACCEPTED | 03, 06 |
| 16 | Temperature theo mired; biên quanh x0 ∩ dải hợp lệ; hệ số Temp/Tint từ một probe trong phiên | ACCEPTED | 03 |
| 17 | D3 khôi phục theo `snapshot_id` sau restart LR; D6 `mask_id` qua rời Develop/restart, nếu không thì khớp theo tên `AI-…` | ACCEPTED | 01, 07, 08 |
| 18 | `neutral_roi` trong `pairs.json`; chấm mù JPEG xáo trộn | ACCEPTED | 10 |
| 19 | Kiểm LR thật bằng cùng file pytest với `-m lr`; `verification_command` là lệnh thật | ACCEPTED | 04–08, feature_list |
| 20 | README dùng đường dẫn tuyệt đối `python.exe` của venv + `PYTHONUTF8=1` | ACCEPTED | 09 |
| 21 | Liệt kê việc người dùng phải làm (GPU, restart LR, ảnh mẫu D3, tải model AI mask, một ảnh, không chạm LR, đóng hộp thoại) | ACCEPTED | 01, 04, 06, 07, 08, 09, 10 |
| 22 | "Process Version cũ" định nghĩa từ danh sách D9, có test | ACCEPTED | 01, 05 |
| 23 | Thêm các dòng nghiệm thu còn thiếu vào `verification_command` | ACCEPTED | feature_list |
| 24 | Phase 04 chỉ chờ D3/D8/D9/D10; D1/D6 chỉ chặn 08; sửa câu objective phase 01 | ACCEPTED | plan, 01, 04 |
| 25 | Bỏ biến môi trường cổng; `LRSM_IMAGE_FALLBACK` chỉ khi D4 trượt; bỏ timeout Gemini; sàn tuyệt đối cho hệ số gần 0 | ACCEPTED | 04, 05, 06, 09 |
| 26 | Quy trình FR-12 trong server instructions và mô tả tool | ACCEPTED | 09 |
| 27 | Dòng nghiệm thu `MULTIPLE_PHOTOS`/`NO_PHOTO` ở 04; pin `DFO-LS>=1.6` | ACCEPTED | 02, 04, plan |

### Re-review (verdict WARN → đã áp dụng)

| # | Finding | Trạng thái | Áp dụng ở |
|---|---|---|---|
| R1 | Timeout finalize = min(mặc định, t0 + budget − now), shield dùng cùng giá trị; `switch_module` về không poll, tính trong `finalize_p95` (D2 đo); test vòng lặp kết thúc đúng deadline | ACCEPTED | 01, 07 |
| R2 | Chỉ gắn phiên cũ khi settings hiện tại khớp `last_written_settings`; không thì mở phiên mới | ACCEPTED | 07, 08 |
| R3 | D1 d2 thêm ghi lại sau vòng JSON qua `run_spike.py`; `add_light` chỉ gửi `{append: entry}`, nối trong Lua; chỉ revert gửi cả mảng | ACCEPTED | 01, 08 |
| R4 | `t_eval` = max(D2 p95, lớn nhất trong phiên); lưu `t_eval_p95`, `finalize_p95` trong `gains-pv6.json`, giá trị giả trong fixture | ACCEPTED | 03, 06, 07 |
| R5 | D10 đo client thứ hai; client một không bị ảnh hưởng, client hai → `LR_BUSY` (từ lỗi kết nối hoặc `BUSY`); fake mô phỏng đúng D10 | ACCEPTED | 01, 04, 05 |
| R6 | Key `crs:` Bước 0b đi qua cùng xếp hạng + trần; test 35 key `crs:` → ≤ 25 slider tool đổi | ACCEPTED | 03 |
| R7 | `match()` nhận `keys`; test dùng `keys-toy.json` từ dải Q2; phase 07 truyền bảng từ `ping`; fake đọc `keys.json` thật | ACCEPTED | 03, 05, 07 |
| R8 | Làm tròn step nằm trong `bridge.set_settings`; dung sai key mảng theo từng phần tử | ACCEPTED | 04, 05 |
| R9 | Revert chỉ kiểm catalog path + uuid; `file_name` chỉ để hiển thị | ACCEPTED | 07 |
| R10 | Bỏ đường dự phòng tra ảnh khác; thiếu `findPhotoByUuid` → dừng, báo người dùng | ACCEPTED | 01, 04 |
| R11 | Biến môi trường `LRSM_GAINS`; T4 ở phase 07 dùng `gains-toy.json` | ACCEPTED | 07 |
| R12 | Dòng nghiệm thu cuối phase 01 = ghi `catalog_path` của `ping` cho từng thí nghiệm; "Library" của D2 nghĩa là Loupe | ACCEPTED | 01 |

## Quyết định của người dùng (validation, 2026-11-25)

- Người dùng **tự chuẩn bị catalog thử** `E:\lr-test\StyleMatchTest.lrcat` cho phase 01 (ảnh bản sao, tắt auto-write XMP, bật GPU, tải model AI mask).
- `t_eval` p95 > 3 s → **nới `time_budget_s` mặc định lên 90 s**, không dừng để hỏi.
- Snapshot không khôi phục mask 100% → **chấp nhận hoàn tác mask `partial`** (toàn ảnh 100%, xoá mask do tool tạo, không đụng mask của người dùng).
- Bộ 10 cặp test: **người dùng chuẩn bị sau**, trước phase 10. Phase 02–03 chỉ dùng ảnh tổng hợp.

## Quyết định T1 (người dùng, 2026-11-25)

Trên harness trung thực (miếng xám 3.23%), grey-pixel đạt ≤ 0.9 Δab ở L45–L75 cho cả cast do chỉnh và do WB, nhưng sai 2–5 Δab ở L15/L30 và 5.35 Δab ở L90 với cast WB. Người dùng chọn **phương án A**:
- T1 chỉ yêu cầu ≤ 1.0 Δab trên bin hợp lệ L45/L60/L75.
- L15/L30/L90 vẫn đo nhưng có trọng số thấp trong khoảng cách.
- "Tông vùng sáng" trong báo cáo và tiêu chí cặp "nắng vàng" dùng bin L75. L90 chỉ báo kèm độ tin cậy.

## Quyết định phạm vi A (người dùng, 2026-11-25)

**Bằng chứng (phase 02, harness trung thực, trọng số Q5):**
- T2 trên 6 kiểu chỉnh vừa phải: tông, bão hoà, fade, HSL và trộn đều có tỉ lệ 2,5–31, trung bình 8,1 (yêu cầu < 0,5). Đặc trưng tông, chroma và HSL tuyệt đối bị **nội dung cảnh** chi phối. Đo tương đối theo cảnh chỉ cải thiện trục tương phản.
- Tông màu trung tính (grey-pixel, bin L45–L75) đạt T1: 0,51 Δab (grade) và 0,75 Δab (WB).
- Ảnh **không có bề mặt trung tính**: một số bin vẫn hợp lệ nhưng sai 21–27 Δab. Guard không phát hiện được.

**Phạm vi mới:**
1. **Máy tự khớp (optimizer):** chỉ phần tông màu theo vùng sáng, tức Temp/Tint và Color Grading (3 vùng hue/sat + Balance + Blending). Exposure chỉ khi `brightness="match"`. Residual của optimizer chỉ gồm tint theo bin (+ median L khi `match`).
2. **Tông, bão hoà, fade, HSL:**
   - (a) Nếu ảnh mẫu có XMP `crs:` thì áp các key đó (Bước 0b, vẫn trong trần ≤ 25 slider).
   - (b) Nếu không có, **không tự kéo**. `analyze`, `compare` và báo cáo `match_style` trả `hints`: chênh lệch từng trục, ghi rõ "phụ thuộc nội dung, chỉ để AI tham khảo". AI nhìn ảnh rồi đề xuất qua `lr_set_settings`.
3. **Ảnh không có bề mặt trung tính:** giới hạn đã biết. Fingerprint báo `neutral_support` theo bin. Test "không có ô trung tính" chỉ **ghi số đo, không assert**. README nêu giới hạn này, và AI dùng `compare` để phát hiện ám sai.
4. Calibration (phase 06) chỉ cần hệ số Temp/Tint và Color Grading, không cần HSL, curve hay band centres.

**Giới hạn độ chính xác (review phase 02, 2026-11-25):** cùng một kiểu chỉnh trên hai cảnh khác nhau vẫn để lại khoảng cách tint ≈ 3,5, tức khoảng **1,25 Δab sai lệch mỗi bin**. Vì vậy chênh lệch kiểu chỉnh dưới khoảng **2,5 Δab/bin** không tách được khỏi khác biệt nội dung. Điều này gồm cả grading vừa phải chỉ ở một vùng (shadow, midtone hoặc highlight); riêng shadow còn yếu hơn do trọng số 0,3. Đo được: shadow-only teal 20 so với 0 cho tỉ lệ 1,13; highlight-only warm 20 so với 0 cho 0,74; WB +10 so với +25 cho 0,51.

Hệ quả:
- Phase 03 khớp Color Grading theo vùng chỉ chính xác tới mức sàn này. T3/T4 không được kỳ vọng tốt hơn.
- Chênh lệch nhỏ hơn mức sàn để AI tinh chỉnh bằng mắt qua `compare`.

## Quyết định phase 03 (người dùng, 2026-11-26)

Sau 6 vòng sửa, trên toy renderer còn 2 ca chưa đạt ±3 b*:
- **#13 (sodium cực mạnh):** b* 5,65. Không slider nào chạm biên; trước khi có soft-barrier là 3,47 nhưng chạm sat 100.
- **T5 (sky → snow có nhiễu):** b* 3,039.

Người dùng chọn **chấp nhận làm giới hạn đã biết**: hai test này đánh dấu `xfail(strict=True)`, ngưỡng giữ nguyên, và đo lại trên Lightroom ở phase 06/10.

Test tốc độ `analyze` và thời gian chạy cả bộ test nhạy với tải máy. Lần chạy 107 s là khi máy rảnh; các lần 146–165 s là khi có game đang chạy.

### Quyết định phase 03 – WB trước (người dùng, 2026-11-26)

Vòng 8 bắt buộc thứ tự **WB → grading**:
- Stage A chỉ tối ưu WB.
- Stage B chỉ thêm grading khi RMS lệch tint trên các bin giữa vượt ngưỡng 1,25; zone đang trung tính chỉ được mở khi chính zone đó còn lệch.
- Grading mới ở zone trung tính bị phạt Tikhonov ×4.

Kết quả:
- #11 đạt: không còn tự thêm grading vùng tối (sat 0→0, hue drift 0°).
- Đổi lại, nhiều cặp T3 (seed 41, seed 7, grade-only, full-grade) lệch tới ~3,92 b* ở L45 hợp lệ, vượt ngưỡng 3.
- Đã thử siết cổng Stage B (max bin > 0,5 × ngưỡng): không hết 3,92 và làm #11 hỏng lại → đã hoàn tác.

Người dùng chọn **A: giữ WB trước** (tránh tự thêm grading vô cớ), ghi các nhóm T3 là giới hạn đã biết bằng `xfail(strict=True)`, ngưỡng giữ nguyên, đo lại trên Lightroom ở phase 06/10. #13 sodium xfail hiện là 6,69 b*. T5 (có nhiễu) cũng lên ~3,92 b* (trước là 3,039); quyết định WB trước của người dùng bao gồm cả mức này. Từ vòng 9, xfail chỉ bao đúng phần kiểm b*; các tiêu chí khác vẫn assert bình thường. Riêng #13 (sodium cực mạnh) được chấp nhận cả kịch bản, gồm b* và slider sat 98/100 sát biên, nên cả hai assert của #13 đều là xfail.

## Phase 05 – kết nối thực tế (2026-11-26)

- Sau mỗi lần client ngắt, LrSocket mở lại cả hai cổng và từ chối kết nối khoảng 2 s; mỗi lần thử connect bị từ chối trên Windows tốn khoảng 2 s.
- Client (`bridge.py`) giữ kết nối gửi lệnh và chỉ thay nó khi socket bị reset; kiểm tiến trình `Lightroom.exe` để báo `LR_NOT_CONNECTED` ngay khi LR tắt.
- Đo trên LR thật: 20/20 lần nối liên tiếp OK, tối đa 1,0 s.
- **Lệch spec đã chấp nhận (#22):** nếu LR đang mở nhưng plugin không chạy (bridge.json cũ, cổng đóng), client thử tới hết 15 s rồi mới báo `LR_NOT_CONNECTED`, thay vì ≤ 2 s. Đây là đánh đổi để không báo nhầm trong khoảng ~2 s plugin mở lại cổng. Khi LR tắt hẳn thì vẫn báo ngay.

## Quyết định phase 07 – huỷ khi đang render (supervisor, 2026-11-26)

Plugin xử lý lệnh theo hàng đợi FIFO và không ngắt được một export đang chạy. Vì vậy tiêu chí #7 ("sau ≤ 2 s không còn lệnh nào") được hiểu là: sau khi huỷ, không gửi lệnh đánh giá mới nào; bước chốt (áp best, cập nhật phiên) xong trong ≤ **thời gian còn lại của render đang chạy + 2 s**. Trên LR thật, render 512 mất khoảng 1 s (D2), nên vẫn ≈ ≤ 3 s.

## Phase 07 – smoke trên LR thật (2026-11-26)

- Luồng phiên đạt 3/3 trên `04_crop`, kể cả sau restart LR; revert 100%.
- **Việc cho phase 10:** Step 0b chạy SAU 3 lần đánh giá WB và đặt lại `best`. Nếu các key crs: của ảnh mẫu (21 key tone/curve/HSL từ `03_trong_nha`) làm mất bin trung tính L45–L75, phiên dừng `no_comparable_bins`, giữ tone đã chép và bỏ kết quả WB (tint 19,6 → 20,4). Cần xét: chạy Step 0b trước WB, hoặc giữ best WB khi sau 0b không còn bin để so.
- LrSocket từng ngừng nghe dù LR vẫn chạy (startup-error lúc 14:49 "No available Style Match port pair"); Disable/Enable plugin là khắc phục được. Chưa rõ nguyên nhân.

## Phase 08 – smoke trên LR thật (2026-11-27)

- Đạt cả 4 bài `-m lr`: 3 AI mask + radial + revert; sky trong nhà → NO_DETECTION; tâm radial 25% đúng trên ảnh ngang/crop/dọc; match → mask → light → restart → revert 100% 3/3 (`04_crop`, mẫu `03_trong_nha`).
- LR từ chối entry gradient có key `Local*` = 0 và chỉ lưu ~6 chữ số → server bỏ key 0, plugin so readback với sai số 1e-4.
- **LrDevelopController ghi trễ:** sau `setValue`, `getDevelopSettings` mới thấy giá trị sau 2–3 s, rồi LR ghi cả mảng mask, đè mọi `applyDevelopSettings` xen giữa (radial bị mất). Server giờ chờ settings đổi so với trước lệnh controller (tối đa 8 s) rồi mới ổn định. `mask_delete` chưa đo trễ trên LR thật.
- Nhiều AI mask làm render chậm (14 mask → `compare` ~34 s). Phase 10/README: cảnh báo hoặc ghi chú.
- Cặp ảnh mẫu/ảnh test hạn chế: 11 không so được với 01 hay 04 (`no_comparable_bins` ngay lượt đầu, không ghi gì). Phase 10 cần bộ cặp ảnh có vùng trung tính chung.
- Plugin không tự lắng nghe sau khi mở lại LR ở vài lần (cần Disable/Enable) → README phase 09 ghi rõ.

## Phase 09 – E2E Codex (2026-11-27)

- Checklist chạy hết trên app Codex (codex-cli 0.171.0), revert 100%, Codex không tự xác nhận hoàn tác. Gemini bỏ (D4).
- Lần đầu Codex không thấy tool: venv chưa `pip install -e server` (test chạy nhờ `pythonpath`) và config còn server Lightroom khác → model gọi nhầm. README đã có bước cài; nên nói rõ "chỉ một server Lightroom trong config".
- **Việc cho phase 10:** `brightness: match` trên 04_crop + mẫu 03 dừng `no_comparable_bins` ngay sau bước sáng (Exposure +0.65): không khớp WB/grading và không áp `crs:` của mẫu, trong khi `keep` cùng cặp áp được 19 slider. Cùng gốc với ghi chú Step 0b ở phase 07: thứ tự các bước và cách xử lý khi mất bin.
- Chưa đo: cài mới theo README ≤ 15 phút.

## Quyết định phase 10 – thước đo và thuật toán tương đối (người dùng, 2026-11-27)

Bối cảnh: chạy gốc trên 5 cặp tune, khoảng cách tint giảm trung bình 18%. Đo "ảnh đáp án" (áp đúng look của `eval/make_refs.py` lên ảnh của người dùng) cho thấy khoảng cách tint tuyệt đối bị nội dung cảnh chi phối: 4/9 cặp có đáp án còn xa ảnh mẫu hơn ảnh gốc; tool kéo quá tay (cặp 04 bão hoà 40). Nghiên cứu `research_notes/` (Van Hurkman, Albers, Gurney, Edwards/Livingstone) cùng kết luận: chép *quan hệ* màu theo vùng, không chép màu tuyệt đối; tách màu ánh sáng khỏi phong cách; bảo vệ da.

1. **Thay tiêu chí "Hội tụ: giảm ≥ 60%"** bằng: ΔE2000 trung bình theo pixel giữa ảnh LR xuất (1024) và **ảnh đáp án** (look của cặp áp lên ảnh `before` do LR xuất) giảm **≥ 30% trung bình trên 5 cặp score, và giảm trên ≥ 4/5 cặp**. Chốt trước khi tinh chỉnh và trước khi chạy cặp score. Đáp án chỉ dùng để chấm, tool không thấy.
2. **Thuật toán (trước khi chấm score, chỉnh trên tune):** khớp tint *tương đối* (bỏ màu trung tính chung của mỗi ảnh, chép độ lệch giữa các vùng) với một hệ số chép màu chung `global_tint_weight` (1 = như cũ); thêm phạt bảo vệ da. Phân loại ánh sáng để chặn hiệu ứng ánh sáng: để sau (cần bộ phân loại).
