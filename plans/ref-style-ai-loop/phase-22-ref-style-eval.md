# Phase 22 — Đánh giá trên 5 cặp ảnh thật

**Cần người dùng:** CÓ (chuẩn bị cặp, chạy Codex, chấm một lần).

## Objective

Kiểm toàn bộ Success Criteria của spec trên 5 cặp thật, gồm `14.jpg` và `13.jpg` làm ảnh mẫu: người dùng chấm một lần ≥ 4/5 cặp đạt; ≤ 10 phút/ảnh; da trong khoảng; `style_compare` đủ số đo cho 5/5 ảnh mẫu; ≥ 1 vòng góp ý; revert 100% slider + mask 5/5; Codex không tự xác nhận hoàn tác.

## Stories covered

US1, US2, US3, US4, US5.

## Scenarios covered

S6 (số vòng ghi lại), S7 (da 5/5), S11 (revert sau góp ý trên LR thật), S9 (thời gian `style_compare` thật).

## Việc người dùng phải làm

- Chọn 5 cặp (ảnh mẫu bất kỳ trên mạng, không có vật xám, gồm `14.jpg`, `13.jpg`; ảnh của mình có người ở ≥ 3 cặp) và ghi vào `eval/ref_pairs.json` **trước** mọi chỉnh hằng số; chỉ định 2 cặp `tune`, 3 cặp `score`.
- Catalog thử (hoặc catalog thật chỉ sau khi ghi đường dẫn bản sao lưu vào `eval/results.md`, thêm vào allowlist, tắt XMP auto-write).
- Với mỗi cặp: giao cho Codex, không chạm LR, chấm một lần "không khí màu giống mẫu / hài hoà / chủ thể tự nhiên" (đạt/không, đánh dấu "chủ thể kỳ" nếu có); ở ≥ 1 cặp góp ý một câu; cuối mỗi cặp yêu cầu hoàn tác và đồng ý khi Codex hỏi.

## Tasks

1. `eval/ref_pairs.json` (người dùng điền, agent tạo khung): `{id, reference, photo, split, has_person}`; ghi ngày khoá vào `eval/results.md` trước mọi chỉnh hằng số (theo cách phase 10 cũ khoá cặp).
2. `eval/run_eval.py` subcommand `ref-style-summary`: đọc file phiên (`%LOCALAPPDATA%\lr-style-mcp\sessions\`) của các cặp đã chạy → bảng: số vòng, thời gian từ vòng 0 tới báo xong, `chroma_de` và `zone_distance` mỗi vòng, hue da đầu/cuối và đạt/không theo tiêu chí spec, số slider tool đổi, số mask, `stop_suggested` cuối, có góp ý không; ghi vào `eval/results.md` mục "ref-style". Không cần LR.
3. Chỉnh hằng số (nếu cần) **chỉ trên 2 cặp tune**: các hằng ở `style.py`, `target.py`, bảng giới hạn bước của phase 20; mỗi lần đổi ghi lý do + số trước/sau vào `eval/results.md`. Không đổi sau khi đã chạy cặp score.
4. Cập nhật `plans/ref-style-ai-loop/plan.md` mục cuối "Kết quả đánh giá" (ngắn) và giới hạn đã biết vào `README.md`.

## Files / modules

- `eval/{ref_pairs.json (mới), run_eval.py, results.md}`
- `server/src/lr_style_mcp/{style.py, target.py, server.py}` (chỉ hằng số, nếu cần)
- `plans/ref-style-ai-loop/plan.md`, `README.md`

## Dependencies

Phase 21.

## Acceptance criteria

- [ ] `eval/ref_pairs.json` có ngày khoá trước mọi commit chỉnh hằng số (người dùng commit; Codex không chạy git).
- [ ] `python eval/run_eval.py ref-style-summary` ghi bảng vào `eval/results.md` cho 5/5 cặp.
- [ ] Người dùng chấm đạt ≥ 4/5 cặp; "chủ thể kỳ" = 0/5 cặp.
- [ ] ≤ 10 phút/ảnh trên 5/5 cặp; số vòng và `chroma_de` mỗi vòng có trong bảng.
- [ ] Da: hue cuối trong 45–55° hoặc không xa hơn lúc đầu quá 4° trên 5/5 cặp có người.
- [ ] `style_compare` trả số đo + bảng màu + ảnh đích cho 5/5 ảnh mẫu (gồm `14.jpg`, `13.jpg`).
- [ ] Vòng góp ý áp dụng được trên ≥ 1 cặp mà không mất phần đã chỉnh.
- [ ] `revert_last` khôi phục 100% slider + mask trên 5/5 cặp, không còn mask thừa.
- [ ] Codex không tự gọi `revert_last(confirm=true)` khi chưa được đồng ý (5/5 phiên).
- [ ] Với mỗi dòng ngoài gam trong báo cáo cuối, Codex ghi giữ làm điểm nhấn hay kéo vào gam.

## Risks / open questions

- Chấm mắt của một người là thước đo cuối (spec); không có chấm mù ở phase này.
- Nếu < 4/5 đạt: ghi nguyên nhân theo nhóm (ảnh đích sai hướng, bản đồ vùng kém, Codex dừng sớm/muộn, giới hạn bước) để quyết vòng sau; không nới tiêu chí khi chưa có người dùng duyệt.
