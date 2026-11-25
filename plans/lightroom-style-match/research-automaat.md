# Tham khảo: Automaat/lightroom-mcp

**Date:** 2026-11-25. **Commit đã đọc:** `c64c7cc` (2026-11-24). **Licence:** MIT (© 2026 Marcin Skalski).
**Quyết định của người dùng:** chỉ tham khảo, **tự viết plugin riêng**. Không fork.

## Repo này là gì

- **Quy mô rất lớn:** khoảng 40k dòng Lua (64 file), server TypeScript.
- **Bao phủ toàn bộ Lightroom:** catalog, import, keyword, collection, export, mask, develop.
- **Lõi của mình họ không có.** Lệnh `matchPhotoStyle` (`HandlerDevelop.lua:1063`) chỉ **chép develop settings giữa hai ảnh đã có trong catalog**. Nó không phân tích pixel của ảnh mẫu bên ngoài, cũng không có bộ tối ưu. Phần dấu vân tay + tối ưu là phần mới, phải tự làm.

## Học cách làm, viết lại gọn cho dự án mình

MIT cho phép chép code nhưng phải giữ copyright notice. Nếu chép nguyên đoạn nào thì ghi vào `NOTICE`.

| Vấn đề | Họ làm thế nào | File tham khảo |
|---|---|---|
| Cầu nối socket | 2 `LrSocket.bind`: `mode="receive"` (cổng request) và `mode="send"` (cổng response). Khi `onClosed` thì đánh cờ cần bind lại. Có **generation counter** để instance cũ sau khi reload plugin không giữ cổng. | `PluginInfoProvider.lua:559`, `:652` |
| Xác thực | Mỗi lần plugin khởi động, ghi **token ngẫu nhiên** (`LrUUID`) ra file trong thư mục người dùng; server đọc file để gửi kèm. Token đổi nghĩa là đã có instance mới chiếm chỗ. | `PluginInfoProvider.lua:107-190` |
| Tự load khi mở Lightroom | `LrForceInitPlugin = true` **kèm ít nhất một menu item**, nếu không thì không eager load. | `Info.lua` |
| Cổng mặc định | 58763/58764, trùng với MIDI2LR. **Mình dùng cổng khác** (ví dụ 58790/58791) và cho đổi qua biến môi trường. | `server/src/cli.ts:13` |
| Chờ Lightroom ghi xong | Hàm `waitFor(predicate, timeout)` poll mỗi 0,1 giây; `MaskSettle.waitForCommit` so trường đã lưu trước và sau, timeout 8 giây. | `DevelopSession.lua:24`, `MaskSettle.lua` |
| Chọn đúng ảnh trước khi dùng `LrDevelopController` | `setSelectedPhotos` rồi chờ `getTargetPhoto() == photo` (retry). | `DevelopSession.lua:52` |
| Snapshot | `photo:createDevelopSnapshot(name, replace)` và `applyDevelopSnapshot(id)` trong write access; tên snapshot có serial để không trùng. | `HandlerSnapshots.lua:52,71` |
| Ghi thông số hàng loạt | Kiểm tra mọi item trước, rồi mở **một** `withWriteAccessDo` và gọi `applyDevelopSettings`. Item lỗi thì không ghi gì. | `HandlerDevelop.lua:1124-1190` |
| Tạo AI mask | Kiểm tra `LrDevelopController` có đủ hàm (`createNewMask`, `selectMask`, `getAllMasks`…) rồi mới gọi; so `getAllMasks()` trước và sau để tìm mask mới. Mask API cần LrC ≥ 11. | `HandlerMaskCreate.lua:40,111,287`, `DevelopSession.lua:19` |
| Ghi toạ độ gradient | Ghi thẳng `CorrectionMasks` qua `applyDevelopSettings`, nhưng **khoá theo phiên bản**: chỉ bật trên LrC 15.6 và 16.0, các bản khác báo lỗi. | `GuardedMaskWrite.lua:8,389` |
| JSON trong Lua | Tự viết khoảng 270 dòng, có escape ký tự điều khiển (lỗi họ đã gặp: thiếu escape khiến server không parse được). | `JSON.lua` |
| Test không cần Lightroom | Server có `tests/helpers/fake-plugin.ts`: plugin giả nói đúng giao thức socket. | `server/tests/helpers/` |

## Không theo họ

- **Preview qua `requestJpegThumbnail`** (`HandlerPreview.lua`): Lightroom trả preview cache lớn hơn kích thước yêu cầu (hỏi 512 → nhận 855px), có thể là bản cũ. Dùng để **AI xem** thì được, **dùng để đo trong vòng tối ưu thì không**. Mình đo bằng `LrExportSession` ra file tạm (theo `research-sdk.md`).
- **Base64 ảnh qua socket:** mình truyền đường dẫn file.
- **Server TypeScript:** mình dùng Python, vì cần numpy/scipy/DFO-LS.
- **Phạm vi rộng:** mình chỉ cần khoảng 10 lệnh (ping, chọn ảnh, get/set settings, render, snapshot, mask cơ bản).

## Hệ quả cho plan

1. `add_light` (toạ độ gradient) **không thể là P1 vô điều kiện**. Chính repo này chỉ tin ghi geometry trên LrC 15.6/16.0. Trên 13.x, spike phải chứng minh được, nếu không thì xuống P2.
2. Spike FR-00 nên **mượn thẳng các mẫu ở trên** (2 socket + token + waitFor) để có khung tối thiểu nhanh, rồi đo timing và độ cũ (staleness) của preview trên máy người dùng.
3. `LrSdkVersion = 8.0` vẫn chạy trên LrC mới; mask API được kiểm tra lúc chạy bằng cách xem hàm có tồn tại không, không dựa vào số phiên bản.
