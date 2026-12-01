# Spec: bộ skill phối màu tự động cho Codex (lr-color-skills)

**Date:** 2026-11-28
**Status:** Approved (2026-11-29, D1–D8 đã chốt)

---

## Problem Statement

Ở E2E phase 21, Codex chép phong cách nhưng chỉnh quá nhỏ (HSL ±5–12, mask ±2–18) nên ảnh "trông như chưa xử lý", hiểu sai từ ngữ góp ý ("đậm" → hạ sáng) và không dùng hết Lightroom. Lý do: kiến thức chỉ đến Codex dưới dạng một `rulebook.md` 5K ký tự đọc một lần, không có quy trình bắt buộc. Cần biến kho kiến thức (`docs/color-knowledge/`, `research_notes/`, `reports/`) thành bộ skill Codex tự kích hoạt, chạy như pipeline tự động với đúng một điểm dừng để người dùng duyệt.

---

## User Stories

- **[P1]** Là người chỉnh ảnh, tôi muốn nói "chép phong cách ảnh X sang ảnh đang chọn" và Codex tự chạy hết quy trình (đọc 2 ảnh → chẩn đoán → phân tích ngược → thẻ phong cách → chỉnh → tự QC → chỉnh lại → báo cáo), chỉ dừng một lần để tôi duyệt thẻ phong cách.
  Accepted when: trên 5 cặp ảnh của phase 22, Codex tự chọn đúng skill (không gõ `$`), dừng đúng một lần trước khi ghi, và người dùng chấm đạt ≥ 4/5.

- **[P1]** Là người chỉnh ảnh, tôi muốn nói "sửa ảnh này" (đục, mờ, ám màu, chủ thể tối…) và Codex tự chẩn đoán, đưa danh sách lỗi + cách sửa để tôi duyệt một lần, rồi tự sửa và tự kiểm tra.
  Accepted when: trên 3 ảnh lỗi thử (đục/haze, chủ thể tối, ám màu), Codex nêu đúng lỗi chính và sửa; chủ thể không tối hơn và không mờ hơn lúc đầu (số đo QC); người dùng chấm đạt ≥ 2/3.

- **[P1]** Là người chỉnh ảnh, tôi muốn góp ý bằng tiếng Việt thông thường ("nền nhạt quá", "đậm hơn", "ánh sáng trắng gắt", "mặt có vệt sáng") và Codex hiểu đúng, chỉnh đủ mạnh để thấy khác ngay ở lần đầu.
  Accepted when: với 5 câu góp ý mẫu, thao tác Codex chọn khớp bảng từ ngữ (ví dụ "đậm" → tăng Saturation + giảm Luminance đúng dải màu, không phải hạ Exposure/Highlights), và người dùng thấy khác biệt rõ sau một lượt.

- **[P2]** Là người chỉnh ảnh, tôi muốn Codex dùng được Point Color và Range Mask theo màu/độ sáng để xử lý từng màu, từng vùng (sàn đất, cột, vùng sáng chói).
  Accepted when: spike trên LrC 13.0.1 kết luận ghi được hay không; nếu được, có tool và skill dùng chúng trong E2E.

- **[P1]** Là người chỉnh ảnh, tôi muốn Codex so từng chi tiết của ảnh mẫu với chi tiết tương ứng của ảnh cần chỉnh (cột, sàn, tường, cây, trời, chủ thể, da, áo, ánh sáng) trước khi chỉnh, để chỉ đổi những gì hợp với tổng thể, thay vì áp một lớp màu lên cả ảnh như preset.
  Accepted when: báo cáo vòng 0 có bảng tương ứng chi tiết; trên 5 cặp đánh giá không cặp nào bị "ám màu chủ đạo của mẫu lên toàn ảnh" theo người dùng chấm.

- **[P1]** Là người chỉnh ảnh, tôi muốn chủ thể hài hoà với tổng thể nhưng da vẫn tự nhiên: khử ám không làm da trắng hồng/bệch; môi, mắt, tóc chỉnh riêng khi cần.
  Accepted when: 0/5 cặp "chủ thể kỳ" hoặc "chủ thể lệch tông so với tổng thể"; cờ QC da (bệch, hồng giả) tắt ở kết quả cuối.

