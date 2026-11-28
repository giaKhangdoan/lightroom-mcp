# Phase 19 — Bản nháp đầu bằng gains (P1, CHỜ NGƯỜI DÙNG XÁC NHẬN)

**Cần người dùng:** CÓ (xác nhận đưa lên P1 trước khi cook; smoke `-m lr`).

> **Trạng thái ưu tiên:** supervisor đề xuất đưa phần rẻ của P2 "bản nháp đầu" lên P1. **Hỏi người dùng trước khi cook plan** (cùng lượt với mục "Cần người dùng duyệt" trong `plan.md`) và ghi câu trả lời vào `plan.md` Quyết định 4. Hiện vẫn **chờ người dùng**. Nếu người dùng không duyệt, phase này là P2 và **bỏ qua**; phase 20 không phụ thuộc phase này.

## Objective

Gánh cho Codex phần dễ dao động nhất — WB và Color Grading toàn ảnh — bằng một lần giải bình phương tối thiểu có biên trên hệ số đã đo (`calibration/gains-pv6.json`), đích là ảnh đích đã đóng băng; một render kiểm; tệ hơn thì trả lại như trước bản nháp. Không có DFO-LS, không vòng lặp render.

## Stories covered

US1 (bớt vòng, ≤ 10 phút).

## Scenarios covered

S6 (bớt dao động ở WB/grading toàn ảnh).

## Việc người dùng phải làm

- Trả lời P1 hay P2 **trước khi cook** (một câu trả lời, ghi vào `plan.md` Quyết định 4).
- Catalog thử, chọn đúng một ảnh; chạy `pytest server/tests/test_draft.py -m lr -q`.
- Tuỳ chọn: chạy `python eval/run_eval.py draft` (task 4) trên 5 cặp `eval/pairs.json` (~10 phút máy, cần LR).

## Tasks

1. `server/src/lr_style_mcp/match.py`: tách phần khởi tạo bằng gains đã có (`lsq_linear`, `grade_limit`, toạ độ WB/mired cho RAW) thành hàm dùng lại được nếu nó đang nằm trong `match()`; **không viết bộ giải thứ hai**. Hàm nhận: Δa*b* mong muốn theo 6 bin L (`L_BINS` 15…90), gains, keys, trạng thái người dùng, biên bản nháp → trả settings.
2. `server/src/lr_style_mcp/server.py` tool `style_draft()`:
   - Cần phiên phong cách ở vòng 0 hoặc 1 (chưa có bản nháp trước đó trong giai đoạn này) → không thì `NO_STYLE_SESSION` / `DRAFT_ALREADY_DONE`.
   - Δ mỗi bin L = trung bình có trọng số (bin L mềm σ=8 theo L render hiện tại × vùng: background/sky 1,0, subject 0,3, pixel da 0) của (a*b* ảnh đích − a*b* render hiện tại).
   - Biên bản nháp (so với giá trị hiện tại): Temp ±15 (incremental; RAW theo mired tương đương qua đường đã có), Tint ±12, saturation grading ≤ 25, Balance ±30; bỏ thay đổi < 2 đơn vị; không đụng `Exposure2012` (brightness keep). Thiếu gains → `NOT_CALIBRATED` (đã có).
   - Đi qua `selected()` + ghim ảnh (`check_style_pin`, phase 18) như mọi tool ghi.
   - Ghi qua `journaled_set` của phiên (vào `written_keys`, đếm vào trần 25 slider); render kiểm; `zone_distance` và `chroma_de` tới ảnh đích sau < trước → giữ; không → ghi lại giá trị trước bản nháp, trả `draft_rejected`.
   - Kết quả: slider đã đổi + giá trị, `zone_distance` trước/sau, `chroma_de` trước/sau, `kept`. Tính là một vòng (ghi vào `style.rounds`).
3. `server/tests/test_draft.py` (fake + `gains-toy.json` qua `LRSM_GAINS`):
   - Render giả có ám lạnh cố định so với ảnh đích → bản nháp làm giảm `zone_distance` ≥ 30% và mọi slider trong biên.
   - Fake làm render xấu đi sau bản nháp → settings trở về giá trị trước bản nháp, `kept=false`.
   - `Exposure2012` không bao giờ có trong lệnh ghi; số slider tool đổi ≤ 25.
   - Không có phiên phong cách → `NO_STYLE_SESSION`; gọi hai lần → `DRAFT_ALREADY_DONE`.
   - `revert_last` sau bản nháp khôi phục 100% (fake).
   - `-m lr`: trên `14.jpg` + một ảnh người dùng: ≤ 10 s, `zone_distance` giảm hoặc `kept=false` rõ ràng; `revert_last` 100%.
4. `eval/run_eval.py` subcommand `draft`: với mỗi cặp trong `eval/pairs.json`: vòng 0 `style_compare` → `style_draft` → ghi `zone_distance` trước/sau vào `eval/results.md` mục "draft"; `revert_last(confirm=true)` cuối mỗi cặp (đây là script của người dùng trên catalog thử, người dùng chạy = người dùng đồng ý). Trả lời câu hỏi mở của research: bản nháp có đi đúng hướng trên ảnh thật không.

## Files / modules

- `server/src/lr_style_mcp/{match.py, server.py}`
- `server/tests/test_draft.py`
- `eval/run_eval.py`, `eval/results.md`
- `README.md` (mã `NO_STYLE_SESSION`, `DRAFT_ALREADY_DONE`)

## Dependencies

Phase 18 (phiên phong cách, ảnh đích đóng băng, `zone_distance`).

## Acceptance criteria

- [ ] Người dùng đã trả lời: P1 (làm) hoặc P2 (bỏ qua) — ghi vào `plan.md` mục Quyết định 4.
- [ ] `pytest server/tests/test_draft.py -q` xanh; `pytest server/tests/test_match.py -q` vẫn xanh sau khi tách hàm.
- [ ] `pytest server/tests/test_draft.py -m lr -q` xanh.
- [ ] `eval/results.md` mục "draft" có số trước/sau cho các cặp đã chạy (tuỳ chọn nhưng nên có trước phase 22).

## Risks / open questions

- Gains đo trên ô trung tính; pixel đậm màu phản ứng khác → bản nháp lệch. Đã giảm bằng biên nhỏ + render kiểm + bỏ khi tệ hơn.
- Hue grading phi tuyến; dùng đúng cách `match.py` đang xử lý hue/sat, không tự nghĩ cách mới.
- 2026-11-28: gains RAW `Temperature`/`Tint` đánh dấu `in_session` (chart không RAW), nên với ảnh RAW bản nháp chỉ chỉnh Color Grading và báo `skipped`; WB RAW để Codex tự chỉnh ở các vòng sau. Ảnh thử hiện là JPEG.
