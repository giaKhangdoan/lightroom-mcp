# Scenarios: Lightroom Style Match MCP (spec rev 2)

**Các tác nhân:**
- Người dùng (một người, trên máy local)
- AI client (Codex CLI, Gemini CLI); có thể gọi tool sai tham số
- MCP server (Python)
- Plugin Lua trong Lightroom Classic
- Catalog Lightroom (dữ liệu thật của người dùng)

**Các chiều đã phân tích:** 1 User types, 2 Input extremes, 3 Timing, 4 Scale, 5 State transitions, 6 Environment, 7 Error cascades, 8 Authorization, 9 Data integrity, 10 Integrations, 11 Compliance, 12 Business logic (thuật toán phong cách).

**Bỏ qua:** không có chiều nào. Chiều 1 chỉ còn "AI client gọi sai" và "tiến trình lạ trên máy", vì tool chạy local, một người dùng, không có tài khoản.

| # | Dimension | Scenario | Severity | Expected behaviour | Test anchor |
|---|---|---|---|---|---|
| 1 | Timing | Người dùng chọn ảnh khác trong Lightroom khi `match_style` đang chạy vòng 10 | CRITICAL | Server ghi nhớ `photo_id` lúc bắt đầu; mỗi lệnh set/render kèm `photo_id`; plugin từ chối nếu ảnh đang chọn khác → dừng phiên, ảnh mới **không bị đổi**, ảnh cũ giữ bộ thông số tốt nhất hoặc được khôi phục | fake plugin đổi target giữa chừng → phiên dừng với lỗi `TARGET_CHANGED`, không có lệnh `set` nào gửi tới ảnh mới |
| 2 | Data integrity | Tạo Snapshot thất bại (SDK không hỗ trợ hoặc lỗi) nhưng phiên vẫn chạy | CRITICAL | Không tạo được điểm khôi phục → **không chạy**; dùng fallback: server lưu toàn bộ develop settings (cả mask) ra file JSON trước khi chỉnh | snapshot lỗi → nếu fallback JSON cũng lỗi thì `match_style` trả lỗi và không có `set` nào |
| 3 | Data integrity | Lightroom crash hoặc socket đứt giữa phiên, ảnh đang ở trạng thái thông số dở dang | CRITICAL | File JSON khôi phục nằm trên đĩa (không chỉ trong RAM); `revert_last` vẫn chạy được sau khi khởi động lại server hoặc Lightroom | kill server giữa phiên → khởi động lại → `revert_last` khôi phục 100% trường |
| 4 | Data integrity | `revert_last` gọi sau khi người dùng đã chỉnh tay thêm | CRITICAL | So thông số hiện tại với thông số cuối phiên; khác nhau → trả cảnh báo và yêu cầu `confirm=true`, không ghi đè ngầm | chỉnh tay 1 slider → `revert_last()` trả `NEEDS_CONFIRM`, thông số không đổi |
| 5 | Data integrity | `set_settings` gửi 30 thông số, Lightroom áp 20 thì lỗi | HIGH | Plugin báo danh sách thông số đã áp / thất bại; server đọc lại thông số thật và coi đó là trạng thái hiện tại, không giả định đã áp hết | fake plugin áp một phần → server cập nhật trạng thái theo kết quả đọc lại |
| 6 | Timing | Render ngay sau `set` nhưng Lightroom chưa ghi xong → preview là trạng thái cũ | HIGH | Đọc lại thông số tới khi khớp (timeout 3 giây); preview có tag phiên bản; bỏ qua lần đo nếu không chắc preview mới | spike FR-00b; fake plugin trả settings trễ → server chờ, không đo nhầm |
| 7 | Integrations | Codex ngắt tool call sau 60 giây trong khi `match_style` vẫn chạy | HIGH | Ngân sách 45 giây có dự phòng; nếu client ngắt, phiên vẫn kết thúc gọn (áp thông số tốt nhất, ghi JSON khôi phục), lệnh sau báo trạng thái phiên trước | giả lập ngắt kết nối giữa phiên → không còn vòng lặp chạy ngầm, thông số tốt nhất đã áp |
| 8 | Authorization | Một tiến trình khác trên máy kết nối vào cổng socket của plugin và gửi lệnh `set_settings` | HIGH | Chỉ bind `127.0.0.1`; handshake có token ngẫu nhiên (plugin ghi ra file trong thư mục người dùng, server đọc); lệnh không có token bị từ chối | gửi lệnh không token → bị từ chối, catalog không đổi |
| 9 | Input extremes | `reference_path` không tồn tại, là thư mục, là file không phải ảnh, hoặc PNG có alpha / CMYK / ảnh xám | HIGH | Lỗi rõ ràng (FR-14); PNG alpha → bỏ alpha; CMYK → chuyển sRGB; ảnh xám → báo "ảnh mẫu đen trắng" và chỉ khớp phần tông | test `analyze_image` với từng loại file |
| 10 | Input extremes | Đường dẫn có tiếng Việt hoặc khoảng trắng (`D:\Ảnh mẫu\nắng vàng.jpg`) | HIGH | Đọc được; JSON giữa plugin và server mã hoá UTF-8 đúng; preview Lightroom xuất vào thư mục temp có ký tự Unicode vẫn chạy | test đường dẫn Unicode ở cả hai phía |
| 11 | Business logic | Ảnh của người dùng đã chỉnh sẵn (có HSL, grading, mask) trước khi match | HIGH | `match_style` bắt đầu từ trạng thái hiện tại; mask có sẵn được giữ nguyên; báo cáo nêu các thông số bị ghi đè | ảnh có sẵn HSL → báo cáo liệt kê thay đổi trước → sau đúng thực tế |
| 12 | Business logic | Ảnh mẫu có vật thể màu nhạt thật (tường be, cát) chiếm phần lớn vùng sáng → tưởng là màu do chỉnh | HIGH | Giới hạn đã biết; AI nhìn `compare` để phát hiện; báo cáo hiển thị tông vùng sáng để AI quyết định giảm | cặp test có tường be: ghi nhận kết quả, không tính vào tỉ lệ đạt |
| 13 | Business logic | Ảnh của người dùng ám màu rất mạnh (đèn sodium, chroma vùng trắng > 30) | HIGH | X% pixel chroma thấp nhất vẫn lấy được mẫu; Temp/Tint kéo về đúng hướng; không slider nào chạm biên | ảnh tổng hợp ám mạnh → b* vùng sáng sau match lệch ≤ 3 so với mẫu |
| 14 | Business logic | Một dải màu chỉ có ở một ảnh (mẫu có trời xanh, ảnh tôi không có) | HIGH | Dải đó bị loại khỏi khoảng cách; HSL của dải đó giữ nguyên, không kéo bừa | test tổng hợp: dải Blue tỉ lệ < ngưỡng → HueAdjustmentBlue không đổi |
| 15 | Business logic | Optimizer đẩy slider ra cực đoan (Temp −80, Grading Sat 100) vì nhiều cách kéo cho cùng kết quả | HIGH | Phạt độ phức tạp và giới hạn biên độ; tiêu chí ≤ 25 slider khác mặc định, không slider nào chạm biên | test tổng hợp: grade đã biết → kết quả không có slider chạm biên |
| 16 | Environment | Ảnh JPEG (Temp −100…+100) và RAW (Kelvin) | HIGH | Plugin báo loại ảnh; server dùng thang và biên đúng | fake JPEG → set Temp = 5500 bị từ chối hoặc cắt biên, có báo lỗi |
| 17 | Environment | Ảnh dùng Process Version cũ | HIGH | Báo và đề nghị nâng cấp, không tự đổi, không chạy match | fake PV cũ → lỗi `OLD_PROCESS_VERSION` |
| 18 | Environment | File gốc offline (ổ ngoài rút ra), chỉ có Smart Preview hoặc không có gì | HIGH | Export có thể chạy bằng Smart Preview; không có gì → lỗi rõ "file gốc không tìm thấy" | spike: export ảnh offline có Smart Preview |
| 19 | Integrations | Client không hiển thị ảnh từ tool MCP (image content) | HIGH | Fallback: trả đường dẫn file; README ghi rõ client nào hỗ trợ | spike FR-00g |
| 20 | Integrations | SDK không cho đặt toạ độ gradient hoặc tạo AI mask | HIGH | Tool trả `UNSUPPORTED` kèm giải thích; story chuyển xuống P2 theo spec | spike FR-00c/d |
| 21 | Error cascades | Cổng socket đã bị chương trình khác chiếm | HIGH | Plugin thử dải cổng hoặc ghi cổng đang dùng ra file cấu hình; server đọc file đó | chiếm cổng trước → plugin dùng cổng khác, server vẫn kết nối được |
| 22 | State transitions | Lightroom chưa mở hoặc plugin chưa bật khi AI gọi tool | MEDIUM | `lr_status` trả "chưa kết nối" kèm hướng dẫn | gọi khi không có plugin → lỗi FR-14 |
| 23 | State transitions | Lightroom khởi động lại khi server đang chạy | MEDIUM | Server tự kết nối lại, lệnh tiếp theo thành công | restart fake plugin → lệnh sau thành công |
| 24 | Timing | AI gọi hai tool cùng lúc (`match_style` và `mask_set`) | HIGH | Server tuần tự hoá lệnh theo ảnh; lệnh thứ hai chờ hoặc trả `BUSY`, không chen ngang vòng tối ưu | gọi song song → lệnh hai trả `BUSY` |
| 25 | Scale | RAW 100MP → render preview chậm (> 2 giây) | MEDIUM | Ước lượng số vòng làm được trong ngân sách; giảm số vòng; báo cáo ghi lý do dừng | fake render 3 giây → số vòng ≤ ngân sách / 3 |
| 26 | Scale | Ảnh đã có 20 mask từ trước | MEDIUM | `mask_list` trả đủ; mask mới có tên riêng (`AI-xxx`) để không lẫn mask của người dùng | — |
| 27 | Input extremes | Ảnh mẫu tí hon (< 200px) hoặc screenshot dính UI/chữ | MEDIUM | Ảnh < 256px → cảnh báo độ tin cậy thấp; README dặn crop | — |
| 28 | Input extremes | AI truyền toạ độ `add_light` ngoài khoảng 0–1, feather âm, hoặc `kind` lạ | MEDIUM | Kiểm tra schema, lỗi rõ ràng, không cắt biên ngầm | gọi với x = 1.5 → lỗi schema |
| 29 | Error cascades | Hết dung lượng đĩa khi xuất preview hoặc ghi JSON khôi phục | HIGH | Không ghi được JSON khôi phục → không chỉnh (như #2); không xuất được preview → dừng, áp thông số tốt nhất | giả lập lỗi ghi → `match_style` không chạy |
| 30 | Data integrity | File preview tạm còn sót sau crash | LOW | Dọn file cũ lúc server khởi động | — |
| 31 | Data integrity | Mỗi vòng lặp sinh một bước History | MEDIUM | Nếu spike FR-00e xác nhận → ghi rõ trong README; cân nhắc gộp bằng `applyDevelopSettings` | spike FR-00e |
| 32 | Compliance | Ảnh của người dùng được client gửi tới model của nhà cung cấp (OpenAI, Google) | MEDIUM | README nói rõ: `compare`/`view_current` gửi ảnh tới model; tính toán dấu vân tay chạy local | — |
| 33 | Compliance | Log ghi đường dẫn file và tên ảnh | LOW | Log chỉ ở local, không ghi pixel | — |
| 34 | Environment | Lightroom đang ở module Library hoặc Map khi AI gọi lệnh | LOW | Plugin tự chuyển sang Develop | fake module khác → lệnh vẫn chạy |
| 35 | Business logic | `brightness="match"` mà ảnh mẫu sáng hơn 3 EV | MEDIUM | Giới hạn ±1 EV; báo cáo ghi "đã chạm giới hạn độ sáng" | test tổng hợp: chênh 3 EV → Exposure chỉ đổi ≤ 1 |

**Tổng kết:** 4 CRITICAL, 19 HIGH, 9 MEDIUM, 3 LOW, trên 11 chiều. Chiều 1 gộp vào 8 và 28.