- **[P2]** Là người chỉnh ảnh, tôi muốn Codex nhận ra ảnh cần cân bằng (nghiêng) hoặc crop và đề xuất/sửa trước khi chỉnh màu.
  Accepted when: trên 3 ảnh nghiêng thử, Codex phát hiện độ nghiêng sai số ≤ 0,5° và sửa bằng CropAngle/Upright; crop bố cục chỉ áp sau khi người dùng duyệt.

- **[P3]** _(ngoài phạm vi)_ đồng bộ một bộ ảnh, tạo preset/profile, export.

---

## Functional Requirements

1. **FR-01 — Bộ skill:** 3 skill Codex chuẩn `SKILL.md` (frontmatter `name`, `description`) + `references/`:
   - `lr-style-copy` (chép phong cách từ ảnh mẫu),
   - `lr-photo-fix` (sửa lỗi ảnh, không cần ảnh mẫu),
   - `lr-feedback-tweak` (chỉnh theo góp ý trên ảnh đang chỉnh).
   Nguồn nằm trong repo; có script/hướng dẫn cài vào `~/.codex/skills/`. Phần `description` có từ khoá tiếng Việt và tiếng Anh để Codex tự kích hoạt; `$tên-skill` vẫn gọi tay được.
2. **FR-02 — Pipeline `lr-style-copy`** (theo luồng 12 bước của `docs/color-knowledge/00_README.md`, quy trình 10 bước Phần VIII và phân tích ngược 15 bước Phần VI — xem bảng "Hai bộ trình tự"):
   1. đọc ảnh và chẩn đoán ảnh cần chỉnh: tình huống ánh sáng L01–L24, lỗi P01–P20;
   2. `style_compare` vòng 0 và phân tích ngược ảnh mẫu theo 15 bước, tách phần ánh sáng (không chép) khỏi phần phong cách (chép);
   3. viết **thẻ phong cách + danh sách lỗi + kế hoạch theo bước + biên độ dự kiến** → **dừng một lần chờ duyệt**;
   4. thực thi: base correction → tonal → color design (HSL/Calibration/Curve) → grading → cục bộ (mask); nhóm chỉnh đầu tiên phải đủ mạnh để thấy rõ;
   5. tự QC sau mỗi nhóm theo checklist (giống mẫu, da, chủ thể không tối/mờ, clipping, bệt màu, halo) → giữ, giảm hoặc `style_restore_round`;
   6. báo cáo: đã làm gì, quyết định điểm nhấn, số vòng, thời gian → chờ chấm.
3. **FR-03 — Pipeline `lr-photo-fix`:**
   1. chẩn đoán theo bảng triệu chứng → nguyên nhân → cách sửa (từ `08`, `09`);
   2. đưa **danh sách lỗi + cách sửa → dừng một lần chờ duyệt**;
   3. sửa và tự QC.
   Luật cứng: chủ thể phải nổi, không tối hơn, không mờ hơn lúc đầu; được dùng Exposure khi cần sửa phơi sáng.
4. **FR-04 — `lr-feedback-tweak`:** dịch góp ý qua bảng từ ngữ → thao tác cụ thể kèm biên độ; không dừng chờ duyệt (góp ý đã là chỉ thị); trong phiên style thì gọi `style_feedback` trước; tự QC; báo cáo.
5. **FR-05 — Tài liệu chung cho các skill:**
   - sổ công thức (vấn đề → công cụ → biên độ khởi điểm → cách kiểm tra);
   - bảng từ ngữ tiếng Việt → thao tác;
   - checklist QC;
   - bản đồ công cụ MCP và các luật (`STEP_LIMIT`, `ROUND_LIMIT`…);
   - chỉ mục trỏ tới đúng chương `docs/color-knowledge/` để mở khi cần (không nạp toàn bộ).
   Bỏ thiên hướng "chỉnh nhỏ": có hướng dẫn biên độ cụ thể.
