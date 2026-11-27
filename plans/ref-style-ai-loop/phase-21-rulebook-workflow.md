# Phase 21 — Bộ luật phối màu, quy trình FR-07, README, E2E Codex

**Cần người dùng:** CÓ (E2E một cặp trên Codex).

## Objective

Cho Codex biết **làm thế nào để phối màu** (FR-05) và **làm theo thứ tự nào** (FR-07), mà không làm phình ngữ cảnh mỗi lượt: bộ luật ≤ ~2.500 token giao một lần (prompt + resource MCP + kèm `style_compare` vòng 0); quy trình ngắn thêm vào `WORKFLOW` (vì vậy có ở `instructions`, prompt, mô tả `compare`/`match_style`) và ở mô tả `style_compare`. README cập nhật. Chạy hết một phiên thật trên Codex.

## Stories covered

US1, US2, US3, US5 (câu `confirm=true`).

## Scenarios covered

S12 (dặn không chạm LR ở vòng 0), S7 (luật da), S6 (luật dừng — phía Codex).

## Việc người dùng phải làm

- Cập nhật server trong Codex (cùng config cũ), mở một client MCP duy nhất.
- Catalog thử, chọn một ảnh của mình; giao cho Codex: "chép phong cách từ `<14.jpg>`".
- Không chạm LR khi Codex chạy; khi Codex báo xong thì chấm một lần, góp ý một câu, để Codex làm tiếp; cuối cùng yêu cầu hoàn tác và đồng ý khi Codex hỏi.
- Gửi lại log/tóm tắt phiên (số vòng, thời gian) để agent ghi `eval/results.md`.

## Tasks

1. `server/src/lr_style_mcp/rulebook.md` (mới, tiếng Anh, ≤ 10.000 ký tự), cô đọng từ `research_notes/` và `docs/color-knowledge/` (không chép nguyên văn, trích ý):
   - Thẻ phong cách: viết ở vòng 0 (3–5 dòng: không khí, nhiệt độ nền, tách ấm/lạnh theo vùng sáng, độ đậm, bảng màu chủ đạo, xử lý chủ thể), đối chiếu mỗi vòng.
   - Thứ tự: cân bằng → phong cách toàn ảnh (WB/grading; `style_draft` nếu có) → vùng (mask background/sky) → hài hoà chủ thể.
   - Chép quan hệ, không chép màu tuyệt đối; tách màu ánh sáng khỏi phong cách; "trầm ≠ tối", không đổi độ sáng trừ khi người dùng yêu cầu.
   - Gam & điểm nhấn (Gurney): màu ngoài gam diện tích nhỏ + vượt nhiều → có thể giữ làm điểm nhấn; diện tích lớn → kéo vào gam (HSL dải đó, Saturation/Hue trong mask, phủ màu nhẹ). **Ghi rõ quyết định** cho từng dòng ngoài gam trong báo cáo cuối.
   - Da (Van Hurkman): hoà da bằng giảm nhẹ bão hoà, ngả highlight theo ánh sáng chung; không đẩy hue da ra ngoài 45–55° (hoặc xa hơn lúc đầu > 4°); `skin.ok=false` → quay lại.
   - Công cụ cho từng việc (WB/grading/HSL/mask local nào), có kèm tên thông số mask phase 14.
   - Biên độ và dừng: theo `STEP_LIMIT`, `caps_hint`, `stop_suggested`, `best_round`; không dùng ΔE tới đích làm đích, ảnh đích chỉ là gợi ý; dùng `style_restore_round` khi vòng sau tệ hơn.
   - Số đo là gợi ý, không ước lượng giá trị Lab/diện tích bằng mắt (ColorBench).
   - Không crop/xoay giữa phiên; không xoá mask vùng; cần thêm `sky` hay vùng khác thì đề nghị người dùng vòng 0 mới, chỉ `restart=true` khi người dùng đồng ý. Gặp `TARGET_CHANGED` có hint ghim ảnh → nhắc người dùng chọn lại ảnh, không tự restart (ghim tự hết hạn 30 phút sau `style_compare` cuối, cùng lúc luật vòng lặp ngừng áp). Hết ngân sách (`ROUND_LIMIT`) vẫn dùng được `style_restore_round` để chốt vòng tốt nhất.
   - Sau vòng 0 lại (`restart=true`), nếu kết quả có `deleted_region_masks` thì báo người dùng những chỉnh mask nào đã mất (tên mask + thông số) và có làm lại hay không.
   - Báo người dùng: tóm tắt đã chỉnh gì, quyết định điểm nhấn, số vòng, thời gian; `revert_last(confirm=true)` chỉ khi người dùng đồng ý; `style_feedback` chỉ khi người dùng góp ý.
