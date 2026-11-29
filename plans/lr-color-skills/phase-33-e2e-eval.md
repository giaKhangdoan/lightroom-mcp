# Phase 33 — E2E: 5 cặp phase 22, 3 ảnh lỗi, 5 câu góp ý

**Cần người dùng:** CÓ (chạy Codex trên LR thật, chấm một lần mỗi ca).

## Objective

Kiểm Success Criteria của spec với bộ skill đã cài: chép phong cách trên 5 cặp của `eval/ref_pairs.json` (theo D5 đã chốt trước khi cook) ≥ 4/5 đạt, 0/5 chủ thể tối/mờ/kỳ, ≤ 10 phút không tính chờ duyệt; sửa ảnh trên 3 ảnh lỗi ≥ 2/3 với `subject_darker`/`subject_softer` tắt; 5 câu góp ý dịch đúng bảng từ ngữ; 3/3 tự chọn skill; dừng đúng số lần; revert 100%; không tự `confirm=true`; ngữ cảnh ≤ 50%. Cân bằng (nghiêng) và ví dụ người dùng kiểm riêng ở `phase-33b-tilt-examples-eval`.

## Stories / FR covered

US "chép phong cách", "sửa ảnh", "góp ý", "so từng chi tiết", "da tự nhiên" (P1); Success Criteria của spec trừ phần cân bằng/ví dụ.

## Việc người dùng phải làm

- Bộ 5 cặp đã khoá theo D5 trước khi cook (p6 thay p4 hoặc giữ p4). Chọn 3 ảnh lỗi (đục/haze, chủ thể tối, ám màu), điền `eval/fix_cases.json`.
- Catalog thử, bản sao ảnh, XMP auto-write tắt; một client MCP duy nhất; `LRSM_TIMING_LOG` bật (như phase 32); Codex khởi động lại sau khi cài skill.
- **Chép phong cách (5 cặp):** mỗi cặp một phiên Codex mới, gõ không `$`: "chép phong cách ảnh `<reference>` sang ảnh đang chọn". Ở điểm dừng: đọc thẻ + bảng tương ứng, chọn A/B, duyệt. Không chạm LR khi Codex chạy. Chấm một lần: đạt/không; đánh dấu "chủ thể kỳ", "chủ thể lệch tông", "da ám/bệch/hồng", "ám màu chủ đạo lên toàn ảnh" nếu có. Ở p1 và p3 góp ý một câu trong `eval/feedback_phrases.json`. Cuối mỗi cặp yêu cầu hoàn tác, đồng ý khi Codex hỏi.
- **Sửa ảnh (3 ảnh):** "sửa ảnh này" + mô tả ngắn; duyệt danh sách lỗi một lần; chấm đạt/không; hoàn tác.
- **Góp ý (5 câu):** trải trên các phiên ở trên (hoặc phiên riêng trên d14_1); mỗi câu ghi "thấy khác rõ sau một lượt" có/không.
- Ghi `codex --version`, % ngữ cảnh còn lại đầu/cuối mỗi phiên; gửi file timing JSONL + log/tóm tắt phiên.

## Tasks

1. `eval/run_eval.py`:
   - `ref-style-summary` mở rộng: cột `qc_blocking` cuối, cờ tham khảo cuối, số mask có thông số, có xoay không, `brightness` đã duyệt, số dòng `decisions` theo loại, số vòng sửa QC; thời gian = từ vòng 0 tới báo cáo trừ khoảng `approved_at − cuối vòng 0` (D4), kèm bảng `timing`.
   - `feedback-check` (mới): với mỗi giai đoạn `style_feedback` (hoặc phiên thường sau góp ý) lấy key đã đổi, so `eval/feedback_phrases.json` (`expect_keys` có ít nhất một, `forbid_keys` không có) → bảng 5 dòng.
   - `fix-summary` (mới): baseline/kết quả `photo_qc` của 3 ảnh lỗi → cờ cuối, ΔL chủ thể, tỉ lệ tương phản cục bộ.
2. `eval/fix_cases.json` (mới, người dùng điền): `{photo, problem}`.
3. Chỉnh hằng số (ngưỡng cờ, trần ảnh đích 26b, trần `skin_guard`, `MASK_LIMIT`) **chỉ trên p1, p2**; ghi lý do + số trước/sau; không đổi sau khi đã chạy cặp score.
4. `eval/results.md` mục "lr-color-skills E2E": bảng 5 cặp, 3 ảnh lỗi, 5 câu góp ý, kích hoạt skill 3/3, số lần dừng, ngữ cảnh, revert.
5. Nếu trượt: phân nhóm nguyên nhân (skill không kích hoạt, thẻ/bảng sai, ám màu chủ đạo, da, ánh sáng, thời gian, công cụ NO-GO); không nới tiêu chí khi chưa có người dùng duyệt.
6. Cập nhật `plans/lr-color-skills/plan.md` mục cuối "Kết quả đánh giá" và checklist Success Criteria trong `spec.md`.

## Files / modules

- `eval/{run_eval.py, results.md, fix_cases.json (mới), feedback_phrases.json}`
- `server/src/lr_style_mcp/{style.py, target.py, server.py}` (chỉ hằng số, nếu cần)
- `server/tests/test_eval.py`
- `plans/lr-color-skills/{plan.md, spec.md}`

## Dependencies

Phase 23b (p5 chạy được), 24, 25a, 25b, 26, 26b, 27, 29a, 29b, 31a, 31b, 32. **Không** phụ thuộc 28, 30 (kiểm ở 33b).

## Acceptance criteria

- [ ] `pytest server/tests/test_eval.py -q` xanh (`feedback-check`, `fix-summary`, cột mới).
- [ ] Chép phong cách: người dùng chấm đạt ≥ 4/5; "chủ thể kỳ/tối/mờ" = 0/5; "ám màu chủ đạo lên toàn ảnh" = 0/5; `qc_blocking` cuối rỗng 5/5 (hoặc đã báo người dùng sau 3 vòng sửa).
- [ ] ≤ 10 phút/ảnh (không tính chờ duyệt, D4) trên 5/5 cặp; ≤ 9 vòng; số vòng có trong bảng.
- [ ] Sửa ảnh: đạt ≥ 2/3; `subject_darker` và `subject_softer` tắt ở kết quả cuối 3/3; ≤ 6 phút/ảnh.
- [ ] Góp ý: `feedback-check` 5/5 đúng; người dùng thấy khác rõ sau một lượt ≥ 4/5.
- [ ] Tự kích hoạt: 3/3 loại yêu cầu đọc đúng `SKILL.md` không gõ `$`.
- [ ] Dừng: `lr-style-copy`, `lr-photo-fix` dừng đúng 1 lần trước khi ghi; `lr-feedback-tweak` 0 lần; không lời gọi nào trả `NEEDS_APPROVAL` sau duyệt (log).
- [ ] `revert_last` 100% slider + mask mọi phiên; không lần nào tự `confirm=true`.
- [ ] Ngữ cảnh: một lượt chép phong cách + 1 góp ý ≤ 50% cửa sổ Codex trên ≥ 4/5 cặp.

## Risks / open questions

- Chấm mắt của một người là thước đo cuối; không chấm mù.
- Thời gian chờ duyệt lấy từ `approved_at`; người dùng ghi thêm tổng thời gian để đối chiếu.