6. **FR-06 — Server, giới hạn bước:** vòng đầu của mỗi giai đoạn được biên rộng (đề xuất HSL/mask ±40, grading sat ±25, WB incremental ±25); các vòng sau giữ giới hạn phase 20 và luật giảm nửa khi đổi chiều.
7. **FR-07 — Server, Calibration:** thêm `ShadowTint`, `RedHue`, `RedSaturation`, `GreenHue`, `GreenSaturation`, `BlueHue`, `BlueSaturation` vào bảng key (plugin + server + giới hạn bước).
8. **FR-08 — Server, QC chủ thể:** `style_compare` (và một tool đo nhẹ dùng được ngoài phiên style, cho `lr-photo-fix`) trả về:
   - độ sáng trung vị của chủ thể so với lúc đầu;
   - độ nét / tương phản cục bộ của chủ thể so với lúc đầu;
   - cờ `subject_darker` / `subject_softer` khi vượt ngưỡng.
9. **FR-09 — MCP instructions:** `rulebook.md` và `REF_STYLE_WORKFLOW` rút gọn thành chỉ dẫn "dùng skill lr-* nếu có"; giữ một bản tối thiểu cho client không có skill.
10. **FR-10 (P2) — Spike Point Color + Range Mask:**
    - xác định LrC 13.0.1 SDK có ghi được Point Color (toàn ảnh và trong mask) và tạo được Range Mask màu/độ sáng không;
    - nếu được thì thêm tool và cập nhật skill.

11. **FR-11 — Bảng tương ứng chi tiết (phase 22):** trước khi ghi, `lr-style-copy` lập bảng: chi tiết | có ở mẫu? | có ở ảnh cần chỉnh? | màu mẫu (đo + mô tả) | màu hiện tại | quyết định (khớp / điều chỉnh cho hợp / giữ / bỏ qua) | lý do (vai trò trong thẻ phong cách). Chi tiết có ở mẫu mà ảnh cần chỉnh không có thì không áp; chi tiết chỉ ảnh cần chỉnh có thì chọn màu hợp thẻ phong cách. Server hỗ trợ bằng số đo theo vùng/chi tiết (mask AI, `mask_range`, `mask_person`) thay vì chỉ toàn ảnh. Mỗi vòng đối chiếu lại bảng.
12. **FR-12 — Chống ám màu chủ đạo** (người dùng: ghét áp màu lên toàn ảnh — gây lệch, rực, mất tự nhiên; phong cách áp lên môi trường qua mask, chủ thể xử lý sau cùng cho hợp ảnh đã áp): lớp chỉnh toàn ảnh chỉ mang phần chung (ánh sáng, không khí, tương phản); màu riêng của chi tiết đi qua mask. QC: các vùng gần trung tính của ảnh cần chỉnh (áo trắng, nón, tường sáng) không bị dịch sắc độ quá ngưỡng (đề xuất Δab > 6) trừ khi thẻ phong cách yêu cầu.
13. **FR-13 — Da an toàn và bộ phận** (người dùng chốt: da *ăn một chút* ánh sáng chung — cảnh ấm thì da hơi ấm hơn — nhưng không bao giờ vàng, hồng giả hay bệch; không cố tái tạo da của ảnh mẫu): công thức khử ám da kéo hue về 45–55° và giảm trục ám, giữ chroma ≥ lúc đầu − 20% và L không tăng quá +4 (chống bệch, hồng giả); môi/mắt/tóc/áo chỉnh riêng bằng `mask_person` (đã có; `mask_range` + `within` khi Lightroom không nhận ra người). Da tự nhiên (người dùng): không bệch, không quá mịn, không mất sắc tố, không mất vùng bóng, không mất highlight. Cờ QC do server đo trên mask da so với lúc đầu: `skin_yellow`, `skin_pink` (lệch trục b*/a* quá ngưỡng), `skin_pale` (L tăng và chroma giảm), `skin_desaturated` (chroma giảm > 20%), `skin_flat` (tương phản cục bộ trên da giảm — mất bóng/khối), `skin_clipped` (vùng highlight trên da cháy thêm), `skin_smooth` (Texture/Clarity âm mạnh trên mask da). Cờ bật thì Codex phải sửa trước khi báo xong.
14. **FR-14 — Ánh sáng hợp tổng thể** (người dùng chốt: khi ảnh cần chỉnh không hợp ánh sáng của mẫu, thử cả hai phương án — giữ ánh sáng gốc chỉ mượn màu, và kéo ánh sáng theo mẫu mức vừa — rồi chọn cái hợp nhất, báo lý do): đo và so quan hệ sáng của mẫu (chủ thể ↔ nền, vùng sáng/bóng, hướng sáng) với ảnh cần chỉnh; chỉnh bằng mask (chủ thể, nền, gradient) để quan hệ khớp mà không đổi Exposure toàn ảnh; báo lệch trong `style_compare`.
15. **FR-15 — Crop và cân bằng:** server đo độ nghiêng (đường thẳng đứng/chân trời, numpy), Codex xác nhận bằng mắt; sửa bằng `CropAngle` hoặc Upright Level/Auto qua plugin **trước vòng 0**; crop bố cục chỉ đề xuất, áp khi người dùng duyệt.
17. **FR-17 — Ví dụ của người dùng:** thư viện vài ảnh người dùng tự chỉnh và thấy đẹp (thông số Lightroom + ảnh trước/sau); skill đọc để học cách xử lý da và chủ thể, nhất là hai lỗi người dùng ghét nhất.
16. **FR-16 — QC chủ thể ↔ tổng thể:** `style_compare` báo độ lệch sắc độ của chủ thể so với độ dịch chung của ảnh (chủ thể bị kéo khác hướng tổng thể = "lệch tông"), cờ `subject_offtone`.

