# Plan: Bộ skill phối màu tự động cho Codex (lr-color-skills)

Mode: hard
Risk: high-risk — đổi thuật toán ảnh đích (dựng lại từ bảng tương ứng đã duyệt) và `style_draft`, cổng duyệt chặn mọi tool ghi trong phiên style, ghi hình học (CropAngle/PerspectiveUpright) lên ảnh người dùng, đổi ngân sách mask, lệnh plugin mới export ảnh không phải ảnh đang chọn (collection ví dụ), cờ QC chặn "xong"

**Date:** 2026-11-29 (rev 2 sau red-team BLOCK, xem mục "Review rev 2" cuối file)
**Spec:** `plans/lr-color-skills/spec.md` (Status Draft, cập nhật 2026-11-29 sau phase 22)
**Inputs:** `plans/reports/261129-lr-color-skills-research-primary.md` (hướng chính), `plans/reports/261129-lr-color-skills-research-alternative.md` (mượn phần luật phía server), `eval/results.md` (phase 21/22), `plans/ref-style-ai-loop/plan.md` (quy ước)
**Test flag:** mặc định (không `--tdd`)
**Project root:** `E:\lightroom-mcp` (rule 2: git root)
**Đánh số:** tiếp nối `feature_list.json` (đang tới `phase-22-ref-style-eval`) → phase mới từ `phase-23-…`; phase tách/thêm dùng hậu tố `a`/`b` (ID = tên file). Orchestrator thêm các phase dưới đây vào `feature_list.json`.
**Scenarios:** chưa có `plans/lr-color-skills/scenarios.md`; mục "Scenarios / mốc test" dưới đây là bản thay thế, mỗi dòng có phase và test.

---

## Tổng quan

Phase 22 trượt (2/5 "tạm ổn", p2 "chủ thể kỳ", 147 phút). Nguyên nhân có hai lớp:
1. **Codex**: kiến thức chỉ là `rulebook.md` đọc một lần, không có quy trình bắt buộc, không so từng chi tiết, không dừng để duyệt thẻ phong cách.
2. **Server**:
   - `target.build_target` (`target.py:64-80`) ghép **cả vùng nền** của ảnh hiện tại với **cả vùng nền** của ảnh mẫu như một phân bố (MKL theo ô vùng × vùng sáng) → nền bị kéo về trung vị nền mẫu (tường vàng/xanh rêu ám cả ảnh). Đây là đường **thực sự chạy** ở phase 22; fallback `all_ref` chỉ kích hoạt ở vài ô chủ thể thiếu (file phiên phase 22).
   - `style_draft` (`server.py:1777-1895`) ghi WB/Grading/Curve/HSL **toàn ảnh** về phía ảnh đích đó, rơi lên da dù da bị loại khỏi phép giải.

Hướng đi (theo research chính, mượn phần luật của research phụ):
- **Codex skill** (3 skill + tài liệu chung) giữ quyết định tương ứng chi tiết, thẻ phong cách, điểm dừng duyệt.
- **Server** đưa số đo và luật cứng: tách chi tiết hai ảnh (FR-11), **ảnh đích dựng lại từ bảng tương ứng đã duyệt** (chỉ chi tiết đã ghép và được chọn "khớp/điều chỉnh" mới đổi a*b*), **cổng duyệt** (mọi tool ghi trả `NEEDS_APPROVAL` tới khi duyệt), cờ QC da / vùng trung tính / lệch tông (FR-12, 13, 16), quan hệ sáng + hai phương án ánh sáng dựng bằng numpy (FR-14), đo nghiêng (FR-15), mask môi trường một lệnh + chặn da (FR-12, 13).
- **Định tuyến**: không dựa vào tự kích hoạt theo `description` (catalog > 300 skill, Codex bỏ description). Đường chắc chắn là `instructions` MCP + một dòng bắt buộc trong kết quả vòng 0: "Follow `<abs>/SKILL.md`; STOP for approval before any write".

