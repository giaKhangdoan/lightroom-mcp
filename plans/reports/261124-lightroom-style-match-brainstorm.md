# Brainstorm: AI tự mô phỏng phong cách màu của ảnh mẫu trong Lightroom Classic

**Date:** 2026-11-24

## Ideas Explored

- **A. AI nhìn ảnh rồi đoán thông số** (cách hiện tại): chụp màn hình gửi chat. Dưới 60% giống, vì LLM ước lượng số từ pixel rất kém. **Loại.**
- **B. Đo thống kê → quy ra thông số (tính một lần):** từ histogram, Lab, HSL suy ra Exposure, WB, HSL, Color Grading, Curve. Nhanh, có quy luật rõ, nhưng một lần chưa khớp hẳn vì Lightroom xử lý ảnh không tuyến tính. **Dùng làm điểm khởi đầu.**
- **C. Vòng lặp đo–chỉnh:** đặt thông số → Lightroom xuất preview → đo → chỉnh lại. Chính xác nhất mà vẫn giữ được slider. **Chọn, chạy ở phía server** (không để LLM tự lặp, vì tốn token và lại phải đoán số).
- **D. LUT/Creative Profile:** xuất .cube từ phép chuyển màu. Màu tổng thể sát, nhưng không phải slider, không chỉnh theo vùng. **Không chọn.**
- **E. Mask theo vùng** (Sky/Subject/Background) và so vùng với vùng. **Để P2.**
- **F. Photoshop qua UXP + batchPlay.** **Để P3.**
- **G. Model AI chuyển màu tạo "ảnh của tôi theo phong cách mẫu" làm đích**, rồi kéo slider khớp với đích đó (dùng ΔE được vì cùng nội dung). **Để P2, hướng nâng cấp độ chính xác.**
- **Ngôn ngữ:** Rust/C không làm chính xác hơn. Plugin trong Lightroom bắt buộc Lua. Phần phân tích ảnh viết bằng Python (numpy, opencv, colour-science, scipy).
- **Lightroom bản cloud** không có API cho plugin. **Chỉ làm Lightroom Classic.**

## User's Direction

- Lightroom Classic (bản 2024), làm trước Photoshop.
- Tool phải **tự thao tác và tự chỉnh thông số tới khi giống**, kết quả là slider chỉnh tay tiếp được.
- AI client: Codex, Gemini trước, ChatGPT sau.
- Insight quan trọng nhất của người dùng: *ảnh mẫu chụp nắng vàng nhưng edit ra trắng ngà; ảnh của tôi chụp vàng nhẹ. Không thể thấy "ảnh mẫu vàng" mà kéo thêm vàng, vì sẽ làm ảnh tôi ám vàng.*
  → Phải copy **phong cách phối màu**, không copy ánh sáng hay nội dung cảnh. Từ đó đi đến "dấu vân tay phong cách": đo **kết quả cuối** của các pixel gần trung tính theo từng vùng sáng tối, hình dạng đường cong tông (sau khi cân lại độ sáng), và hành vi của từng dải màu. Không so màu trung bình của cả ảnh.

### Rev 2: sau khi review spec (2026-11-24)

- Review chỉ ra 14 điểm sai. Nghiêm trọng nhất:
  - khoảng 50 thông số không thể tối ưu trong 30 vòng → phần lớn tính bằng công thức, chỉ lặp ≤ 12 thông số;
  - đường cong tông dạng histogram cũng copy nội dung cảnh → chỉ so fade, nén sáng, độ dốc tương phản;
  - ngưỡng chroma tuyệt đối bỏ sót đúng những pixel đang ám màu → dùng X% pixel chroma thấp nhất;
  - nhiều cách kéo slider cho cùng kết quả → thêm phạt độ phức tạp.
- Người dùng: độ sáng tổng thể phải **linh hoạt**. AI phải **nhìn thấy ảnh** (không chỉ đọc số) để quyết định luân phiên: tạo mask, thêm vệt sáng.
  → Thêm `compare`/`view_current` trả về ảnh cho AI; `brightness` do AI chọn; mask AI (Subject/Sky/Background/People) và `add_light` (Radial/Linear) lên P1, phụ thuộc spike SDK.

## Open Questions

- Phiên bản Lightroom Classic chính xác (13.x?). SDK của bản đó có API tạo AI mask (`LrDevelopController.createNewMask`…) không? Câu hỏi này quyết định cách làm P2.
- Thời gian xuất một preview 512px qua `LrExportSession` trên máy người dùng là bao nhiêu? Nó quyết định số vòng lặp làm được trong 60 giây.
- Trọng số các thành phần của dấu vân tay cần tinh chỉnh trên bộ test 10 cặp.
- Chọn model chuyển màu nào cho P2 (hướng G).

## Risks

1. **Dấu vân tay không bắt đúng "phong cách" theo mắt người.** Khoảng cách giảm nhưng người dùng vẫn thấy không giống. Giảm thiểu bằng bộ test 10 cặp chấm bằng mắt, dùng làm thước đo chính.
2. **Xuất preview chậm** (trên 2 giây mỗi vòng) → không đủ vòng lặp trong 60 giây. Giảm thiểu bằng điểm khởi đầu tốt từ B, tối ưu theo nhóm thông số, preview nhỏ.
3. **Các thông số Lightroom tương tác nhau** (Exposure, Highlights, Curve…) → bộ tối ưu dễ kẹt ở cực tiểu cục bộ hoặc đẩy slider ra giá trị cực đoan. Giảm thiểu bằng cách tối ưu theo từng nhóm và giới hạn biên độ hợp lý.
