# Phase 06 — Calibration slider trên Lightroom thật

**Cần người dùng:** CÓ (xem "Việc người dùng phải làm").

## Objective

Đo một lần cho Process Version hiện tại: mỗi slider trong phạm vi A (Temp/Tint, Color Grading 3 vùng + Balance + Blending) đổi 1 đơn vị thì dấu vân tay đổi bao nhiêu, và tâm thật của 8 dải HSL. Lưu `calibration/gains-pv6.json` để `match.py` Bước 1 dùng (ghi đè spec #5). Đồng thời đo nhiễu render bằng dấu vân tay thật và chạy lại T5 ở mức nhiễu đó.

## Stories covered

US1, US2.

## Scenarios covered

#14 (tâm dải đúng → loại dải đúng), #15 (hệ số đúng → khởi tạo không cực đoan).

## Việc người dùng phải làm

- GPU acceleration bật; catalog thử đang mở; XMP auto-write tắt.
- Import `calibration/chart.tif` vào catalog thử, chọn **đúng một ảnh** (chart), đóng mọi hộp thoại, rồi **không chạm LR** trong lúc script chạy (~2–5 phút).
- Khi script yêu cầu: chọn lần lượt 1 RAW và 1 JPEG thật (bản sao) để đo chuyển giao.

## Tasks

1. `calibration/make_chart.py` (đã có từ phase 03) xuất `calibration/chart.tif` 16-bit sRGB: dải xám 11 bậc + vòng hue 24 bước ở 3 mức L × 2 mức C.
2. Backend `lr` cho `calibrate.py`: `evaluate` = `set_settings` → `render_preview(512)` → fingerprint qua `bridge.py`. Chạy `python -m lr_style_mcp.calibrate --backend lr --out calibration/gains-pv6.json`. Trước khi chạy: snapshot chart; xong: khôi phục snapshot.
3. Đo chuyển giao: trên 1 RAW và 1 JPEG thật, đo lại 6 slider mẫu (`SaturationAdjustmentOrange`, `HueAdjustmentBlue`, `SplitToningShadowHue`+`Saturation`, `ColorGradeMidtoneSat`, điểm đen curve, `Vibrance`), so với hệ số chart.
4. **Nhiễu:** render trực tiếp cùng một bộ thông số hai lần, 10 cặp, trên chart và trên RAW thật → Δ dấu vân tay từng thành phần → `noise` trong JSON. Chạy lại T5 của phase 03 với nhiễu Gaussian ở mức đo được (`LRSM_NOISE` đọc từ JSON).
5. `match.py` đọc `gains-pv6.json` mặc định; thiếu file → lỗi `NOT_CALIBRATED` kèm lệnh chạy calibration (không lặng lẽ dùng hệ số toy).

## Nhánh theo kết quả đo chuyển giao

- Lệch tương đối ≤ 30% (hoặc lệch tuyệt đối dưới sàn, xem tiêu chí) trên cả hai ảnh → dùng hệ số chart cho mọi ảnh.
- Lệch > 30% ở một slider → slider đó được đánh dấu `in_session: true` trong JSON; `match.py` đưa nó vào tập ứng viên tham số tự do thay vì tính bằng công thức. Ghi lý do vào JSON.
- RAW và JPEG lệch nhau có hệ thống → lưu hai bảng `raw`/`non_raw` trong cùng file (không tạo file thứ hai).

## Files / modules

- `server/src/lr_style_mcp/{calibrate.py, match.py}`
- `calibration/{make_chart.py, chart.tif, gains-pv6.json}`

## Dependencies

Phase 03 (`calibrate.py`), phase 05 (`bridge.py`).

## Acceptance criteria

- [ ] `gains-pv6.json` có hệ số cho mọi slider phạm vi A (Temp/Tint, ColorGrade 3 vùng hue/sat, Balance, Blending), `noise`, `process_version`, ngày đo, và số D2 `t_eval_p95`, `finalize_p95` (chép từ `spike.md`) để phase 07 dùng.
- [ ] Chạy calibration hai lần → hệ số mỗi slider lệch ≤ 10% giữa hai lần, **hoặc** lệch tuyệt đối ≤ 0.02 ΔE/đơn vị slider với hệ số gần 0 (sàn tuyệt đối, để slider hầu như không tác động không làm trượt tiêu chí).
- [ ] Bảng chuyển giao 6 slider × 2 ảnh ghi trong JSON (`transfer`), kèm quyết định theo nhánh trên.
- [ ] `noise` có giá trị cho mọi thành phần, đo từ ≥ 10 cặp render trực tiếp.
- [ ] `LRSM_NOISE=calibration/gains-pv6.json pytest server/tests/test_match.py -k T5 -q` xanh (T5 ở mức nhiễu thật).
- [ ] Chart được khôi phục về snapshot sau calibration (readback khớp 100% trong dung sai step/2).
- [ ] `match.py` thiếu file calibration → `NOT_CALIBRATED`, có test.
- [ ] Toàn bộ calibration ≤ 5 phút trên máy người dùng.

## Risks / open questions

- Hệ số Color Grading phụ thuộc L; chart có dải xám nên đo theo bin L. Nếu Balance/Blending làm hệ số phi tuyến mạnh, đo ở 2 điểm Balance (−50, +50) và nội suy tuyến tính, không hơn.
- Process Version đổi (LR cập nhật) → hệ số cũ không còn đúng. `match.py` so `process_version` của ảnh với JSON, lệch → cảnh báo trong báo cáo.
- T5 trượt ở nhiễu thật → tăng bước probe hoặc giảm `n_free`, ghi trong JSON; không đổi kiến trúc.
