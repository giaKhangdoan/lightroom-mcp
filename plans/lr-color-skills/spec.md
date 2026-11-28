# Spec: bộ skill phối màu tự động cho Codex (lr-color-skills)

**Date:** 2026-11-28
**Status:** Draft

---

## Problem Statement

Ở E2E phase 21, Codex chép phong cách nhưng chỉnh quá nhỏ (HSL ±5–12, mask ±2–18) nên ảnh "trông như chưa xử lý", hiểu sai từ ngữ góp ý ("đậm" → hạ sáng) và không dùng hết Lightroom. Lý do: kiến thức chỉ đến Codex dưới dạng một `rulebook.md` 5K ký tự đọc một lần, không có quy trình bắt buộc. Cần biến kho kiến thức (`docs/color-knowledge/`, `research_notes/`, `reports/`) thành bộ skill Codex tự kích hoạt, chạy như pipeline tự động với đúng một điểm dừng để người dùng duyệt.

---

## User Stories

- **[P1]** Là người chỉnh ảnh, tôi muốn nói "chép phong cách ảnh X sang ảnh đang chọn" và Codex tự chạy hết quy trình (đọc 2 ảnh → chẩn đoán → phân tích ngược → thẻ phong cách → chỉnh → tự QC → chỉnh lại → báo cáo), chỉ dừng một lần để tôi duyệt thẻ phong cách.
  Accepted when: trên 5 cặp ảnh của phase 22, Codex tự chọn đúng skill (không gõ `$`), dừng đúng một lần trước khi ghi, và người dùng chấm đạt ≥ 4/5 [NEEDS CLARIFICATION: ngưỡng].

- **[P1]** Là người chỉnh ảnh, tôi muốn nói "sửa ảnh này" (đục, mờ, ám màu, chủ thể tối…) và Codex tự chẩn đoán, đưa danh sách lỗi + cách sửa để tôi duyệt một lần, rồi tự sửa và tự kiểm tra.
  Accepted when: trên 3 ảnh lỗi thử (đục/haze, chủ thể tối, ám màu), Codex nêu đúng lỗi chính và sửa; chủ thể không tối hơn và không mờ hơn lúc đầu (số đo QC); người dùng chấm đạt ≥ 2/3.

- **[P1]** Là người chỉnh ảnh, tôi muốn góp ý bằng tiếng Việt thông thường ("nền nhạt quá", "đậm hơn", "ánh sáng trắng gắt", "mặt có vệt sáng") và Codex hiểu đúng, chỉnh đủ mạnh để thấy khác ngay ở lần đầu.
  Accepted when: với 5 câu góp ý mẫu, thao tác Codex chọn khớp bảng từ ngữ (ví dụ "đậm" → tăng Saturation + giảm Luminance đúng dải màu, không phải hạ Exposure/Highlights), và người dùng thấy khác biệt rõ sau một lượt.

- **[P2]** Là người chỉnh ảnh, tôi muốn Codex dùng được Point Color và Range Mask theo màu/độ sáng để xử lý từng màu, từng vùng (sàn đất, cột, vùng sáng chói).
  Accepted when: spike trên LrC 13.0.1 kết luận ghi được hay không; nếu được, có tool và skill dùng chúng trong E2E.

- **[P3]** _(ngoài phạm vi)_ đồng bộ một bộ ảnh, tạo preset/profile, export.

---

## Functional Requirements

1. **FR-01 — Bộ skill:** 3 skill Codex chuẩn `SKILL.md` (frontmatter `name`, `description`) + `references/`:
   - `lr-style-copy` (chép phong cách từ ảnh mẫu),
   - `lr-photo-fix` (sửa lỗi ảnh, không cần ảnh mẫu),
   - `lr-feedback-tweak` (chỉnh theo góp ý trên ảnh đang chỉnh).
   Nguồn nằm trong repo; có script/hướng dẫn cài vào `~/.codex/skills/`. Phần `description` có từ khoá tiếng Việt và tiếng Anh để Codex tự kích hoạt; `$tên-skill` vẫn gọi tay được.
2. **FR-02 — Pipeline `lr-style-copy`** (theo luồng 12 bước của `docs/color-knowledge/00_README.md` và 9 bước của `05_quy_trinh_chinh_mau.md`):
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
- [ ] Chép phong cách: 5 cặp phase 22 đạt ≥ 4/5; 0/5 chủ thể tối, mờ hoặc kỳ [NEEDS CLARIFICATION: người dùng chốt ngưỡng].
- [ ] Sửa lỗi ảnh: 3 ảnh lỗi thử đạt ≥ 2/3; trên cả 3 ảnh, cờ `subject_darker` và `subject_softer` đều tắt ở kết quả cuối.
- [ ] Góp ý: 5/5 câu mẫu được dịch đúng theo bảng từ ngữ (kiểm bằng fake test trên lời gọi tool hoặc đọc log E2E).
- [ ] Mỗi pipeline dừng đúng một lần trước khi ghi (`lr-style-copy`, `lr-photo-fix`) hoặc không dừng (`lr-feedback-tweak`), theo log E2E.
- [ ] Revert 100% slider + mask sau mỗi E2E; không lần nào tự `confirm=true`.

---

## Out of Scope

- Đồng bộ màu một bộ nhiều ảnh, preset/profile, export, crop/xoay, healing, Lens Blur, Generative Remove.
- Viết lại kho kiến thức `docs/color-knowledge/` (chỉ trích ý và trỏ tới).
- Đổi thuật toán ảnh đích / `style_draft` (trừ khi E2E chỉ ra là nguyên nhân chính).

---

## Assumptions

- Codex 0.171 tự kích hoạt skill trong `~/.codex/skills/` theo `description` (đúng với các skill đã cài như `vietnamese-business-comms`). Nếu không, phải gõ `$tên`.
- Point Color có trong giao diện LrC 13.0.1 (Adobe: từ 13.0). Chưa biết SDK có ghi được không.
- Kho kiến thức `docs/color-knowledge/` đủ đúng để làm nguồn; phần "thay đổi nhỏ" trong đó được skill ghi đè bằng hướng dẫn biên độ.
- Người dùng chạy E2E và chấm như phase 21/22.

---

## [NEEDS CLARIFICATION]

- [ ] Ngưỡng đạt: đề xuất 5 cặp ≥ 4/5, 0/5 chủ thể tối/mờ/kỳ, ≤ 10 phút không tính chờ duyệt — người dùng chưa xác nhận.
- [ ] Ngưỡng cờ `subject_darker` / `subject_softer` (đề xuất: L trung vị chủ thể giảm > 3; tương phản cục bộ giảm > 15%) — chốt khi lập plan, đo trên ảnh thật.
