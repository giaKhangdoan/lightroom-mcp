# Phase 31b — Skill `lr-photo-fix` và `lr-feedback-tweak`

**Cần người dùng:** đọc duyệt `vn-phrases.md` (từ ngữ mình hay dùng) — không cần LR.

## Objective

Hai skill còn lại dùng tài liệu chung của 31a: `lr-photo-fix` (chẩn đoán → một điểm dừng → sửa → `photo_qc`), `lr-feedback-tweak` (dịch góp ý tiếng Việt → thao tác đủ mạnh, không dừng).

## Stories / FR covered

US "sửa ảnh", US "góp ý" (P1); FR-01 (nội dung), FR-03, FR-04.

## Việc người dùng phải làm

- Đọc `skills/lr-shared/references/vn-phrases.md`: sửa/thêm từ ngữ mình hay dùng; xác nhận 5 câu mẫu trong `eval/feedback_phrases.json` đúng ý.

## Tasks

1. `skills/lr-photo-fix/SKILL.md` (≤ 12.000 ký tự; `description` có "sửa ảnh, ảnh đục, ám màu, chủ thể tối, fix photo, haze, color cast"):
   - Bảng thời gian: ≤ 6 phút; `photo_qc` ≤ 5 s; ≤ 6 vòng.
   - `photo_qc(tilt=true)` (baseline) → chẩn đoán theo bảng triệu chứng → nguyên nhân → cách sửa (`../lr-shared/references/recipes.md`, chỉ mục chương 08, 09) → danh sách lỗi + cách sửa → **`## STOP — wait for approval`** (một lần) → sửa (chỉnh toàn ảnh trước, `mask_range` sau) → `photo_qc` sau mỗi nhóm.
   - Luật cứng: `subject_darker` (chặn) và `subject_softer` phải tắt ở cuối; được dùng Exposure khi sửa phơi sáng; tối đa 3 vòng sửa QC.
   - (Không có phiên style nên server không có cổng duyệt; điểm dừng do skill giữ — ghi rõ rủi ro trong skill: không gọi tool ghi trước khi người dùng duyệt.)
2. `skills/lr-feedback-tweak/SKILL.md` (≤ 12.000 ký tự; `description` có "góp ý, nhạt quá, đậm hơn, gắt, feedback, tweak, adjust"):
   - Dịch góp ý qua `vn-phrases.md` → thao tác + biên độ (đủ thấy ngay ở lượt đầu); **không dừng**; trong phiên style gọi `style_feedback(note)` trước; ngoài phiên dùng `photo_qc` làm QC.
   - Tự QC (`style_compare` hoặc `photo_qc`), báo cáo key đã đổi + vì sao.
3. `agents/openai.yaml` cho hai skill: `policy.allow_implicit_invocation: true`.
4. `eval/feedback_phrases.json` (mới): 5 câu ("nền nhạt quá", "đậm hơn", "ánh sáng trắng gắt", "mặt có vệt sáng", "da hơi vàng") với `expect_keys`, `forbid_keys` (vd. "đậm hơn": expect `SaturationAdjustment*`/`LuminanceAdjustment*`, forbid `Exposure2012`, `Highlights2012`).
5. Mở rộng `server/tests/test_skills.py`:
   - Hai `SKILL.md`: frontmatter, kích thước, đường dẫn, tên tool (như 31a).
   - `lr-photo-fix` có đúng một `## STOP — wait for approval`; `lr-feedback-tweak` không có.
   - Mỗi câu trong `feedback_phrases.json` có dòng trong `vn-phrases.md` mà key nêu ra khớp `expect_keys` và không chứa `forbid_keys` (5/5).

## Files / modules

- `skills/lr-photo-fix/{SKILL.md, agents/openai.yaml}`, `skills/lr-feedback-tweak/{SKILL.md, agents/openai.yaml}` (mới)
- `eval/feedback_phrases.json` (mới), `server/tests/test_skills.py`

## Dependencies

Phase 25b (`photo_qc`), 31a (tài liệu chung).

## Acceptance criteria

- [ ] `pytest server/tests/test_skills.py -q` xanh (gồm 5/5 câu mẫu khớp bảng, số STOP đúng mỗi skill).
- [ ] Người dùng xác nhận `vn-phrases.md` và 5 câu mẫu.

## Risks / open questions

- `lr-photo-fix` không có cổng duyệt phía server → nếu E2E thấy ghi trước duyệt, cân nhắc mở rộng cổng cho phiên thường có baseline `photo_qc` (ghi vào "Kết quả đánh giá", không làm trước).
