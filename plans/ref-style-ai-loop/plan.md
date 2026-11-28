# Plan: Chép phong cách từ ảnh mẫu bất kỳ bằng vòng lặp AI nhìn ảnh, phối màu theo vùng

Mode: hard
Risk: high-risk — imports reference photos into the user's Lightroom catalog (cannot remove on LrC 13.0.1), temporarily switches the selected photo, new SDK calls (addPhoto, collections, setActiveSources/setSelectedPhotos, new local_* mask params)

**Date:** 2026-11-27 (rev 2 sau red-team BLOCK, xem mục "Review rev 2" cuối file)
**Spec:** `plans/ref-style-ai-loop/spec.md` (Status Ready, mục Decisions cuối file)
**Inputs:** `plans/reports/261127-ref-style-ai-loop-brainstorm.md`, `...-research-primary.md`, `...-research-alternative.md`, `plans/ref-style-ai-loop/scenarios.md`, toàn bộ quyết định và ghi chú smoke trong `plans/lightroom-style-match/plan.md`
**Test flag:** mặc định (không `--tdd`)
**Project root:** `E:\lightroom-mcp` (rule 2: git root)
**Đánh số:** tiếp nối `feature_list.json` (đang tới `phase-10-evaluation`), nên phase mới bắt đầu từ `phase-11-…`.

---

## Tổng quan

`match_style` hiện cần vùng trung tính; ảnh mẫu thật trên mạng (`14.jpg`, `13.jpg`) không có → `no_comparable_bins`, 0 slider. Tính năng này thêm đường thứ hai: **Codex nhìn ảnh và tự chỉnh nhiều vòng**, còn tool đưa số đo, bảng màu, ảnh đích và giới hạn bước. Quyết định là của Codex, chấm cuối là người dùng. `compare` và `match_style` cũ **không đổi**; đường mới dùng tool mới `style_compare`.

Luồng một phiên (FR-07):
1. `style_compare` vòng 0: **mở phiên mới** (snapshot + file phiên; vòng 0 lại trên cùng ảnh dùng lại cùng file phiên, QĐ 15) → chép ảnh mẫu (hash) → import vào collection "Style Match – references" (một lần) → bản đồ vùng của ảnh mẫu bằng AI mask của LR (cache theo hash) → mask Subject (+ Sky nếu Codex yêu cầu) trên ảnh người dùng → số đo vùng × 3 vùng sáng, bảng màu, gam, danh sách màu ngoài gam → **ảnh đích đóng băng** → **ghim ảnh** của phiên (`style_photo_id`) → bộ luật phối màu (một lần).
2. `style_draft` (P1, **chờ người dùng xác nhận**): một lần giải bình phương tối thiểu có biên trên `gains-pv6.json` (WB + Color Grading) về phía ảnh đích, một render kiểm.
3. Codex lặp: chỉnh (`lr_set_settings`, `mask_*`) → `style_compare` (bảng chênh lệch gọn ≤ ~2.000 ký tự) → … có trần vòng/thời gian, giới hạn bước, giảm nửa khi đổi chiều, giữ vòng tốt nhất, dừng khi chững.
4. Báo người dùng; nhận góp ý (`style_feedback`) và làm tiếp trong cùng phiên; `revert_last` hoàn tác tất cả.

Hai luồng làm song song:
- **Luồng A (không cần Lightroom):** 12 → 13. Số đo, bảng màu, gam, alpha vùng từ hai render, ảnh đích. Chỉ pytest.
- **Luồng B (cần Lightroom):** 11 (spike, người dùng chạy) → 14, 15 → 16 → 17.
- Gặp nhau ở 18 (`style_compare`), rồi 19 → 20 → 21 → 22.

## Phase index