Luồng `lr-style-copy` sau plan (khớp bảng "Hai bộ trình tự" của spec):
1. **01 Image Analysis** — `style_compare` vòng 0: vùng, chi tiết + ghép cặp (26), cờ QC nền (25a), quan hệ sáng + panel A/B (27), độ nghiêng (28). Chỉ tạo mask Subject đo đạc **không thông số** (không tính ngân sách mask).
2. **02 Color Intent** — Codex phân tích ngược 15 bước trên ảnh mẫu, viết thẻ phong cách + bảng tương ứng (khoá theo vai trò + dải màu + mô tả) + kế hoạch + biên độ + đề xuất cân bằng → **dừng một lần**.
3. **Duyệt** — người dùng duyệt; Codex gọi `style_feedback(note, brightness, decisions)` (26b): `state['approved']`, đặt lại đồng hồ giai đoạn, dựng lại ảnh đích từ `decisions`.
4. **03 Base** — xoay nếu duyệt (`CropAngle` → `restart=true`, khớp lại bảng tự động, không dừng lần hai), WB nhỏ, `style_draft` (giới hạn).
5. **04–06** — **mọi chỉnh toàn ảnh xong trước** khi tạo bất kỳ `mask_range`; HSL dải không có da; phong cách lên môi trường qua `mask_environment` / `mask_range(sample_xy)` / curve kênh trong mask (nếu S1 GO); S3 NO-GO → màu chi tiết qua HSL toàn ảnh chỉ dải không có da.
6. **07** — chủ thể sau cùng: `mask_person` (hoặc `mask_range` da trong Subject), `skin_guard`; đo lại độ phủ mask sau `skin_guard`.
7. **09 QC** — `style_compare` mỗi nhóm; cờ chặn (`skin_yellow`, `skin_pink`, `skin_pale`, `subject_offtone`, `subject_darker`, `skin_qc_unavailable`) bật → sửa, tối đa **3 vòng sửa QC tổng cộng**, rồi `style_restore_round`.
8. Báo cáo → góp ý qua `lr-feedback-tweak`.

Ngân sách thời gian (SKILL.md có bảng): ~45 s/vòng, ≤ 9 vòng kể cả vòng 0, ≤ 10 phút không tính chờ duyệt (D4).

Ba luồng làm song song:
- **Luồng A (không cần LR, fake test):** 24 → 25a → 25b; 25a → 26 → 26b; 24 → 27.
- **Luồng B (cần LR):** 23 (spike, người dùng chạy) → 23b (sửa p5), 28, 29a → 29b, 30.
- **Luồng C (nội dung skill):** 31a bắt đầu ngay (khung + tài liệu chung), hoàn thiện sau 25a–29b; 31b sau 25b; 32 sau 31a/31b.
- Gặp nhau ở 33 (E2E 5 cặp + 3 ảnh lỗi + 5 câu góp ý); 33b (nghiêng + ví dụ) chạy riêng.

## Phase index

