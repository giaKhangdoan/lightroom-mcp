# Style Match cho Lightroom Classic

MCP server hỗ trợ so ảnh và chỉnh màu trong Lightroom Classic 13.0.1 trên Windows.

## Cài đặt và chuẩn bị

1. Dùng catalog thử và bản sao ảnh. Trước lần dùng catalog thật, hãy sao lưu catalog.
2. Trong Lightroom, mở **File → Plug-in Manager → Add**, chọn `plugin/StyleMatch.lrplugin` và bật plugin.
   Sau khi cập nhật file plugin, **Disable** rồi **Enable** trong Plug-in Manager, hoặc khởi động lại LR.
3. Trong **Catalog Settings**, tắt **Automatically write changes into XMP**. Đóng các hộp thoại LR.
4. Plugin tạo `%APPDATA%\lr-style-mcp\allowed_catalogs.json`; mặc định chỉ cho phép catalog thử
   `E:\lr-test\StyleMatchTest\StyleMatchTest.lrcat`. Sửa file này thành mảng JSON chứa đường dẫn
   tuyệt đối của các catalog được phép ghi; dùng `\\` cho mỗi dấu `\` trong JSON. Ví dụ file thực tế
   chứa mảng `["E:\\Ảnh\\Thu.lrcat"]`, không chứa đối tượng.
5. Trong PowerShell tại thư mục dự án, tạo môi trường và cài server:

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e server
   ```

6. Calibration một lần với catalog thử: bật GPU, chọn đúng một ảnh, giữ LR ở **Develop** (nhấn D).
   Tạo chart:

   ```powershell
   .\.venv\Scripts\python.exe calibration/make_chart.py
   ```

   Import `calibration/chart.tif` vào catalog thử, rồi chạy:

   ```powershell
   .\.venv\Scripts\python.exe -m lr_style_mcp.calibrate --backend lr --out calibration/gains-pv6.json
   ```

   Theo lời nhắc, lần lượt chọn chart, một bản sao RAW và một bản sao JPEG cùng Process Version;
   nhấn D và Enter mỗi lần. Không thao tác LR khi đo; chờ khôi phục xong. Nếu khôi phục lỗi,
   chọn lại đúng ảnh, nhấn D và Enter. Xem [hướng dẫn calibration](calibration/README.md) để xử lý lỗi.
   Chạy các lệnh từ thư mục dự án để server tìm được file gains; nếu chạy nơi khác, đặt `LRSM_GAINS`
   thành đường dẫn tuyệt đối tới file đó trong `env` của client.

## Codex CLI

Thêm cấu hình sau vào `~/.codex/config.toml`, đổi đường dẫn Python theo nơi cài. Giữ các cấu hình khác.
Thoát và mở lại Codex, sau đó yêu cầu gọi `lr_status` để kiểm tra kết nối và ảnh đã chọn.
Chỉ chạy **một client MCP** tại một thời điểm. Timeout 120 giây bao gồm ngân sách `match_style`
(mặc định 45 giây, tối đa 100 giây) và bước hoàn tất.
Tắt các MCP server Lightroom khác trong config, nếu không model có thể gọi nhầm tool của chúng.
Nếu Codex không thấy tool `compare`/`match_style`: kiểm tra đã chạy `pip install -e server` (bước 5).

```toml
[mcp_servers.lightroom]
command = 'E:\lightroom-mcp\.venv\Scripts\python.exe'
args = ["-m", "lr_style_mcp"]
env = { PYTHONUTF8 = "1" }
startup_timeout_sec = 20
tool_timeout_sec = 120
```

Codex CLI 0.171.0 đã nhận và xem trực tiếp ảnh trả về trong thử nghiệm D4. `compare` và
`view_current` gửi ảnh tới model của nhà cung cấp client; fingerprint và tối ưu chạy cục bộ.

## Chép phong cách từ ảnh mẫu bất kỳ