| Phase | Tên | Phụ thuộc | Luồng | Cần người dùng chạy LR |
|---|---|---|---|---|
| `phase-11-ref-spike` | Spike R1–R4 trên LrC 13.0.1: thông số local, addPhoto + collection, đổi/khôi phục ảnh chọn, chất lượng + thời gian bản đồ vùng | — | B | **Có** |
| `phase-12-style-measures` | Số đo phối màu theo vùng × vùng sáng, bảng màu kmeans2, gam 24 sector, màu ngoài gam, alpha vùng từ hai render, `lab_to_srgb`, ΔE2000 chung | — | A | Không |
| `phase-13-target-image` | Ảnh đích MKL theo ô (vùng × 3 vùng sáng), chỉ a*b*, giữ L, strength 0.6, clamp, guard da; ΔE chỉ màu theo vùng | 12 | A | Không |
| `phase-14-local-params` | Mở rộng `mask_set` theo R1 (Hue, Whites/Blacks, Texture, phủ màu, Amount) | 11 (R1) | B | Có (smoke) |
| `phase-15-ref-import` | Bản sao hash, `ref_import` + collection, `REFERENCE_PHOTO` trong đường `selected()` duy nhất của server | 11 (R2) | B | Có (smoke) |
| `phase-16-region-render` | Lệnh plugin `region_render`: tạm chọn ảnh mẫu (không mask sẵn), mask, render có/không chỉnh, dọn, khôi phục trong `pcall`; nhánh ảnh người dùng xoá mask của chính lần chạy khi lỗi | 11 (R3, R4), 15 | B | **Có** |
| `phase-17-region-maps` | Server: alpha vùng từ render, cache theo hash (ảnh mẫu), mask vùng của ảnh người dùng tạo một lần ở vòng 0, trần 4 mask | 12, 16 | A+B | Có (smoke) |
| `phase-18-style-compare` | Tool mới `style_compare`: vòng 0 mở phiên mới + ảnh đích đóng băng + ghim ảnh sống 30 phút (`TARGET_CHANGED` cho ảnh khác) + `adopt_drift`; các vòng sau bảng gọn; ảnh ghép mẫu \| hiện tại \| đích + dải màu + gam; JPEG 4:4:4 | 13, 17 | A+B | Có (smoke) |
| `phase-19-style-draft` | Bản nháp đầu bằng `lsq_linear` trên gains (WB + Color Grading) về ảnh đích, một render kiểm (**P1 chờ xác nhận, hỏi trước khi cook**) | 18 | A+B | Có (smoke) |
| `phase-20-loop-guards` | Trạng thái vòng: trần thời gian/vòng, giới hạn bước, giảm nửa khi đổi chiều, chững, vòng tốt nhất, `style_feedback` (phát hiện chỉnh tay, `brightness`) | 18 (19 nếu được duyệt) | A+B | Có (smoke) |
| `phase-21-rulebook-workflow` | Bộ luật phối màu (≤ ~2,5k token) + quy trình FR-07 (thêm vào `WORKFLOW`), README, E2E Codex một cặp | 14, 20 | — | **Có** |
| `phase-22-ref-style-eval` | 5 cặp thật (gồm `14.jpg`, `13.jpg`), chấm một lần, ≤ 10 phút/ảnh, da, góp ý, revert | 21 | — | **Có** |

Thứ tự gợi ý: 11 (người dùng chạy) song song với 12 → 13; khi `spike.md` có R1 thì 14, có R2 thì 15, có R3/R4 thì 16 → 17; rồi 18 → 19 → 20 → 21 → 22. R1 chỉ chặn 14; R2 chặn 15; R3/R4 chặn 16. **Trước khi cook bất kỳ phase nào, hỏi người dùng quyết định 4 (phase 19 P1 hay P2).**

## Stories (P1 trong spec)

| ID | Story | Phase |
|---|---|---|
| US1 | Đưa ảnh mẫu bất kỳ; Codex làm từ đầu tới cuối, ≥ 4/5 cặp đạt, ≤ 10 phút/ảnh | 12, 13, 17, 18, 19, 20, 21, 22 |
| US2 | Góp ý → Codex làm tiếp từ trạng thái hiện tại, vẫn hoàn tác được | 20, 21, 22 |
| US3 | Codex tự đánh giá chủ thể hợp tổng thể, chỉnh nhẹ, da không kỳ (45–55° hoặc ≤ 4° xa hơn lúc đầu), ghi quyết định điểm nhấn | 12, 13, 14, 18, 20, 21, 22 |
| US4 | `style_compare` trả số đo phối màu + bảng màu + ảnh đích cho cả hai ảnh, kể cả ảnh mẫu không có vật xám | 12, 13, 17, 18 |
| US5 | `revert_last` khôi phục 100% slider + mọi mask Codex tạo, kể cả sau vòng góp ý | 16, 17, 18, 20, 22 |

P2 của spec: bản xem "chỉ có màu" — **không có phase**. Bộ tối ưu DFO-LS chạy tới ảnh đích — **không có phase** (vẫn P2). Bản nháp đầu được tách khỏi P2 và đưa lên P1 ở dạng rẻ (phase 19), chờ xác nhận. P3 ngoài phạm vi.

## Cổng quyết định từ spike (phase 11)

`plans/ref-style-ai-loop/spike.md` phải có bảng R1–R4, mỗi dòng có số đo, GO/NO-GO và phase rẽ nhánh:

| ID | Câu hỏi | Phase rẽ nhánh |
|---|---|---|
| R1 | Với `local_Hue, local_ToningHue, local_ToningSaturation, local_Whites, local_Blacks, local_Texture, local_Amount` (+ `local_RefineSaturation` để tham khảo): `getRange`, `setValue`/`getValue` readback, step quan sát được, key lưu + thang trong `MaskGroupBasedCorrections`, có hiện trong panel | 14 (danh sách và biên thật) |
| R2 | `addPhoto` sau khi chép file: thời gian, `findPhotoByPath` để không import lại, `createCollection(name, nil, true)` idempotent, `addPhotos` vào collection; có đổi selection / active source / "Previous Import" không; có XMP sidecar cạnh bản sao không; catalog ngoài allowlist → `CATALOG_NOT_ALLOWED` và số ảnh trong catalog không đổi | 15 |
| R3 | `setActiveSources` + `setSelectedPhotos` (thử lại tới khi `getTargetPhoto()` là ảnh mẫu) + Develop, rồi khôi phục source/selection/module: thời gian, khôi phục đúng 10/10; script bị kill giữa chừng thì LR ở trạng thái nào; người dùng bấm vào LR giữa chừng thì sao | 16 |
| R4 | Bản đồ vùng trên `14.jpg`, `13.jpg`, một ảnh phong cảnh không người, một ảnh trong nhà không trời, và một ảnh người dùng: thời gian tạo mask, trễ commit, render −4 EV, alpha map (PNG để người dùng nhìn, chấm OK/kém), tổng thời gian; hộp thoại "No sky detected" qua đường controller; ảnh mẫu sau dọn không còn mask; số bước History | 16, 17 |