| Phase | Tên | Phụ thuộc | Luồng | Người dùng chạy LR/Codex |
|---|---|---|---|---|
| `phase-23-lr-spikes` | Spike LR thật S1–S7: curve kênh trong mask, CropAngle/Upright, thời gian vòng 4–10 mask, mask môi trường một lệnh, gain local + độ phủ mask trên da, tái hiện `SELECTION_FAILED` p5, phát lại phase 22 | — | B | **Có** |
| `phase-23b-p5-selection-fix` | Sửa gốc `SELECTION_FAILED` (p5, PNG) theo workflow `fix`; cổng: vòng 0 của p5 chạy sạch một lần | 23 (S6) | B | **Có** |
| `phase-24-target-draft-scope` | Bỏ fallback `all_ref` (ô chủ thể thiếu); `style_draft` chỉ ghi key không rủi ro da (D1 đã duyệt) | D1 | A | Có (smoke) |
| `phase-25a-qc-flags` | Mask da/trung tính đóng băng (+ mask da dự phòng khi không có Subject); cờ chặn / cờ tham khảo, tương đối với lúc đầu; `qc_blocking`; chạy trên `s7/*.npz` | 24 | A | Có (smoke) |
| `phase-25b-photo-qc` | Tool `photo_qc` ngoài phiên style (baseline + cờ) cho `lr-photo-fix` | 25a | A | Có (smoke) |
| `phase-26-element-split` | Tách chi tiết hai ảnh, ghép cặp, `only_ref`/`only_target`, ảnh đánh số, `sample_xy`, khoá vai trò + dải màu | 25a | A | **Có** (chấm p1, p2) |
| `phase-26b-approval-target` | Cổng duyệt (`NEEDS_APPROVAL`, `style_feedback(note, brightness, decisions)`); ảnh đích dựng lại từ bảng tương ứng đã duyệt; `chroma_de`/`best_round`/`style_draft` theo ảnh đích mới; khớp lại bảng sau restart | 24, 25a, 26 | A | Có (đo trên `.style.npz` thật p1/p2) |
| `phase-27-light-variants` | Quan hệ sáng + panel A (`keep`) / B (`match`, nền trần ±8 L) ở vòng 0, nhãn khoảng lệch trên panel B; không thêm tham số mới | 24 | A | Có (smoke) |
| `phase-28-tilt-crop` | Đo nghiêng numpy; key `CropAngle`, `PerspectiveUpright` theo S2; xoay sau duyệt + `restart=true` giữ bảng tương ứng | 23 (S2), 25b, 26b | A+B | **Có** (3 ảnh nghiêng) |
| `phase-29a-env-mask-budget` | `mask_environment` (dùng lại Subject vòng 0 làm phần trừ); mask vùng không thông số ngoài ngân sách; `MASK_LIMIT` theo S3; curve kênh trong mask nếu S1 GO | 23 (S1, S3, S4), 26 | B | **Có** |
| `phase-29b-skin-guard` | `skin_guard` (phản chỉnh có trần trên mask da, một render kiểm); test LR ca hồng/bệch; đo lại độ phủ | 23 (S5), 25a, 26, 26b, 29a | B | **Có** |
| `phase-30-user-examples` | Collection "Style Match – examples": đọc thông số + render trước/sau (chỉ đọc), bản tóm tắt chữ cache — ngoài đường chạy mỗi phiên | 23b | B | **Có** (tạo collection) |
| `phase-31a-style-copy-skill` | `lr-style-copy` + `lr-shared/references/` (gồm bảng ngân sách mask, bảng thời gian) | 25a, 26, 26b, 27, 29a, 29b (bản đồ tool); 28, 30 tuỳ chọn | C | Không (người dùng đọc duyệt) |
| `phase-31b-fix-feedback-skills` | `lr-photo-fix` + `lr-feedback-tweak` | 25b, 31a | C | Không |
| `phase-32-skill-install-routing` | Script cài (in dòng tắt skill, không ghi config); `instructions` định tuyến; dòng "Follow…STOP" ở vòng 0; rút gọn rulebook; log thời gian tool; **chạy thử có bấm giờ trên p1** | 31a, 31b | C | **Có** |
| `phase-33-e2e-eval` | E2E: 5 cặp phase 22 (theo D5), 3 ảnh lỗi, 5 câu góp ý | 23b, 24, 25a, 25b, 26, 26b, 27, 29a, 29b, 31a, 31b, 32 | — | **Có** |
| `phase-33b-tilt-examples-eval` | E2E riêng: 3 ảnh nghiêng + ví dụ người dùng | 28, 30, 32 | — | **Có** |

Thứ tự gợi ý: **trước khi cook, hỏi người dùng các quyết định D1–D8** (gồm D5). Sau đó 23 (người dùng chạy) song song với 24 → 25a → 26 → 26b, 27 và khung 31a. Có S6 → 23b; có S2 → 28; có S1/S3/S4 → 29a → 29b (cần S5); 30 sau 23b. 31a/31b hoàn thiện → 32 (gồm chạy thử p1) → 33; 33b khi 28 và 30 xong.

## Bản đồ phase ↔ FR / US

| FR / US | Nội dung | Phase |
|---|---|---|
| FR-01 | 3 skill + `references/` + cài đặt | 31a, 31b, 32 |
| FR-02 | Pipeline `lr-style-copy` (10 bước + 15 bước, một điểm dừng) | 26b (cổng duyệt), 31a (+ số đo 25a–29b) |
| FR-03 | Pipeline `lr-photo-fix` | 25b, 31b |
| FR-04 | `lr-feedback-tweak` | 31b, 33 |
| FR-05 | Tài liệu chung, biên độ cụ thể | 31a |
| FR-06 | Biên rộng vòng đầu | **Đã có** (`server.py:325-345`); 31a ghi vào bản đồ tool |
| FR-07 | Calibration keys | **Đã có** (`keys.json`, `step_size`); 31a ghi vào bản đồ tool |
| FR-08 | QC chủ thể (+ tool ngoài phiên) | Đã có trong `style_compare`; 25a (cờ chặn `subject_darker`), 25b (`photo_qc`) |
| FR-09 | `instructions` định tuyến, rút gọn rulebook | 32 |
| FR-10 | Point Color / Range Mask | **Đã đóng** (`eval/results.md` mask_range 2026-11-29) → 31a ghi giới hạn |
| FR-11 | Bảng tương ứng chi tiết, server tách | 26, 26b, 31a |
| FR-12 | Chống ám màu chủ đạo; QC vùng trung tính | 24, 25a, **26b**, 29a, 31a |
| FR-13 | Da an toàn, cờ `skin_*`, bộ phận | 24, 25a, 29b, 31a |
| FR-14 | Ánh sáng hợp tổng thể, 2 phương án | 27, 26b (chọn qua `brightness`), 31a |
| FR-15 | Crop và cân bằng | 23 (S2), 28, 33b |
| FR-16 | `subject_offtone` | 25a |
| FR-17 | Ví dụ của người dùng | 30, 31a, 33b |
| US "chép phong cách" (P1) | ≥ 4/5, tự chọn skill, dừng một lần | 26b, 31a, 32, 33 |
| US "sửa ảnh" (P1) | 3 ảnh lỗi ≥ 2/3, `subject_darker/softer` tắt | 25b, 31b, 33 |
| US "góp ý" (P1) | 5 câu mẫu đúng bảng từ ngữ | 31b, 33 |
| US "Point Color/Range" (P2) | spike đã kết luận | (đã đóng), 31a |
| US "so từng chi tiết" (P1) | bảng tương ứng, 0/5 ám màu chủ đạo | 24, 26, 26b, 29a, 31a, 33 |
| US "da tự nhiên" (P1) | 0/5 chủ thể kỳ/lệch tông, cờ da tắt | 24, 25a, 29b, 31a, 33 |
| US "cân bằng/crop" (P2) | 3 ảnh nghiêng ≤ 0,5° | 23, 28, 33b |

