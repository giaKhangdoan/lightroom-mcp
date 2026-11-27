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
| R1 | 2026-11-27, plugin 0.5.2 (logic R1 giống 0.5.3), ảnh `d14_1.jpg`, mask Subject; commit ~2.2–2.6 s mỗi lần; dọn sạch (`cleaned: true`, cleanup_diff rỗng); người dùng không bấm LR | 6/8 GO; ToningHue/Saturation NO-GO qua controller | 14 |
| R2 | 2026-11-27, code 0.5.3 (ping còn ghi nhầm 0.5.2 ở Commands.lua, đã sửa): ảnh mẫu đã có sẵn từ lần chạy trước → `first` 9 ms reused, `second` 10 ms reused, bản đổi tên 11 ms reused; collection "Style Match – references" đúng 1 ảnh; selection/source trước = sau; không có XMP sidecar; All Photographs 29. Chưa đo được ms của lần import thật đầu tiên; guard: catalog `E:\lr-test\GuardTest\GuardTest.lrcat` (ngoài allowlist, plugin 0.5.3) → `CATALOG_NOT_ALLOWED` trước mọi ghi, catalog vẫn 0 ảnh | **GO** | 15 |
| R3 | 2026-11-27, Develop, nguồn Previous Import, ảnh `548FFF20…`: 10 lần chọn ảnh mẫu rồi khôi phục — chọn median 2.29 s (p95 2.45), khôi phục median 1.83 s (p95 2.31), tổng median 4.18 s (p95 4.62); khôi phục đúng 10/10 (module, nguồn, ảnh như trước). `--click`: người dùng bấm `d14_10.jpg` khi LR đang ở ảnh mẫu → tool vẫn khôi phục đúng ảnh ban đầu (`548FFF20…`, Develop, Previous Import), chọn 2.13 s + khôi phục 1.72 s. `--kill`: dừng sau khi chọn ảnh mẫu (2.31 s), LR ở lại ảnh mẫu; `--resume` (không restart LR) khôi phục đúng ảnh ban đầu, 1.59 s — trạng thái chờ khôi phục được giữ trong plugin giữa hai lần gọi | **GO** | 16 |
| R4 | 2026-11-27: chất lượng — người dùng: subject bắt đúng, ôm người, lem nhẹ ở viền; sky bắt đúng vùng trời (14.jpg), lem nhẹ. An toàn — mọi lượt `cleaned: true`, `remaining_masks` rỗng, `settings_diff` rỗng, khôi phục đúng ảnh. Thời gian — mỗi vùng 20–26 s (tạo mask 4.5–10.6 s, đặt −4 0.55 s, chờ commit ~2.2 s, render tối ~1 s, reset 2.8 s, xoá 3.7 s, dọn 7.5 s); ảnh người dùng 33 s (subject + sky NO_DETECTION), 13.jpg 44 s, 14.jpg 46 s (gồm chọn/khôi phục). History: ảnh người dùng +6 bước, ảnh mẫu 6/11 | **GO chất lượng; NO-GO thời gian** (mục tiêu ảnh mẫu ≤ 15 s, ảnh người dùng ≤ 10 s) | 16, 17 |

| R1 tham số | Range | Min/max/lẻ và bước | Key lưu / thang | Panel | GO/NO-GO |
| --- | --- | --- | --- | --- | --- |
| `local_Hue` | −180…180 | min/max/12.5/12.24/12.26 đọc lại đúng (12.5→12.49992); bước ~0.02 | `LocalHue` = giá trị/180 | Không quan sát được (đã khôi phục) | **GO** |
| `local_ToningHue` | getRange −100…100 nhưng getValue không đọc được | — | `LocalToningHue` có trong settings | — | **NO-GO** qua controller (chỉ ghi được qua masks_write nếu cần) |
| `local_ToningSaturation` | như trên | — | `LocalToningSaturation` có trong settings | — | **NO-GO** qua controller |
| `local_Whites` | −100…100 | min/max/lẻ đúng; bước ~0.02 | `LocalWhites2012` = giá trị/100 | Không quan sát được | **GO** |
| `local_Blacks` | −100…100 | min/max/lẻ đúng; bước ~0.02 | `LocalBlacks2012` = giá trị/100 | Không quan sát được | **GO** |
| `local_Texture` | −100…100 | min/max/lẻ đúng; bước ~0.02 | `LocalTexture` = giá trị/100 | Không quan sát được | **GO** |
| `local_Amount` | 0…200 | min/max/lẻ đúng; bước ~0.02 | `CorrectionAmount` = giá trị/100 | Không quan sát được | **GO** |
| `local_RefineSaturation` | 0…100 | lưu số nguyên (12.5→13, 12.24/12.26→12); lần đọc 100 quá sớm (24 ms) | `LocalCurveRefineSaturation` 0…100 | Không quan sát được | GO nhưng không cần cho phối màu |

| R4 ảnh | Subject/sky OK/kém | Thời gian từng bước / tổng / commit | Không trời / hộp thoại | Dọn mask / settings diff | History |
| --- | --- | --- | --- | --- | --- |
| `14.jpg` | subject OK (lem nhẹ), sky OK (lem nhẹ; area 0.148, ambiguous 0.106) | subject 23.9 s, sky 21.7 s, tổng 45.6 s; commit 2.2–2.3 s | có trời | dọn sạch, diff rỗng | 11 |
| `13.jpg` | subject OK (lem nhẹ; area 0.015) | subject 25.6 s, sky 18.5 s (NO_DETECTION), tổng 44.1 s | không có trời → NO_DETECTION, không hộp thoại | dọn sạch, diff rỗng | 6 |
| Phong cảnh không người | Chờ | Chờ | Chờ | Chờ | Chờ |
| Trong nhà không trời | Chờ | Chờ | Chờ | Chờ | Chờ |
| Ảnh người dùng | Chờ | Chờ | Chờ | Chờ | Chờ |

Mục tiêu tổng: ảnh mẫu ≤ 15 giây, ảnh người dùng ≤ 10 giây. Nếu R2 hoặc R3 NO-GO, phase 15–16
sử dụng nhánh ảnh mẫu không có vùng. Nếu R4 NO-GO, phase 16–17 dùng ô toàn ảnh cho cả hai ảnh;
phase 16 chỉ tạo mask làm việc trên ảnh người dùng.

**Kết luận R4 (supervisor):** bản đồ vùng đủ tốt (lem viền nhẹ chấp nhận được cho số đo thống kê). Thời gian vượt mục tiêu ~2–3 lần: phase 16 phải bỏ bước reset −4 (xoá mask là đủ), gộp dọn/kiểm tra một lần, chỉ tạo sky khi Codex yêu cầu (đã có trong plan); đo lại, nếu vẫn vượt thì ngân sách vòng 0 với ảnh mẫu mới cần người dùng duyệt lại (~60 s).