Nhánh dự phòng:
- **R2 hoặc R3 NO-GO:** ảnh mẫu không có vùng (phương án E của research): ảnh mẫu dùng ô toàn ảnh × 3 vùng sáng, `confidence: "none"`; vùng ảnh người dùng vẫn lấy từ mask của chính ảnh đó (nếu R4 GO). Phase 15 chỉ còn bản sao hash + guard; phase 16 bỏ nhánh ảnh mẫu.
- **R4 NO-GO** (alpha từ render kém hoặc quá chậm): **cả hai ảnh** dùng ô toàn ảnh × 3 vùng sáng. Phase 16 chỉ còn tạo mask làm việc trên ảnh người dùng (không render, không alpha); phase 17 bỏ alpha và cache, chỉ còn tạo mask làm việc ở vòng 0 + trần 4 mask. Ảnh đích và số đo chạy với `regions=None`.

## Quyết định (supervisor, 2026-11-27)

1. **Ảnh mẫu:** server chép ảnh mẫu thành `%LOCALAPPDATA%\lr-style-mcp\refs\<sha1 của bytes gốc>.jpg` (sRGB, đã xoay theo EXIF, JPEG q95 4:4:4, không còn tag orientation), import vào catalog đang mở và thêm vào collection **"Style Match – references"**. Lần sau dùng lại ảnh catalog đó và cache vùng. Plugin **không bao giờ gỡ** ảnh mẫu (LrC 13.0.1 không có API); README hướng dẫn người dùng tự dọn collection và thư mục `refs` (lớn dần theo số ảnh mẫu). XMP sidecar (nếu có) chỉ rơi vào thư mục `refs` của tool.
2. **Bản đồ vùng:** dùng AI mask của LR trên ảnh mẫu. Toàn bộ thao tác "tạm chọn ảnh mẫu → (xoá mask sẵn có nếu có) → mask → render → dọn tới khi không còn mask → chọn lại ảnh người dùng" nằm trong **một lệnh plugin** `region_render`, khôi phục trong `pcall`/finally phía Lua. Ghi mask đi qua phần trong của `commands.masks_write`, không `applyDevelopSettings` thô. Cache theo hash. **Background = 1 − subject**; sky ⊂ background. Mặc định chỉ `regions=['subject']`; `sky` chỉ khi Codex yêu cầu ở vòng 0.
3. **Ảnh người dùng:** mask Subject (+ Sky) tạo **một lần ở vòng 0** trong phiên mới (snapshot, `tool_masks`), giữ lại làm mask làm việc, tính vào trần **≤ 4 mask** (gồm cả `add_light`). Vùng không tính lại giữa phiên; nếu id mask vùng đổi (Codex xoá mask) → `confidence: none` + gợi ý vòng 0 mới.
4. **Bản nháp đầu đưa lên P1 — CHỜ NGƯỜI DÙNG XÁC NHẬN (hỏi trước khi cook, ghi câu trả lời vào đây).** Một lần `scipy.optimize.lsq_linear` trên `calibration/gains-pv6.json` (WB + Color Grading), tái dùng phần khởi tạo bằng gains đã có trong `match.py`, đích là chênh lệch a*b* theo bin sáng giữa **ảnh đích** và render hiện tại; một render kiểm; tệ hơn thì trả về trước bản nháp. Nếu người dùng không duyệt: phase 19 chuyển P2, bỏ qua, phase 20 không phụ thuộc 19. DFO-LS tới ảnh đích vẫn **P2, ngoài plan**. Câu trả lời người dùng: _(chưa có)_.
5. **Luật vòng lặp (prior art PhotoArtAgent/RetouchLLM):** **trần thời gian cứng ~570 s** (`ROUND_LIMIT`); trần vòng mềm đặt từ thời gian một vòng đo ở phase 18 (mặc định 10 nếu chưa đo), trần vòng cứng = mềm + 2; giới hạn bước mỗi vòng theo slider; đổi chiều → bước tiếp theo ≤ ½ bước trước; giữ vòng tốt nhất (khôi phục được); dừng khi chững (2 vòng liền cải thiện < 2% và < 0,3 ΔE). Luật chỉ áp khi `style_compare` gần nhất cách < 30 phút. Số do tool tính, Codex phán.
6. **Ảnh đích:** chuyển màu kiểu MKL (Pitié–Kokaram) theo ô vùng × 3 vùng sáng (theo hạng phần trăm L của chính mỗi ảnh), **chỉ a*b*, giữ L của ảnh**, strength 0,6 (chủ thể ×0,5, da ≤ 0,3 và lệch hue da ≤ ±4°), clamp trị kỳ dị [0,6; 1,5], |Δμ| ≤ 25, trần diện tích mỗi dải hue 30%; **đóng băng** từ render đầu tiên của phiên. ΔE2000 chỉ màu (L1:=L2) tới ảnh đích chỉ là **tín hiệu chững**, không phải đích.
7. **Bảng màu & gam:** `scipy.cluster.vq.kmeans2` trong Lab, 8 màu (`minit='++'`, `rng=np.random.default_rng(0)`), gộp tâm < ΔE 5; gam = bao chroma P95 trên 24 sector hue × 15°, sàn C = 6, max-filter ±1 sector. Danh sách ngoài gam: dải LR, vùng, diện tích, khoảng vượt, chroma max, tâm, % trùng da.
8. **Đầu ra `style_compare`:** vòng ≥ 1 là bảng chênh lệch gọn (≤ ~2.000 ký tự JSON); vòng 0 ≤ ~3.500 ký tự (không tính bộ luật); `zone_stats` đầy đủ, bảng màu đầy đủ chỉ khi `detail=true`. JPEG `subsampling=0`, chất lượng ≥ 70 (thu nhỏ trước khi giảm chất lượng), ≤ 200 KB. Bộ luật (≤ ~2.500 token) giao **một lần**: prompt + resource MCP, và kèm trong kết quả vòng 0 (Codex có thể không hiện prompt, xem phase 09 cũ).
9. **Spike trước:** phase 11 là spike trên LR thật, người dùng chạy; mã Lua của spike là phiên bản đầu của lệnh thật (không viết hai lần).
10. **Ràng buộc cũ giữ nguyên:** độ sáng giữ mặc định (`Exposure2012` khoá trong phiên phong cách trừ khi người dùng yêu cầu `brightness="match"` ở vòng 0 hoặc qua `style_feedback`); ≤ 25 slider toàn ảnh do tool đổi; ≤ 4 mask; mọi ghi đi qua phiên (snapshot + file phiên) và `revert_last`; `revert_last(confirm=true)` chỉ khi người dùng đồng ý; `MaskGroupBasedCorrections` chỉ qua `masks_write`; chỉ catalog trong allowlist.
11. **Phân vai:** Codex viết code, **không bao giờ chạy git**; người dùng chạy smoke trên LR thật (`-m lr`, `spike/run_spike.py`). Không thêm phụ thuộc mới (scipy/numpy/Pillow đủ).
12. **Ghim ảnh (C1, N1):** vòng 0 ghi `style_photo_id` vào phiên. **Phiên sống** = có `style`, `status == 'open'` và `now − style.last_compare_at < 30 phút` (cùng cửa sổ với luật vòng lặp). Khi phiên phong cách **sống, mới nhất** trong catalog (`session.latest_style_open`: lọc `style` + `status == 'open'` trước, rồi lấy `started_at` lớn nhất) thuộc ảnh khác ảnh đang chọn, mọi tool ghi (`lr_set_settings`, `match_style`, `mask_*`, `add_light`, `style_*`) và `style_compare` vòng ≥ 1 trả `TARGET_CHANGED` kèm hint "chọn lại ảnh `<file_name>`". Ghim **hết hạn cùng vòng lặp** (30 phút sau `style_compare` cuối). **"Sống" chỉ gác ghim ảnh và luật vòng lặp**, không quyết định chọn phiên: với ảnh đang chọn, phiên luôn là `latest_style_open(catalog, photo_id)` bất kể tuổi; `style_compare` (cùng `ref_sha1`) và `style_feedback` tiếp tục phiên đó và đặt `last_compare_at = now`, làm phiên sống lại (bật lại ghim và luật). Gỡ sớm khi `revert_last` thành công hoặc khi người dùng yêu cầu vòng 0 mới trên ảnh khác (`style_compare(restart=true)`: phiên cũ → `status: done`, vẫn hoàn tác được qua `session.latest`).
14. **Chỉnh tay giữa vòng không tách phiên (N2):** helper `adopt_drift(path, data, current)` — key toàn ảnh đổi tay thêm vào `written_keys`, mảng mask đổi → `masks_touched=True`, `last_written_settings = current`, cùng file phiên. `lr_set_settings`, `mask_session` (mọi `mask_*`, `add_light`) và `style_feedback` (sau confirm) gọi helper này khi ảnh đang chọn có **bất kỳ** phiên phong cách mở nào (`latest_style_open(catalog, photo_id)`, sống hay đã quá 30 phút), thay vì `open_session`. Nhờ vậy `revert_last` luôn về ảnh gốc.
15. **Vòng 0 lại trên cùng ảnh (N5):** `style_compare(restart=true)` khi phiên phong cách mở (bất kể tuổi) thuộc **chính ảnh này** dùng lại **cùng file phiên**: giữ `start_settings`, `written_keys`, `tool_masks`, snapshot; chỉ đặt lại `style` (vùng, ảnh đích, vòng, giai đoạn); mask vùng cũ xoá qua đường owned (`mask_delete`, bỏ khỏi `tool_masks`) trước khi tạo mask vùng mới; kết quả liệt kê id mask vùng đã xoá và các thông số local khác 0 của chúng (Codex báo người dùng).
13. **Một đường kiểm ảnh mẫu (H7):** `get_selected_photo` trả thêm `path`; hàm `selected()` duy nhất của server trả `REFERENCE_PHOTO` khi `path` nằm trong `refs_dir()`. Không có guard riêng phía Lua.