## Cổng quyết định từ spike (phase 23)

`plans/lr-color-skills/spike.md` có bảng S1–S7, mỗi dòng có số đo, GO/NO-GO và phase rẽ nhánh:

| ID | Câu hỏi | Phase rẽ nhánh | NO-GO thì |
|---|---|---|---|
| S1 | Curve theo kênh trong mask: key lưu, ghi lại qua `masks_write`, readback, hiệu ứng | 29a | Chỉ Temp/Tint/Hue/Saturation local (đã có) |
| S2 | `CropAngle`: dấu, tự thu crop, readback, revert; `PerspectiveUpright` 0..5 không cần key khác; `add_light` sau xoay | 28 | Chỉ đo + đề xuất; người dùng tự xoay rồi `restart=true` |
| S3 | Thời gian vòng với 4/6/8/10 mask | 29a (`MASK_LIMIT`) | Giữ 4; màu chi tiết qua **HSL toàn ảnh chỉ dải không có da** (Green/Aqua/Blue/Purple/Magenta), `mask_range` chỉ cho chi tiết quan trọng nhất |
| S4 | Mask môi trường một lệnh (toàn ảnh trừ Subject) | 29a | Subject `MaskInverted` |
| S5 | Gain local trên mask da + độ phủ `mask_range` da trước/sau Temp +20 toàn ảnh | 29b | `skin_guard` chỉ đề xuất, không ghi |
| S6 | Tái hiện `SELECTION_FAILED` p5 | 23b | — (23b là phase bắt buộc trước 30, 33) |
| S7 | Phát lại thông số vòng cuối phase 22 → `s7/*.npz` | 25a (ngưỡng + nghiệm thu) | Ngưỡng khởi điểm, chỉnh trên p1/p2 ở 33 |

## Cần người dùng duyệt (hỏi một lần trước khi cook, gồm D5)

**Đã duyệt 2026-11-29:** D1 cho sửa ảnh đích + bản nháp; D5 thay p4 bằng cặp mới p6 (người dùng chọn, khoá trước khi cook); D6 chỉ cảnh báo; D2, D3, D4, D7, D8 đồng ý như đề xuất.

- **D1 — Sửa dòng Out of Scope của spec** "Đổi thuật toán ảnh đích / `style_draft` (trừ khi E2E chỉ ra là nguyên nhân chính)". **Đề xuất: đổi thành trong phạm vi** vì bằng chứng cho thấy đây là nguyên nhân chính:
  - `target.py:64-80`: nền hiện tại được ghép với nền ảnh mẫu như một phân bố → kéo cả nền về trung vị nền mẫu (phase 22: "tường vàng/xanh rêu ám cả ảnh"); thêm fallback `all_ref` ở ô chủ thể thiếu.
  - `server.py:1808-1823`: `style_draft` ghi WB, Grading, Curve, HSL toàn ảnh; slider rơi lên da (p2: da tím/hồng, bệch).
  - Thay đổi đề xuất: phase 24 (bỏ `all_ref`, bản nháp không chạm key rủi ro da) và **phase 26b** (ảnh đích a*b* dựng lại từ bảng tương ứng đã duyệt: chỉ chi tiết đã ghép + "khớp/điều chỉnh" mới đổi, có trần; còn lại giữ như lúc đầu). L giữ đường `build_target` theo `brightness`.
  - Nếu **không** duyệt: bỏ 24 và phần ảnh đích của 26b (giữ cổng duyệt); rủi ro ám màu chủ đạo/da còn nguyên, phase 33 nhiều khả năng trượt.
