# Phase 10 — Đánh giá trên bộ 10 cặp

**Cần người dùng:** CÓ (xem "Việc người dùng phải làm").

## Objective

Chấm các tiêu chí thành công của spec trên ảnh thật, tách bạch tinh chỉnh và chấm điểm, chấm mù bằng mắt, và so với mốc "AI nhìn ảnh rồi đoán slider".

## Stories covered

Tất cả P1 (US1–US7), ở mức đo kết quả; US3 chấm riêng bằng mô tả của AI.

## Scenarios covered

#12 (cặp tường be ghi nhận, không tính điểm), #15 (slider gọn trên ảnh thật).

## Việc người dùng phải làm

- Cung cấp 10 cặp ảnh (mẫu, ảnh của tôi) và đánh dấu `neutral_roi` cho cặp "nắng vàng".
- Nếu dùng catalog thật: **sao lưu catalog, ghi đường dẫn bản sao lưu vào `eval/results.md`**, tắt "Automatically write changes into XMP", rồi mới thêm path catalog thật vào `allowed_catalogs.json`. Thoát/mở lại LR sau khi sửa allowlist.
- Một client MCP một lúc; chọn đúng một ảnh; đóng hộp thoại; không chạm LR khi `match_style` chạy.
- Chấm mù các JPEG đã xáo trộn (không biết ảnh nào của cách nào); chấm mô tả của AI.

## Tasks

1. **Chốt bộ test trước khi tinh chỉnh:** `eval/pairs.json` liệt kê 10 cặp, mỗi cặp có `split: tune|score`, ảnh của tôi ở trạng thái đầu phiên của người dùng. Bắt buộc có "nắng vàng / trắng ngà" và "tuyết / rừng tối", **cả hai nằm trong `score`**. Cặp "nắng vàng" có `neutral_roi` (hình chữ nhật chuẩn hoá `[x0, y0, x1, y1]`) trên **cả** ảnh mẫu và ảnh của tôi, bao một vùng sáng thật sự trung tính. Thêm (ngoài 10 cặp) một cặp có vật thể màu nhạt thật (#12), đánh dấu `excluded_from_score`. Commit file này trước bước 2 (bằng chứng không dùng cặp chấm để tinh chỉnh).
2. **Tinh chỉnh trên 5 cặp `tune`:** trọng số thành phần, λ phạt, ngưỡng dừng. Chỉ sửa dict hằng trong `fingerprint.py`/`match.py`. Ghi giá trị trước/sau vào `eval/results.md`. Không mở các cặp `score` trong bước này.
3. **Mốc cách cũ** trên 5 cặp `score`: trên cùng client, gửi ảnh mẫu + ảnh của tôi, bảo AI đoán slider và chỉ dùng `lr_set_settings` (không `match_style`). `python eval/run_eval.py capture <pair> old` xuất JPEG 1024 kết quả vào `eval/out/`. `revert_last` sau mỗi cặp. Ghi tỉ lệ đạt sau bước chấm mù.
4. **Cách mới** trên 5 cặp `score`, chạy quy trình `style_match_workflow`:
   - Ghi nguyên văn **mô tả của AI sau `compare` đầu tiên** vào `results.md`; người dùng chấm đúng/sai "AI mô tả đúng khác biệt chính"; US3 đạt nếu ≥ 4/5.
   - `python eval/run_eval.py capture <pair> new` xuất JPEG kết quả.
   - Ghi từ báo cáo `match_style`: thời gian, khoảng cách trước/sau, % giảm, số slider tool đổi so với trạng thái đầu phiên, slider chạm biên.
   - Rồi `revert_last` và so từng trường (5/5).
5. `eval/run_eval.py`:
   - `capture <pair> <method>`: gọi `render_preview(1024)` qua `bridge.py`, lưu JPEG.
   - `blind`: chép các JPEG cũ/mới của cặp `score` sang `eval/blind/` với tên ngẫu nhiên, thứ tự xáo trộn, kèm ảnh mẫu; khoá giải mã ghi vào `eval/blind-key.json` (người dùng không mở trước khi chấm xong).
   - `summary`: đọc `pairs.json`, báo cáo JSON, điểm chấm mù, và tính: b\* trung bình **trong `neutral_roi`** của kết quả so với mẫu (cặp nắng vàng, không dùng bộ ước lượng của tool); median L trước/sau (cặp tuyết/rừng); bảng tiêu chí.
6. `eval/results.md`: đường dẫn bản sao lưu catalog (nếu dùng catalog thật), bảng từng cặp, mô tả AI, điểm chấm mù, bảng tiêu chí đạt/không đạt. Tiêu chí trượt → ghi nguyên nhân nghi ngờ và đề xuất (không sửa code trong phase này).

## Files / modules

- `eval/{pairs.json, run_eval.py, results.md, blind-key.json}`, `eval/out/`, `eval/blind/` (gitignored)
- `server/src/lr_style_mcp/{fingerprint.py, match.py}` (chỉ dict hằng trọng số/ngưỡng, ở bước 2)

## Dependencies

Phase 09.

## Acceptance criteria (= Success Criteria của spec, đo trên 5 cặp `score`)

- [ ] `pairs.json` được commit trước mọi commit tinh chỉnh trọng số (kiểm bằng `git log --follow eval/pairs.json` so với `git log -- server/src/lr_style_mcp/fingerprint.py server/src/lr_style_mcp/match.py`).
- [ ] Nếu dùng catalog thật: đường dẫn bản sao lưu có trong `results.md` trước lần ghi đầu tiên vào catalog đó; XMP auto-write ghi là tắt.
- [ ] Mốc cách cũ: tỉ lệ đạt (chấm mù) được ghi lại trong `results.md`.
- [ ] US3: mô tả của AI sau `compare` đầu tiên được người dùng chấm đúng ≥ 4/5 cặp.
- [ ] Độ giống theo mắt (chấm mù): ≥ 4/5 cặp cách mới đạt "đúng phong cách, không ám màu", **và** cao hơn mốc cách cũ.
- [ ] Không ám màu: cặp nắng vàng → b\* trong `neutral_roi` của kết quả lệch ≤ ±3 so với `neutral_roi` của mẫu.
- [ ] Không copy độ sáng cảnh: cặp tuyết/rừng, `brightness="keep"` → median L đổi ≤ 5.
- [ ] Slider gọn: ≤ 25 slider bị tool thay đổi so với trạng thái đầu phiên, 0 slider chạm biên, trên 5/5 cặp.
- [ ] Hội tụ: khoảng cách giảm ≥ 60%, trung bình 5 cặp.
- [ ] Tốc độ: `match_style` ≤ 45 s trên 5/5 cặp (hoặc ngân sách đã được người dùng duyệt lại ở phase 07).
- [ ] Hoàn tác: `revert_last` khôi phục 100% (toàn ảnh và mask, hoặc mức D3 đã duyệt) trên 5/5 lần.
- [ ] Client: end-to-end gồm AI xem ảnh và tạo mask chạy trên Codex CLI và Gemini CLI (mục E2E của `results.md`, chạy lại nếu code đổi ở bước 2).
- [ ] Cặp tường be (#12): kết quả ghi trong `results.md`, không tính vào tỉ lệ đạt.

## Risks / open questions

- 5 cặp là mẫu nhỏ; một cặp trượt đổi kết quả 20%. Ghi rõ trong `results.md`, không thêm cặp sau khi đã xem kết quả.
- Chấm mù chỉ mù với cách làm, không mù với ảnh mẫu (người dùng cần thấy mẫu để chấm).
