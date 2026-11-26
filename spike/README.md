# Kiểm tra plugin Style Match

Chỉ dùng catalog thử và bản sao ảnh; tắt tự động ghi XMP. Trong Lightroom Plug-in Manager, gỡ bản cũ,
thêm lại `plugin/StyleMatch.lrplugin`, rồi thoát và mở lại Lightroom. Nếu plugin chưa tự chạy, bấm
Library → Plug-in Extras → Style Match: status.

Chuẩn bị ảnh RAW, JPEG, ảnh A và B, ảnh offline không có Smart Preview, ảnh offline có Smart Preview,
và ảnh lớn để xuất 4096 px. Sau đó chạy:

```powershell
.venv\Scripts\python.exe spike\run_spike.py verify-plugin
```

Làm theo từng lời nhắc. Kết quả từng bước được nối vào `spike/out/verify-plugin.jsonl`.
Khi kiểm tra không cần Lightroom, chạy:

```powershell
.venv\Scripts\python.exe -m pytest spike -q -p no:faulthandler
```