## Ghi đè spec

1. **FR-02 "import tạm":** ảnh mẫu ở lại catalog vĩnh viễn trong collection riêng (đúng mục Decisions của spec).
2. **FR-01 vùng sáng:** 3 vùng mềm theo **hạng phần trăm L của chính mỗi ảnh** (tâm 1/6, 1/2, 5/6, trọng số tam giác), không theo L tuyệt đối — để bóng tối của ảnh mẫu tối map vào bóng tối của ảnh người dùng ("trầm ≠ tối").
3. **FR-03 gam:** bao chroma theo sector hue, không dùng convex hull.
4. **FR-04:** ΔE2000 tới ảnh đích tính **chỉ màu** và chỉ dùng phát hiện chững; vòng tốt nhất chọn theo khoảng cách vùng (phase 20), có guard da.
5. **FR-04/FR-07 `compare`:** số đo + ảnh đích nằm ở tool mới `style_compare`; `compare` cũ giữ nguyên cho `match_style`.
6. **FR-05:** bộ luật giao một lần (prompt/resource + `style_compare` vòng 0), không gắn vào mô tả tool mỗi lượt.
7. **P2 "bản nháp đầu":** phần rẻ (gains + `lsq_linear`, một render) lên P1, chờ xác nhận (Quyết định 4).

