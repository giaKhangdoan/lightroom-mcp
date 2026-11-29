# Phase 26b — Cổng duyệt và ảnh đích dựng lại từ bảng tương ứng đã duyệt

**Cần người dùng:** chạy một lệnh đo trên `.style.npz` thật của p1/p2 (do smoke phase 26 lưu) và xác nhận bảng quyết định mẫu; không cần chỉnh ảnh.

## Objective

1. **Cổng duyệt phía server** (thay cho tham số `light`): trong phiên style, mọi tool ghi trả `NEEDS_APPROVAL` tới khi Codex gọi `style_feedback(note, brightness, decisions)` sau khi người dùng duyệt. Lời gọi này đặt `state['approved']`, đặt lại đồng hồ giai đoạn (thời gian chờ duyệt không tính vào 570 s, D4) và chọn phương án ánh sáng qua `brightness` (`keep` = A, `match` = B).
2. **Ảnh đích = bảng đã duyệt** (sửa nguyên nhân chính của "ám màu chủ đạo"): `build_target` hiện ghép cả nền hiện tại với cả nền mẫu như một phân bố (`target.py:64-80`). Sau duyệt, a*b* của ảnh đích chỉ dịch trên **chi tiết đã ghép có quyết định `match`/`adjust`**, về phía chi tiết mẫu đã ghép, cường độ có trần; chi tiết `only_target`, `keep`, `skip`, da giữ như lúc đầu. `chroma_de`, `best_round`, `style_draft` tự theo ảnh đích mới (cùng đọc `archive['target']`).
3. **Khớp lại sau `restart=true` cùng ảnh** (vd. sau xoay, phase 28): dòng quyết định khoá theo `key` (vai trò + dải màu + hạng sáng, phase 26) + mô tả, không theo `id`; server ánh xạ lại, giữ `approved`; Codex khớp lại im lặng những dòng không ánh xạ được, không dừng lần hai.

## Stories / FR covered

US "chép phong cách" (dừng một lần), US "so từng chi tiết" (0/5 ám màu chủ đạo); FR-02 (điểm dừng), FR-11, FR-12, FR-14 (chọn phương án), FR-15 (restart).

## Việc người dùng phải làm

- Sau smoke phase 26 (đã lưu `.style.npz` của p1, p2): mở `eval/decisions_p1.json`, `eval/decisions_p2.json` agent soạn từ ảnh chi tiết đánh số (mỗi dòng: `key`, mô tả, `match`/`adjust`/`keep`/`skip`), sửa cho đúng ý mình (như khi duyệt thật), rồi chạy `python eval/run_eval.py target-check p1 p2`; gửi lại bảng trước/sau.

## Tasks

1. `server/src/lr_style_mcp/server.py` — cổng duyệt:
   - Vòng 0 (phiên mới hoặc `restart=true` sang ảnh khác): `state['approved'] = False`. `restart=true` cùng ảnh: giữ `approved`, `decisions`, `brightness`.
   - Helper `check_approval(found)` gọi trong mọi tool ghi khi ảnh có phiên style mở (`latest_style_open`): `lr_set_settings`, `match_style`, `mask_create/set/delete`, `mask_range`, `mask_person`, `add_light`, `mask_environment`, `skin_guard`, `style_draft`, `style_restore_round` → `NEEDS_APPROVAL` (hint: "show the style card and correspondence table, wait for the user, then call style_feedback(note, brightness, decisions)"). `revert_last` **không** bị chặn.
   - `style_feedback(note, brightness=None, decisions=None, strength=None, confirm=False)`: khi chưa duyệt → `decisions` bắt buộc (danh sách `{key, description, decision, ref_key?, lch?}`; `decision` ∈ `match|adjust|keep|skip`; `adjust` cho chi tiết `only_target` cần `lch` đích do Codex chọn theo thẻ phong cách), kiểm hợp lệ, đặt `approved=True`, `approved_at`, `stage_started_at = last_compare_at = now`, `brightness`, dựng ảnh đích (task 2). Khi đã duyệt → hành vi góp ý cũ; `decisions` (nếu có) cập nhật bảng và dựng lại ảnh đích.
   - Không có tham số `light`.
2. `server/src/lr_style_mcp/target.py` — `approved_target(start_lab, labels, cur_elements, ref_elements, decisions, light_l)`:
   - a*b* = start + Σ (mask chi tiết, làm mềm biên `gaussian_filter` σ 2 px) × s × (ab median chi tiết mẫu đã ghép − ab median chi tiết hiện tại) (hoặc − tới `lch` đích với `adjust` không có cặp); s = 0,6 cho `match`, 0,35 cho `adjust`, |Δab| mỗi chi tiết ≤ 15; chủ thể ≤ 0,3; **da luôn giữ**.
   - Không có dòng nào khác đổi a*b*; không có fallback.
   - L lấy từ `build_target(..., brightness)` (đường L sẵn có, trần nền ±8 L của phase 27 khi đã có).
   - Lưu `target` mới + `decisions` (theo `key`) vào `.style.npz`/file phiên.
