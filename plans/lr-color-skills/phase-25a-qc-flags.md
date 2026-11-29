# Phase 25a — Cờ QC da, vùng trung tính, lệch tông trong `style_compare`

**Cần người dùng:** không chạy LR riêng (dùng dữ liệu S7 của phase 23 nếu có).

## Objective

Server đo và bật cờ cho các lỗi người dùng ghét nhất (da vàng, hồng giả, bệch; chủ thể lệch tông, tối đi). Chỉ **5 cờ chặn** (skill không được báo "xong" khi còn bật): `skin_yellow`, `skin_pink`, `skin_pale`, `subject_offtone`, `subject_darker` — cộng `skin_qc_unavailable` khi không đo được da. Các cờ khác chỉ tham khảo. Mọi cờ **tương đối với lúc đầu** (ảnh vốn có da hồng không bị phạt).

## Stories / FR covered

US "da tự nhiên" (P1), US "so từng chi tiết" (P1, phần QC); FR-08 (cờ chặn `subject_darker`), FR-12 (QC trung tính), FR-13 (cờ), FR-16.

## Việc người dùng phải làm

- Không có bước LR riêng. Nếu S7 đã chạy: xác nhận `spike/out/lr-color/s7/*.npz` có p1 và p2 (agent báo kết quả cờ trên đó).

## Tasks

1. `server/src/lr_style_mcp/style.py` — hàm thuần (mảng Lab, không I/O):
   - `qc_masks(start_lab, subject_alpha)` → `skin` = `_skin(start_lab) & subject > .5` co 2 px (`binary_erosion`); **không có Subject** (`subject_alpha is None` hoặc rỗng): mask da dự phòng = thành phần liên thông lớn nhất của `_skin(start_lab)` có tâm trong 60% giữa ảnh (`scipy.ndimage.label`), `skin_source: 'fallback'`; không có thành phần nào → `skin: None`. `neutral` = C < 8, 20 < L < 90, không da, không chủ thể; `scene` = nền C < 15. Đóng băng ở vòng 0 (lưu `.style.npz`).
   - `skin_flags(start, now, skin, settings=None)` → median L, a*, b*, C, h (start/now) + cờ, ngưỡng hằng số đầu file, **tương đối với h0/C0/L0**:
     - chặn: `skin_yellow` h > 60 và h > h0 + 3 và (Δh > +6 hoặc Δb* > +6); `skin_pink` h < 42 **và** h < h0 − 3; `skin_pale` ΔL > +4 và C < 0,9·C0.
     - tham khảo: `skin_desaturated` C < 0,8·C0; `skin_flat` tỉ lệ Laplace < 0,85 hoặc (p90−p10) < 0,8 lần lúc đầu; `skin_clipped` tỉ lệ L > 97 tăng > 0,5 điểm %; `skin_smooth` mask chồng da có Texture/Clarity < −30; `skin_warmth` tỉ lệ Δb*da/Δb*cảnh ngoài 0,1–0,45 khi |Δcảnh| ≥ 2.
   - `neutral_cast(start, now, neutral, exclude=None)` → mean Δab, cờ tham khảo khi > 6; `exclude` = mask các chi tiết có quyết định đã duyệt là đổi màu (26b truyền vào) — không tính cast ở đó.
   - `subject_offtone(start, now, subject, scene)` → **chặn** khi tích vô hướng Δab chủ thể · Δab cảnh < 0 và |Δcảnh| ≥ 2.
   - `subject_darker`/`subject_softer`: giữ `measure_subject_qc` sẵn có (L trung vị giảm > 3 / tương phản cục bộ giảm > 15%); `subject_darker` chặn, `subject_softer` tham khảo.
2. `server/src/lr_style_mcp/server.py` — `style_compare`:
   - Vòng 0 tính và lưu `qc_masks`; mỗi vòng trả `qc: {skin: {...}, skin_source, neutral_cast, subject_offtone, subject}`, `qc_blocking: [...]`, `qc_advisory: [...]` (≤ 400 ký tự).
   - `skin_source == 'fallback'` hoặc `skin is None` → `skin_qc_unavailable` trong `qc_blocking`, gỡ khi `style_compare(skin_check='<mô tả da nhìn thấy trên ảnh ghép>')` (chuỗi ≥ 20 ký tự, lưu vào vòng).
   - `best_round` loại vòng có `qc_blocking` khác rỗng.
