# Phase 31a — Skill `lr-style-copy` và tài liệu chung `lr-shared/references/`

**Cần người dùng:** đọc duyệt `SKILL.md` + mẫu thẻ phong cách — không cần LR.

## Objective

Viết skill chính chạy như pipeline đúng một điểm dừng, theo quy trình 10 bước + phân tích ngược 15 bước của người dùng, dùng các tool mới (25a–30), có biên độ cụ thể, bảng thời gian, bảng ngân sách mask, và luật QC. Viết luôn tài liệu chung mà `lr-photo-fix`, `lr-feedback-tweak` (31b) dùng lại.

## Stories / FR covered

US "chép phong cách", "so từng chi tiết", "da tự nhiên" (P1); FR-01 (nội dung), FR-02, FR-05, FR-11, FR-13, FR-14, FR-15 (đề xuất), FR-17 (đọc tóm tắt ví dụ); ghi giới hạn FR-10; FR-06/07 vào bản đồ tool.

## Việc người dùng phải làm

- Đọc `skills/lr-style-copy/SKILL.md` và `skills/lr-shared/references/style-card.md`: thứ tự bước có khớp quy trình của mình (đọc phong cách → xét ảnh theo được không → áp lên môi trường → chủ thể/da sau cùng); mẫu thẻ phong cách đủ (tên, biến thể gam, màu chủ đạo, gợi ý phối gắn bảng tương ứng). Ghi góp ý; agent sửa trước phase 32.

## Tasks

1. `skills/lr-style-copy/SKILL.md` (≤ 12.000 ký tự; frontmatter `name`, `description` có từ khoá Việt + Anh: "chép phong cách, ảnh mẫu, phối màu theo mẫu, style copy, reference look, Lightroom"):
   - **Bảng thời gian** (đầu file): vòng 0 ≤ 60 s (ảnh mẫu đã cache ≤ 25 s); mỗi vòng sau ~45 s gồm suy nghĩ; **≤ 9 vòng kể cả vòng 0**; restart sau xoay ≤ 25 s; `style_draft` ~10 s; `skin_guard` ≤ 8 s; tổng ≤ 10 phút không tính chờ duyệt. Hết 8 vòng → báo cáo, không mở thêm.
   - **01:** `style_compare` vòng 0 (không chạm LR); đọc `elements/pairs/only_*`, `light`, `tilt`, `qc`. Ảnh có người: đọc `examples-summary.md` nếu có (không gọi `style_examples`).
   - **02:** phân tích ngược 15 bước trên ảnh mẫu (1–4 ánh sáng = không chép; 5–13 phong cách = chép); viết **thẻ phong cách** + **bảng tương ứng** (mỗi dòng: `key` server, mô tả, có ở mẫu?, có ở ảnh?, màu mẫu, màu hiện tại, quyết định `match/adjust/keep/skip`, lý do theo thẻ) + lỗi + kế hoạch + biên độ + đề xuất xoay/crop + panel A/B → **`## STOP — wait for approval`** (một lần duy nhất; mọi tool ghi trả `NEEDS_APPROVAL` trước đó).
   - **Duyệt:** `style_feedback(note, brightness='keep'|'match', decisions=[…])`. Gặp `NO_STYLE_SESSION` (phiên đã đóng do chờ lâu) → `style_compare(restart=true)`, dùng lại thẻ và bảng đã duyệt, không dừng lần hai.
   - **03:** xoay nếu duyệt (`CropAngle`/Upright → `style_compare(restart=true)`; khớp lại `decisions_unmatched` **im lặng** bằng `style_feedback(decisions=…)`); WB nhỏ; `style_draft`.
   - **04–06:** **mọi chỉnh toàn ảnh (WB, tone, HSL, Calibration) xong trước khi tạo bất kỳ `mask_range`** (vùng chọn range phụ thuộc màu sau chỉnh); HSL chỉ dải không có da; phong cách lên môi trường qua `mask_environment` + `mask_range(sample_xy)` cho chi tiết `match/adjust` + curve kênh trong mask (nếu có). Nhánh 4 mask (S3 NO-GO): màu chi tiết qua HSL toàn ảnh dải Green/Aqua/Blue/Purple/Magenta, `mask_range` chỉ cho chi tiết quan trọng nhất. Chọn B: đạt quan hệ sáng bằng mask (chủ thể, nền, `add_light`), không đổi Exposure toàn ảnh trừ khi người dùng yêu cầu.
   - **07:** chủ thể sau cùng: `mask_person` (da, môi, mắt, tóc, áo) hoặc `mask_range` da `within` Subject khi không nhận ra người; `skin_guard`; nếu kết quả có `coverage_drop_pct` > 10 → báo người dùng và tạo lại mask da.
   - **09 QC:** `style_compare` sau mỗi nhóm; chỉ `qc_blocking` chặn "xong" (`skin_yellow`, `skin_pink`, `skin_pale`, `subject_offtone`, `subject_darker`, `skin_qc_unavailable`); `qc_advisory` chỉ báo. `skin_qc_unavailable` → nhìn ảnh ghép, gọi `style_compare(skin_check='<mô tả da>')`. **Tối đa 3 vòng sửa QC tổng cộng**, sau đó `style_restore_round(best_round)` và báo cờ còn lại.
   - Mỗi bước ghi 1–2 câu "thấy gì trên ảnh ghép" trước khi gọi tool ghi.
   - **Báo cáo:** đã làm gì, bảng tương ứng cuối, quyết định điểm nhấn, số vòng, thời gian, cờ còn lại; `revert_last(confirm=true)` chỉ khi người dùng đồng ý.