3. `server/src/lr_style_mcp/server.py` — `style_compare` với `restart=true` cùng ảnh: sau khi tách chi tiết mới, ánh xạ `decisions` theo `key`; dòng không ánh xạ được → `decisions_unmatched` trong kết quả; dựng lại ảnh đích ngay với các dòng còn khớp. `neutral_cast` (25a) nhận `exclude` = mask chi tiết `match`/`adjust`.
4. `eval/run_eval.py target-check <pair…>`: đọc `.style.npz` thật + `eval/decisions_<pair>.json` → median |Δab(target − start)| trên chi tiết `keep`/`skip`/`only_target` không `adjust`, cho ảnh đích cũ (`build_target`) và mới (`approved_target`) → bảng vào `eval/results.md`.
5. `README.md`: mã lỗi `NEEDS_APPROVAL`, chữ ký `style_feedback`, ý nghĩa `decisions`; `pytest server/tests/test_readme.py -q`.
6. Test `server/tests/test_approval.py` (mới) + `server/tests/test_target.py`:
   - Ghi trước duyệt: sau vòng 0, `lr_set_settings`, `mask_create`, `style_draft`, `add_light` → `NEEDS_APPROVAL`, `get_settings` không đổi; `revert_last` vẫn chạy.
   - Chờ lâu: giả lập +600 s (monkeypatch `time.time`) rồi `style_feedback(note, 'keep', decisions)` → ghi được; đồng hồ giai đoạn bắt đầu từ lúc duyệt (`check_round_limit` không báo `ROUND_LIMIT`).
   - +31 phút: `style_feedback` vẫn tiếp phiên mới nhất của ảnh và duyệt được; phiên đã `done` → `NO_STYLE_SESSION` (skill xử lý bằng `restart=true`, test chữ ở 31a).
   - `decisions` sai (`decision` lạ, `key` không tồn tại) → `INVALID_ARGUMENT`.
   - "Tường vàng" đối ứng phase 24: ảnh mẫu nền vàng 70%, ảnh hiện tại nền xám + cây; quyết định: sàn `match`, cây `keep`, tường hiện tại `keep` → median |Δab| trên tường/cây ≤ 1 (code cũ > 5), sàn dịch đúng hướng; da Δab ≤ 0,5.
   - Restart cùng ảnh sau `CropAngle` (fake xoay `toy_render`, phase 28; trước đó: xoay bằng `scipy.ndimage.rotate` trên scene): `approved` giữ, ≥ 90% dòng `decisions` ánh xạ lại theo `key`, `decisions_unmatched` liệt kê phần còn lại; tool ghi không bị `NEEDS_APPROVAL`.
   - `style_draft` sau duyệt dùng ảnh đích mới (fake: không có key HSL của dải chỉ thuộc chi tiết `keep`).

## Files / modules

- `server/src/lr_style_mcp/{server.py, target.py}`
- `server/tests/{test_approval.py (mới), test_target.py, test_style_loop.py, test_draft.py, fake_plugin.py}`
- `eval/run_eval.py`, `eval/decisions_p1.json`, `eval/decisions_p2.json` (mới), `eval/results.md`, `README.md`

## Dependencies

Phase 24, 25a, 26. D1 (phần ảnh đích; nếu D1 bị từ chối chỉ làm cổng duyệt + khớp lại).

## Acceptance criteria

- [ ] `pytest server/tests/test_approval.py server/tests/test_target.py -q` xanh (gồm ghi trước duyệt bị từ chối, +600 s ghi được, +31 phút, "tường vàng" ≤ 1, restart giữ bảng).
- [ ] `pytest server/tests -q` xanh.
- [ ] Trên `.style.npz` **thật** của p1 và p2: median |Δab(target − start)| trên chi tiết không ghép / `keep` ≤ 1 với ảnh đích mới; bảng trước (ảnh đích cũ) / sau ghi trong `eval/results.md`.
- [ ] Dựng ảnh đích lúc duyệt ≤ 300 ms (ảnh 512, đo trong test).

## Risks / open questions

- Quyết định "khớp" tràn lan vẫn có thể ám màu → cường độ có trần, skill bắt ghi lý do từng dòng, QC `neutral_cast` trên phần còn lại.
- Cổng duyệt chặn cả chỉnh tay qua tool khi người dùng muốn bỏ qua duyệt → người dùng nói "duyệt", Codex gọi `style_feedback` với bảng hiện có.