- **D2 — Thứ tự cân bằng** (FR-15 "trước vòng 0" vs NFR "không ghi khi chưa duyệt"). Đề xuất: đo nghiêng ở vòng 0 (chỉ đọc), đề xuất trong thẻ duyệt; sau duyệt áp `CropAngle` rồi `style_compare(restart=true)` (≈ 25 s); bảng tương ứng khớp lại tự động theo vai trò + dải màu + mô tả, Codex khớp lại im lặng, **không dừng lần hai**.
- **D3 — "Trước" của ảnh ví dụ RAW** (FR-17): chỉ đọc — thông số + ảnh "sau" + ảnh gốc khi JPEG/PNG/TIFF; RAW không có "trước".
- **D4 — Cách đo "≤ 10 phút/ảnh"**: từ lời gọi tool đầu tiên tới báo cáo, trừ khoảng chờ duyệt (từ cuối vòng 0 tới lời gọi duyệt; cổng duyệt đặt lại đồng hồ giai đoạn); vòng góp ý ghi riêng.
- **D5 — Cặp p4** ("không khác biệt", `chroma_de` 0,2 từ đầu). Đề xuất: thay p4 bằng cặp score mới `p6`, khoá trong `eval/ref_pairs.json` (ghi ngày khoá vào `eval/results.md`) **trước khi cook**, trước mọi chỉnh hằng số. Hoặc giữ p4 và ghi chú. **Chốt cùng D1–D8, không để tới phase 33.**
- **D6 — Key rủi ro da** (HSL Red/Orange/Yellow, Grading Midtone/Highlight/Global, Calibration Red khi ảnh có da): chỉ gắn cờ `skin_risky_keys`, không từ chối.
- **D7 — Ngân sách đầu ra vòng 0** ≤ 5.000 ký tự JSON + ảnh chi tiết đánh số; vòng sau ≤ ~2.000.
- **D8 — `MASK_LIMIT` mới** từ S3 (dự kiến 8); mask vùng không thông số (Subject vòng 0) **không tính** vào ngân sách.

## Quyết định thiết kế (planner)

1. **Định tuyến skill**: `instructions` MCP trỏ đường dẫn tuyệt đối `SKILL.md` khi có; kết quả vòng 0 **luôn** có một dòng "Follow `<abs>/SKILL.md`; STOP for approval before any write" (không có skill → "STOP for approval before any write" + quy trình tối thiểu). `agents/openai.yaml` có `policy.allow_implicit_invocation: true`.
2. **Tắt skill trùng**: chỉ in dòng `[[skills.config]] path=… enabled=false`; script **không bao giờ ghi** `~/.codex/config.toml`.
3. **Cổng duyệt phía server**: trong phiên style, mọi tool ghi (`lr_set_settings`, `mask_*`, `add_light`, `mask_environment`, `skin_guard`, `style_draft`, `style_restore_round`) trả `NEEDS_APPROVAL` tới khi có `style_feedback(note, brightness, decisions)`. Không thêm tham số `light`: phương án A/B = `brightness` `keep`/`match`.
4. **Ảnh đích = bảng đã duyệt**: a*b* chỉ dịch trên chi tiết đã ghép có quyết định `match`/`adjust`, về phía chi tiết mẫu đã ghép, có trần; `only_target`, `keep`, `skip` giữ như lúc đầu. Không có fallback trung vị ở bất kỳ đâu.
5. **Mặc định da theo phương án (b)** của research phụ: phong cách qua mask môi trường; lớp toàn ảnh chỉ ánh sáng/tương phản/WB nhỏ; chủ thể sau cùng.
6. **Cờ QC**: chặn chỉ `skin_yellow`, `skin_pink`, `skin_pale`, `subject_offtone`, `subject_darker` (+ `skin_qc_unavailable`); còn lại tham khảo. Mọi cờ tương đối với lúc đầu. Tối đa 3 vòng sửa QC tổng cộng.
7. **Ngân sách mask**: mask vùng không thông số không tính; `mask_environment` dùng lại thành phần Subject của vòng 0 làm phần trừ; bảng ngân sách trong `tool-map.md`.
8. **Ví dụ người dùng ngoài đường chạy mỗi phiên**: `style_examples` chạy khi người dùng yêu cầu, ghi bản tóm tắt chữ cache; skill chỉ đọc bản tóm tắt.
9. Không thêm phụ thuộc Python (`scipy.ndimage`, `scipy.optimize.linear_sum_assignment`, `PIL.ImageDraw`).