---

## Non-Functional Requirements

- **Thời gian:** `lr-style-copy` ≤ 10 phút mỗi ảnh, không tính lúc chờ duyệt; `lr-photo-fix` ≤ 6 phút.
- **Ngữ cảnh:**
  - mỗi `SKILL.md` ≤ 12.000 ký tự;
  - mỗi file trong `references/` ≤ 25.000 ký tự;
  - một lượt chép phong cách + 1 góp ý dùng ≤ 50% cửa sổ ngữ cảnh Codex (E2E phase 21: ≈ 36% cho 3 giai đoạn).
- **An toàn:** giữ nguyên luật hiện có: không tự `confirm=true`, ghim ảnh, `revert_last` 100%, không ghi khi chưa duyệt.
- **Tương thích:** LrC 13.0.1, codex-cli ≥ 0.171; không thêm phụ thuộc Python mới.

---

## Success Criteria

- [ ] Tự kích hoạt: 3/3 loại yêu cầu (chép phong cách, sửa ảnh, góp ý) gọi đúng skill mà không gõ `$`.
- [ ] Chép phong cách: 5 cặp phase 22 đạt ≥ 4/5; 0/5 chủ thể tối, mờ hoặc kỳ.
- [ ] Sửa lỗi ảnh: 3 ảnh lỗi thử đạt ≥ 2/3; trên cả 3 ảnh, cờ `subject_darker` và `subject_softer` đều tắt ở kết quả cuối.
- [ ] Góp ý: 5/5 câu mẫu được dịch đúng theo bảng từ ngữ (kiểm bằng fake test trên lời gọi tool hoặc đọc log E2E).
- [ ] Mỗi pipeline dừng đúng một lần trước khi ghi (`lr-style-copy`, `lr-photo-fix`) hoặc không dừng (`lr-feedback-tweak`), theo log E2E.
- [ ] Revert 100% slider + mask sau mỗi E2E; không lần nào tự `confirm=true`.

---

## Out of Scope

