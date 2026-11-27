# Phase 11 — kết quả spike Lightroom Classic 13.0.1

## Chuẩn bị

Dùng catalog thử và ảnh bản sao. Tắt Automatically write changes into XMP, bật GPU, tải model AI mask.
Xác nhận đường dẫn catalog trong `%APPDATA%\lr-style-mcp\allowed_catalogs.json`: mặc định là
`E:\lr-test\StyleMatchTest\StyleMatchTest.lrcat`. Nếu dùng `E:\lr-test\StyleMatchTest.lrcat`, thêm đúng
đường dẫn đó vào allowlist. Chuẩn bị catalog thứ hai ngoài allowlist để thử R2 guard.

Cài plugin `plugin/StyleMatch.lrplugin`, thoát và mở lại Lightroom. Nếu plugin không tự nghe, mở Library →
Plug-in Extras → Style Match: status; kiểm tra `netstat -ano | findstr 5879`. Output `ping` cần báo
`plugin_version: 0.5.3`. Đặt `14.jpg`, `13.jpg`, ảnh phong cảnh không người, ảnh trong nhà không trời
vào cùng thư mục, ví dụ `E:\lr-test\refs`.

Mỗi lệnh bắt đầu với đúng một ảnh bản sao của mình được chọn. Không thao tác LR khi đang chạy, trừ
`r3 --click`; nếu hộp thoại “No sky detected” hiện, bấm OK và ghi nhận. Ảnh mẫu được chép vào
`%LOCALAPPDATA%\lr-style-mcp\refs` theo SHA-1 rồi import vào collection **Style Match – references**. LR 13.0.1 không có API
xoá ảnh khỏi catalog: ảnh mẫu vẫn nằm trong catalog và file sao chép phải được giữ ở đường dẫn đó.
R4 xoá mask có sẵn trên ảnh mẫu qua `masks_write`; không dùng ảnh mẫu có mask cần giữ.
Các phép thử tạo bước History. Nếu `restored: false`, `cleaned: false` hoặc có `cleanup_error`, dừng và
kiểm tra ảnh đang chọn cùng panel Masking trước khi tiếp tục.

## Lệnh

Trong PowerShell tại `E:\lightroom-mcp`:

```powershell
$env:PYTHONUTF8 = '1'
.\.venv\Scripts\python.exe spike\run_spike.py r1
.\.venv\Scripts\python.exe spike\run_spike.py r2 --refs 'E:\lr-test\refs'
.\.venv\Scripts\python.exe spike\run_spike.py r3 --refs 'E:\lr-test\refs'
.\.venv\Scripts\python.exe spike\run_spike.py r3 --refs 'E:\lr-test\refs' --click
.\.venv\Scripts\python.exe spike\run_spike.py r3 --refs 'E:\lr-test\refs' --kill
.\.venv\Scripts\python.exe spike\run_spike.py r3 --resume
.\.venv\Scripts\python.exe spike\run_spike.py r4 --refs 'E:\lr-test\refs'
```

Ở `--click`, làm theo lời nhắc để bấm ảnh khác. `--kill` cố ý kết thúc client khi LR còn chọn ảnh mẫu:
ghi ảnh đang chọn và chạy ngay `--resume`, không khởi động lại LR giữa hai lệnh, để thử biến module.
Xem PNG trong `spike/out/r4/`, chấm OK/kém từng subject/sky; ghi hộp thoại và số bước History hoặc
“không đếm”. R1 lần lượt đặt các giá trị trên panel; ghi khả năng quan sát và giá trị hiển thị.

Sau đó mở catalog thứ hai ngoài allowlist, ghi số ảnh trước và sau, rồi chạy:

```powershell
.\.venv\Scripts\python.exe spike\run_spike.py r2 --refs 'E:\lr-test\refs' --guard
```

Mong `CATALOG_NOT_ALLOWED` và số ảnh không đổi. Chép output, `spike/out/results.jsonl`, nhận xét panel,
đánh giá alpha, số bước History và hộp thoại vào bảng sau hoặc dán cho agent.

## Kết quả và cổng quyết định

| Cổng | Số đo / quan sát | GO/NO-GO | Phase rẽ nhánh |
| --- | --- | --- | --- |
| R1 | Chờ người dùng: bảng tám tham số bên dưới | Chờ | 14 |
| R2 | Chờ: `first.ms`, reused lần hai / bản đổi tên, collection, source/selection, XMP, guard và số ảnh | Chờ | 15 |
| R3 | Chờ: median/p95 chọn và khôi phục, đúng 10/10, kill/resume, click và cảm nhận | Chờ | 16 |
| R4 | Chờ người dùng: bảng từng ảnh và mask bên dưới | Chờ | 16, 17 |

| R1 tham số | Range | Min/max/lẻ và bước | Key lưu / thang | Panel | GO/NO-GO |
| --- | --- | --- | --- | --- | --- |
| `local_Hue` | Chờ | Chờ | Chờ | Chờ | Chờ |
| `local_ToningHue` | Chờ | Chờ | Chờ | Chờ | Chờ |
| `local_ToningSaturation` | Chờ | Chờ | Chờ | Chờ | Chờ |
| `local_Whites` | Chờ | Chờ | Chờ | Chờ | Chờ |
| `local_Blacks` | Chờ | Chờ | Chờ | Chờ | Chờ |
| `local_Texture` | Chờ | Chờ | Chờ | Chờ | Chờ |
| `local_Amount` | Chờ | Chờ | Chờ | Chờ | Chờ |
| `local_RefineSaturation` | Chờ | Chờ | Chờ | Chờ | Chờ |

| R4 ảnh | Subject/sky OK/kém | Thời gian từng bước / tổng / commit | Không trời / hộp thoại | Dọn mask / settings diff | History |
| --- | --- | --- | --- | --- | --- |
| `14.jpg` | Chờ | Chờ | Chờ | Chờ | Chờ |
| `13.jpg` | Chờ | Chờ | Chờ | Chờ | Chờ |
| Phong cảnh không người | Chờ | Chờ | Chờ | Chờ | Chờ |
| Trong nhà không trời | Chờ | Chờ | Chờ | Chờ | Chờ |
| Ảnh người dùng | Chờ | Chờ | Chờ | Chờ | Chờ |

Mục tiêu tổng: ảnh mẫu ≤ 15 giây, ảnh người dùng ≤ 10 giây. Nếu R2 hoặc R3 NO-GO, phase 15–16
sử dụng nhánh ảnh mẫu không có vùng. Nếu R4 NO-GO, phase 16–17 dùng ô toàn ảnh cho cả hai ảnh;
phase 16 chỉ tạo mask làm việc trên ảnh người dùng.
