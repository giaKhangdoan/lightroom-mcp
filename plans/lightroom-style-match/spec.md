# Spec: Lightroom Style Match MCP

**Date:** 2026-11-24
**Status:** Draft (rev 2: thêm review 14 điểm, AI nhìn được ảnh, mask và vệt sáng)

---

## Rev 3: thu hẹp phạm vi (quyết định A, 2026-11-25)

Đo trên harness trung thực cho thấy đặc trưng tông, bão hoà, fade và HSL tuyệt đối bị nội dung cảnh chi phối (T2 = 8,1). Vì vậy:
- **Máy tự khớp** chỉ phần tông màu theo vùng sáng (Temp/Tint, Color Grading). Đây là phần đã chứng minh được: 0,51/0,75 Δab.
- **Tông, bão hoà, fade, HSL:** lấy từ XMP `crs:` của ảnh mẫu nếu có. Nếu không có, AI nhìn `compare` và `hints` rồi đề xuất.
- **Giới hạn đã biết:** ảnh không có bề mặt trung tính thì đo tông màu có thể sai.

Chi tiết ở plan.md, mục "Quyết định phạm vi A". Các FR bên dưới đọc theo phạm vi này.

## Problem Statement

Hiện nay, muốn copy phong cách màu của một ảnh trên mạng thì phải gửi ảnh cho AI rồi để nó đoán thông số. Cách này giống dưới khoảng 60%. Lý do: LLM ước lượng số từ pixel rất kém, và nó so màu trung bình nên copy luôn cả ánh sáng và nội dung cảnh, khiến ảnh bị ám màu.

Cần một MCP server cho AI client (Codex, Gemini) làm hai việc **luân phiên** trong Lightroom Classic:
1. **Máy tự đo và tự kéo slider toàn ảnh** cho tới khi mang đúng phong cách phối màu của ảnh mẫu, mà không copy ánh sáng hay nội dung cảnh.
2. **AI nhìn ảnh** (ảnh mẫu đặt cạnh ảnh đang chỉnh) để quyết định tạo mask, chỉnh theo vùng, và thêm vệt sáng. Sau mỗi bước, AI nhìn lại ảnh và tiếp tục.

**Chia việc:** con số để máy tính. Phần hiểu nội dung ảnh (trời, người, nguồn sáng, độ sáng tổng thể có phải là "phong cách" hay không) để AI quyết định dựa trên những gì nó nhìn thấy.

---

## User Stories

- **[P1]** Là người chỉnh ảnh, tôi muốn đưa một ảnh mẫu (file ảnh/screenshot) cho AI và bảo "làm ảnh đang mở giống style này", để Lightroom tự kéo slider toàn ảnh mà tôi không phải chỉnh tay.
  Accepted when: `match_style(reference_path)` trên ảnh đang chọn → slider trong Lightroom thay đổi; trả kết quả trong ≤ 45 giây kèm khoảng cách dấu vân tay trước/sau.

- **[P1]** Là người chỉnh ảnh, tôi muốn tool không làm ảnh tôi ám màu hay sáng/tối sai khi ảnh mẫu chụp dưới ánh sáng và cảnh khác, để thứ được copy là cách phối màu chứ không phải thời tiết hay nội dung cảnh.
  Accepted when: cặp test "mẫu chụp nắng vàng, edit trắng ngà / ảnh tôi chụp vàng nhẹ" → b* của vùng sáng gần trung tính lệch ≤ ±3 so với ảnh mẫu. Cặp test "mẫu cảnh tuyết / ảnh tôi cảnh rừng tối" với `brightness="keep"` → median L của ảnh tôi đổi ≤ 5.

- **[P1]** Là người chỉnh ảnh, tôi muốn AI **nhìn thấy** ảnh mẫu và ảnh đang chỉnh cạnh nhau, để AI tự quyết định bước tiếp theo (độ sáng, tạo mask, thêm vệt sáng), rồi xem lại kết quả và chỉnh tiếp.
  Accepted when: `compare(reference_path)` trả về **ảnh** (mẫu | hiện tại) mà AI client hiển thị được. AI mô tả đúng khác biệt chính trên ≥ 4/5 cặp chấm thử.

- **[P1]** Là người chỉnh ảnh, tôi muốn AI tạo được mask theo vùng (trời, chủ thể, nền, người) và chỉnh riêng vùng đó, để phối màu từng chi tiết.
  Accepted when: AI tạo được mask Subject/Sky/Background, đặt được thông số riêng cho mask (Exposure, Temp, Tint, Saturation…); mask hiện trong panel Masking của Lightroom.