## Cần người dùng duyệt

Các điểm lệch spec / quyết định mở, hỏi cùng lúc với quyết định 4 trước khi cook:
- **Thời gian vòng 0:** NFR "một vòng `compare` ≤ 15 s" chỉ áp cho vòng ≥ 1. Vòng 0 lần đầu với một ảnh mẫu ≤ 45 s (import + bản đồ vùng hai ảnh); ảnh mẫu đã cache ≤ 25 s.
- **Vòng ≥ 1 ≤ 15 s** với ≤ 4 mask (đo ở phase 18; vượt → báo, không tự nới).
- **Bộ luật ~2.500 token** thay vì "≤ ~3k" để bộ luật + một vòng ≤ ~4k token.
- **Ảnh đích và vùng đóng băng ở vòng 0:** muốn thêm `sky` (hoặc đổi strength ngoài `style_feedback`) giữa phiên thì phải vòng 0 lại (`restart=true`, chỉ khi người dùng yêu cầu). Trên cùng ảnh: **cùng file phiên**, ảnh đích mới dựng từ trạng thái **hiện tại** của ảnh, mask vùng cũ bị xoá và tạo lại, còn `revert_last` vẫn về **ảnh gốc** (giữ `start_settings`, `written_keys`, `tool_masks`).
- **Trần thời gian ~570 s** (chừa ~30 s cho báo cáo trong 10 phút) và trần vòng mềm lấy từ đo đạc.
- **Ghim ảnh:** trong lúc có phiên phong cách sống (≤ 30 phút từ `style_compare` cuối), lệnh ghi lên ảnh khác bị chặn tới khi hoàn tác, vòng 0 mới, hoặc hết 30 phút.

## Quy ước cho mọi phase

- File phase tiếng Việt; code, docstring, bộ luật cho Codex bằng tiếng Anh.
- Mỗi phase thêm mã lỗi mới (server hoặc Lua) phải thêm dòng vào bảng mã lỗi `README.md` và chạy `pytest server/tests/test_readme.py -q`.
- Test LR thật dùng cùng file pytest với `-m lr`; test thường không chạm plugin thật (`conftest.py` guard `LRSM_BRIDGE_FILE`).
- Người dùng: thoát/mở lại LR sau mỗi lần sửa plugin, bấm Plug-in Extras nếu plugin không tự nghe, catalog thử `E:\lr-test\StyleMatchTest.lrcat`, tắt XMP auto-write, GPU bật, model AI mask đã tải.
- Ảnh mẫu thật: đường dẫn `14.jpg`, `13.jpg` do người dùng cung cấp qua biến môi trường `LRSM_REF_DIR`; test cần ảnh thật `skip` khi thiếu.
- Hàm nội bộ gọi plugin (`render_regions`, `user_regions`, `reference_regions`) yêu cầu **caller đang giữ `operation_lock`** (ghi trong docstring); chỉ tool MCP lấy khoá.

## Ma trận phủ scenarios CRITICAL và HIGH

