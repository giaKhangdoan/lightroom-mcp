# Calibration Lightroom Classic 13.0.1

Dùng catalog thử và bản sao của hai ảnh thật. Bật tăng tốc GPU, tắt **Automatically write changes into XMP**, mở plugin Style Match và đóng mọi hộp thoại. Snapshot chỉ khôi phục được trong **Develop**: giữ Lightroom ở Develop trong suốt quá trình, kể cả khi đổi ảnh. Không đóng Lightroom, không chạy client MCP khác, và không thao tác Lightroom trong lúc đang đo.

1. Từ PowerShell tại thư mục dự án, tạo chart (vài giây):

   ```powershell
   .\.venv\Scripts\python.exe calibration/make_chart.py
   ```

   Import `calibration/chart.tif` vào catalog thử. Chọn duy nhất chart và nhấn **D**. Chart là TIFF 16-bit sRGB; không cần đo tâm dải HSL vì optimizer phạm vi A không dùng HSL.

2. Chạy calibration (ước tính khoảng 2–3 phút máy chạy, cộng thời gian chọn ảnh; cần xác nhận thời gian thực):

   ```powershell
   $env:PYTHONPATH = "server/src;."
   .\.venv\Scripts\python.exe -m lr_style_mcp.calibrate --backend lr --out calibration/gains-pv6.json
   ```

   Khi được nhắc, chọn chart, nhấn D và Enter. Không chạm Lightroom khi script đang đo. Script tạo snapshot, thử khôi phục trước lần ghi đầu, đo, rồi khôi phục và đọc lại. Nếu khôi phục lỗi, chọn lại đúng ảnh, nhấn D và Enter để thử lại. Sau ba lần lỗi, dùng tiền tố duy nhất và snapshot ID được in ra để tìm snapshot trong panel Snapshots. Plugin tự thêm thời gian và UUID vào tên nhưng không trả toàn bộ tên cho script. Khi nhấn Ctrl+C, chờ thông báo khôi phục hoàn tất trước khi thao tác Lightroom.

3. Khi được nhắc, chọn duy nhất bản sao RAW `01_raw_troi`, nhấn **D**, rồi nhấn Enter trong PowerShell. Không chạm Lightroom đến lời nhắc tiếp theo. Tiếp theo chọn duy nhất bản sao JPEG `02_jpeg`, nhấn **D**, rồi nhấn Enter. Chờ thông báo lưu JSON. Các ảnh phải có cùng Process Version; chart và JPEG là non-RAW. RAW WB được đo riêng vì TIFF không hỗ trợ key Temperature/Tint của RAW.

4. Để kiểm tra độ lặp, sao lưu JSON kết quả thành `calibration/gains-lan1.json`, chạy lại bước 2–3 với cùng ba ảnh rồi so sánh từng gain (vài giây):

   ```powershell
   .\.venv\Scripts\python.exe -m lr_style_mcp.calibrate --compare calibration/gains-lan1.json calibration/gains-pv6.json
   ```

   Mỗi lần đo ước tính 2–3 phút máy chạy cộng thời gian chọn ảnh. Không thay ngưỡng nếu so sánh thất bại.

5. Chạy T5 với nhiễu đo được (thời gian phụ thuộc máy, khoảng vài phút):

   ```powershell
   $env:LRSM_NOISE = "calibration/gains-pv6.json"
   .\.venv\Scripts\python.exe -m pytest server/tests/test_match.py -k T5 -q -p no:faulthandler
   Remove-Item Env:LRSM_NOISE
   ```

   T5 có một kiểm tra b* được đánh dấu xfail nghiêm ngặt theo quyết định phase 03; ghi kết quả thực tế. Kiểm tra thời gian đo ≤5 phút, độ lặp và tình trạng khôi phục trên Lightroom thật; nếu bất kỳ mục nào không đạt, giữ JSON và báo kết quả, không nới ngưỡng.

Backend toy giữ chart tổng hợp cũ vì phép đo tâm dải HSL toy phụ thuộc dải hue ở hàng đầu; chart TIFF của Lightroom dùng bố cục khác để đủ bin trung tính. Gains toy không dùng được cho Lightroom.