3. `server/src/lr_style_mcp/server.py` — `lr_set_settings`: trong phiên style có da, kết quả thêm `skin_risky_keys` (giao với `SKIN_RISKY_KEYS` của phase 24) + hint; **không chặn** (D6).
4. **Chạy trên dữ liệu thật S7:** script nhỏ `eval/run_eval.py qc-replay` đọc `spike/out/lr-color/s7/*.npz` (start/final Lab + alpha) → bảng cờ mỗi cặp vào `eval/results.md`. Chỉnh ngưỡng **chỉ** theo p1/p2, ghi lý do.
5. `README.md`: bảng cờ QC (tên, chặn/tham khảo, ngưỡng), tham số `skin_check`.
6. Test `server/tests/test_skin_qc.py` (mới), Lab tổng hợp:
   - Mỗi cờ: một ca bật, một ca tắt sát ngưỡng; ca tương đối: da lúc đầu h 40 (vốn hồng) giữ 40 → `skin_pink` **tắt**; 46 → 40 → bật.
   - Ca p2 tổng hợp (L +6, C −25%, a* +5, h 50 → 41) → `skin_pale`, `skin_pink` bật (chặn).
   - `neutral_cast`: áo trắng dịch b* +8 → bật; cùng dịch nhưng nằm trong `exclude` → tắt.
   - `subject_offtone`: cảnh Δb* +4, chủ thể Δb* −3 → bật; cùng chiều → tắt.
   - `regions=None` (không có Subject): da trung tâm → `skin_source: 'fallback'`, `qc_blocking` có `skin_qc_unavailable`; vòng sau với `skin_check` → gỡ; ảnh không da → `skin: None` + `skin_qc_unavailable`.
   - Fake `style_compare`: `qc`, `qc_blocking`, `qc_advisory`; `best_round` bỏ vòng có cờ chặn; `lr_set_settings` ghi `HueAdjustmentOrange` → `skin_risky_keys`.
   - `eval/run_eval.py qc-replay` với file `.npz` giả (test trong `server/tests/test_eval.py`).

## Files / modules

- `server/src/lr_style_mcp/{style.py, server.py}`
- `server/tests/{test_skin_qc.py (mới), test_style_compare.py, test_style_loop.py, test_eval.py}`
- `eval/run_eval.py`, `eval/results.md`, `README.md`

## Dependencies

Phase 24 (`SKIN_RISKY_KEYS`; nếu D1 bị từ chối và 24 bỏ, định nghĩa hằng ở đây). Phase 23 S7 cho nghiệm thu dữ liệu thật.

## Acceptance criteria

- [ ] `pytest server/tests/test_skin_qc.py server/tests/test_eval.py -q` xanh: ≥ 2 ca (bật/tắt) cho mỗi cờ, ca tương đối, ca `regions=None`.
- [ ] `pytest server/tests -q` xanh; JSON vòng ≥ 1 ≤ 2.000 ký tự; thêm ≤ 150 ms/vòng (ảnh 1024, đo trong test).
- [ ] Trên `s7/*.npz`: vòng cuối **p2 bật `skin_pink` hoặc `skin_pale`**; vòng cuối **p1 không bật `skin_pink`**. (S7 NO-GO → ghi "không có dữ liệu", kiểm lại ở phase 33 trên p1/p2.)
- [ ] Ngưỡng `subject_darker` (> 3 L) và `subject_softer` (> 15%) ghi vào `spec.md` NEEDS CLARIFICATION là đã chốt (hoặc số mới từ S7).

## Risks / open questions

- `_skin` dính gỗ/tường màu da → giới hạn trong Subject, mask dự phòng chỉ vùng trung tâm và luôn kèm cờ chặn tới khi Codex kiểm bằng mắt.
- Ngưỡng khít p1/p2 → báo số p3–p5 ở phase 33.
