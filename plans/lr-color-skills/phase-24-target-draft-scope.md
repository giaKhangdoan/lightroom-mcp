# Phase 24 — Bỏ fallback `all_ref`, bản nháp không chạm da

**Cần người dùng:** quyết định **D1** trước khi cook (sửa dòng Out of Scope của spec); smoke `-m lr` một lần.

## Objective

Gỡ hai nguồn phụ gây "ám màu" và "da bị kéo": (1) `build_target` dùng phân bố toàn ảnh mẫu (`all_ref`) khi ô của ảnh mẫu thiếu (ở phase 22 chỉ kích hoạt trên vài ô **chủ thể**); (2) `style_draft` ghi slider toàn ảnh rơi lên da. Nguồn chính — cả nền hiện tại bị ghép với cả nền mẫu như một phân bố (`target.py:64-80`) — được xử lý ở **phase 26b** (ảnh đích dựng lại từ bảng tương ứng đã duyệt); phase này không viết lại MKL.

## Stories / FR covered

US "so từng chi tiết" (P1), US "da tự nhiên" (P1); FR-12, FR-13.

## Việc người dùng phải làm

- Trả lời D1 (đồng ý/không) — ghi vào `plan.md` mục "Cần người dùng duyệt" và sửa dòng Out of Scope của `spec.md` nếu đồng ý.
- Smoke: chọn d14_1, chạy `pytest server/tests/test_draft.py -m lr -q`; nhìn ảnh sau bản nháp: da không đổi màu thấy được so với trước.

## Tasks

1. `server/src/lr_style_mcp/target.py` — `build_target`:
   - Khi `ref_regions is not None` và ô (vùng × vùng sáng) của ảnh mẫu dưới `MIN_PIXELS`/`MIN_AREA`: **không đổi** a*b* ô đó (bỏ `all_ref` cho trường hợp này), thêm `'<vùng>:<ô>'` vào `skipped` (đổi tên key `fallback` → `skipped`).
   - Phần L (`distribution`): vùng thiếu ở ảnh mẫu → giữ L (bỏ `rw = np.ones`).
   - Giữ nguyên nhánh `ref_regions is None` (không có bản đồ vùng).
2. `server/src/lr_style_mcp/server.py` — `compact_target_info`: `fallback` → `skipped`.
3. `server/src/lr_style_mcp/server.py` — `style_draft` + `server/src/lr_style_mcp/match.py`:
   - Khi ảnh có da (`state['skin_start'] is not None`): bỏ khỏi `values` các key rủi ro da — `ColorGradeMidtone*`, `ColorGradeHighlight*`, `ColorGradeGlobal*`, `SplitToningHighlight*`, HSL `Red/Orange/Yellow` (Hue/Sat/Lum), `RedHue`, `RedSaturation`; trần |ΔTemperature|, |ΔTint| (incremental) ≤ 8 so với hiện tại. Danh sách trong hằng `SKIN_RISKY_KEYS` (25a dùng lại).
   - Key bị bỏ ghi vào `skipped` với lý do `skin_risky`.
4. Test:
   - `server/tests/test_target.py` — **đường thực sự chạy ở phase 22**: ảnh mẫu có vùng `subject` nhưng chủ thể mẫu không có pixel vùng sáng `highlight` (ô `subject:highlight` dưới ngưỡng), ảnh hiện tại có chủ thể sáng → ô đó của ảnh đích có a*b* = ảnh hiện tại (|Δ| < 0,01), `skipped` chứa `subject:highlight`; trên code cũ ô này bị kéo về `all_ref` (ghi số thật trong docstring). Ảnh mẫu đủ vùng → hành vi cũ (test cũ xanh, sửa tên `fallback`).
   - Test "tường vàng" ghi **hành vi hiện tại** làm mốc: ảnh mẫu nền vàng 70%, ảnh hiện tại nền xám/xanh → Δb* trung vị nền của ảnh đích `build_target` (đường ghép nền↔nền) > 5 (ghi số); test này đánh dấu "được sửa ở 26b" và 26b có test đối ứng ≤ 1.
   - `server/tests/test_draft.py`: ảnh có da → `settings` không có key nào trong `SKIN_RISKY_KEYS`; |ΔTemp/Tint| ≤ 8; ảnh không da → hành vi cũ.
   - `-m lr` (d14_1): median ΔC da sau bản nháp ≥ −10%, |Δh| da ≤ 3°.

## Files / modules

- `server/src/lr_style_mcp/{target.py, server.py, match.py}`
- `server/tests/{test_target.py, test_draft.py}`

## Dependencies

Quyết định D1. Không phụ thuộc phase khác.

## Acceptance criteria

- [ ] `pytest server/tests/test_target.py server/tests/test_draft.py -q` xanh, gồm test ô `subject:highlight`, test mốc "tường vàng", test `SKIN_RISKY_KEYS`.
- [ ] `pytest server/tests -q` toàn bộ fake xanh.
- [ ] Không còn `all_ref` được dùng khi `ref_regions` có giá trị (đọc code + test).
- [ ] `-m lr` trên d14_1: da ΔC ≥ −10%, |Δh| ≤ 3°, `revert_last` 100%.

## Risks / open questions

- Phase này một mình **không** chữa ám màu chủ đạo trên nền (test mốc ghi rõ); phải có 26b.
- `zone_distance` đổi số; `best_round` so trong cùng phiên nên không ảnh hưởng.