| # | Mức | Phase (tiêu chí nghiệm thu) |
|---|---|---|
| S1 | CRITICAL | 11 (R3: kill giữa chừng), 15 (ảnh mẫu đang chọn → mọi tool ghi trả `REFERENCE_PHOTO` từ `selected()`), 16 (lỗi tiêm giữa `region_render` → ảnh chọn là ảnh người dùng hoặc `SELECTION_RESTORE_FAILED`; không lệnh ghi nào trong `region_render` chạm ảnh khác), 18 (ghim ảnh: chọn ảnh B khi phiên của A đang mở → `lr_set_settings` trả `TARGET_CHANGED`, B không đổi; fake + `-m lr`) |
| S2 | HIGH | 11 (R4), 16 (ảnh mẫu trước render không còn mask, sau dọn không còn mask) |
| S3 | HIGH | 15 (cùng bytes đổi tên → không import lại), 17 (lần hai dùng cache, không gọi plugin) |
| S4 | CRITICAL | 11 (R2), 15 (`ref_import` và tạo collection bị từ chối `CATALOG_NOT_ALLOWED` trước mọi ghi). Nửa XMP auto-write: **rủi ro còn lại được chấp nhận** — SDK không cho đọc cài đặt này; README nhắc tắt, và sidecar nếu có chỉ rơi vào thư mục `refs` |
| S5 | HIGH | 12 (ảnh xám, < 256 px, ảnh chụp màn hình có UI → số đo + cờ tin cậy thấp), 17 (`NO_DETECTION` → vùng vắng, `confidence` thấp, không crash) |
| S6 | HIGH | 20 (trần thời gian/vòng, giới hạn bước, giảm nửa khi đổi chiều, chững, vòng tốt nhất), 22 (số vòng ghi lại) |
| S7 | HIGH | 13 (guard da trong ảnh đích), 18 (hue da mỗi vòng), 20 (vòng vi phạm da không thành "tốt nhất"), 22 (5/5 cặp) |
| S8 | HIGH | 13 (giữ L, clamp theo ô, ô da có guard, strength 0,6) |
| S9 | HIGH | 11 (R4 thời gian), 17 (trần 4 mask), 18 (`style_compare` ≤ 15 s vòng ≥ 1 với 4 mask trên LR thật) |
| S10 | HIGH | 16 (chờ develop settings đổi rồi mới render; fake trễ commit 2 s vẫn ra alpha đúng) |
| S11 | HIGH | 20 (hai giai đoạn + chỉnh tay giữa chừng + revert trên fake), 22 (LR thật) |
| S12 | HIGH | 16 (người dùng bấm ảnh khác giữa `region_render` → khôi phục đúng hoặc `SELECTION_RESTORE_FAILED`), 18 (sau đó mọi lệnh ghi trên ảnh B trả `TARGET_CHANGED` nhờ ghim ảnh), 21 (README/bộ luật dặn không chạm LR ở vòng 0) |

## An toàn dữ liệu

- `ref_import` đi qua `h.write` (allowlist) và chỉ thêm ảnh/collection; không bao giờ xoá ảnh, không ghi file gốc của người dùng (chỉ đọc bytes để băm và chép).
- Tool ghi khi ảnh đang chọn là ảnh mẫu → `REFERENCE_PHOTO` (kiểm một chỗ, trong `selected()` của server). Chỉ `region_render` chạm ảnh mẫu: trước render yêu cầu ảnh mẫu không có mask (xoá nếu có), sau dọn kiểm "không còn mask".
- Mọi ghi lên ảnh người dùng đi qua phiên đã có (snapshot + file phiên + `tool_masks`), nên `revert_last` không cần đổi logic. Mask do `region_render` tạo trên ảnh người dùng luôn vào `tool_masks` (kể cả khi lệnh lỗi, id nằm trong payload lỗi).
- Đổi ảnh đang chọn chỉ xảy ra bên trong `region_render`, có khôi phục và kiểm uuid; thất bại → `SELECTION_RESTORE_FAILED` + hướng dẫn chọn lại ảnh. Vì ảnh B có uuid hợp lệ riêng, kiểm `TARGET_CHANGED` theo từng lệnh **không đủ**; lớp chặn thật là **ghim ảnh** (Quyết định 12): khi phiên phong cách của A còn sống, mọi tool ghi trên B trả `TARGET_CHANGED`. Sau 30 phút không `style_compare`, ghim hết hạn: lúc đó vòng lặp đã dừng, ghi lên B là thao tác mới hợp lệ (phiên riêng của B).

## Rủi ro (xếp hạng)

1. **Đổi ảnh chọn không khôi phục được / người dùng bấm giữa chừng** → lệnh sau có thể ghi vào ảnh B. Giảm thiểu: khôi phục trong Lua `pcall`, kiểm uuid, ghim ảnh phía server (Quyết định 12), cache để chỉ chạy một lần mỗi ảnh mẫu, README dặn không chạm LR.
2. **Ảnh mẫu ở lại catalog** (luôn xảy ra). Người dùng đã chấp nhận (spec Decisions). Collection riêng + bản sao hash để không trùng, không ảnh mất file.
3. **Render trước khi LR commit mask** → bản đồ vùng rỗng. Giảm thiểu: chờ develop settings đổi và ổn định (bài học phase 08), test fake trễ 2 s.
4. **Codex dao động / làm quá tay** (PhotoArtAgent). Giảm thiểu: bản nháp số (19), giới hạn bước + giảm nửa + trần thời gian/vòng + vòng tốt nhất (20).
5. **Ảnh đích kéo màu nội dung hoặc độ sáng** (tường vàng → da vàng). Giảm thiểu: chỉ a*b*, clamp, trần dải 30%, guard da, strength 0,6; ảnh đích chỉ là gợi ý.
6. **Tên/biên `local_*` khác dự đoán.** R1 quyết; phase 14 chỉ thêm thứ spike chứng minh.
7. **Hộp thoại "No sky detected" chặn plugin.** Sky chỉ khi Codex yêu cầu; timeout 10 s đã có; README.
8. **Ngân sách token/thời gian** (> 4k token/vòng, > 10 phút). Giảm thiểu: bảng gọn, bộ luật một lần, trần thời gian cứng, đo ở phase 18/21/22.
9. **Gains ngoại suy sai cho bản nháp** (gains đo trên ô trung tính). Giảm thiểu: trần biên độ bản nháp, render kiểm, tệ hơn thì bỏ.
10. **Ghim ảnh chặn việc khác của người dùng** (phiên bỏ dở). Giảm thiểu: ghim hết hạn sau 30 phút cùng vòng lặp; hint rõ ràng (hoàn tác hoặc `restart=true` khi người dùng yêu cầu); README.