## Quy ước cho mọi phase

- File phase tiếng Việt; code, docstring, nội dung `SKILL.md`/`references/` bằng tiếng Anh, riêng bảng từ ngữ và từ khoá `description` có tiếng Việt.
- Mỗi mã lỗi mới (`NEEDS_APPROVAL`, `EXAMPLES_NOT_FOUND`, …) → dòng trong bảng mã lỗi `README.md` + `pytest server/tests/test_readme.py -q`.
- Test LR thật dùng cùng file pytest với `-m lr`; test thường không chạm plugin thật (`conftest.py` guard `LRSM_BRIDGE_FILE`).
- **Fake `toy_render` bỏ qua mask** (chỉ hack −4 EV, `fake_plugin.py:470-475`): chất lượng mask chỉ nghiệm thu trên LR thật; fake kiểm cấu trúc, ghi/journal/revert, ngân sách, cổng duyệt.
- Số đo mới là hàm thuần trên mảng Lab (test bằng ảnh tổng hợp); tool chỉ ghép.
- Người dùng: thoát/mở lại LR sau mỗi lần sửa plugin, catalog thử `E:\lr-test\StyleMatchTest.lrcat`, XMP auto-write tắt; agent viết code, **không chạy git**.
- Hằng số chỉ chỉnh trên cặp **tune** (p1, p2); ghi lý do + số trước/sau vào `eval/results.md`.

## Scenarios / mốc test

| # | Tình huống | Mức | Phase (test) |
|---|---|---|---|
| SC1 | Người dùng chờ duyệt > 30 phút (phiên hết "sống", ghim hết hạn) | HIGH | 26b: fake +600 s → duyệt rồi ghi được; fake +31 phút → `style_feedback` vẫn tiếp phiên mới nhất của ảnh (hoặc `NO_STYLE_SESSION`) và skill dùng `restart=true` khi gặp `NO_STYLE_SESSION` (31a test chữ) |
| SC2 | Ghi trước khi duyệt (Codex bỏ qua điểm dừng) | CRITICAL | 26b: mọi tool ghi trả `NEEDS_APPROVAL`, ảnh không đổi |
| SC3 | Revert sau khi xoay + `restart=true` | CRITICAL | 28: fake + `-m lr` — `revert_last` khôi phục `CropAngle`, slider, mask 100%; bảng tương ứng khớp lại sau restart |
| SC4 | Revert sau `skin_guard` (cả nhánh `kept=false`) | HIGH | 29b: fake + `-m lr` revert 100% |
| SC5 | Export ví dụ khi phiên style đang ghim ảnh khác | HIGH | 30: fake + `-m lr` — `style_examples` chạy, ảnh đang chọn không đổi, ghim còn, không lệnh ghi nào |
| SC6 | Không có Subject / không nhận ra người (p2) | HIGH | 25a (`regions=None`, mask da dự phòng, `skin_qc_unavailable`), 29b (`mask_range` da) |
| SC7 | Hết ngân sách mask | HIGH | 29a (`MASK_LIMIT`, mask vùng không tính), 31a (bảng ngân sách, nhánh S3 NO-GO) |
| SC8 | Vượt 10 phút | HIGH | 31a (bảng thời gian), 32 (chạy thử p1 có bấm giờ), 33 |
| SC9 | Chỉnh toàn ảnh sau `mask_range` làm lệch vùng chọn | MEDIUM | 23 (S5 độ phủ trước/sau Temp +20), 29b (đo lại sau `skin_guard`), 31a (luật thứ tự) |

## An toàn dữ liệu

- Mọi ghi mới (`CropAngle`, `PerspectiveUpright`, `mask_environment`, `skin_guard`) đi qua phiên hiện có (snapshot + file phiên + `tool_masks`) → `revert_last` không đổi logic; test revert 100% cho từng đường mới (SC3, SC4).
- Cổng duyệt: không ghi nào trong phiên style trước `state['approved']` (SC2), trừ mask vùng không thông số của vòng 0.
- `examples_list`/`example_render` chỉ đọc, chỉ cho ảnh trong collection ví dụ; không đổi selection, không ghi develop settings (SC5).
- Script cài skill không ghi `config.toml`, không xoá skill khác.
- Không tự `confirm=true`.

