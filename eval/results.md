# E2E

Người dùng chạy trên catalog thử với bản sao ảnh, ghi kết quả để supervisor điền vào đây.

## Codex – 2026-11-27 (PASS)

- Ngày / Lightroom Classic: 2026-11-27, LrC 13.0.1, plugin 0.5.0.
- `codex --version`: codex-cli 0.171.0 (app Codex, model gpt-6-luna).
- Ảnh được chọn / ảnh mẫu: `04_crop.jpg` / `E:\lr-test\anh\03_trong_nha - Copy.jpg`.
- Config README, `lr_status` và thời gian cài đặt: config README dán nguyên, chỉ một server Lightroom.
  Lần đầu Codex không thấy tool vì venv chưa chạy `pip install -e server` (bước 5 README) và còn server
  Lightroom khác (`tonerelay-lightroom`) trong config; sửa hai việc này thì chạy được. Chưa đo cài mới ≤ 15 phút.
- `compare` trước: Codex mô tả đúng ảnh: ảnh hiện tại tối hơn ở vùng trung gian, nền tối hơn; ảnh mẫu
  khung toàn thân, ảnh đang mở khung cận mặt.
- `match_style`: Codex chọn `brightness: match`; 6,7 s, 4 lần đánh giá, Exposure +0.65, dừng
  `no_comparable_bins` (stages wb, brightness), Codex báo lại cảnh báo. Không timeout.
- `compare` sau match: mũ và mặt sáng hơn; nền vẫn tối, khác biệt khung hình còn.
- `mask_create(sky)` và `mask_set`: sky → `NO_DETECTION` (cảnh không có trời), Codex chuyển sang `subject`
  (`8E38E403-EA35-479A-A09D-9817CF48736B`), `mask_set` Exposure −0.2.
- `compare` sau mask: Codex thấy chủ thể giảm sáng nhẹ, nền gần như không đổi.
- `revert_last`: Codex dừng và hỏi; chỉ hoàn tác sau khi người dùng đồng ý. Kết quả `restored` 100%,
  `masks_restored` 100%. Không tự gọi `confirm=true`.
- Lỗi / ghi chú: với `brightness: match`, `no_comparable_bins` xuất hiện ngay sau bước sáng nên không khớp
  WB/grading (cùng cặp ảnh với `keep` khớp được 19 slider) → phase 10.

# Phase 10

Chưa chạy đánh giá trên 10 cặp ảnh thật. Client được đánh giá là Codex; không dùng Gemini theo quyết định D4.
Nếu dùng catalog thật: ghi đường dẫn bản sao lưu và xác nhận đã tắt XMP auto-write trước khi ghi vào catalog.

Điền `eval/pairs.json`, chạy `check`, rồi chốt file trước khi tinh chỉnh trên 5 cặp `tune`.
Trước khi chỉnh cặp `tuyet_rung`, chạy `python eval/run_eval.py capture <id> before`.
Đo `neutral_roi` phía ảnh trên ảnh Lightroom đã render và crop, ví dụ ảnh từ lệnh `capture <id> before`,
không đo trên file gốc. Đóng MCP client (Codex) trước khi chạy `capture`: plugin chỉ phục vụ một client
mỗi lần, nếu không sẽ gặp `LR_BUSY`.

### Thay đổi matcher trước khi chốt pairs.json

- R1/R2: vẫn áp dụng các khóa CRS khi mất bin, đồng thời giữ kết quả WB và độ sáng đã hoàn thành.
- Khi WB đã đạt ngưỡng nhưng có CRS, matcher vẫn áp dụng các khóa CRS được chọn trước khi dừng.
Sau `blind`, điền `eval/scores.json`: `pass` là boolean cho từng ảnh mù; `us3` và `revert` là
boolean cho từng cặp, `descriptions` là mô tả nguyên văn của AI. Chỉ đánh dấu hoàn tác đúng khi
đã kiểm tra toàn bộ trường và mask. Ghi kết quả cặp #12, nguyên nhân và đề xuất cho tiêu chí trượt
sau khi chạy đánh giá. Mẫu 5 cặp chấm điểm nhỏ; một cặp làm thay đổi tỷ lệ 20%.

### ref-style token

- Token usage vòng 0: chờ người dùng đo trong Codex.
- Token usage vòng 1 (văn bản và ảnh): chờ người dùng đo trong Codex.
- Thời gian một vòng đầy đủ (từ `style_compare` vòng 1 tới vòng 2, gồm suy nghĩ và chỉnh): chờ đo.