- Đồng bộ màu một bộ nhiều ảnh, preset/profile, export, healing, Lens Blur, Generative Remove. (Crop/xoay đã chuyển vào FR-15.)
- Viết lại kho kiến thức `docs/color-knowledge/` (chỉ trích ý và trỏ tới).
- ~~Đổi thuật toán ảnh đích / `style_draft`~~ — **đưa vào phạm vi** (D1, người dùng duyệt 2026-11-29): ảnh đích kéo cả nền về màu trung vị nền ảnh mẫu và bản nháp ghi slider toàn ảnh làm da ăn màu.

---

## Assumptions

- Codex 0.171 tự kích hoạt skill trong `~/.codex/skills/` theo `description` (đúng với các skill đã cài như `vietnamese-business-comms`). Nếu không, phải gõ `$tên`.
- Point Color có trong giao diện LrC 13.0.1 (Adobe: từ 13.0). Chưa biết SDK có ghi được không.
- Kho kiến thức `docs/color-knowledge/` đủ đúng để làm nguồn; phần "thay đổi nhỏ" trong đó được skill ghi đè bằng hướng dẫn biên độ.
- Người dùng chạy E2E và chấm như phase 21/22.

---

## Phát hiện phase 22 (2026-11-29) — nguồn cho FR-11…16

Người dùng chấm 5 cặp (`eval/results.md`): cả 5 cặp mắc chung các lỗi, p2 nặng nhất (chủ thể kỳ, da tím/hồng bệch, 147 phút).
- Áp màu tổng thể như preset; màu chiếm diện tích lớn của mẫu (tường vàng/xanh rêu) ám lên cả ảnh, như vẫn kéo về trung vị.
- Không so từng chi tiết mẫu ↔ ảnh cần chỉnh; không phân biệt chi tiết có/không có ở mỗi ảnh.
- Chủ thể lệch tông so với tổng thể; khử ám da làm da trắng hồng/bệch; môi, mắt, tóc chưa chỉnh riêng.
- Ánh sáng chưa chỉnh cho hợp tổng thể; không nhận ra ảnh cần crop/cân bằng.
- Codex có xem ảnh nhưng vẫn giống chỉnh theo quy trình hơn là hiểu lệch ở đâu.
- Đã có công cụ: `mask_range` (+ `within`), `mask_person` (bộ phận người, tự Update), Calibration, Tone Curve, ảnh đích mạnh, `subject_qc`.

## Quy trình của người dùng (2026-11-29, làm khuôn cho skill)

1. Đọc phong cách: ảnh mẫu kể câu chuyện/mood gì, phối màu kiểu gì (người dùng vẫn nhờ ChatGPT mô tả).
2. Xét ảnh cần chỉnh có cho phép đi theo không (ánh sáng, bối cảnh), tới mức nào.
3. Áp phong cách lên môi trường; chi tiết không có vật tương ứng thì bỏ qua.
4. Sau cùng chỉnh chủ thể và da cho hợp ảnh đã áp màu: không ám, không bệch, không trắng hồng.
Lỗi ghét nhất: da/chủ thể ám vàng; da trắng hồng, bệch. Kế đó: ám màu chủ đạo lên toàn ảnh.

Thẻ phong cách (người dùng): tên phong cách; gam màu của phong cách (một phong cách có thể có nhiều biến thể, ví dụ
Đông Á xanh lá lạnh hoặc cam vàng ấm — nêu biến thể nào khớp ảnh mẫu); màu chủ đạo; gợi ý phối màu. Gợi ý phối màu kiểu
chung chung dễ gây nhầm, nên phải gắn với bảng tương ứng chi tiết của chính cặp ảnh (vật nào đổi thành màu gì, vì sao).
Điểm dừng duyệt duy nhất cho xem **cả hai phương án ánh sáng** (ảnh ghép cạnh nhau) để người dùng chọn cùng lúc duyệt thẻ.

## Hai bộ trình tự người dùng gửi (2026-11-27) — bắt buộc trong pipeline

**Quy trình chỉnh màu chuyên nghiệp 10 bước (Phần VIII)** → bước của `lr-style-copy` / công cụ:

