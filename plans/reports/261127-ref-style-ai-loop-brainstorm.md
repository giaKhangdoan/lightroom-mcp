# Brainstorm: Chép phong cách từ ảnh mẫu bất kỳ (ảnh đã xuất, không vùng xám) bằng vòng lặp AI nhìn ảnh

**Date:** 2026-11-27

## Bối cảnh
- `match_style` hiện đo phong cách bằng tint của pixel trung tính (bin L45–L75). Ảnh mẫu không có vật xám → `no_comparable_bins`, không làm gì.
- LR thật: `14.jpg` làm mẫu cho 5 ảnh Huế → 5/5 dừng, 0 slider. Ảnh đẹp trên mạng thường tối, đậm màu, không có vật xám, không có XMP `crs:` → đây là **trường hợp chính** của người dùng, không phải ngoại lệ.
- Tune pairs (ảnh mẫu tổng hợp): khoảng cách tint tuyệt đối bị nội dung chi phối; tool kéo quá tay (bão hoà 40, Tint +67).

## Ideas Explored
- **A. Thống kê màu theo vùng sáng (LCh mọi pixel)** + optimizer khớp số đo. Không cần vật xám; dễ chép màu nội dung.
- **B. Nới "vật xám" thành "pixel ít màu nhất"** (trung tâm bảng màu chủ quan, Gurney). Ít code nhất; sai nhiều với ảnh tối/đậm màu. Loại.
- **C. Khớp theo nhóm màu (HSL)**: lá ngả olive, trời ngọc… — chính là "màu nền" người dùng muốn; fingerprint đã đo 8 band.
- **D. Theo vùng bằng AI mask** (Subject/Sky/Background): nền theo mẫu, người giữ gần gốc. Người dùng chủ động đề xuất "tạo mask riêng cho từng vùng".
- **E. AI (Codex) nhìn ảnh và quyết**, lặp nhiều vòng; tool đưa số đo làm gợi ý. → **Hướng được chọn**.
- **E2. Bản nháp tự động** từ số đo trước khi Codex tinh chỉnh. Để sau, chỉ làm nếu E1 cần quá nhiều vòng.
- Tách vùng trên ảnh mẫu: nhờ AI mask của Lightroom (import tạm ảnh mẫu, render có/không mask) vs model tách nền offline (~170 MB, thêm phụ thuộc).

## User's Direction
- "Thường là tất cả, nhưng chủ yếu là **tông màu chung**" — ví dụ `13.jpg` (cổ kính, trầm) → `IMG_9891.png` (Đông Á xanh tối lạnh): chép **màu tổng thể và background**; "người, da, áo quần sẽ không ảnh hưởng quá nhiều".
- "Có thể tạo mask riêng cho từng vùng để tinh chỉnh."
- "Trầm hơn không có nghĩa làm ảnh tối hơn… trầm là phong cách tổng thể" → **giữ độ sáng** ảnh người dùng.
- "Muốn Codex có thể nhìn thấy được ảnh và tinh chỉnh nhiều lượt cho tới ưng nhất (màu tổng thể gần giống ảnh ref mà chủ thể không bị quá kì)."
- "1 ảnh chỉnh từ 5–10 phút là được; tôi là người sẽ chấm cuối cùng."
- "**Cái quan trọng là làm sao để phối màu.**"

## Open Questions
- Cách lấy vùng người/nền trên ảnh mẫu: AI mask của Lightroom (import tạm) hay heuristic màu da? (plan quyết sau khi spike thời gian và độ tin cậy).
- Các thông số local nào của mask đọc/ghi được qua SDK LrC 13.0.1 ngoài bộ hiện có (Hue, Color/tint overlay, Whites/Blacks)? Cần spike.
- Bộ "luật phối màu" cho Codex lấy từ `research_notes/` + `docs/color-knowledge/` cô đọng cỡ nào để vừa ngữ cảnh model.

## Risks
- Codex tự kéo slider theo cảm tính → lặp vô hạn hoặc làm quá tay; cần luật dừng và giới hạn biên độ mỗi vòng.
- Nhiều mask làm render chậm (14 mask → ~34 s/compare); giữ ≤ 3–4 mask/ảnh.
- Chép màu nội dung của ảnh mẫu (tường vàng, lá) thành ám màu trên chủ thể; cần guard da và quy tắc "nền theo mẫu, người hoà nhẹ".

## Vòng brainstorm 2
- Hướng mới: **F** ảnh đích cùng cảnh (chuyển màu cổ điển làm "đáp án nháp" + ΔE tới đích làm tín hiệu hội tụ); **G** bảng màu trực quan; **H** ảnh chỉ có màu (P2); **I** thẻ phong cách cố định; **J** nhiều ảnh mẫu (P3); **K** người dùng chọn phương án giữa chừng (bỏ); **L** áp cho cả bộ (bỏ).
- Người dùng: "cho Codex làm từ đầu tới cuối, rồi tôi sẽ chấm 1 lần, nếu có thay đổi thì làm tiếp"; "tinh chỉnh ảnh lẻ thôi".
- Người dùng: không cần giữ nguyên người/da; **Codex đánh giá chủ thể có hợp tổng thể không** — vd. phong cách Đông Á xanh lạnh mà áo đỏ rực thì giảm rực, ngả nhẹ hoặc phủ màu. → luật gam màu/điểm nhấn (Gurney) + hoà da (Van Hurkman), da vẫn có guard.