2. `server/src/lr_style_mcp/server.py`:
   - Đọc `rulebook.md` một lần; prompt MCP `ref_style_rulebook`, resource `lightroom://ref-style/rulebook`.
   - `style_compare` vòng 0 kèm `rulebook` một lần mỗi phiên (cờ `rulebook_sent` trong `style`); `detail=true` không gửi lại.
   - Hằng `REF_STYLE_WORKFLOW` (≤ 1.200 ký tự, FR-07): `style_compare` (vòng 0) → thẻ phong cách + kế hoạch → `style_draft` (nếu có) → chỉnh toàn ảnh → `style_compare` → mask nền/trời/chủ thể → `style_compare` → hài hoà chủ thể → lặp tới `stop_suggested` → báo người dùng → góp ý → `style_feedback` → tiếp. `match_style` chỉ khi ảnh mẫu có vùng xám. Dặn không chạm LR khi đang `style_compare` vòng 0; `restart=true` chỉ khi người dùng yêu cầu. Nối vào cuối hằng `WORKFLOW` (đường cũ `compare` → `match_style` giữ nguyên chữ, câu `confirm=true` giữ nguyên), nên tự có ở `instructions`, prompt `style_match_workflow`, mô tả `compare` và `match_style`; thêm vào mô tả `style_compare`.
   - Tạo file `rulebook.md` được đóng gói: thêm vào package data trong `server/pyproject.toml` (chỉ dòng cấu hình setuptools, không phụ thuộc mới).
3. `README.md`: mục "Chép phong cách từ ảnh mẫu bất kỳ": cách giao việc cho Codex, ảnh mẫu được import vào collection (không gỡ được trên 13.0.1, cách dọn), không chạm LR ~15–30 s lần đầu mỗi ảnh mẫu, bảng tool mới (`style_compare`, `style_draft`, `style_restore_round`, `style_feedback`), ghim ảnh trong lúc có phiên mở, mỗi mask thêm vài bước History, giới hạn đã biết (ảnh đích chỉ là gợi ý; sky chỉ khi yêu cầu).
4. `server/tests/test_readme.py` + `server/tests/test_style_loop.py` (hoặc test mới nhỏ):
   - `rulebook.md` ≤ 10.000 ký tự; có các mục bắt buộc (style card, skin 45–55, accent, confirm=true, style_feedback).
   - `REF_STYLE_WORKFLOW` có trong `instructions`, prompt, mô tả `compare`, `match_style`, `style_compare`; câu `confirm=true` còn nguyên; `test_workflow_is_exposed_everywhere` cũ vẫn xanh (chỉ mở rộng nếu cần kiểm `style_compare`).
   - `style_compare` vòng 0 có `rulebook`, vòng 1 không; `detail=true` không gửi lại.
   - Mọi mã lỗi mới có trong README (test cũ tự kiểm).
5. Checklist E2E (người dùng chạy, agent ghi `eval/results.md` mục "ref-style E2E"): một cặp (`14.jpg` → ảnh người dùng): số vòng, thời gian, `chroma_de` mỗi vòng, hue da đầu/cuối, quyết định điểm nhấn Codex ghi, vòng góp ý áp dụng được, revert 100% slider + mask, Codex không tự gọi `confirm=true`, không tool call nào bị timeout, `codex --version`.

## Files / modules

- `server/src/lr_style_mcp/{rulebook.md (mới), server.py}`
- `server/pyproject.toml` (package data)
- `README.md`
- `server/tests/{test_readme.py, test_style_loop.py}`
- `eval/results.md`

## Dependencies

Phase 14 (tên thông số mask trong bộ luật), phase 20 (và 19 nếu duyệt).

## Acceptance criteria

- [ ] `pytest server/tests/test_readme.py server/tests/test_style_loop.py -q` xanh (độ dài bộ luật, mục bắt buộc, quy trình ở 3 chỗ, bộ luật chỉ một lần).
- [ ] `pytest server/tests -q` toàn bộ fake xanh.
- [ ] E2E Codex một cặp chạy hết ≤ 10 phút, góp ý áp dụng được, revert 100%, không `confirm=true` tự ý; ghi trong `eval/results.md`.

## Risks / open questions

- Codex có thể không đọc resource/prompt; đường chắc chắn là `rulebook` trong `style_compare` vòng 0.
- Bộ luật dài hơn ngân sách khi viết tiếng Việt; viết tiếng Anh, test giới hạn ký tự.
