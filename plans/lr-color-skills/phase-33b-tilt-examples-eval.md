# Phase 33b — E2E riêng: cân bằng (3 ảnh nghiêng) và ví dụ người dùng

**Cần người dùng:** CÓ (chạy Codex trên LR thật).

## Objective

Kiểm phần P2 cân bằng/crop (FR-15) và phần ví dụ người dùng (FR-17) tách khỏi E2E 5 cặp, để 33 không bị chặn bởi 28/30.

## Stories / FR covered

US "cân bằng/crop" (P2); US "da tự nhiên" (P1, phần học từ ví dụ); FR-15, FR-17.

## Việc người dùng phải làm

- **Cân bằng (3 ảnh trong `eval/tilt_cases.json`):** mỗi ảnh một phiên Codex mới: "chép phong cách ảnh `<một ảnh mẫu bất kỳ>` sang ảnh đang chọn" hoặc "sửa ảnh này". Xác nhận Codex đề xuất xoay (độ, trục) trong thẻ/danh sách duyệt; duyệt; ảnh thẳng sau duyệt, Codex **không dừng lần hai** sau `restart=true`; crop bố cục chỉ được đề xuất bằng lời. Hoàn tác, đồng ý khi Codex hỏi; xác nhận ảnh về như cũ (cả góc xoay).
- **Ví dụ:** yêu cầu Codex "học ví dụ của tôi" (gọi `style_examples` một lần); đọc `examples-summary.md`; chạy lại một cặp có người (p1) và chấm: da/chủ thể có gần cách mình xử lý hơn lần chạy ở phase 33 không (có/không + ghi chú).

## Tasks

1. `eval/run_eval.py ref-style-summary`/`fix-summary`: thêm cột `tilt_deg`, `tilt_truth`, sai số, `CropAngle` đã ghi, có restart, `decisions_unmatched` sau restart.
2. `eval/results.md` mục "lr-color-skills E2E – cân bằng/ví dụ".

## Files / modules

- `eval/{run_eval.py, results.md, tilt_cases.json}`
- `server/tests/test_eval.py`

## Dependencies

Phase 28, 30, 32 (và 33 cho đối chiếu p1).

## Acceptance criteria

- [ ] `pytest server/tests/test_eval.py -q` xanh (cột mới).
- [ ] 3/3 ảnh nghiêng: phát hiện với sai số ≤ 0,5°, đề xuất trong thẻ duyệt, áp sau duyệt, đúng một điểm dừng (không dừng sau restart); crop bố cục không tự áp.
- [ ] `revert_last` 100% (kể cả `CropAngle`/Upright) 3/3.
- [ ] `examples-summary.md` được skill đọc trong lượt p1 (log đọc file); người dùng ghi nhận xét so với phase 33.

## Risks / open questions

- S2 NO-GO → tiêu chí "áp sau duyệt" đổi thành "người dùng tự xoay theo đề xuất, Codex `restart=true`".