- **[P1]** Là người chỉnh ảnh, tôi muốn AI thêm được vệt sáng (Radial/Linear Gradient có vị trí, kích thước, độ mềm, độ sáng, màu), để tạo ánh sáng giống ảnh mẫu.
  Accepted when: `add_light(kind, x, y, …)` tạo gradient đúng vị trí (sai ≤ 5% cạnh ảnh) với thông số đã đặt. **Phụ thuộc kết quả spike FR-00. Nếu SDK không cho đặt toạ độ thì chuyển story này xuống P2.**

- **[P1]** Là người chỉnh ảnh, tôi muốn hoàn tác cả phiên match, để thử thoải mái.
  Accepted when: `revert_last()` trả ảnh về đúng trạng thái trước phiên (thông số toàn ảnh và mask), khớp 100% từng trường.

- **[P1]** Là người dùng Codex CLI hoặc Gemini CLI, tôi muốn cài MCP bằng một đoạn config, để dùng ngay.
  Accepted when: README có config mẫu cho Codex (`config.toml`, kèm `tool_timeout_sec`) và Gemini CLI (`settings.json`); chạy end-to-end thành công trên cả hai.

- **[P2]** So vùng với vùng bằng số: tự tách vùng (trời, da, lá…) trên ảnh mẫu, rồi so dấu vân tay từng vùng với mask tương ứng của ảnh tôi.
- **[P2]** Dùng model AI chuyển màu tạo "ảnh của tôi theo phong cách mẫu" làm đích, rồi tối ưu slider theo ΔE tới ảnh đích.
- **[P2]** Panel Calibration và đổi Profile như một phần của phong cách.
- **[P3]** _(out of scope — noted for future)_ ChatGPT (Streamable HTTP + tunnel); Photoshop 2024 (UXP + batchPlay); chỉnh hàng loạt nhiều ảnh.

---

## Functional Requirements

### Nền tảng

0. **FR-00 — Spike kiểm chứng SDK (làm trước tiên, trên Lightroom Classic 2024 của người dùng):**
   - (a) Thời gian `LrExportSession` xuất preview 512px và 1024px.
   - (b) Đặt thông số xong rồi render ngay thì preview có phản ánh thông số mới không (race condition).
   - (c) `LrDevelopController` có tạo mask AI (`createNewMask` / Subject / Sky / Background) không, và đặt thông số local cho mask được không.
   - (d) Có đặt được **toạ độ** cho Radial/Linear Gradient không, qua `LrDevelopController` hay qua `applyDevelopSettings` với cấu trúc mask.
   - (e) Mỗi lần đặt thông số có sinh một bước History không.
   - (f) Tạo được Snapshot từ plugin không.
   - (g) Codex CLI và Gemini CLI có hiển thị ảnh (image content) trả về từ tool MCP không.
   - Kết quả spike có thể đẩy story xuống P2. Ghi vào `plans/lightroom-style-match/spike.md`.
1. **FR-01 — Plugin Lightroom Classic (Lua):**
   - Dùng **2 `LrSocket`** (một gửi, một nhận) trên `127.0.0.1`, mỗi message là một dòng JSON có `id`.
   - Nhúng `json.lua`, vì Lua không có sẵn thư viện JSON.
   - Tự bind lại socket khi mất kết nối.
   - Lệnh: `ping`, `get_selected_photo`, `get_settings`, `set_settings` (nhiều thông số trong một lệnh), `render_preview(long_edge)`, các lệnh mask (FR-09), `snapshot` / `restore`.
2. **FR-02 — Đọc/ghi thông số:**
   - Tự chuyển sang module Develop nếu cần.
   - Cắt về biên hợp lệ và báo lại khi thông số ngoài biên.
   - **Sau `set_settings`, đọc lại cho tới khi khớp** rồi mới cho phép render (chống preview cũ).
   - Xử lý cả ảnh RAW (Temp theo Kelvin) và JPEG/TIFF (Temp −100…+100).
   - Process Version cũ → báo và đề nghị nâng cấp, không tự đổi.
3. **FR-03 — Preview cố định:** sRGB, không output sharpening, không watermark, không metadata. Long edge 512px khi tính toán, 1024px khi cho AI xem.
4. **FR-04 — MCP server (Python, stdio):** các tool `lr_status`, `lr_get_settings`, `lr_set_settings`, `analyze_image(path)`, `analyze_current()`, `view_current()`, `compare(reference_path)`, `match_style(...)`, các tool mask (FR-09), `revert_last()`.

### Dấu vân tay phong cách (chỉ đo phần thuộc về cách chỉnh)

