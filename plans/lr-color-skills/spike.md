# Spike Lightroom Classic 13.0.1

Dùng catalog thử `E:\lr-test\StyleMatchTest.lrcat`, tắt XMP auto-write, bật GPU và tải model AI mask.
Cài plugin 0.5.17, thoát và mở lại Lightroom. Chọn bản sao ảnh trong Develop. Mỗi lần chạy ghi JSONL
trong `spike/out/lr-color/`; kiểm tra `restored_exact` và báo ngay nếu là `false`.

Trong PowerShell tại thư mục dự án:

```powershell
$env:PYTHONUTF8='1'
$env:LRSM_TEST_ALLOW_WRITES='1'
```

- **S1:** Chọn bản sao d14_1, tạo mask Brush hoặc Linear và vẽ curve Đỏ, Xanh lam trong mask.
  Chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s1 dump`, rồi
  `.venv\Scripts\python.exe spike/lr_color_spike.py s1 write`. Quan sát panel curve và màu ảnh;
  gửi ảnh màn hình và `spike/out/lr-color/s1.jsonl`.
- **S2:** Chọn bản sao ảnh nghiêng, chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s2`.
  Thứ tự: CropAngle +2, −2, 0 → Upright 1..5 → Upright 0 → CropAngle +2 rồi một gradient tối.
  Mỗi lần dừng, quan sát chiều xoay, viền trắng, crop tự thu và hiệu ứng Upright; nhấn Enter để tiếp tục.
  **Không bấm sang ảnh khác** trong lúc chạy; nếu lỡ bấm, script nhắc chọn lại.
  Gửi ghi chú, `spike/out/lr-color/s2.jsonl` và thư mục `s2/`.
- **S3:** Chọn bản sao d14_1, chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s3` (vài phút),
  không chạm Lightroom. Gửi `s3.jsonl` (dòng `summary` có `MASK_LIMIT`).
- **S4:** Chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s4` lần lượt trên bản sao d14_1 và
  d14_2. Xem `s4/<tên ảnh>/subtract_alpha.png`, `inverted_alpha.png` (trắng = vùng được phủ): có phải
  "toàn ảnh trừ người" không; chấm OK/kém cho từng ảnh.
- **S5:** Chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s5` lần lượt trên bản sao d14_1 và
  d14_2 (ảnh lưu ở `s5/<tên ảnh>/`); không chạm Lightroom. Gửi `s5.jsonl`.
- **S6:** Đặt `E:\lr-test\refs\IMG_6431.png`, chọn `p09_IMG_6420.png`, chạy
  `.venv\Scripts\python.exe spike/lr_color_spike.py s6`. Nếu lỗi, gửi `s6.jsonl` và log plugin
  (`Documents\LrClassicLogs\StyleMatch.log`, dòng `SELECTION_FAILED`).
- **S7:** Kiểm tra các file phiên phase 22 trong `%LOCALAPPDATA%\lr-style-mcp\sessions`;
  chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s7`.
  Chọn đúng ảnh khi được nhắc; gửi JSONL và thư mục `s7/`.

## Ngưỡng và kết quả người dùng điền

- S1: GO nếu có key curve kênh và readback khớp 100% điểm.
- S2: GO khi xác định được dấu, crop, tác dụng Upright và revert khớp 100% key.
- S3: chọn N lớn nhất trong 4, 6, 8, 10 có tổng trung vị ba phép đo ≤ 15 giây.
- S4: GO khi người bị phủ ≤ 5% và nền được phủ ≥ 90% trên d14_1; ghi thêm số p2.
- S5: ghi gain của bốn tham số trên hai ảnh và phần trăm thay đổi độ phủ sau Temp +20.
- S6: tái hiện có log nguyên nhân hoặc không tái hiện sau ba lượt.
- S7: có số đo ít nhất hai cặp, gồm p2; nếu thiếu ghi `file phiên đã bị xoá`.

