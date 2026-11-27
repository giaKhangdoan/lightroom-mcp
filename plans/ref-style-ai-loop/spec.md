# Spec: Chép phong cách từ ảnh mẫu bất kỳ bằng vòng lặp AI nhìn ảnh, phối màu theo vùng

**Date:** 2026-11-27
**Status:** Ready

---

## Problem Statement
Người dùng lấy một ảnh đẹp bất kỳ trên mạng (đã xuất, không có thông số gốc, thường tối/đậm màu, không có vật xám) làm mẫu và muốn **một ảnh lẻ** của mình mang cùng không khí màu. Tool hiện chỉ khớp được khi ảnh mẫu có vùng trung tính, nên với ảnh thật như `14.jpg` nó không làm gì (5/5 ảnh, 0 slider).

---

## User Stories

- **[P1]** Là người chỉnh ảnh, tôi đưa một ảnh mẫu bất kỳ và chọn ảnh của mình; Codex tự làm **từ đầu tới cuối** (nhìn, phối màu, chỉnh nhiều vòng) rồi báo tôi chấm một lần.
  Accepted when: trên 5 cặp ảnh thật, người dùng chấm "không khí màu giống ảnh mẫu, tổng thể hài hoà, chủ thể tự nhiên" cho ≥ 4/5 cặp; mỗi ảnh ≤ 10 phút từ lúc giao tới lúc Codex báo xong.
- **[P1]** Là người chỉnh ảnh, khi tôi chưa ưng và góp ý ("nền còn xanh quá", "áo đỏ vẫn chói"), Codex làm tiếp từ trạng thái hiện tại theo góp ý.
  Accepted when: một vòng góp ý được Codex áp dụng mà không mất phần đã chỉnh, và vẫn hoàn tác được về ảnh gốc.
- **[P1]** Là người chỉnh ảnh, tôi muốn Codex **tự đánh giá chủ thể có hợp tổng thể không** (vd. áo đỏ rực trong phong cách Đông Á xanh lạnh) và chỉnh nhẹ (giảm rực, ngả màu, phủ nhẹ) khi cần — nhưng da không bị kỳ.
  Accepted when: trên 5/5 cặp, góc màu da nằm trong 45–55° (Lab) hoặc không xa khoảng đó hơn lúc đầu quá 4°, và người dùng không đánh dấu "chủ thể kỳ"; với màu lệch khỏi bảng màu mẫu, Codex ghi rõ quyết định giữ làm điểm nhấn hay kéo vào bảng màu.
- **[P1]** Là Codex, tôi cần thấy rõ hai ảnh khác nhau về phối màu ở đâu để quyết định, không phải đoán.
  Accepted when: `compare` trả số đo phối màu + bảng màu + ảnh đích cho cả hai ảnh, kể cả khi ảnh mẫu không có vật xám.
- **[P1]** Là người chỉnh ảnh, tôi muốn hoàn tác toàn bộ (slider + mọi mask Codex tạo) bằng một lệnh.
  Accepted when: `revert_last` khôi phục 100% slider và mask trên 5/5 cặp, kể cả sau vòng góp ý.
- **[P2]** Bản xem "chỉ có màu" (bỏ sáng tối) cho Codex; bộ tối ưu tự động chạy tới ảnh đích (ΔE cùng cảnh) làm bản nháp đầu nếu Codex cần > 8 vòng.
- **[P3]** _(ngoài phạm vi)_ nhiều ảnh mẫu một lúc; áp cho cả bộ ảnh; chép bố cục/ánh sáng; Photoshop.

---

## Functional Requirements