5. **FR-05 — `analyze_*`**: tính trên ảnh sRGB đã thu nhỏ, chuyển sang CIELAB.
   - (a) **Vùng sáng tối:** chia tối/giữa/sáng theo L *sau khi* chuẩn hoá median L.
   - (b) **Tông màu theo vùng:** trong mỗi vùng, lấy **X% pixel có chroma thấp nhất** (ngưỡng tương đối, không dùng ngưỡng tuyệt đối) → trung bình a*, b*. Đây là phần chống ám màu, kể cả khi ảnh đang ám mạnh.
   - (c) **Đặc trưng tông thuộc về cách chỉnh:** mức đen (fade), độ nén/cháy vùng sáng, độ dốc tương phản quanh vùng giữa. **Không so toàn bộ phân phối độ sáng** (histogram), vì phần này do nội dung cảnh quyết định.
   - (d) **Độ sáng tổng thể (median L):** tách riêng, chỉ dùng khi `brightness="match"`.
   - (e) **Theo 8 dải màu HSL của Lightroom:** tỉ lệ pixel, chroma trung bình, hue trung bình.
   - (f) **Chroma tổng thể:** trung bình và phân vị 90%.
   - Không dùng màu trung bình của cả ảnh làm mục tiêu.
6. **FR-06 — Khoảng cách:**
   - Tổng có trọng số các thành phần FR-05.
   - Dải màu có tỉ lệ pixel dưới ngưỡng ở một trong hai ảnh thì bị loại.
   - **Cộng phạt độ phức tạp:** phạt slider lệch xa 0 và số slider bị động đến, để kết quả gọn, chỉnh tay tiếp được.
   - Trả điểm tổng và điểm từng thành phần.

### Khớp màu toàn ảnh (máy tự làm)

7. **FR-07 — `match_style(reference_path, brightness="keep"|"match", time_budget_s=45)`:**
   - **AI chọn `brightness`** sau khi nhìn ảnh. `match` thì kéo độ sáng theo mẫu, giới hạn ±1 EV.
   - **Bước 0:** tạo Snapshot để hoàn tác.
   - **Bước 1, tính bằng công thức** (không lặp) phần lớn thông số:
     - HSL từng dải ← chênh lệch theo dải;
     - Color Grading 3 vùng ← chênh lệch tông màu theo vùng;
     - Temp/Tint ← chênh lệch ở vùng giữa gần trung tính;
     - điểm đen của Curve ← mức fade.
   - **Bước 2, vòng lặp hiệu chỉnh** chỉ ≤ 12 thông số có tác động mạnh và chồng chéo (Temp, Tint, Exposure, Contrast, Highlights, Shadows, Whites, Blacks, Vibrance, Saturation, Grading Balance/Blending). Hướng tác động của từng slider được ước lượng một lần đầu phiên (≤ 12 lần render thử), sau đó lặp kiểu Gauss-Newton.
   - **Thứ tự cố định:** WB → tông → grading → HSL.
8. **FR-08 — Điều kiện dừng:** khoảng cách < ngưỡng, **hoặc** 3 vòng liên tiếp không cải thiện, **hoặc** hết `time_budget_s` (mặc định 45 giây, dưới timeout mặc định của Codex). Khi dừng, luôn áp bộ thông số tốt nhất đã thấy và trả báo cáo: thông số đổi (trước → sau), khoảng cách theo từng thành phần, số vòng, thời gian, lý do dừng.

### AI nhìn ảnh, mask, vệt sáng (AI điều khiển, luân phiên)

9. **FR-09 — Tool mask:**
   - `mask_create(kind)`, với `kind ∈ {subject, sky, background, people}`.
   - `mask_set(mask_id, local params)`: Exposure, Contrast, Highlights, Shadows, Temp, Tint, Saturation, Clarity, Dehaze.
   - `mask_list()`, `mask_delete(mask_id)`.
10. **FR-10 — `add_light(kind=radial|linear, x, y, size/angle, feather, exposure, temp, tint)`:** toạ độ chuẩn hoá 0–1 theo ảnh đã crop. Phụ thuộc FR-00d.
11. **FR-11 — Tool cho AI xem ảnh:**
    - `view_current()`: trả **ảnh** 1024px của trạng thái hiện tại.
    - `compare(reference_path)`: trả **một ảnh ghép** (mẫu | hiện tại) cùng chiều cao, kèm JSON chênh lệch dấu vân tay.
    - Nếu FR-00g cho thấy client không hiển thị được ảnh thì fallback: trả đường dẫn file để client tự mở.
12. **FR-12 — Quy trình gợi ý** (prompt MCP `style_match_workflow`):
    `compare` → AI chọn `brightness` → `match_style` → `compare` → AI quyết định mask/vệt sáng → `mask_*` / `add_light` → `compare` → … lặp tới khi AI và người dùng hài lòng.

### An toàn và lỗi

13. **FR-13 — `revert_last()`:** khôi phục Snapshot tạo ở đầu phiên (toàn ảnh và mask). Nếu có chỉnh tay sau phiên thì cảnh báo trước khi khôi phục.
14. **FR-14 — Lỗi rõ ràng, kèm cách khắc phục:** Lightroom chưa mở hoặc plugin chưa chạy; không chọn ảnh hoặc chọn nhiều ảnh; file mẫu không đọc được; SDK không hỗ trợ loại mask hoặc gradient.
15. **FR-15 — Dọn file tạm:** xoá các preview tạm sau mỗi phiên.

