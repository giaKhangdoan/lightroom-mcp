# Hướng dẫn chạy spike Lightroom

**Lưu ý (quan sát 2026-11-25, LrC 13.0.1):** dù có `LrForceInitPlugin = true`, plugin KHÔNG tự khởi động khi mở Lightroom; `bridge.json` chỉ được tạo sau khi bấm **Library → Plug-in Extras → Style Match Spike** (hoặc mở Plug-in Manager). Mỗi lần mở lại Lightroom (đổi catalog, restart trong D3/D6) phải bấm menu này trước khi chạy script. Phase 04 phải sửa (so với ToneRelay: LrSdkVersion 5.0, có LrPluginInfoProvider).

Chạy `netstat -ano | findstr 5879`; hai cổng 58790/58791 phải hiện địa chỉ 127.0.0.1.

Chỉ dùng bản sao ảnh trong catalog thử `E:\lr-test\StyleMatchTest.lrcat`. Bật GPU, tắt **Automatically write changes into XMP**, tải model Sky bằng cách tạo mask thủ công, cài `plugin\StyleMatch.lrplugin`, rồi thoát và mở lại Lightroom. Mỗi lần sửa plugin phải khởi động lại Lightroom. Chọn đúng một ảnh, đóng hộp thoại trước khi chạy; bấm OK nếu Lightroom hiện hộp thoại trong lúc đo. Chạy lệnh bằng `.venv\Scripts\python.exe spike\run_spike.py <lệnh>`. Kết quả JSONL và ảnh xuất nằm trong `spike/out/`; ghi đường dẫn catalog từ ping cho từng lần đo.

1. **Guard:** mở catalog khác, chọn ảnh bản sao, chạy `guard`; xác nhận `CATALOG_NOT_ALLOWED` và diff rỗng. Mở lại catalog thử và chạy lại để xác nhận lệnh ghi hoạt động.
2. **D10:** chạy `d10`, lần lượt chọn RAW offline có Smart Preview và ảnh offline không có Smart Preview. Ghi lỗi thực tế, kết quả đường dẫn temp tiếng Việt, ping và chuỗi 100 KB. Khởi động lại client ba lần; thử client thứ hai khi client đầu đang có request và ghi kết quả cả hai.
3. **D9:** chạy `d9`, lần lượt chọn RAW/JPEG mặc định và đã chỉnh, rồi ảnh dùng Process Version cũ; dùng bản sao để thử step và curve. So sánh các key thiếu, dao động, readback và UUID.
4. **D2:** chọn RAW khoảng 24 MP, chạy `d2`, đặt Library Loupe hoặc Develop Loupe khi được nhắc. Ghi median/p95 cho mỗi kích thước, thời gian apply, finalize và kết quả thử tái sử dụng export session.
5. **D8:** chọn RAW bản sao, chạy `d8`, kiểm tra baseline và 10 cặp render +2/0 cùng L* trung bình; ghi số cặp mới.
6. **D7:** chọn một ảnh, chạy `d7`, giữ nguyên chỉnh sửa; ghi ΔL/Δa/Δb trung bình và p99 của 10 cặp.
7. **D5:** chọn ảnh bản sao trong Develop, chạy `d5`; đếm bước History sau từng kiểu ghi, có và không có nhóm.
8. **D3:** chọn ảnh có Sky mask và Radial Gradient, chạy `d3`; thay đổi ảnh khi được nhắc, quan sát mask và thông báo AI sau khôi phục tại Library và Develop. Lưu snapshot ID, khởi động lại Lightroom rồi chạy `d3 --resume SNAPSHOT_ID`; ghi diff và trạng thái mask.
9. **D6:** chọn RAW có trời, chạy `d6`; quan sát panel, tên và ID của subject/sky/background; sau đó chọn ảnh trong nhà. Ghi hộp thoại và thời gian. Sau restart, chọn lại ảnh đầu và chạy `d6 --resume` để so sánh ID.
10. **D1:** chọn ảnh có AI mask, chạy `d1`; quan sát sau hai lần ghi lại, xem tool radial có xuất hiện. Thử geometry radial và linear tại (0.25, 0.25) trên ảnh thường, ảnh crop và ảnh dọc; lưu render, đo tâm và sai số phần trăm. Ghi NO-GO nếu không thử được.
11. **D4:** cấu hình Codex và Gemini chạy `.venv\Scripts\python.exe spike\mcp_image_probe.py` như MCP stdio server. Ghi `codex --version`, `gemini --version`; ở mỗi client gọi tool `split_image` và hỏi “ảnh bên trái màu gì?”, chép câu trả lời.