## Không làm (ponytail)

- Không gỡ ảnh mẫu khỏi catalog, không nhánh LrC ≥ 14.3 (`removeFromCatalog`).
- Không model tách nền offline, không thêm phụ thuộc.
- Không DFO-LS tới ảnh đích, không bản xem "chỉ có màu" (P2), không nhiều ứng viên mỗi vòng.
- Không calibration HSL mới; HSL/Saturation do Codex chỉnh bằng mắt trong giới hạn bước.
- Không câu "gợi ý theo đơn vị slider" trong bảng gọn; bản nháp đã lo phần số toàn ảnh.
- Không đụng `compare`, `test_server_tools.py`, `test_workflow_is_exposed_everywhere` (trừ phần `WORKFLOW` thêm đường mới ở phase 21); `match_style` chỉ đổi sang `selected()` (phase 15) + `check_style_pin` (phase 18).
- Không tính lại vùng giữa phiên (không khoá cache theo crop, không `reuse_mask_ids`).
- `feature_list.json` do orchestrator cập nhật (phase 11–22).

## Review rev 2 (red-team BLOCK → đã áp dụng)

| # | Finding | Trạng thái | Áp dụng ở |
|---|---|---|---|
| C1 | `TARGET_CHANGED` không bắt được khi người dùng chọn ảnh B; ghim `style_photo_id` qua `session.latest_in_catalog` | ACCEPTED | plan (QĐ 12, an toàn, S1/S12), 16, 18, 20 |
| H1 | Không biến `compare` thành tool ghi; tool mới `style_compare` | ACCEPTED | plan, 18, 19, 20, 21 |
| H2 | Nhánh R4 NO-GO: ô toàn ảnh cho cả hai ảnh; 16 chỉ tạo mask; 17 bỏ alpha/cache | ACCEPTED | plan, 16, 17 |
| H3 | `region_render` ảnh người dùng: finally xoá mask của lần chạy khi lỗi, id trong payload lỗi → `tool_masks`; test `fail_after` nhánh người dùng | ACCEPTED | 16, 17 |
| H4 | Ảnh mẫu không cần mask: trước render rỗng hoặc xoá bằng `masks_write replace={}`; dọn = "không còn mask" | ACCEPTED | plan, 16 |
| H5 | `style_feedback` phát hiện chỉnh tay → `NEEDS_CONFIRM`; confirm → nhận trạng thái hiện tại trong cùng file phiên | ACCEPTED | 20 |
| H6 | Vòng 0 luôn `open_session` mới, không gắn qua `mask_session` | ACCEPTED | 17, 18 |
| H7 | `REFERENCE_PHOTO` ở một đường `selected()` phía server; bỏ guard Lua | ACCEPTED | plan, 15, 16 |
| M1 | Phase 18 đo thời gian một vòng trong Codex; phase 20 trần thời gian ~570 s, trần vòng mềm từ số đo | ACCEPTED | 18, 20 |
| M2 | Phase 21 phụ thuộc 14 | ACCEPTED | plan, 21 |
| M3 | Hỏi P1/P2 phase 19 trước khi cook, ghi vào QĐ 4 | ACCEPTED | plan, 19 |
| M4 | Vòng 0 ≤ ~3.500 ký tự (`zone_stats` sau `detail=true`); vòng sau ≤ ~2.000 | ACCEPTED | plan, 18 |
| M5 | `region_render` ghi mask qua phần trong của `masks_write` | ACCEPTED | 16 |
| M6 | Bỏ khoá cache crop + `reuse_mask_ids`; vùng tính một lần ở vòng 0 | ACCEPTED | plan, 17 |
| M8 | `mask_set` đầu tiên trên mask tạo trong cùng vòng miễn giới hạn bước | ACCEPTED | 20 |
| M9 | Luật chỉ áp khi `style_compare` cuối < 30 phút; `style_feedback(brightness)` | ACCEPTED | plan, 20 |
| M10 | Phase 11 thêm dòng README cho mã lỗi Lua mới, chạy `test_readme` | ACCEPTED | 11 |
| M11 | Phase 22 "chủ thể kỳ" = 0/5 | ACCEPTED | 22 |
| M12 | `style_restore_round`: key ghi sau vòng k về `start_settings`; `-m lr` mask AI bị xoá sau đó được thêm lại; `stable_settings` sau `masks_write` | ACCEPTED | 20 |
| L1 | `add_light` tính vào trần 4 mask | ACCEPTED | 17 |
| L2 | `session.cleanup` xoá cả `.style.npz`/`.regions.npz`; README nói `refs/` lớn dần | ACCEPTED | 15, 18 |
| L3 | `render_regions` ghi rõ caller giữ `operation_lock` | ACCEPTED | plan, 16 |
| L4 | S4 nửa XMP: rủi ro còn lại được chấp nhận | ACCEPTED | plan |
| L5 | Mục "Cần người dùng duyệt" liệt kê các ghi đè | ACCEPTED | plan |