## Rủi ro (xếp hạng)

1. **Ảnh đích vẫn kéo trung vị** nếu bảng tương ứng sai hoặc Codex chọn "khớp" tràn lan. Giảm: 26b dựng từ bảng, trần cường độ, nghiệm thu trên `.style.npz` thật p1/p2; skill bắt ghi lý do từng dòng.
2. **Skill không được dùng** (catalog > 300). Giảm: `instructions` + dòng "Follow…STOP" ở vòng 0 + cổng duyệt phía server (dù không đọc skill vẫn không ghi được trước duyệt).
3. **Vượt 10 phút** (p2: 147 phút). Giảm: bảng thời gian trong SKILL.md, ≤ 9 vòng, ≤ 3 vòng sửa QC, ví dụ ngoài đường chạy, chạy thử p1 ở 32.
4. **Chặn da hỏng khi không nhận ra người** (p2). Giảm: mask da dự phòng + `skin_qc_unavailable` chặn tới khi Codex kiểm bằng mắt; `mask_range` da trong Subject.
5. **Ngưỡng cờ quá khít cặp tune.** Giảm: chỉ 5 cờ chặn, tương đối với lúc đầu, chỉnh trên p1/p2, báo số p3–p5.
6. **Xoay sau vòng 0 làm hỏng bản đồ vùng/bảng.** Giảm: D2, khoá bảng theo vai trò + dải màu + mô tả.
7. **Hết mask.** Giảm: D8, mask vùng ngoài ngân sách, dùng lại Subject, nhánh HSL dải không có da.
8. **Ngữ cảnh > 50%.** Giảm: SKILL.md ≤ 12.000 ký tự, đọc references theo mục, tóm tắt ví dụ dạng chữ.
9. **`SELECTION_FAILED` (p5).** Phase 23b đã qua cổng LR thật ngày 2026-12-01: vòng 0 sạch,
   selection đúng, settings/masks hoàn tác 100%; giữ test hồi quy cho các phase sau.
10. **Phạm vi bổ sung ở 23b:** full suite phát hiện blocker hoàn tác do timestamp trùng;
    sửa tối thiểu phân xử `revert_last` và thêm hồi quy trước/bằng/sau để bảo đảm tiêu chí hoàn tác.
    Hồi quy selection chạy trực tiếp production Lua thay fake Python vì fake không chạy logic Lua;
    yêu cầu hồi quy đỏ→xanh và nghiệm thu LR thật vẫn được giữ đủ.

## Không làm (ponytail)

- Không bộ lập kế hoạch phía server (research phụ phương án 1), không hiệu chỉnh tham số local tổng quát (chỉ gain da S5).
- Không Point Color, không Color Grading trong mask, không preset/profile/export/đồng bộ nhiều ảnh.
- Không tham số `light` riêng (trùng `brightness`).
- Không viết lại `docs/color-knowledge/`; không đổi `compare`/`match_style`; không tính lại vùng giữa phiên (trừ `restart=true`).
- Không tự ghi `~/.codex/config.toml`.

## Review rev 2 (red-team BLOCK → đã áp dụng)