Chọn một ảnh của bạn trong Develop, rồi giao cho Codex ví dụ: “Chép phong cách phối màu từ
`E:\lr-test\refs\14.jpg` sang ảnh đang chọn; giữ nguyên độ sáng, ưu tiên nền và bảng màu tổng thể,
hài hoà quần áo nếu cần và giữ da tự nhiên.” Ảnh mẫu có thể là ảnh xuất từ web, không cần XMP.
Codex xem và chỉnh nhiều vòng; khi báo xong, hãy chấm một lần và góp ý một câu để chỉnh tiếp.

Lần đầu với mỗi ảnh mẫu, không chạm Lightroom trong khoảng 15–30 giây khi `style_compare` tạo
bản đồ vùng; máy chậm có thể lâu hơn. Ảnh mẫu được import vào collection **Style Match – references**;
Lightroom 13.0.1 không cho plugin gỡ ảnh khỏi catalog. Cách tự dọn collection và file sao chép có ở
mục [Ảnh mẫu trong catalog](#ảnh-mẫu-trong-catalog). Mỗi mask có thể thêm vài bước History.
Ảnh người dùng được ghim trong phiên; nếu chọn nhầm ảnh, chọn lại ảnh cũ. Ghim hết hạn 30 phút sau
lần so sánh cuối. Không crop hoặc xoay giữa phiên. Ảnh đích chỉ là gợi ý, không phải kết quả bắt buộc;
chỉ yêu cầu vùng `sky` khi cần. Bắt đầu vòng 0 mới chỉ khi người dùng yêu cầu.

| Tool | Công dụng |
| --- | --- |
| `style_compare` | Xem ảnh mẫu, ảnh hiện tại, ảnh đích và số đo theo vòng. |
| `style_draft` | Thử bản nháp WB, Color Grading, Tone Curve và HSL có giới hạn; kết quả cho biết `kept`, `skipped`. |
| `style_restore_round` | Khôi phục slider và mask của một vòng đã đo trong giai đoạn hiện tại. |
| `style_feedback` | Tiếp tục phiên sau khi người dùng góp ý. |

## Sử dụng và giới hạn

- Chọn đúng một ảnh; không thao tác LR trong khi `match_style` chạy. Cắt chữ và UI khỏi ảnh chụp mẫu;
  ảnh mẫu có cạnh dài dưới 256 px kém tin cậy.
- Máy khớp WB và Color Grading, có thể áp `crs:` từ XMP. AI xem ảnh và `hints` để chỉnh tông,
  bão hoà, fade và HSL qua `lr_set_settings`. Nếu không có bin trung tính chung ngay từ đầu,
  `no_comparable_bins` dừng mà không thay đổi ảnh; AI chỉnh bằng mắt qua `compare` và `lr_set_settings`.
  Nếu mất bin giữa phiên, các chỉnh WB/Exposure/`crs:` đã áp có thể vẫn còn: kiểm tra kết quả phiên.
- Vật thể màu nhạt thật có thể bị nhận nhầm là trung tính; ảnh thiếu bề mặt trung tính có thể cho màu sai.
  Kiểm tra bằng mắt. Nhiều AI mask làm render chậm: 14 mask từng khiến `compare` mất khoảng 34 giây.
- `mask_range(kind='color'|'luminance', x, y, refine=50)` tạo mask Color/Luminance Range lấy mẫu tại điểm (x, y) trên ảnh, ví dụ sàn hay cột, rồi chỉnh bằng `mask_set`. Kết quả có `at_point` (mức chọn tại điểm) và `selected_pct`; công thức màu đo trên chart, vùng rất tối có thể lệch. Color Range không tách được hai vật cùng màu (sàn và cột gỗ): dùng `within` (gradient linear/radial) để giới hạn vùng. Tool tự hiệu chỉnh độ sáng theo ảnh (Lightroom đo tương đối theo dải sáng của ảnh) và trả về ảnh overlay đỏ của vùng chọn. Đánh giá: `eval/mask_range_eval.py`.
- `mask_person(parts)` tạo mask People theo bộ phận (facial_skin, eyebrows, body_skin, hair, lips, eye_sclera, iris_pupil, clothes) từ mask Subject. SDK của LrC 13.0.1 không tự cập nhật mask AI, nên server đưa Lightroom lên trước rồi gửi **Ctrl+Alt+U** (Update AI Settings) và chờ tính xong; chỉ gửi khi đúng cửa sổ Lightroom đang ở trên cùng, nếu không thì báo `ai_masks_pending` để người dùng tự bấm. Từ LrC 13.3 plugin áp qua preset để Lightroom tự cập nhật.
- Mask AI dùng ID; `people` là `UNSUPPORTED`. `add_light` hỗ trợ gradient; toạ độ được chuyển về khung
  cảm biến gốc, phép chuyển với CropAngle khác 0 chưa được kiểm trên LR thật.
- `style_compare(reference_path, regions=['subject'], detail=false, restart=false, brightness='keep', skin_check=None)`
  trả ảnh mẫu, ảnh hiện tại và ảnh đích cùng số đo. Chỉ yêu cầu `sky` khi cần; nếu Lightroom hiện
  “No sky detected”, bấm OK. Không thao tác Lightroom trong vòng đầu. Phiên ghim ảnh đang chọn trong
  30 phút từ lần so sánh cuối; để gỡ ghim, hoàn tác khi người dùng đồng ý, đợi hết hạn, hoặc dùng
  `restart=true` để bắt đầu lại khi người dùng yêu cầu. `detail=true` trả thêm số liệu đầy đủ ở vòng 0;
  `brightness='match'` chỉ dùng khi người dùng yêu cầu.
  `target_info.skipped` thay cho `fallback`, liệt kê ô vùng × sáng thiếu dữ liệu ở mẫu: ô đó giữ màu hiện tại;
  vùng mẫu không đủ dữ liệu cũng giữ L hiện tại. Khi không có bản đồ vùng mẫu, vẫn dùng phân bố toàn ảnh mẫu.
  Ghép màu nền↔nền hiện vẫn theo toàn vùng; phần này được xử lý ở phase 26b.
- `subject_qc` reports subject median lightness shift and local contrast ratio versus round 0.
- Trong phiên style có da, `lr_set_settings` trả thêm `skin_risky_keys` và gợi ý kiểm tra da khi ghi
  key màu rủi ro. Đây là cảnh báo (D6), không chặn lệnh ghi và không thay giới hạn bước hiện có.
- `style_restore_round(round)` restores the settings and masks of a measured round in the current stage.
- `style_feedback(note, strength=None, brightness=None, confirm=false)` continues after user feedback;
  confirm manual changes before using `confirm=true`, so revert still restores the original photo.
- `style_draft()` chạy ngay sau vòng 0 (hoặc 1) của `style_compare`: một bản nháp WB + Color Grading + Tone Curve + HSL có biên
  từ gains, kiểm bằng một render, chỉ giữ khi đạt điều kiện cải thiện số đo (`kept`), nếu không trả về giá trị cũ.
  Khi có da, bỏ key màu rủi ro da: Grading midtone/highlight/global, HSL đỏ/cam/vàng và Calibration đỏ;
  WB incremental Temperature/Tint đổi tối đa ±8 so với hiện tại. Ảnh không có da giữ cách dựng nháp cũ.
  Mỗi giai đoạn chỉ một lần; `skipped` ghi lý do `skin_risky` hoặc `in_session` (slider cần probe trong phiên).
- Mỗi lần đánh giá tạo một bước History: một phiên `match_style` thường để lại khoảng 25 bước và một
  snapshot `StyleMatch …`. Hoàn tác mask có thể cần khôi phục snapshot trong **Develop** (nhấn D);
  kiểm tra `masks_restored` vì kết quả có thể chỉ một phần. Chỉ đồng ý `revert_last(confirm=true)`
  khi chấp nhận các thay đổi được nêu có thể bị xoá.

## Cờ QC trong phiên phong cách

`style_compare` trả `qc` (da, nguồn mask da, vùng trung tính, chủ thể so với cảnh và số đo chủ thể),
`qc_blocking` và `qc_advisory`. Mask được đóng băng ở vòng 0; mọi thay đổi so với ảnh lúc đầu,
không phạt riêng việc ảnh gốc vốn có da hồng. `best_round` bỏ các vòng có cờ chặn;
không báo hoàn tất khi `qc_blocking` còn phần tử. Cờ tham khảo giúp chọn cách sửa, không tự chặn.
Vòng sau giữ JSON trong 2.000 ký tự: ưu tiên đủ QC và cờ; có thể rút gọn gợi ý slider/vùng màu,
ghi số mục lược bớt bằng trường `*_omitted`. Các giới hạn ghi thực tế vẫn được kiểm đầy đủ.

Khi thiếu Subject, server dùng thành phần da lớn nhất có tâm trong 60% giữa ảnh làm mask dự phòng.
Mask dự phòng hoặc không đo được da luôn bật `skin_qc_unavailable`. Sau khi nhìn ảnh ghép, gọi
`style_compare(..., skin_check='mô tả da thực tế nhìn thấy trên ảnh ghép')` với ít nhất 20 ký tự
(sau bỏ khoảng trắng đầu/cuối) để gỡ riêng cờ này **trong vòng đang đo**. Ghi chú được lưu cùng vòng;
không gỡ các cờ da khác và không tự áp dụng cho những vòng sau.

Trong bảng, `0` là số đo lúc đầu; Δ là hiện tại trừ lúc đầu. L, a*, b*, C là số đo Lab trên mask
đóng băng; h tính bằng độ. Dấu `>`/`<` là so sánh nghiêm ngặt; `≥` bao gồm điểm biên.

| Cờ | Mức | Điều kiện |
| --- | --- | --- |
| `skin_yellow` | Chặn | h > 60°, h > h0 + 3° và (Δh > 6° hoặc Δb* > 6). |
| `skin_pink` | Chặn | h < 42° và h < h0 − 3°. |
| `skin_pale` | Chặn | ΔL > 4 và C < 0,9 × C0. |
| `subject_offtone` | Chặn | Δab chủ thể và Δab cảnh ngược hướng (tích vô hướng < 0), độ dịch cảnh ≥ 2. |
| `subject_darker` | Chặn | L trung vị chủ thể giảm > 3. |
| `skin_qc_unavailable` | Chặn | Chỉ có mask da dự phòng hoặc không có mask da, chưa có `skin_check` hợp lệ ở vòng này. |
| `skin_desaturated` | Tham khảo | C < 0,8 × C0. |
| `skin_flat` | Tham khảo | Tỉ lệ tương phản Laplace < 0,85 hoặc dải L p90−p10 < 0,8 lần lúc đầu. |
| `skin_clipped` | Tham khảo | Tỉ lệ pixel da L > 97 tăng > 0,5 điểm phần trăm. |
| `skin_smooth` | Tham khảo | Texture/Clarity < −30 trên da, toàn ảnh hoặc mask xác định chồng da. |
| `skin_warmth` | Tham khảo | Δb* da / Δb* cảnh ngoài 0,1–0,45 khi \|Δb* cảnh\| ≥ 2. |
| `neutral_cast` | Tham khảo | Độ lớn mean Δab vùng trung tính > 6; loại vùng đã duyệt đổi màu khi có `exclude`. |
| `subject_softer` | Tham khảo | Tương phản cục bộ chủ thể giảm > 15% (tỉ lệ < 0,85). |

## Lỗi và cách xử lý

| Mã | Ý nghĩa | Cách xử lý |
| --- | --- | --- |
| `BUSY` | Server đang xử lý hoặc chờ render. | Chờ lệnh trước kết thúc. |
| `CANCELLED` | Phiên bị huỷ. | Chờ bước hoàn tất rồi kiểm tra ảnh. |
| `CATALOG_NOT_ALLOWED` | Catalog chưa được phép ghi. | Thêm đường dẫn vào allowed catalogs. |
| `EXPORT_FAILED` | LR không xuất được ảnh xem trước. | Kiểm tra ảnh gốc, ổ đĩa và hộp thoại LR. |
| `FINALIZE_TIMEOUT` | Hết thời gian hoàn tất phiên. | Kiểm tra ảnh và trạng thái phiên trước khi thử lại. |
| `GRADIENT_ROLLBACK_FAILED` | Không xác minh được khôi phục mask. | Kiểm tra mask và snapshot trong Develop. |
| `GRADIENT_WRITE_FAILED` | Ghi gradient thất bại; đã xác minh khôi phục. | Kiểm tra mask rồi thử lại. |
| `INTERNAL_ERROR` | Lỗi nội bộ không phân loại. | Xem thông báo chi tiết và log plugin. |
| `INVALID_ARGUMENT` | Tham số không hợp lệ hoặc ngoài khoảng. | Sửa tham số theo mô tả tool. |
| `INVALID_CALIBRATION` | File calibration hỏng hoặc sai Process Version. | Chạy lại calibration cho Process Version hiện tại. |
| `LR_BLOCKED` | LR không phản hồi kịp. | Đóng hộp thoại LR, chờ render và thử lại. |
| `LR_BUSY` | LR đang bận hoặc client khác kết nối. | Đóng client khác và hộp thoại LR, rồi thử lại. |
| `LR_NOT_CONNECTED` | Chưa kết nối được plugin. | Mở LR và bật plugin; xem hướng dẫn khởi động bên dưới. |
| `STEP_LIMIT` | Slider change exceeds the round limit. | Choose a value in `allowed`. |
| `ROUND_LIMIT` | The stage exceeded its time or round limit. | Restore the best round or wait for feedback. |
| `BRIGHTNESS_LOCKED` | Brightness is locked. | Unlock only at the user's request. |
| `PEOPLE_UNAVAILABLE` | Lightroom found no person in the photo for `mask_person` (even its own People panel). | Use `mask_range` on the skin with a radial `within`. |
| `TOO_MANY_SLIDERS` | More than 25 global sliders would be changed. | Reduce the number of sliders. |
| `MASK_LIMIT` | Phiên phong cách đã đủ bốn mask của công cụ. | Không xoá mask vùng; hỏi người dùng trước khi bắt đầu lại. |
| `MASK_DELETE_FAILED` | Mask vẫn còn sau lệnh xoá. | Kiểm tra mask trong LR, thử lại hoặc dùng snapshot. |
| `MASK_NOT_FOUND` | Không tìm thấy ID mask. | Gọi `mask_list` và dùng ID hiện có. |
| `MATCH_FAILED` | Quá trình khớp thất bại. | Xem thông báo, kiểm tra ảnh và thử lại. |
| `MULTIPLE_PHOTOS` | Đang chọn nhiều ảnh. | Chọn đúng một ảnh. |
| `NEEDS_CONFIRM` | Có thay đổi từ sau phiên. | Xem khác biệt và hỏi người dùng trước khi xác nhận. |
| `NEEDS_DEVELOP` | Khôi phục snapshot cần Develop. | Nhấn D trong LR rồi thử lại. |
| `NO_STYLE_SESSION` | No live style session for the selected photo. | Run `style_compare` round 0. |
| `DRAFT_ALREADY_DONE` | A draft has already been attempted in this stage. | Continue editing or restart. |
| `NOT_CALIBRATED` | Chưa có file gains. | Chạy calibration ở trên. |
| `NOT_OWNED` | Mask cần xoá không do phiên hiện tại tạo. | Chỉ xoá mask do phiên hiện tại tạo. |
| `NO_DETECTION` | AI không tìm thấy vùng cần tạo mask. | Kiểm tra ảnh và hộp thoại LR, chọn vùng khác. |
| `NO_PHOTO` | Chưa chọn ảnh. | Chọn đúng một ảnh. |
| `NO_SESSION` | Không có phiên để hoàn tác. | Chọn lại ảnh có phiên hoặc tạo phiên mới. |
| `OLD_PROCESS_VERSION` | Process Version quá cũ. | Nâng cấp Process Version trong LR. |
| `PHOTO_NOT_FOUND` | Không tìm thấy ảnh theo ID. | Chọn lại ảnh trong catalog. |
| `READBACK_FAILED` | Giá trị mask đọc lại không khớp. | Kiểm tra mask trong LR trước khi thử lại. |
| `READBACK_TIMEOUT` | Settings mask chưa ổn định kịp. | Chờ LR xử lý, kiểm tra rồi thử lại. |
| `RECOVERY_WRITE_FAILED` | Không lưu được dữ liệu phục hồi phiên. | Kiểm tra quyền ghi và dung lượng ổ đĩa. |
| `REFERENCE_PHOTO` | Ảnh đang chọn là ảnh mẫu. | Chọn ảnh của bạn. |
| `REF_IMPORT_FAILED` | Không import được ảnh mẫu hoặc tạo collection. | Kiểm tra đường dẫn ảnh và catalog. |
| `REF_COLLECTION_MISSING` | Không tìm thấy collection ảnh mẫu. | Import ảnh mẫu trước khi chọn. |
| `REFERENCE_MASKS_PRESENT` | Không dọn được mask trên ảnh mẫu. | Kiểm tra mask trong Lightroom trước khi thử lại. |
| `REF_IS_DIRECTORY` | Đường dẫn mẫu là thư mục. | Chọn file ảnh mẫu. |
| `REF_NOT_FOUND` | Không tìm thấy ảnh mẫu. | Kiểm tra đường dẫn tuyệt đối. |
| `REF_NOT_IMAGE` | File mẫu không đọc được như ảnh. | Chọn file ảnh hợp lệ. |
| `SET_FAILED` | Một hoặc nhiều setting không ghi được. | Xem chi tiết, kiểm tra LR và setting. |
| `SELECTION_RESTORE_FAILED` | Không khôi phục được ảnh đang chọn. | Chọn lại ảnh của bạn trong Lightroom. |
| `REF_RESTORE_FAILED` | Không dọn được mask trên ảnh mẫu. | Kiểm tra và xoá mask trên ảnh mẫu. |
| `INJECTED_FAILURE` | Lỗi được tiêm trong bài kiểm tra. | Chỉ dùng khi thử nghiệm. |
| `SELECTION_FAILED` | Không chọn được ảnh mẫu. | Kiểm tra selection và collection trong Lightroom. |
| `SELECTION_PENDING` | Còn selection đã lưu chưa khôi phục. | Chạy khôi phục selection trước khi thử lại. |
| `SNAPSHOT_FAILED` | Không tạo hoặc khôi phục được snapshot. | Kiểm tra catalog và Develop rồi thử lại. |
| `SNAPSHOT_NOT_FOUND` | Không tìm thấy snapshot. | Chọn đúng ảnh và kiểm tra panel Snapshots. |
| `SOURCE_MISSING` | Thiếu ảnh gốc hoặc preview dùng được. | Kết nối lại ảnh gốc hoặc tạo Smart Preview. |
| `TARGET_CHANGED` | Ảnh đã đổi khi ghi hoặc có phiên phong cách sống trên ảnh khác. | Chọn lại ảnh phiên, hoàn tác hoặc bắt đầu lại khi người dùng yêu cầu. |
| `UNAUTHORIZED` | Token kết nối không hợp lệ. | Disable/Enable plugin và khởi động lại client. |
| `UNKNOWN_COMMAND` | Lệnh bridge không được hỗ trợ. | Kiểm tra phiên bản server và plugin. |
| `UNKNOWN_KEY` | Key setting không được hỗ trợ. | Dùng key được LR trả về, không ghi trực tiếp mask. |
| `UNSUPPORTED` | Chức năng hoặc loại mask không hỗ trợ. | Dùng subject, sky hoặc background thay cho people. |
| `WRITE_TIMEOUT` | Không vào được phiên ghi catalog kịp. | Đóng hộp thoại và kiểm tra LR trước khi thử lại. |

Nếu `LR_NOT_CONNECTED` sau khi mở LR, hoặc log báo `No available Style Match port pair`, vào
**File → Plug-in Manager → Style Match → Disable**, rồi **Enable**; sau đó thử lại.

## Gemini (chưa kiểm)

Gemini là tuỳ chọn và chưa được kiểm thử. Nếu dùng, cấu hình `~/.gemini/settings.json` với server
tên `lightroom` (không có `_`), giữ timeout mặc định và đổi đường dẫn Python:

```json
{"mcpServers": {"lightroom": {"command": "E:\\lightroom-mcp\\.venv\\Scripts\\python.exe", "args": ["-m", "lr_style_mcp"], "env": {"PYTHONUTF8": "1"}}}}
```

## Thông số mask

| Tham số | Khoảng | Ý nghĩa |
| --- | --- | --- |
| Exposure | −4…4 | Phơi sáng |
| Contrast, Highlights, Shadows | −100…100 | Tương phản và vùng sáng/tối |
| Temp, Tint, Saturation | −100…100 | Nhiệt độ, sắc độ và độ bão hòa |
| Clarity, Dehaze, Texture | −100…100 | Độ nét cục bộ, khử mờ và kết cấu |
| Hue | −180…180 | Xoay sắc màu |
| Whites, Blacks | −100…100 | Điểm trắng và đen |
| Amount | 0…200 | Cường độ mask |

## Ảnh mẫu trong catalog

Ảnh mẫu được nhập một lần theo nội dung vào collection **Style Match – references** và ở lại catalog.
Để dọn, chọn collection trong Library, nhấn Ctrl+A rồi chọn Remove from Catalog. Thư mục
`%LOCALAPPDATA%\lr-style-mcp\refs` lớn dần theo số ảnh mẫu; có thể xóa sau khi gỡ ảnh khỏi catalog.
Lần sau ảnh sẽ được nhập lại và tính lại vùng. Mọi ảnh nằm trong thư mục này đều được coi là ảnh mẫu.
Tắt **Automatically write changes into XMP** trong Catalog Settings; SDK không kiểm tra được cài đặt này.


Trước khi chạy kiểm thử Lightroom phase 15 với `-m lr`, xóa các ảnh tham chiếu thử khỏi
catalog thử, rồi làm trống `%LOCALAPPDATA%\lr-style-mcp\refs`. Hai bản sao do spike tạo
có hash bắt đầu bằng `0e89d7` và `f8ac45` cũng cần được dọn.

Lần `style_compare` đầu với ảnh mẫu mới, không thao tác trong Lightroom khoảng 15 giây.
Việc tạo bản đồ vùng có thể thêm 2–3 bước History cho mỗi mask trên ảnh của bạn.

Cache alpha vùng (.npz) trong thư mục `refs` cũng lớn dần theo ảnh mẫu và các vùng được yêu cầu.
Xóa cache `.npz` để tính lại nếu Lightroom đổi model AI; giữ ảnh JPEG khi cần trong catalog.
Trong phiên phong cách, `add_light` và mask vùng đều tính vào giới hạn bốn mask.
Không crop giữa phiên; bắt đầu vòng 0 mới nếu cần bản đồ vùng sau khi crop.