---

## Non-Functional Requirements

- **Performance:**
  - một vòng (set + verify + render 512 + analyze) ≤ 2 giây;
  - `match_style` ≤ 45 giây với RAW 24MP;
  - mỗi lệnh mask/light/compare ≤ 5 giây.
- **Token:** ảnh trả cho AI ≤ 1024px JPEG, khoảng ≤ 1,5k token mỗi ảnh.
- **Security:** socket chỉ bind `127.0.0.1`; không gửi ảnh ra mạng (ngoài việc client gửi ảnh cho model của chính nó); chỉ tác động lên **đúng ảnh đang chọn**.
- **Data safety:** không động vào file gốc; mọi phiên đều có Snapshot để hoàn tác.
- **Availability:** MCP server tự kết nối lại khi Lightroom khởi động lại.
- **Môi trường:** Windows 11, Lightroom Classic 2024, Python ≥ 3.11.

---

## Success Criteria

Bộ test có 10 cặp (ảnh mẫu, ảnh của tôi), **chia 5 cặp để tinh chỉnh trọng số và ngưỡng, 5 cặp để chấm** (không dùng cặp chấm điểm để tinh chỉnh). Bộ test bắt buộc có 2 cặp: "nắng vàng / trắng ngà" và "tuyết / rừng tối".

- [ ] **Mốc so sánh:** chạy cách cũ (AI nhìn ảnh rồi đoán slider) trên 5 cặp chấm, ghi tỉ lệ đạt.
- [ ] **Độ giống theo mắt:** ≥ 4/5 cặp chấm được người dùng đánh giá "đúng phong cách, không ám màu", và **cao hơn mốc cách cũ**.
- [ ] **Không ám màu:** cặp nắng vàng → b* vùng sáng gần trung tính lệch ≤ ±3 so với mẫu.
- [ ] **Không copy độ sáng của cảnh:** cặp tuyết/rừng với `brightness="keep"` → median L đổi ≤ 5.
- [ ] **Slider gọn:** sau `match_style`, ≤ 25 slider bị tool thay đổi so với trạng thái đầu phiên của người dùng (không đếm các chỉnh sẵn có của người dùng), và không slider nào chạm biên. _(sửa theo review plan rev 2, #11)_
- [ ] **Hội tụ:** khoảng cách **tint** của dấu vân tay giảm ≥ 60%, trung bình trên 5 cặp chấm (phạm vi A).
- [ ] **Tốc độ:** `match_style` ≤ 45 giây trên 5/5 cặp (≤ 90 giây nếu spike đo được t_eval p95 > 3 s; người dùng đã duyệt 2026-11-25).
- [ ] **Hoàn tác:** `revert_last` khôi phục 100% (toàn ảnh và mask) trên 5/5 lần.
- [ ] **Client:** end-to-end, bao gồm AI xem ảnh và tạo mask, chạy được trên Codex CLI và Gemini CLI.

---

## Out of Scope

- So vùng bằng số, model AI tạo ảnh đích, Calibration/Profile (P2).
- ChatGPT / HTTP transport, Photoshop, chỉnh hàng loạt (P3).
- Lightroom bản cloud (không có API cho plugin).
- Xuất LUT/Creative Profile; tải ảnh mẫu từ URL.
- Mask Brush tô tay, mask Objects, Color/Luminance/Depth Range.
- Lens correction, độ nét, khử nhiễu, crop.

---

## Assumptions

- Lightroom Classic 2024 (13.x) có `LrSocket`, `LrDevelopController`, `LrExportSession`. Các giả định về mask, toạ độ gradient, Snapshot, timing sẽ được **FR-00 kiểm chứng trước khi code chính**.
- Codex CLI và Gemini CLI hiển thị được ảnh trả về từ tool MCP. Nếu sai thì dùng fallback ở FR-11.
- Ảnh mẫu là sRGB. Người dùng crop bỏ phần chữ/UI khỏi screenshot trước khi đưa vào.
- Profile ảnh của người dùng giữ nguyên trong P1 (tool báo profile đang dùng).
- **Giới hạn đã biết:** nếu ảnh mẫu có vật thể màu nhạt thật (ví dụ tường màu be), FR-05b có thể hiểu nhầm đó là màu do chỉnh. AI nhìn ảnh qua `compare` để phát hiện và chỉnh lại.
- Story mask/vệt sáng ở P1 **có điều kiện**: kết quả spike FR-00 (c, d, g) quyết định giữ ở P1 hay chuyển xuống P2. Đây là quyết định kỹ thuật, không cần người dùng trả lời; spike là phase đầu của plan.
