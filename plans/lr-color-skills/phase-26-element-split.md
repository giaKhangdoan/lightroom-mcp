# Phase 26 — Tách chi tiết hai ảnh và ghép cặp (bảng tương ứng phía server)

**Cần người dùng:** smoke `-m lr` (nhìn ảnh chi tiết đánh số của p1, chấm tách có hợp lý không).

## Objective

Ở vòng 0, server tự tách chi tiết (tường, sàn, cột, cây, trời, chủ thể, da, áo…) trên cả hai ảnh từ render 512 đã có (không render thêm), đo màu từng chi tiết và đề xuất ghép cặp; chi tiết không có cặp → `only_ref` / `only_target`. Codex nhìn ảnh đánh số để xác nhận/đặt tên rồi quyết định (spec NEEDS CLARIFICATION đã chốt: "server tự tách").

## Stories / FR covered

US "so từng chi tiết" (P1); FR-11, FR-12 (đầu vào cho mask môi trường).

## Việc người dùng phải làm

- Sau khi agent chạy `pytest server/tests/test_elements.py -m lr -q` trên p1 và p2: mở `spike/out/lr-color/elements_p1.jpg`, `elements_p2.jpg`, chấm từng ảnh: "các vật chính (tường, sàn, cột, chủ thể) có số riêng" OK/kém; ghi vào `eval/results.md`.

## Tasks

1. `server/src/lr_style_mcp/style.py` — hàm thuần:
   - `elements(lab, alpha, k=6)`: trên `(1 − subject)(1 − sky)` gom cụm Lab + x,y yếu (trọng số vị trí 0,3) bằng `kmeans2` (`minit='++'`, `rng=default_rng(0)`, như `palette`), gộp tâm ΔE < 8, bỏ cụm < 3% diện tích, `scipy.ndimage.label` lấy mảng liên thông lớn nhất cho tâm/bbox; thêm phần tử `subject`, `sky` (nếu có), `skin` (từ `qc_masks` phase 25a). Mỗi phần tử: `{id, key, side, region, area_pct, centroid_xy, bbox, lab_median, lch, band, sample_xy}`; `key` = `<vai trò>:<dải HSL>:<hạng sáng>` (ổn định qua xoay/crop nhỏ, dùng để khoá dòng bảng tương ứng ở 26b/28 — **không** khoá theo `id`); `sample_xy` = điểm thuộc chi tiết gần tâm nhất (đầu vào `mask_range`).
   - `pair_elements(ref, cur)`: `scipy.optimize.linear_sum_assignment` trên chi phí = khoảng cách dải HSL + hạng độ sáng + vai trò vùng (subject↔subject, sky↔sky, nền↔nền; khác vai trò = vô cực) + vị trí yếu; cặp vượt ngưỡng chi phí → tách thành `only_ref` / `only_target`. Trả `pairs: [{ref, target, cost, delta: {dL, dC, dh}}]`.
   - Tối đa 12 chi tiết mỗi ảnh (gộp phần nhỏ nhất).
2. `server/src/lr_style_mcp/imaging.py` — `draw_element_ids(rgb, elements)`: đánh số (PIL `ImageDraw`) tại tâm, viền bbox mảnh; ghép hai ảnh cạnh nhau (mẫu | hiện tại) 1024×≤ 512, JPEG 4:4:4 ≤ 150 KB.
3. `server/src/lr_style_mcp/server.py` — `style_compare` vòng 0: thêm `elements` (dòng gọn: `id, key, region, area_pct, lch, sample_xy`), `pairs`, `only_ref`, `only_target` và ảnh chi tiết đánh số (ảnh thứ hai trong output). Vòng ≥ 1: `element_deltas` chỉ cho cặp đã ghép (Δ hiện tại vs màu mẫu, ≤ 10 dòng). Lưu nhãn chi tiết (ảnh hiện tại) vào `.style.npz` (đóng băng như vùng).
4. Test `server/tests/test_elements.py` (mới):
   - Ảnh tổng hợp 4 khối (tường vàng, sàn nâu, cây xanh, chủ thể) vs ảnh mẫu 3 khối (tường xanh rêu, sàn nâu đỏ, chủ thể): ghép sàn↔sàn, chủ thể↔chủ thể; cây → `only_target`; không ghép cây với tường dù cùng diện tích.
   - Ổn định: chạy 2 lần cùng kết quả (seed); ảnh xám đồng nhất → ≤ 2 chi tiết, không crash; ảnh < 256 px chạy được.
   - Fake `style_compare` vòng 0: có `elements`, `pairs`, hai ảnh; JSON vòng 0 ≤ 5.000 ký tự (D7); vòng 1 có `element_deltas` ≤ 10 dòng, JSON ≤ 2.000 ký tự.
   - Thời gian `elements` + `pair_elements` trên hai ảnh 512 ≤ 300 ms.
   - `key` ổn định: ảnh tổng hợp xoay 1,5° (`scipy.ndimage.rotate`) → cùng tập `key` cho các chi tiết > 5% diện tích.
   - `-m lr` (p1, p2): lưu ảnh đánh số vào `spike/out/lr-color/`.

## Files / modules

- `server/src/lr_style_mcp/{style.py, imaging.py, server.py}`
- `server/tests/test_elements.py` (mới), `server/tests/test_style_compare.py` (kích thước JSON)

## Dependencies

Phase 25a (`qc_masks` cho phần tử `skin`). Phase 24 không bắt buộc.

## Acceptance criteria

- [ ] `pytest server/tests/test_elements.py -q` xanh (ghép đúng ca tổng hợp, `only_target` đúng, ổn định, ≤ 300 ms).
- [ ] `pytest server/tests -q` xanh; vòng 0 ≤ 5.000 ký tự, vòng ≥ 1 ≤ 2.000 ký tự.
- [ ] Người dùng chấm OK ảnh đánh số của **cả 2/2 cặp tune** (p1 **và p2**); ghi trong `eval/results.md`. p2 kém → chỉnh `k`/ngưỡng gộp/trọng số vị trí trên p1/p2 rồi chấm lại; không sang 26b khi p2 chưa OK.

## Risks / open questions

- Cụm theo màu gộp nhầm hai vật cùng màu (tường vàng + áo vàng) → vai trò vùng tách chủ thể khỏi nền; Codex xác nhận bằng mắt.
- Ghép tự động tái tạo kéo trung vị nếu skill áp mù → 26b chỉ đổi màu chi tiết có quyết định đã duyệt; skill bắt Codex ghi quyết định từng dòng (phase 31a).