| # | Bước | Trong pipeline | Công cụ |
|---|---|---|---|
| 01 | Image Analysis | đọc 2 ảnh, chẩn đoán ánh sáng L01–L24, lỗi P01–P20, đo độ nghiêng | `style_compare` vòng 0, `analyze_*`, đo nghiêng (FR-15) |
| 02 | Color Intent | thẻ phong cách + biến thể gam màu + bảng tương ứng chi tiết → **điểm dừng duyệt** (kèm 2 phương án ánh sáng) | FR-11, tách chi tiết phía server |
| 03 | Base Correction | Profile, WB theo ánh sáng của chính ảnh, cân bằng/crop (crop chỉ khi duyệt) | `lr_set_settings`, CropAngle/Upright |
| 04 | Tonal Design | tương phản, curve, điểm đen/trắng; Exposure khoá | Tone Curve, Basic |
| 05 | Color Design | HSL, Calibration (Point Color chưa dùng được) | `lr_set_settings` |
| 06 | Creative Color Grading | phong cách lên **môi trường qua mask** (FR-12), không ám chủ thể | mask nền/`mask_range`/curve kênh màu trong mask (cần spike) |
| 07 | Local Adjustment | chủ thể sau cùng: da (FR-13), môi/mắt/tóc/áo, ánh sáng chủ thể ↔ nền (FR-14) | `mask_person`, `mask_set`, `add_light` |
| 08 | Finishing | ngoài phạm vi màu (sharpen, noise, grain, vignette) — chỉ báo nếu cần | – |
| 09 | Color Matching & QC | cờ da, lệch tông chủ thể (FR-16), ám vùng trung tính (FR-12), clipping | `style_compare`, `subject_qc` |
| 10 | Export & Color Management | ngoài phạm vi | – |

**Phân tích ngược 15 bước (Phần VI §20)** — chạy ở bước 01–02 trên **ảnh mẫu**, kết quả vào thẻ phong cách và bảng tương ứng:
nguồn sáng/đặc tính ánh sáng → exposure tổng thể → black/white point → tương phản → bảng màu chủ đạo → hue, saturation,
luminance từng nhóm màu → màu shadows, midtones, highlights → màu da → tách chủ thể/hậu cảnh → grain/texture/độ nét →
dựng lại tone trên ảnh gốc. Phần ánh sáng (bước 1–4) là của cảnh mẫu, không chép; phần phong cách (5–13) mới chép, qua
bảng tương ứng chi tiết và luật da.

## [NEEDS CLARIFICATION]

- [x] Ngưỡng QC phase 25a (2026-12-01): vùng trung tính mean |Δab| > 6 (tham khảo);
  da vàng h > 60°, h > h0 + 3° và (Δh > 6° hoặc Δb* > 6); da hồng h < 42° và h < h0 − 3°;
  da bệch ΔL > 4 và C < 0,9·C0; lệch tông khi Δab chủ thể · Δab cảnh < 0 và |Δcảnh| ≥ 2.
  Các ngưỡng tương đối với vòng 0; xem đầy đủ cờ tham khảo trong phase 25a và README.
- [x] Bảng tương ứng chi tiết: **server tự tách** chi tiết trên cả hai ảnh (mask AI, mask theo màu, mask bộ phận người), đo màu từng phần và ghép cặp; Codex nhìn để xác nhận/đặt tên rồi quyết định (người dùng chọn 2026-11-29).
- [x] Ví dụ FR-17: collection "Style Match – examples" trong catalog, 3–5 ảnh; tool đọc thông số Lightroom và render trước/sau.

- [x] Ngưỡng đạt: 5 cặp ≥ 4/5, 0/5 chủ thể kỳ/da ám/bệch, ≤ 10 phút không tính chờ duyệt (người dùng chốt 2026-11-29).
- [x] Ngưỡng cờ `subject_darker` / `subject_softer` chốt ở phase 25a (2026-12-01), giữ số hiện có:
  L trung vị chủ thể giảm > 3 là cờ chặn; tương phản cục bộ giảm > 15% (tỉ lệ < 0,85) là cờ tham khảo.