| Spike | Số đo | GO/NO-GO | Phase rẽ nhánh | Ghi chú người dùng |
| --- | --- | --- | --- | --- |
| S1 | Key trong mask: `RedCurve`/`GreenCurve`/`BlueCurve` + bản `Extended*` cùng điểm, dạng chuỗi `"x,y"` (vd. `["0,0","65,72","255,255"]`); ghi qua `masks_write` 5 điểm vào cả `RedCurve` và `ExtendedRedCurve` → readback 100% cả hai, panel Curve của mask hiện curve mới; revert khớp 100% | GO | 29a | |
| S2 | `CropAngle` +2 → nội dung xoay ngược chiều kim đồng hồ (tương quan 0,91 vs 0,80), ô Angle trên UI hiện −2 (dấu ngược UI); crop **tự thu** (CropLeft/Top 0,021 ở +2, 0,046 ở −2) và **không nở lại** khi về 0 → phase 28 phải ghi lại `Crop*`; Upright 1–4 đổi ảnh (\|Δ\| ≈ 10/255), 5 (Guided) không đổi, không cần key khác, `Perspective*` giữ 0; `add_light` linear (0,5; 0,5) sau CropAngle +2: mép ở x = 0,503, nghiêng −0,4° theo khung crop; revert khớp 100% | GO | 28 | UI hiện −2 khi ghi +2 |
| S3 | Trung vị (ms) masks_write / render 1024 / get_settings: N=4: 156/1031/15; 6: 141/1047/15; 8: 188/1047/16; 10: 172/1063/16; JSON 5,6–9,8 KB → tổng ≈ 1,25 s ≪ 15 s | GO, `MASK_LIMIT` = 10 | 29a (D8) | |
| S4 | Cả hai phương án (Subject trừ khỏi toàn ảnh / Subject `MaskInverted`) được LR nhận, cho kết quả **giống hệt**; bản sao Subject giữ `MaskDigest`, không cần Update AI (`ai_masks_pending` 0). Số đo (alpha từ −1 EV): d14_1 người 2,4%, nền 62%; d14_2 người 13,8%, nền 86% — **không tin được**: vùng mơ hồ 43–51% vì nền tối gần như không đổi ở −1 EV. Mắt người dùng: đúng phần lớn cả hai ảnh, hụt vài chi tiết nhỏ sát chủ thể (vùng Subject AI ôm thêm), d14_2 phần gần chủ thể chưa trọn | GO có điều kiện: dùng `MaskInverted` (1 thành phần); 29a cho Codex bù vùng sát chủ thể bằng `mask_range`, và đổi cách đo nghiệm thu (không dùng alpha −1 EV trên nền tối) | 29a | d14_1, d14_2: đúng phần lớn, hụt chi tiết nhỏ sát người |
| S5 | Đo trên da mà mask thực phủ, đổi qua `mask_set`. **d14_1, People** (1.160 px phủ / 4.177 px da): Temp +20 → Δb* +7,7, Δa* +1,5 (0,38 b*/đv); Temp −20 → Δb* −8,4; Tint +20 → Δa* +2,2, Δb* −2,2 (0,11 a*/đv); Sat −20 → ΔC −5,0 (0,25/đv); Exposure +0,2 → ΔL +3,3 (16 L/EV). **d14_2, `mask_range` da** (People không có; 2.419/4.013 px): Temp +20 → Δb* +2,4; Tint +20 → Δa* +0,7; Sat −20 → ΔC −1,3; Exposure +0,2 → ΔL +1,0 — chỉ ≈ 1/3 mask People vì mask Color Range mềm. Độ phủ `mask_range` da sau Temp toàn ảnh +20: d14_1 +1,3%, d14_2 −3,8% (< 10%); revert 100% | GO | 29b | |
| S6 | Tái hiện 1/1: `region_render` → `SELECTION_FAILED` sau 2,1 s, hint rỗng, ảnh mẫu `IMG_6431.png` đã import (reused), selection trước/sau giống nhau, khôi phục 100%. Dòng log chi tiết mới (nhánh pcall của `select_photo`) **không xuất hiện** → lỗi phát ra ở chỗ khác (ứng viên: `Refs.lua:107–108` kiểm `getTargetPhoto()` trước khi chọn, hoặc `h.fail` ngoài pcall) | Tái hiện được | 23b | |
| S7 | p1, p2, p3 phát lại vòng cuối phase 22 → `s7/p{1,2,3}.npz` (start_lab, final_lab, subject_alpha 512×341); p6, p5 không có file phiên; revert khớp 100% cả 3 | GO (3 cặp, có p2) | 25a | |

## Kết luận cho các phase sau (2026-11-30)

- **28:** ghi `CropAngle` được; UI hiện dấu ngược (SDK +2 = UI −2, nội dung xoay ngược chiều kim đồng hồ). LR tự thu crop và **không nở lại** khi về 0 → khi xoay/bỏ xoay phải ghi lại `CropLeft/Right/Top/Bottom`. Upright 1–4 dùng được một mình; 5 (Guided) vô dụng qua SDK. `add_light` sau xoay vẫn đúng khung crop. Key mới chưa có giới hạn bước → 28 tự chặn trong `lr_set_settings`.
- **29a:** curve kênh trong mask dùng key `RedCurve`/`GreenCurve`/`BlueCurve` **và** `ExtendedRedCurve`… (cùng điểm, chuỗi `"x,y"`). `MASK_LIMIT` = 10 (vòng ≈ 1,3 s). Mask môi trường = bản sao Subject `MaskInverted`, không cần Update AI; vùng sát chủ thể Codex bù bằng `mask_range`; nghiệm thu bằng mắt + cách đo khác (alpha −1 EV không tin được trên nền tối).
- **29b:** mask People ghi lại thô bị "chết" → chỉ đổi thông số qua `mask_set`. Với trần đề xuất |Temp|,|Tint| ≤ 8: mask People dịch da ≈ Δb* 3, Δa* 0,9; mask Color Range chỉ ≈ 1/3 → dùng gain theo loại mask, hoặc nới trần khi rơi về `mask_range`.
- **23b:** `SELECTION_FAILED` phát ra ngoài nhánh pcall đã có log; thêm log ở mọi `h.fail('SELECTION_FAILED')` của `Refs.lua` trước khi kết luận nguyên nhân.
- **25a:** dữ liệu thật p1, p2, p3 ở `spike/out/lr-color/s7/*.npz`.