Các mẫu D2 gồm cả `t_eval` (apply, readback, export và phân tích fingerprint) cho mỗi module.
D2 và `t_eval` bao gồm thời gian `apply` đọc toàn bộ settings một lần trước khi ghi.
D9 đo white balance RAW và các key incremental trên JPEG; range không đọc được được giữ rỗng.
D9 báo step là khoảng cách nhỏ nhất quan sát được giữa các giá trị đọc lại.
D8 xuất baseline trước khi đếm số lần L* đổi theo hướng mong đợi. D1 lưu crop và orientation;
với `CropAngle` khác 0, sai số để trống và cần đánh giá bằng render. `displayed_point` giả định
crop nằm trong hệ tọa độ ảnh gốc; đây là giả thuyết chính phép thử này cần kiểm tra.

## Kết quả

| ID | Đo được | Kết luận | Phase đổi theo |
|---|---|---|---|
| Guard | Catalog thử `E:\lr-test\StyleMatchTest\StyleMatchTest.lrcat`: apply chạy (16–40 ms, `Exposure2012` +0.37 đọc lại khớp). Catalog `E:\lr-test\Khac\Khac.lrcat`: `CATALOG_NOT_ALLOWED`. LrC 13.0.1 (build 202310121438). Ghi chú cho D9: ProcessVersion hiện tại = "15.4"; JPEG có sẵn `IncrementalTemperature/Tint` = 0; RAW có `Temperature`/`Tint` (5000/18 khi As Shot) và key `Look`. | GO | 04 (guard giữ nguyên) |
| D1 | chưa đo | chưa đo | chưa đo |
| D2 | chưa đo | chưa đo | chưa đo |
| D3 | chưa đo | chưa đo | chưa đo |
| D4 | chưa đo | chưa đo | chưa đo |
| D5 | chưa đo | chưa đo | chưa đo |
| D6 | chưa đo | chưa đo | chưa đo |
| D7 | chưa đo | chưa đo | chưa đo |
| D8 | chưa đo | chưa đo | chưa đo |
| D9 | chưa đo | chưa đo | chưa đo |
| D10 | Ping round-trip 32 ms; dòng 100 KB nguyên vẹn. Client 2 nối khi client 1 đang export 1024: client 1 nhận kết quả bình thường (1038 ms), client 2 **timeout ở handshake** (không nhận được `BUSY`). Kill client đột ngột 3 lần liên tiếp: lần nối 1 và 3 timeout handshake (5 s), lần 2 OK; ping sau đó OK (plugin tự phục hồi). Export vào `%TEMP%\lr-style-mcp\Ảnh thử\` OK (512 ms). Offline có Smart Preview: export OK (507 ms). Offline không Smart Preview: lỗi `The file could not be found.` | GO, kèm điều kiện: (1) client thứ hai → server map timeout handshake thành `LR_BUSY`; (2) sau khi client chết đột ngột, handshake có thể trượt vài giây → cửa sổ handshake phía server ~15 s và thử lại; (3) ảnh offline có Smart Preview export được, không có → `SOURCE_MISSING`. | 04 (map lỗi "could not be found" → `SOURCE_MISSING`), 05 (handshake ~15 s + retry, `LR_BUSY`) |

## Quyết định

- `add_light`: chưa đo (P1 hay P2).
- `t_eval` median/p95: chưa đo; lấy số tệ hơn giữa Library Loupe và Develop. `finalize_p95`: chưa đo; `n_free` mặc định: chưa quyết định. Nếu Develop chậm hơn Library trên 30%, chạy vòng lặp tại Library. Nếu p95 D2 trên 3 giây, `time_budget_s` mặc định là 90 giây.
- Hoàn tác toàn ảnh: chưa quyết định (snapshot hay JSON); mask: chưa quyết định (snapshot, ghi lại mảng hay chỉ xóa mask của tool).
- Codex và Gemini: chưa đo (trả ảnh hay đường dẫn cho từng client).
- Các kind mask P1/`UNSUPPORTED`: chưa đo; định danh bằng ID hay tên `AI-…`: chưa quyết định.
- Bảng step JSON: chưa đo.
- Bảng giá trị mặc định JSON: chưa đo.
- Danh sách ProcessVersion chấp nhận JSON: chưa đo.
