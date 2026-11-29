# Phase 27 — Quan hệ sáng và hai phương án ánh sáng ở vòng 0 (numpy, không ghi LR)

**Cần người dùng:** smoke `-m lr` (nhìn ảnh ghép 4 panel của p1).

## Objective

Đo quan hệ sáng của ảnh mẫu và ảnh cần chỉnh (chủ thể ↔ nền, tương phản, hướng sáng, độ rơi nền) và dựng **hai ảnh đích** ngay ở vòng 0: (A) `brightness='keep'` — giữ ánh sáng gốc, chỉ mượn màu; (B) `brightness='match'` — kéo quan hệ sáng theo mẫu mức vừa, **trung vị nền dịch tối đa ±8 L**. Ảnh ghép vòng 0 có panel thứ 4 để người dùng chọn tại điểm dừng duyệt duy nhất. Lựa chọn đi qua `style_feedback(note, brightness, decisions)` của phase 26b — **không thêm tham số `light`** (trùng `brightness`).

## Stories / FR covered

US "chép phong cách" (P1, điểm dừng có 2 phương án); FR-14.

## Việc người dùng phải làm

- Nhìn `spike/out/lr-color/light_p1.jpg` (ảnh ghép 4 panel do test `-m lr` lưu): panel A và B khác nhau thấy được không, B có giữ da tự nhiên không, dòng khoảng lệch in trên panel B có dễ hiểu không; ghi OK/kém vào `eval/results.md`.

## Tasks

1. `server/src/lr_style_mcp/style.py` — `light_relations(lab, alpha)` (hàm thuần): ΔL chủ thể − nền (median từ `zone_stats`), tương phản chủ thể p95−p5, hướng sáng = vector tâm chủ thể → tâm 10% điểm sáng nhất, độ rơi nền = mặt phẳng `lstsq` của L(x,y) trên nền (độ dốc + hướng). Trả dict gọn (≤ 8 số). `light_gap(ref, cur)` = hiệu từng số.
2. `server/src/lr_style_mcp/target.py` — `build_target(..., brightness='match')`: trần dịch trung vị L của vùng nền ±8 (hằng `BACKGROUND_L_CAP = 8`); chủ thể giữ trần ±3 sẵn có.
3. `server/src/lr_style_mcp/server.py` — `style_compare` vòng 0:
   - Dựng ảnh đích A (`keep`) và B (`match`) từ cùng mảng vòng 0, lưu cả hai trong `.style.npz` (`target_keep`, `target_match`); trước duyệt `chroma_de` tính theo A.
   - Kết quả có `light: {reference, current, gap, b_median_shift: {subject, background}}`.
   - `compose_panels([mẫu, hiện tại, đích A, đích B])`, nhãn "A keep light" / "B match light (intended look)"; panel B in một dòng khoảng lệch `light_gap` (vd. "subj−bg ΔL ref 18 / cur 6; bg slope …"). Vòng ≥ 1: 3 panel (đích đang dùng).
4. `server/src/lr_style_mcp/imaging.py` — `compose_panels` nhận 4 panel + nhãn + dòng chữ (PIL `ImageDraw`), giữ chữ ký cũ cho 3 panel.
5. Ghi chú cho skill (31a): chọn B → `brightness='match'` mở khoá `Exposure2012` theo luật cũ; skill chỉ dùng mask (chủ thể, nền, `add_light`) để đạt B, Exposure toàn ảnh chỉ khi người dùng yêu cầu (FR-14).
6. Test `server/tests/test_light.py` (mới) + mở rộng `test_style_compare.py`:
   - `light_relations`: chủ thể sáng hơn nền 20 L → ΔL ≈ 20 ± 1; nguồn sáng trái-trên → hướng đúng ± 15°; nền rơi trái→phải → độ dốc đúng dấu.
   - `build_target(match)`: ảnh mẫu nền sáng hơn 25 L → trung vị nền ảnh đích dịch ≤ 8 L.
   - Fake vòng 0: ảnh ghép 4 panel, `light` đủ khoá, `.style.npz` có `target_keep`, `target_match`; thêm ≤ 400 ms (ảnh 1024).
   - `style_feedback` không nhận tham số `light` (chữ ký); duyệt với `brightness='match'` → ảnh đích đang dùng = `target_match` (phối hợp 26b).

## Files / modules

- `server/src/lr_style_mcp/{style.py, target.py, server.py, imaging.py}`
- `server/tests/{test_light.py (mới), test_style_compare.py}`
- `README.md` (panel A/B)

## Dependencies

Phase 24. (26b đọc `target_keep`/`target_match` để lấy phần L; hai phase cook theo thứ tự nào cũng được, test phối hợp ở phase cook sau.)

## Acceptance criteria

- [ ] `pytest server/tests/test_light.py server/tests/test_style_compare.py -q` xanh; `pytest server/tests -q` xanh.
- [ ] Vòng 0 vẫn ≤ 5.000 ký tự JSON (D7); thêm ≤ 400 ms trên fake.
- [ ] Trên p1 (`-m lr`) và trong test tổng hợp có nền mẫu sáng hơn: **|median L nền đích A − đích B| ≥ 3** và ≤ 8.
- [ ] Người dùng chấm panel A/B của p1 OK (khác nhau thấy được).

## Risks / open questions

- Ảnh đích B chỉ là "dáng dự kiến"; kết quả thật phụ thuộc mask sáng → skill nói rõ khi duyệt.
- Panel thứ 4 làm ảnh ghép lớn hơn → giữ ≤ 200 KB (thu nhỏ trước khi giảm chất lượng).