1. FR-01 **Số đo phối màu không cần vật xám**, trên mọi pixel, cho ảnh mẫu và ảnh hiện tại, theo 3 vùng sáng: trung tâm bảng màu chủ quan mỗi vùng (a*, b*), độ lệch giữa các vùng (split ấm/lạnh), độ đậm màu (chroma trung vị, P90), nhóm màu ưu thế (8 band: hue, chroma, lightness, diện tích). Độ sáng/tương phản chỉ để tham khảo, mặc định không chép ("trầm ≠ tối").
2. FR-02 **Theo vùng ảnh**: nền vs chủ thể (và trời nếu có) cho cả hai ảnh, **tách bằng AI mask của chính Lightroom**: ảnh mẫu được chép vào thư mục riêng (đặt tên theo hash), import một lần vào collection "Style Match – references" của catalog đang mở và dùng lại lần sau (LrC 13.0.1 không cho plugin gỡ ảnh khỏi catalog; người dùng tự dọn collection khi muốn). Lần đầu với mỗi ảnh mẫu, plugin tạm chọn ảnh mẫu trong Develop (~10 s) để tạo mask Subject/Sky, render có/không chỉnh trong mask lấy bản đồ vùng, rồi chọn lại đúng ảnh của người dùng; bản đồ vùng được lưu cache theo hash. Kèm độ tin cậy.
3. FR-03 **Bảng màu & gam màu (Gurney)**: 6–8 màu chủ đạo mỗi ảnh kèm tỉ lệ diện tích, vẽ thành dải màu trong ảnh `compare`; gam màu của ảnh mẫu trên mặt phẳng a*b*; liệt kê màu của ảnh hiện tại **nằm ngoài gam mẫu** (vùng, diện tích, đậm cỡ nào, thuộc nền hay chủ thể) để Codex quyết: giữ làm điểm nhấn nhỏ hay kéo vào gam (HSL band, Saturation/Hue trong mask, phủ màu nhẹ).
4. FR-04 **Ảnh đích cùng cảnh**: chuyển màu cổ điển (phân bố Lab theo vùng sáng, theo nền/chủ thể) từ ảnh mẫu sang ảnh của người dùng, chỉ để làm hướng dẫn nhìn; `compare` hiện ảnh đích và ΔE2000 trung bình giữa ảnh LR hiện tại và ảnh đích (theo vùng) làm tín hiệu hội tụ mỗi vòng. Không áp ảnh đích vào Lightroom.
5. FR-05 **Bộ luật phối màu cho Codex** (prompt/resource MCP, ≤ ~3k token) cô đọng từ `research_notes/` + `docs/color-knowledge/`: thẻ phong cách (viết ở vòng đầu, đối chiếu mọi vòng); thứ tự cân bằng → phong cách → vùng → hài hoà chủ thể; chép quan hệ, không chép màu tuyệt đối; tách ánh sáng khỏi phong cách; luật gam màu và điểm nhấn; hoà da (giảm nhẹ bão hoà, ngả highlight theo ánh sáng chung) nhưng không đẩy da khỏi khoảng tự nhiên; công cụ cho từng việc; giới hạn biên độ mỗi vòng; luật dừng (ΔE tới đích không còn giảm, thẻ phong cách đạt, hết ngân sách).
6. FR-06 Mask local hỗ trợ thêm **mọi thông số local mà LrC 13.0.1 cho đọc/ghi qua SDK** (quyết định người dùng: dùng đúng những gì Lightroom làm được), ưu tiên Hue, Whites/Blacks, phủ màu; spike liệt kê danh sách thật.
7. FR-07 Quy trình `style_match_workflow` mới: `compare` → thẻ phong cách + kế hoạch → chỉnh toàn ảnh → `compare` → mask nền/trời/chủ thể → `compare` → hài hoà chủ thể → lặp tới khi dừng → báo người dùng (tóm tắt đã chỉnh gì, quyết định điểm nhấn) → nhận góp ý và làm tiếp. `match_style` vẫn dùng khi ảnh mẫu có vùng xám.
8. FR-08 Giữ ràng buộc: độ sáng mặc định giữ nguyên; ≤ 25 slider toàn ảnh; ≤ 4 mask/ảnh; mọi ghi qua phiên có snapshot + revert; `revert_last(confirm=true)` chỉ khi người dùng đồng ý.

---

## Non-Functional Requirements

- Performance: số đo FR-01..03 cho ảnh 512 px ≤ 300 ms; ảnh đích ≤ 1 s; một vòng `compare` ≤ 15 s với ≤ 4 mask; cả phiên ≤ 10 phút/ảnh.
- An toàn: chỉ catalog trong allowlist; `MaskGroupBasedCorrections` chỉ qua `masks_write`; không thêm phụ thuộc > 50 MB trừ khi plan chứng minh cần.
- Ngữ cảnh model: bộ luật + số đo một vòng ≤ ~4k token; ảnh `compare` ≤ 200 KB.

---

## Success Criteria

- [ ] Người dùng chấm một lần (bằng mắt) ≥ 4/5 cặp thật "không khí màu giống mẫu, hài hoà, chủ thể tự nhiên".
- [ ] ≤ 10 phút/ảnh trên 5/5 cặp; số vòng và ΔE-tới-đích mỗi vòng được ghi lại.
- [ ] Da: 45–55° hoặc không xa hơn lúc đầu quá 4° trên 5/5 cặp.
- [ ] `compare` trả số đo + bảng màu + ảnh đích cho 5/5 ảnh mẫu, gồm `14.jpg` và `13.jpg`.
- [ ] Vòng góp ý: áp dụng được trên ≥ 1 cặp thật mà không mất phần đã chỉnh.
- [ ] `revert_last` khôi phục 100% slider + mask trên 5/5 cặp; không còn mask thừa.
- [ ] Codex không tự gọi `revert_last(confirm=true)` khi chưa được đồng ý.

---

## Out of Scope

- Nhiều ảnh mẫu, áp cho cả bộ ảnh (chỉ ảnh lẻ).
- Chép độ sáng/tương phản theo mẫu (trừ khi người dùng yêu cầu rõ).
- Chép bố cục, hướng sáng, hiệu ứng quang học, thay trời.

---

## Assumptions

- Codex nhìn được ảnh `compare` trực tiếp (D4) và chịu được phiên 5–10 phút nhiều tool call.
- AI mask Subject/Sky/Background của LrC 13.0.1 đủ tốt trên ảnh của người dùng (phase 08).
- Số đo và ảnh đích là gợi ý; quyết định là mắt Codex, chấm cuối là người dùng.

---

## Decisions

- Tách vùng trên ảnh mẫu: dùng AI mask của Lightroom; ảnh mẫu giữ trong collection "Style Match – references" (không gỡ được trên 13.0.1). — người dùng, 2026-11-27
- Thông số mask: dùng những gì SDK Lightroom 13.0.1 cho phép, spike xác nhận. — người dùng, 2026-11-27