| # | Mức | Finding | Áp dụng ở |
|---|---|---|---|
| 1 | CRITICAL | Ảnh đích vẫn kéo cả nền về trung vị nền mẫu; dựng lại từ bảng đã duyệt; sửa test "tường vàng" | plan (Tổng quan, D1, QĐ 4), 24, **26b** (mới) |
| 2 | HIGH | Bỏ tham số `light`; cổng duyệt `style_feedback(note, brightness, decisions)` + `NEEDS_APPROVAL`; test chờ 600 s, `restart=true` khi `NO_STYLE_SESSION` | plan (QĐ 3), 26b, 27, 31a |
| 3 | HIGH | Ngân sách mask: mask vùng không thông số ngoài ngân sách, dùng lại Subject vòng 0; bảng ngân sách; nhánh S3 NO-GO | plan (D8, QĐ 7, cổng S3), 29a, 31a |
| 4 | HIGH | Chỉ 5 cờ chặn, tương đối lúc đầu, bỏ `neutral_cast` trên chi tiết được duyệt đổi màu, ≤ 3 vòng sửa QC | plan (QĐ 6), 25a, 26b, 31a |
| 5 | HIGH | Mask da dự phòng khi không có Subject; `skin_qc_unavailable` chặn tới khi kiểm bằng mắt; test `regions=None` | 25a |
| 6 | HIGH | Bảng thời gian trong SKILL.md; chạy thử p1 có bấm giờ ở 32; ví dụ ngoài đường chạy | 30, 31a, 32 |
| 7 | HIGH | Restart sau xoay: khoá bảng theo vai trò + dải màu + mô tả; khớp lại im lặng; test fake | 26, 26b, 28 |
| 8 | HIGH | Chạy cờ trên `s7/*.npz`; p2 bật `skin_yellow`/`skin_desaturated` (người dùng duyệt đổi 2026-12-01), p1 không bật `skin_pink`; pink/pale kiểm bằng dữ liệu tổng hợp | 25a |
| 9 | MEDIUM | Test LR `skin_guard` ca hồng và bệch | 29b |
| 10 | MEDIUM | Luật: chỉnh toàn ảnh xong trước `mask_range`; đo lại độ phủ sau `skin_guard`; S5 đo độ phủ | 23, 29b, 31a |
| 11 | MEDIUM | Phương án B: nền trần ±8 L, nhãn khoảng lệch; nghiệm thu ≥ 3 L | 27 |
| 12 | MEDIUM | Tách 25a/25b, 29a/29b, 31a/31b | phase index |
| 13 | MEDIUM | Vòng 0 luôn có dòng "Follow…STOP" | plan (QĐ 1), 32 |
| 14 | MEDIUM | E2E 5 cặp chỉ phụ thuộc phần cần; nghiêng + ví dụ sang 33b | 33, **33b** (mới) |
| 15 | MEDIUM | Sửa p5 thành phase 23b, cổng "vòng 0 p5 chạy sạch một lần" | **23b** (mới), 23 |
| 16 | MEDIUM | D5 chốt trước khi cook | plan (D5), 33 |
| 17 | MEDIUM | Phase 26 cần p2 OK (2/2 cặp tune) | 26 |
| 18 | MEDIUM | Mục Scenarios với mốc test | plan (Scenarios), 26b, 28, 29b, 30 |
| 19 | LOW | Sửa phụ thuộc (29 cần 26; 28 cần 25) | phase index, 28, 29a, 29b |

## Session Notes
<!-- Updated by cook automatically — do not edit manually -->

**Last active:** 2026-12-01
**Phase in progress:** Không có; phase-25a-qc-flags đã hoàn tất.
**Status:** Phase 25a passing, đủ 4/4 acceptance; phase 25b chưa bắt đầu.

### Decisions made this session
- [x] `phase-25a-qc-flags`: mask QC đóng băng trong archive; da dự phòng trung tâm luôn cần
  skin_check ≥20 ký tự ở từng vòng. Ghi chú này chỉ gỡ skin_qc_unavailable, không gỡ lỗi đo được.
- best_round chỉ chọn vòng có QC không bị chặn; cảnh báo skin_risky_keys không chặn ghi D6.
  QC cũng nằm trong transaction draft, lỗi thì rollback exact và cho thử lại; không nới guard.
- Người dùng duyệt 2026-12-01 tiêu chí S7 p2 yellow/desaturated theo số đo thực;
  giữ nguyên định nghĩa pink/pale và test tổng hợp. Không chỉnh ngưỡng theo ảnh score.
  S7 p1 pale/neutral, không pink; p2 yellow + desaturated/neutral; p3 chỉ neutral tham khảo.
- Focused cuối 153 passed/4 skipped (81,68 s); full suite 543 passed, 29 skipped,
  2 deselected, 7 xfailed, 3 warning DFO-LS có sẵn (462,25 s), không fail/tốc độ trượt.
  QC ảnh 1024 median 119,39 ms; JSON ≤2.000 ký tự giữ QC/cờ/counter; review APPROVED 10/10.
- Đã xem composite baseline/cuối phase 22 p1/p2/p3 và ghi replay ở eval/results.md.
  Không chạy Lightroom thật trong phase 25a; không sửa Lua/dependency, plugin vẫn 0.5.19.
- Đã push các commit trước tới `3652bbb` lên origin theo yêu cầu; phase 25a được chốt một commit.
  Server có đổi: thoát hẳn Codex rồi mở lại trước khi dùng tool mới.

### Next immediate action
Phase 25a chốt trong một commit; push theo yêu cầu của người dùng trong lượt này.
Phase tiếp theo `phase-25b-photo-qc` chưa bắt đầu: đọc phase, spec, spike và Session Notes
trước khi đặt active. Không chạy Lightroom thật từ agent.
