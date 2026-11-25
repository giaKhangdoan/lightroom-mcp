# Phase 02 — Dấu vân tay phong cách + harness tổng hợp (không cần Lightroom)

**Cần người dùng:** Không.

## Objective

Xây phần đo: đọc ảnh mẫu an toàn, chuyển sRGB → CIELAB, tính dấu vân tay (FR-05, đã ghi đè theo plan.md #1–#3), khoảng cách và vector residual (FR-06), đọc XMP `crs:` nhúng (Bước 0b). Kèm toy renderer và cảnh tổng hợp để chứng minh dấu vân tay bắt đúng "phong cách" chứ không bắt ánh sáng/nội dung (T1, T2).

## Stories covered

US2 (chống ám màu, không copy độ sáng), nền cho US1 và US3.

## Scenarios covered

#9, #10 (đường dẫn mẫu), #13, #14, #27.

## Tasks

1. Khung package `server/`: `pyproject.toml` (`requires-python >=3.11`, deps `numpy`, `scipy`, `Pillow`, `DFO-LS>=1.6`, `mcp>=2.3,<3`; dev `pytest`; marker `lr` khai báo trong `[tool.pytest.ini_options]`), `src/lr_style_mcp/__init__.py`. Chưa có MCP tool ở phase này.
2. `imaging.py`:
   - `load_image(path)` → mảng sRGB float, kèm cảnh báo. Lỗi có mã: `REF_NOT_FOUND`, `REF_IS_DIRECTORY`, `REF_NOT_IMAGE`. EXIF transpose. Bỏ alpha. Có ICC profile (CMYK, P3) → chuyển sang sRGB bằng `PIL.ImageCms`. Ảnh xám (hoặc chroma gần 0 toàn ảnh) → cờ `grayscale`, chỉ dùng đặc trưng tông. Cạnh dài < 256 px → cảnh báo độ tin cậy thấp.
   - Thu nhỏ về cạnh dài 512.
   - `srgb_to_lab()` bằng numpy (EOTF sRGB, ma trận D65, công thức Lab), khoảng 10 dòng.
   - `read_crs_xmp(path)` → dict các key `crs:` nếu có (`Image.getxmp()` hoặc regex trên bytes), rỗng nếu không có.
3. `fingerprint.py`:
   - Bỏ pixel bị cắt (kênh ≤ 1 hoặc ≥ 254) khỏi đặc trưng màu.
   - **Tông theo L:** 6 bin mềm Gaussian σ=8 tại L\* 15/30/45/60/75/90 trên L thật; hạt giống = trung bình 15% pixel chroma thấp nhất của bin; mean-shift Gaussian bandwidth 4 Δab, ≤ 10 vòng; tin cậy = trọng số trong 2 bandwidth / trọng số bin; bin hỏng nếu tin cậy < 3% hoặc < 300 pixel.
   - **Tông:** fade = P0.5 của L; trần sáng = P99.5; độ dốc giữa = P75 − P25 sau khi dời median về 50.
   - **Median L** tách riêng.
   - **8 dải HSL:** pixel C\* > 10, màng tam giác mềm theo hue HSV; mỗi dải: tỉ lệ, C\* trung bình, hue trung bình vòng, L trung bình. Tâm dải đọc từ bảng (mặc định danh nghĩa R0 O30 Y60 G120 A180 B225 P270 M315; phase 06 thay bằng số calibration).
   - **Chroma tổng:** trung bình, P90.
   - Mọi màng là mềm (không ngưỡng cứng) để sai phân hữu hạn trơn.
4. `distance(fp_ref, fp_cur, weights, brightness)` → tổng + từng thành phần; và `residuals(...)` → vector (cùng code, để bộ tối ưu dùng). Đơn vị kiểu ΔE (Δa, Δb, ΔH = 2√(C₁C₂)·sin(Δh/2), ΔC, ΔL). Dải có tỉ lệ < 3% pixel có màu hoặc < 1500 pixel ở một trong hai ảnh → loại. Bin chỉ so khi hợp lệ ở cả hai ảnh. Trọng số mặc định theo `research-algorithm.md` Q5, đặt trong một dict hằng (phase 10 tinh chỉnh). Ảnh mẫu `grayscale` → chỉ thành phần tông.
5. Harness (`server/tests/`):
   - `scenes.py`: sinh cảnh tổng hợp có seed (lá nhiều, trời nhiều, tuyết, đêm, da người, cảnh cân bằng), mỗi cảnh dán một miếng xám chuẩn (đáp án "b\* trung tính thật"). Biến môi trường `LRSM_REAL_IMAGES` cho phép thêm ảnh thật local (không commit).
   - `toy_render.py`: hộp đen `toy_render(img_linear, params)` gồm exposure, WB von Kries, S-curve, Highlights/Shadows **cục bộ** (mask độ sáng đã blur), fade, roll-off trắng, vibrance/saturation, grading 3 vùng, HSL 8 dải mềm, lượng tử 8-bit, tuỳ chọn JPEG q=85. Tên params dùng đúng key Lightroom (2012) để phase 03 dùng lại.
6. Tests: `test_imaging.py` (từng loại file #9, đường dẫn Unicode `Ảnh mẫu\nắng vàng.jpg` tạo trong `tmp_path`, PNG alpha, CMYK, xám, ảnh 100 px), `test_fingerprint.py` (T1, T2, #13, #14, XMP).

## Files / modules

- `server/pyproject.toml`, `server/src/lr_style_mcp/{__init__.py, imaging.py, fingerprint.py}`
- `server/tests/{scenes.py, toy_render.py, test_imaging.py, test_fingerprint.py}`

## Dependencies

Phase 01 task 1 (`git init`). Chạy song song với phần còn lại của phase 01.

## Acceptance criteria

- [ ] **T1 (sửa 2026-11-25, người dùng chọn A):** harness trung thực (miếng xám ≤ 5%, có bề mặt gần trung tính lẫn vào cảnh), cast **do chỉnh và do WB**, b\* +3…+20 trên mọi cảnh. Tông ước lượng ở các bin **hợp lệ L45/L60/L75** lệch miếng xám ≤ **1.0 Δab trung bình**, cho từng loại cast. Bin L15/L30/L90 vẫn đo và báo cáo, không tính vào ngưỡng; chúng có trọng số thấp trong khoảng cách. Ước lượng "trung bình 15% chroma thấp nhất" chạy trên cùng dữ liệu, cùng bin L45–L75, phải **trượt** (> 1.0).
- [ ] **T2 (sửa theo quyết định phạm vi A):** chỉ trên phần **tint** của dấu vân tay (residual của optimizer). Với các cặp kiểu chỉnh thiên về tint (grade cast, WB cast, split-tone vừa phải): d_tint(A+G, B+G) < 0.5 × d_tint(A+G1, A+G2), trung bình trên mọi cặp cảnh. Bảng tỉ lệ từng trục cho tông/bão hoà/fade/HSL vẫn in ra để ghi nhận, **không assert**.
- [ ] **Không có ô trung tính (giới hạn đã biết):** test in bảng số hợp lệ và sai số tối đa cho L45–L75 khi không có ô hoặc chỉ có ô nhỏ, **không assert**. Fingerprint có `neutral_support` theo bin.
- [ ] **#13:** cảnh ám đèn sodium (chroma vùng trắng > 30): bin vẫn hợp lệ ở ≥ 3/6 bin và tông lệch miếng xám ≤ 2 Δab.
- [ ] **#14:** cảnh mẫu có trời xanh, cảnh đích không có xanh → thành phần dải Blue không có trong residual.
- [ ] **#9/#27:** mỗi loại file hỏng trả đúng mã lỗi; PNG alpha, CMYK, xám đọc được với cờ/cảnh báo đúng; ảnh < 256 px có cảnh báo.
- [ ] **#10:** đọc được file mẫu ở đường dẫn có dấu tiếng Việt và khoảng trắng.
- [ ] Ảnh JPEG có XMP `crs:` (fixture tự tạo) → `read_crs_xmp` trả đúng ≥ 5 key; ảnh không XMP → dict rỗng.
- [ ] `analyze` một ảnh 512 px ≤ 150 ms trên máy người dùng (đo trong test, đánh dấu `slow` nếu cần).
- [ ] Cả bộ `pytest server/tests -q` xanh, < 60 s.

## Risks / open questions

- Mean-shift trượt khi gần như không có bề mặt trung tính (5% neutral, hue đều). Điểm tin cậy phải bắt được ca này → bin bị loại, không đo sai. Nếu T1 vẫn trượt trên cảnh thật: A/B thử grey-pixel (Grayness Index, port ~30 dòng) trong phase này, giữ cái thắng.
- Toy renderer khác Lightroom; chỉ chứng minh logic, không tinh chỉnh trọng số ở đây.
