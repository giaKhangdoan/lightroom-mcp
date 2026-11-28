# Brainstorm: bộ skill phối màu tự động cho Codex

**Date:** 2026-11-28

## Bối cảnh (E2E phase 21, 2026-11-28)

Codex chép phong cách `14.jpg` → `d14_1.jpg` qua 3 giai đoạn (lần đầu + 2 góp ý). Người dùng: "chưa đạt", nền và ánh sáng trông như chưa xử lý; bảo "đậm hơn" thì Codex tạo mask nền rồi hạ sáng; chưa dùng hết Lightroom (Point Color…).

Bằng chứng từ log Codex (`~/.codex/sessions/2026/11/28/rollout-…01a2226c….jsonl`):
- Mọi chỉnh đều rất nhỏ: HSL ±5–12; mask nền Temp −2…−8, Tint −6…−8, Saturation ±4…8, Highlights −10…−18. **Không lần nào bị `STEP_LIMIT` chặn**: Codex tự chọn nhỏ.
- Nguyên nhân: `rulebook.md` lặp "small/gentle/subtle"; chính `docs/color-knowledge/00_README.md` ghi "chọn thay đổi nhỏ có lý do"; giới hạn bước ±10/±15 gợi ý rằng chỉnh lớn là sai.
- Không có bảng từ ngữ tiếng Việt → thao tác ("đậm", "nhạt", "trầm", "trong", "gắt", "ánh trắng").
- Rulebook ~5K ký tự là bản rút quá mức từ kho kiến thức ~1,9 MB (`docs/color-knowledge/` 14 chương, luồng 12 bước, L01–L24, P01–P20, phân tích ngược 15 bước). Codex đọc một lần, không có quy trình bắt buộc.
- Công cụ thiếu: Calibration không có trong `keys.json`; Point Color (có trong LrC 13.0 trở lên) và Range Mask màu/độ sáng chưa có qua plugin; Tone Curve từng kênh có nhưng không được dạy.
- Ngữ cảnh: 89% → 53% (≈93K token) cho 3 giai đoạn.

## Ideas Explored

1. **Viết lại rulebook dài và cụ thể hơn** (hướng A cũ) — vẫn là đọc một lần, không có pipeline; loại như hướng chính, giữ phần nội dung (sổ công thức, bảng từ ngữ).
2. **Một skill lớn nhiều chế độ** — Codex khó tự chọn chế độ, file dài; loại.
3. **Bộ skill Codex tách theo việc, tự kích hoạt theo mô tả** (`SKILL.md` + `references/`) — chọn.
4. **Nới luật server** (vòng đầu mỗi giai đoạn chỉnh mạnh), **thêm Calibration**, **số đo QC chủ thể** — chọn, đi kèm skill.
5. **Spike Point Color + Range Mask qua SDK** (hướng B cũ) — giữ, ưu tiên P2, làm sau.
6. **Một skill router "lr-color" gọi các skill con** — không cần: Codex tự chọn theo mô tả; ghi lại nếu kích hoạt sai.

## User's Direction

- "Thay vì chỉ cho Codex đọc rulebook… muốn nó là một bộ harness skill giống /brainstorm", nhưng **tự động như pipeline**: đánh giá ảnh mẫu và ảnh cần chỉnh → phân tích (theo quy trình trong bộ kiến thức) → làm → tự đánh giá và điều chỉnh → kết quả cuối "phù hợp nhất và không làm lệch".
- Không chỉ chép phong cách: có skill **sửa lỗi ảnh** (ảnh đục mờ → khử xám; chủ thể phải được thể hiện, không bị làm mờ và tối) và **chỉnh lại theo góp ý**.
- Codex tự gọi skill khi có yêu cầu (không phải gõ `$tên`).
- **Một điểm dừng để duyệt**: chép phong cách dừng ở thẻ phong cách; sửa lỗi ảnh cũng dừng một lần ở danh sách lỗi.

## Open Questions

- Tiêu chí đạt (đề xuất, người dùng chưa chốt): 5 cặp phase 22, ≥ 4/5 đạt, 0/5 chủ thể tối/mờ/kỳ, ≤ 10 phút không tính lúc chờ duyệt.
- Nơi đặt skill: nguồn trong repo + script cài vào `~/.codex/skills/`; phần tài liệu chung dùng chung bằng đường dẫn tương đối hay chép vào từng skill.
- Đo "chủ thể mờ hơn" bằng gì (độ tương phản cục bộ / năng lượng Laplacian trong mask chủ thể so với lúc đầu) và ngưỡng.
- Giới hạn bước vòng đầu nới bao nhiêu (đề xuất HSL/mask ±40, grading sat ±25, WB ±25) mà không mất tác dụng chống dao động.
- Skill sửa lỗi ảnh chạy trong phiên nào (phiên `match_style`/thường, không có khoá sáng) và có cần luật vòng lặp không.

## Risks

- Codex không tự kích hoạt đúng skill, hoặc bỏ qua `references/` → kiểm trong E2E; mô tả skill phải có từ khoá tiếng Việt.
- Nới bước làm Codex chỉnh quá tay (lệch da, cháy màu) → QC bắt buộc trong skill + `style_restore_round`.
- Point Color / Range Mask có thể không ghi được qua SDK 13.0.1 → skill phải chạy tốt khi thiếu chúng.