### Re-review rev 3 (BLOCK → đã áp dụng)

| # | Finding | Trạng thái | Áp dụng ở |
|---|---|---|---|
| N1 | Ghim ảnh hết hạn cùng cửa sổ 30 phút của vòng lặp; test +31 phút → ghi lên B được | ACCEPTED | plan (QĐ 12), 18, 20, 21 |
| N2 | `adopt_drift` trong `lr_set_settings`/`mask_session`/`style_feedback` khi phiên sống thuộc ảnh này; không tách phiên | ACCEPTED | plan (QĐ 14), 18, 20 |
| N3 | `latest_style_open` lọc trước rồi lấy mới nhất; test phiên không-style mới hơn | ACCEPTED | plan, 18 |
| N4 | `match_style` đi qua `selected()` rồi `check_style_pin` | ACCEPTED | 15, 18 |
| N5 | `restart=true` cùng ảnh dùng lại cùng file phiên, xoá mask vùng cũ qua đường owned | ACCEPTED | plan (QĐ 15, Cần duyệt), 18 |
| N6 | `style_restore_round` miễn trần thời gian và trần vòng | ACCEPTED | 20 |
| N7 | `is_reference(None)` → False, có test | ACCEPTED | 15 |

### Re-review rev 4 (WARN → đã áp dụng)

| # | Finding | Trạng thái | Áp dụng ở |
|---|---|---|---|
| W1 | "Sống" chỉ gác ghim + luật; chọn phiên theo `latest_style_open` của ảnh bất kể tuổi; `style_compare`/`style_feedback` tiếp phiên và đặt `last_compare_at = now`; `adopt_drift` cho mọi phiên phong cách mở của ảnh; test +45 phút ở phase 20 | ACCEPTED | plan (QĐ 12, 14, 15), 18, 20 |
| W2 | Restart cùng ảnh liệt kê mask vùng đã xoá + thông số local khác 0; bộ luật dặn báo người dùng | ACCEPTED | plan (QĐ 15), 18, 21 |

## Duyệt của người dùng (2026-11-27)

- **Quyết định 4 (phase 19 bản nháp tự động): P1 — làm ngay.**
- **Các mốc thời gian lệch spec được duyệt:** vòng 0 ~45 s với ảnh mẫu mới, ~25 s khi đã cache; các vòng sau ≤ 15 s; tổng ≤ 10 phút/ảnh.
- **Thứ tự bắt đầu:** phase 11 (spike LR thật, người dùng chạy) song song với phase 12–13 (không cần LR).

## Quyết định phase 16 – thời gian render vùng (người dùng, 2026-11-28)

Đo trên LrC 13.0.1 (plugin 0.5.7): ảnh mẫu chỉ Subject 10,6–14,0 s (9/10 lượt), lượt đầu khi AI mask khởi động lạnh 16,8 s; Subject+Sky 21–25 s; ảnh người dùng 7,9 s. Người dùng: "không nhất thiết là ép 15 giây". Ngưỡng test: ảnh mẫu ≤ 15 s cho lượt đã khởi động, ≤ 20 s cho lượt đầu; ảnh người dùng giữ ≤ 10 s. Ảnh mẫu chỉ render vùng một lần (cache theo hash).

Cập nhật 2026-11-28 (plugin 0.5.9, đo lại): 14.jpg 11,2–12,5 s (lượt đầu 23,3 s có thử lại Subject); 13.jpg 14,0–20,0 s vì riêng tạo mask Subject (chủ thể nhỏ) mất 6–9,5 s. Theo ý người dùng không ép 15 s: ngưỡng test ảnh mẫu ≤ 20 s, lượt đầu ≤ 25 s (chỉ tốn một lần mỗi ảnh mẫu, có cache). Subject+Sky trên ảnh không có trời có thể bị hộp thoại "No sky detected" chặn → vòng 0 chỉ xin Sky khi Codex thấy ảnh mẫu có trời.

Cập nhật 2026-11-28: ảnh người dùng chỉ Subject đo 7,9 s (AI ấm) và 16,0 s (AI lạnh, tạo mask 9,8 s); không còn mask sót sau 2 lượt chèn lỗi (kiểm sau 4 s). Ngưỡng test ảnh người dùng ≤ 20 s (chỉ chạy ở vòng 0).

Cập nhật 2026-11-28 (phase 18): vòng 0 lạnh (ảnh mẫu mới + AI lạnh) đo 55 s > 45 s đã duyệt; theo ý người dùng không ép thời gian, ngưỡng test vòng 0 lạnh ≤ 60 s. Vòng 0 khi ảnh mẫu đã cache giữ ≤ 25 s, vòng sau ≤ 15 s.
