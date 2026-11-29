# Phase 29b — `skin_guard`: phản chỉnh da có trần sau bước chủ thể

**Cần người dùng:** CÓ (smoke trên LR thật, nhìn da sau `skin_guard`).

## Objective

Sau bước chủ thể, server đo da so với lúc đầu (mask da đóng băng của 25a) và áp **một** phản chỉnh có trần trên mask da (local Temp/Tint/Saturation/Exposure theo gain S5), một render kiểm, không đỡ thì khôi phục (như `style_draft`). Codex có thể bỏ qua khi có lý do. Mượn từ research phụ (borrow #1).

## Stories / FR covered

US "da tự nhiên" (P1); FR-13.

## Việc người dùng phải làm

- Để agent chạy `pytest server/tests/test_skin_guard.py -m lr -q` trên d14_1 và p2; không chạm LR. Nhìn da ở mỗi ca (ấm, hồng, bệch) sau `skin_guard`: không vàng/hồng/bệch hơn lúc đầu; chấm OK/kém vào `eval/results.md`. Test tự revert và so `get_settings`.

## Tasks

1. `server/src/lr_style_mcp/server.py` — tool `skin_guard(apply: bool = True)`:
   - Đọc `qc_masks['skin']` + `start_lab` (25a); render hiện tại; Δ median a*, b*, L, C trên da so với lúc đầu; mục tiêu: da "ăn" 20–30% Δb*/Δa* của cảnh, C ≥ 0,8·C0, ΔL ≤ +4, h trong 45–55° hoặc không xa hơn lúc đầu.
   - Phản chỉnh = Δcần / gain S5, trần |Temp|, |Tint| ≤ 8, |Saturation| ≤ 15, |Exposure| ≤ 0,2.
   - Mask da: mask People `facial_skin`/`body_skin` của phiên; không có → `mask_range` da (`sample_xy` của phần tử `skin`, phase 26) `within` Subject; `skin_source == 'fallback'` (25a) → chỉ `apply=false`.
   - `apply=true`: ghi, một render kiểm; số cờ chặn da (`skin_yellow/pink/pale`) không giảm → khôi phục giá trị trước, `kept: false`. `apply=false`: chỉ đề xuất. S5 NO-GO → luôn như `apply=false`.
   - **Độ phủ:** nếu mask da là `mask_range`, đo lại vùng chọn thực sau phản chỉnh (cách đo của `mask_range`); giảm > 10% so với trước → `coverage_drop_pct` + hint (Codex báo người dùng / tạo lại mask).
   - Kết quả: `{before, after, values, kept, flags_before, flags_after, coverage_drop_pct?}`. Đi qua `mask_session`, cổng duyệt, ghim ảnh, journal.
2. `README.md`: tool `skin_guard`, trần, khi nào `kept: false`.
3. Test `server/tests/test_skin_guard.py` (mới):
   - Fake, Lab tổng hợp + gain giả: Δb* da +6 → đề xuất Temp âm, |Temp| ≤ 8; `apply=true` mà render không đổi (toy bỏ qua mask) → `kept: false`, giá trị khôi phục; trước duyệt → `NEEDS_APPROVAL`.
   - Fake (SC4): sau `skin_guard` (cả `kept` true giả lập và false), `revert_last` khôi phục slider + mask 100%.
   - Fake: `mask_range` da, độ phủ giả giảm 15% → `coverage_drop_pct` ≈ 15.
   - `-m lr` (d14_1, p2), mỗi ca trên mask da của phiên rồi `skin_guard`:
     - **ấm/vàng:** Temperature toàn ảnh +20 → số cờ chặn da giảm hoặc 0;
     - **hồng:** local Tint +15, Temp −15 trên mask da → `skin_pink` tắt hoặc |Δh da| giảm;
     - **bệch:** local Exposure +0,4, Saturation −25 trên mask da → `skin_pale` tắt hoặc ΔL/ΔC giảm;
     - mỗi ca: |Δh da| ≤ 3° so với lúc đầu sau guard (hoặc `kept: false` và đã khôi phục); ghi `coverage_drop_pct`; revert 100%.

## Files / modules

- `server/src/lr_style_mcp/server.py`
- `server/tests/{test_skin_guard.py (mới), fake_plugin.py}`
- `README.md`

## Dependencies

Phase 23 (S5), 25a (mask da, cờ), 26 (`sample_xy` da), 26b (cổng duyệt), 29a (ngân sách mask).

## Acceptance criteria

- [ ] `pytest server/tests/test_skin_guard.py -q` xanh; `pytest server/tests -q` xanh.
- [ ] `-m lr`: 3 ca (ấm, hồng, bệch) × d14_1: cờ chặn da giảm hoặc tắt, hoặc `kept: false` đã khôi phục; p2 có số; revert 100% mọi ca.
- [ ] Một lần `skin_guard` ≤ 8 s trên LR thật (ghi + một render).

## Risks / open questions

- Gain S5 đo trên một ảnh có thể sai cho ảnh khác → một render kiểm + khôi phục.
- Đổi màu da làm `mask_range` da trượt vùng chọn → đo lại độ phủ, báo khi giảm > 10%.
