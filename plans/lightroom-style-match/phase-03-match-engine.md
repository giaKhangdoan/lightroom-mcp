# Phase 03 — Bộ khớp màu toàn ảnh trên toy renderer (không cần Lightroom)

**Cần người dùng:** Không.

## Objective

Viết lõi `match_style` không phụ thuộc Lightroom: nhận một hàm `evaluate(settings) -> fingerprint` (hộp đen), bảng hệ số calibration, trạng thái đầu phiên của người dùng, rồi trả bộ thông số tốt nhất + báo cáo (FR-07 Bước 0b/1/2, FR-08). Cùng một hàm calibrate chạy được trên toy renderer (phase này) và trên Lightroom (phase 06). Chứng minh bằng T3–T5 trên toy renderer.

## Stories covered

US1, US2.

## Scenarios covered

#11 (phạt neo vào trạng thái người dùng), #13, #14, #15, #25, #35.

## Tasks

1. `calibrate.py`: `calibrate(evaluate, sliders, step)` → với mỗi slider ít tương tác (HSL 24 slider, Color Grading hue/sat 3 vùng + global, Balance, Blending, điểm đen curve, Vibrance, Saturation) đặt ±step, render chart, ghi Δ đặc trưng trên từng miếng chart (theo bin L và theo hue) chia cho đơn vị slider → JSON `{process_version, sliders: {key: gains}, band_centres}`. Chart sinh bằng `calibration/make_chart.py` (dải xám + vòng hue ở nhiều L và C). Có CLI `python -m lr_style_mcp.calibrate --backend toy|lr --out ...`. Chạy backend `toy` để tạo fixture `server/tests/data/gains-toy.json`.
2. `match.py`, hàm `match(ref_fp, evaluate, user_start, gains, keys, brightness, deadline, kind, t_eval, crs=None, noise=None, now=time.monotonic)`:
   - `keys` = bảng key (min, max, step, mặc định, họ RAW/non-RAW). Phase này dùng `server/tests/data/keys-toy.json` dựng từ các dải trong `research-sdk.md` Q2; phase 07 truyền bảng `ping` trả về. Biên, làm tròn và mặc định đều lấy từ `keys`, không hằng trong `match.py`.
   - `t_eval` do caller tính (phase 07: max(D2 p95, `t_eval` lớn nhất đã thấy trong phiên)). `gains-toy.json` có `t_eval_p95`, `finalize_p95` mặc định giả cho test.
   - **Bước 0b:** nếu có `crs` từ ảnh mẫu → HSL, ColorGrade\*, SplitToning\*, ToneCurvePV2012\*, Vibrance, Saturation trở thành **ứng viên** Bước 1, đi qua cùng bộ lọc, xếp hạng và trần như slider Bước 1 (không được áp hết vô điều kiện).
   - **Phạm vi (quyết định A, plan.md):** optimizer chỉ chạm Temp/Tint, Color Grading (3 vùng hue/sat + Balance + Blending), và Exposure khi `brightness="match"`. Tông, bão hoà, fade và HSL chỉ đổi qua Bước 0b (`crs:` của ảnh mẫu). Nếu không có `crs:` thì giữ nguyên, và báo cáo kèm `hints` cho AI. Các mục Bước 1/Bước 2 dưới đây áp dụng trong phạm vi này; slider ngoài phạm vi bị bỏ qua.
   - **Bước 1 (công thức, thứ tự cố định WB → grading):**
     - Temp/Tint: hệ số lấy từ **một probe trong phiên** (một lần `evaluate`, tính vào ngân sách), áp lên chênh tông bin giữa (45+60).
     - Điểm đen curve từ chênh fade; Color Grading 3 vùng từ chênh tông nhóm bin (15+30 / 45+60 / 75+90; bin 15/30/90 trọng số thấp theo quyết định T1) chia hệ số; HSL từng dải từ chênh hue/chroma/L chia hệ số. Dải bị loại (#14) → không đụng slider của dải đó.
     - Bỏ qua slider khi giá trị dự kiến < 5 đơn vị **hoặc** residual dải/bin dưới mức nhiễu (`noise`, mặc định ±0.5 L tương đương).
     - Xếp hạng slider Bước 1 theo độ cải thiện dự kiến; **trần** = 25 − `n_free` slider, để tổng slider tool đổi luôn ≤ 25.
     - Một lần `evaluate` cho điểm khởi tạo.
   - **Bước 2 (DFO-LS):**
     - Chọn tập tham số tự do trong 12 tham số mạnh (Temp, Tint, Exposure, Contrast, Highlights, Shadows, Whites, Blacks, Vibrance, Saturation, SplitToningBalance, ColorGradeBlending) theo độ lợi ước lượng đối với residual hiện tại; số tham số tự do `n_free` theo ngân sách.
     - Residual = residual dấu vân tay có trọng số + **√λ·(x − x_user_start)/range** (neo vào trạng thái đầu phiên, nên slider người dùng đã chỉnh không bị kéo về 0, #11).
     - Biên = **[x0 ± 70% dải] ∩ dải hợp lệ**, luôn chứa x0 (x0 = điểm khởi tạo sau Bước 1). Dải hợp lệ theo `kind`: RAW Kelvin, non-RAW ±100.
     - Temperature RAW được tối ưu theo **mired** (10⁶/K), đổi lại Kelvin khi gửi.
     - Seed DFO-LS bằng các lần `evaluate` đã có. Bước probe = 10–15% dải slider; `objfun_has_noise=True`.
   - **Deadline:** `deadline` do caller truyền đã trừ thời gian finalize (phase 07). Không bắt đầu một lần `evaluate` nếu `now() + t_eval > deadline`; `maxfun` ban đầu = `(deadline − now) / t_eval`.
   - **brightness:** `keep` → thêm residual trọng số cao giữ median L của ảnh đích ở giá trị ban đầu; `match` → residual tới median L của mẫu, Exposure bị chặn ±1 EV quanh giá trị đầu phiên, báo `brightness_limit_hit` nếu chạm (#35).
   - **Dừng (FR-08):** wrapper quanh `evaluate` giữ best-so-far, ném `StopMatch` khi khoảng cách < ngưỡng, hoặc 3 lần đánh giá liên tiếp sau giai đoạn probe không cải thiện, hoặc lần đánh giá kế tiếp không kịp deadline. Luôn trả best-so-far. Wrapper gọi callback `on_eval(settings)` sau mỗi lần đánh giá (phase 07 dùng để cập nhật file phiên).
   - **Báo cáo:** thông số đổi (trước → sau, gồm cả thông số người dùng có sẵn bị ghi đè), khoảng cách từng thành phần trước/sau, số lần đánh giá, thời gian, lý do dừng, slider nào chạm biên, **số slider tool đổi so với `user_start`**, tông vùng sáng của mẫu và của kết quả.
3. Tests `test_match.py` dùng `toy_render` + `scenes.py` + `gains-toy.json`.

## Nhánh theo spike

- **D2 (`t_eval`):** mặc định `n_free`: p95 ≤ 1,5 s → 12; 1,5–2,5 s → 8; 2,5–3 s → 5; > 3 s → `time_budget_s` mặc định 90 s và `n_free` 8 (người dùng đã duyệt 2026-11-25, plan.md rủi ro #2). Phase này chỉ cần tham số hoá, test bằng đồng hồ giả.
- Nhiễu render thật được phase 06 đo và T5 chạy lại ở đó; phase này dùng ±0.5 L.

## Files / modules

- `server/src/lr_style_mcp/{calibrate.py, match.py}`
- `calibration/make_chart.py`
- `server/tests/{test_match.py, data/gains-toy.json, data/keys-toy.json}`

## Dependencies

Phase 02.

## Acceptance criteria

- [ ] **T3 (phạm vi A):** mẫu = cảnh A + grade G đã biết (WB cast + split-tone/grading 3 vùng), đích = cảnh B mặc định, ngân sách tương đương 22 lần đánh giá, trên ≥ 8 cặp cảnh: khoảng cách **tint** giảm **≥ 60% trung bình**; b\* miếng xám ±3 so với mẫu ở mọi cặp; không slider nào chạm biên; ≤ 25 slider tool đổi; số lần `evaluate` ≤ 22; không slider ngoài phạm vi bị đổi (trừ key `crs:`).
- [ ] **Bước 0b phạm vi A:** ảnh mẫu có `crs:` HSL/Tone/Vibrance → các key đó được áp (trong trần 25); không có `crs:` → mọi slider tông/HSL/bão hoà giữ nguyên, báo cáo có `hints`.
- [ ] **T4:** cặp "nắng vàng / trắng ngà vs ảnh vàng nhẹ" → b\* vùng sáng trung tính lệch ≤ ±3; cặp "tuyết / rừng tối" với `brightness="keep"` → median L đổi ≤ 5.
- [ ] **T5:** thêm nhiễu Gaussian ±0.5 L vào mỗi render → T3 vẫn đạt (`noise` là tham số test, phase 06 chạy lại ở mức đo được).
- [ ] **#11:** đích đã có 30 slider người dùng chỉnh sẵn → kết quả không kéo slider nào về 0 chỉ vì phạt; số slider tool đổi ≤ 25.
- [ ] **Bước 0b + trần:** ảnh mẫu mang 35 key `crs:` khác mặc định → số slider tool đổi ≤ 25.
- [ ] **#13:** đích ám sodium mạnh → b\* vùng sáng sau match lệch ≤ 3 so với mẫu, không slider chạm biên.
- [ ] **#14:** dải Blue bị loại → `HueAdjustmentBlue`, `SaturationAdjustmentBlue`, `LuminanceAdjustmentBlue` không đổi.
- [ ] **#15:** grade cực (Grading Sat 100 trong mẫu) → kết quả không có slider nào chạm biên.
- [ ] **#35:** mẫu sáng hơn 3 EV, `brightness="match"` → Exposure đổi ≤ 1, `brightness_limit_hit = true`.
- [ ] **#25:** `evaluate` giả mất 3 s (đồng hồ giả, `t_eval=3`), deadline 45 s → không lần đánh giá nào kết thúc sau deadline, số lần ≤ 15, lý do dừng = `time_budget`, best-so-far được trả.
- [ ] Biên: x0 ở sát biên hợp lệ (ví dụ Temp RAW 2100 K) → biên tính ra vẫn chứa x0, không lỗi DFO-LS.
- [ ] Dừng sớm: khoảng cách < ngưỡng → lý do `threshold`; 3 lần không cải thiện → `no_improvement`.
- [ ] `calibrate --backend toy` sinh JSON và tâm dải toy khớp tâm dải thật của toy renderer ±5°.
- [ ] `pytest server/tests -q` toàn bộ xanh, < 120 s.

## Risks / open questions

- DFO-LS cần > 25 lần đánh giá trên harness → chuyển sang LM + cập nhật Broyden tự viết (~60 dòng), chỉ khi số đo chứng minh.
- "3 vòng không cải thiện" được hiểu là 3 lần `evaluate` liên tiếp sau probe (DFO-LS không có khái niệm vòng rõ ràng); ghi trong docstring.
- Hệ số toy khác Lightroom; phase 06 thay bằng hệ số thật, phase 07 chạy lại T4 trên fake plugin.