2. `skills/lr-style-copy/agents/openai.yaml`: `policy.allow_implicit_invocation: true`.
3. `skills/lr-shared/references/` (mỗi file ≤ 25.000 ký tự):
   - `recipes.md` — sổ công thức: vấn đề → công cụ → biên độ khởi điểm → cách kiểm (cờ nào); bỏ thiên hướng "chỉnh nhỏ" (từ `rulebook.md` + chương 05, 06, 08, 09).
   - `vn-phrases.md` — bảng từ ngữ → thao tác (key + biên độ + key **cấm**), gồm 5 câu mẫu (dùng chung với 31b).
   - `qc-checklist.md` — cờ chặn vs tham khảo, ý nghĩa, cách sửa từng cờ, luật ≤ 3 vòng sửa.
   - `tool-map.md` — bản đồ tool + luật (`STEP_LIMIT` + biên vòng đầu FR-06, Calibration FR-07, `ROUND_LIMIT`, `MASK_LIMIT`, `NEEDS_APPROVAL`, `BRIGHTNESS_LOCKED`, `skin_risky_keys`, ghim ảnh, `revert_last`), giới hạn Point Color (FR-10), và **bảng ngân sách mask**:

     | `MASK_LIMIT` | Môi trường | Da | Bộ phận khác | Chi tiết (`mask_range`) | Ánh sáng (`add_light`) |
     |---|---|---|---|---|---|
     | 4 (S3 NO-GO) | 1 | 1 | 0–1 (môi) | 1 (quan trọng nhất; còn lại qua HSL dải không có da) | 0 |
     | 8 (dự kiến) | 1 | 1 | 2 (môi, tóc/áo) | 3 | 1 |

     (Mask Subject không thông số của vòng 0 không tính; số cuối chỉnh theo D8.)
   - `style-card.md` — mẫu thẻ phong cách + bảng tương ứng + ví dụ ngắn từ p1 (14.jpg).
   - `reverse-15.md` — 15 bước phân tích ngược (Phần VI §20) và 10 bước (Phần VIII) gắn tool.
   - `knowledge-index.md` — chủ đề → file + heading trong `docs/color-knowledge/` (`rg -n "^#+ "`), dặn chỉ đọc đoạn cần.
4. Test `server/tests/test_skills.py` (mới, không cần LR; 31b mở rộng):
   - `SKILL.md`: frontmatter `name` = tên thư mục, `description` ≥ 3 từ khoá Việt + ≥ 3 Anh, ≤ 12.000 ký tự; mỗi file `references/` ≤ 25.000 ký tự.
   - Đường dẫn tương đối trỏ tới file có thật; tên tool nhắc tới có trong danh sách tool của server.
   - Đúng **một** `## STOP — wait for approval`; có chuỗi `NO_STYLE_SESSION` → `restart=true`; có "≤ 9 rounds"/bảng thời gian; có luật "global edits before any mask_range"; có "3 QC-fix rounds"; tên 6 cờ chặn khớp hằng số server (import từ `server.py`/`style.py`).
   - `tool-map.md` có bảng ngân sách với `MASK_LIMIT` hiện hành của server.
   - Tổng ký tự một lượt đọc điển hình (`SKILL.md` + `style-card.md` + `qc-checklist.md` + `tool-map.md`) ≤ 45.000 ký tự — test in số.

## Files / modules

- `skills/lr-style-copy/{SKILL.md, agents/openai.yaml}` (mới)
- `skills/lr-shared/references/*.md` (mới)
- `server/tests/test_skills.py` (mới)

## Dependencies

Khung + `recipes.md` + `vn-phrases.md` bắt đầu ngay. Bản đồ tool và các bước cần 25a, 26, 26b, 27, 29a, 29b; 28 (xoay) và 30 (tóm tắt ví dụ) tuỳ chọn — chưa có thì skill ghi nhánh dự phòng (người dùng tự xoay; bỏ qua ví dụ).

## Acceptance criteria

- [ ] `pytest server/tests/test_skills.py -q` xanh (kích thước, frontmatter, đường dẫn, tên tool, một STOP, luật thời gian/thứ tự/QC, bảng ngân sách khớp `MASK_LIMIT`, tổng ≤ 45.000 ký tự).
- [ ] Người dùng duyệt thứ tự bước và mẫu thẻ phong cách (ghi "đã duyệt" + ngày vào `plan.md`).

## Risks / open questions

- Skill dài vượt ngân sách ngữ cảnh → references đọc theo mục; chỉ mục kiến thức thay vì nạp chương.
- Codex vẫn "chỉnh theo quy trình" thay vì nhìn → bắt buộc câu "thấy gì" trước mỗi lần ghi; cổng duyệt phía server giữ điểm dừng dù Codex bỏ qua skill.
