# AGENTS.md — lightroom-mcp (hướng dẫn cho Codex khi phát triển dự án)

Từ 2026-11-30, Codex tự làm tiếp các phase còn lại; Claude không còn giám sát. File này là toàn bộ bộ quy tắc
và ngữ cảnh. Trả lời người dùng bằng **tiếng Việt**, ngắn gọn.

## Dự án

- MCP server Python `server/src/lr_style_mcp/` + plugin Lua `plugin/StyleMatch.lrplugin/` (hiện **0.5.17**) cho
  Lightroom Classic 13.0.1 (Windows). Mục tiêu: chép phong cách màu của một ảnh mẫu trên web sang ảnh người dùng,
  da tự nhiên, không ám màu chủ đạo lên toàn ảnh.
- Kế hoạch đang làm: `plans/lr-color-skills/plan.md` (đã duyệt D1–D8), spec `plans/lr-color-skills/spec.md`,
  từng phase `plans/lr-color-skills/phase-*.md`, kết quả spike `plans/lr-color-skills/spike.md` (đọc mục
  "Kết luận cho các phase sau" trước khi làm 23b/28/29a/29b).
- Trạng thái phase: `feature_list.json` (id = tên file phase, `not_started` → `active` → `passing`).
- Ghi chú E2E/đánh giá: `eval/results.md`; cặp ảnh chấm: `eval/ref_pairs.json` (p1, p2 tune; p3, p6, p5 score — khoá).

## Thứ tự phase còn lại

23b → 24 → 25a → 25b → 26 → 26b → 27 → 28 → 29a → 29b → 30 → 31a → 31b → 32 → 33 → 33b
(phụ thuộc chi tiết: bảng "Phase index" trong `plan.md`; không làm phase khi phụ thuộc chưa `passing`).

## Quy trình mỗi phase (bắt buộc)

1. Đọc file phase + phần liên quan của spec, `spike.md`, Session Notes cuối `plan.md`. Đặt phase `active`.
2. Lỗi/bug (như 23b): tìm nguyên nhân gốc bằng bằng chứng (log, tái hiện) **trước** khi sửa; viết test hồi quy
   fail trên code cũ, xanh sau sửa.
3. Làm thay đổi nhỏ nhất giải quyết trọn yêu cầu; dùng lại code sẵn có; không thêm dependency; không viết
   abstraction "để sau". Dòng ≤ ~110 ký tự; comment chỉ cho "tại sao".
4. Test: `$env:PYTHONUTF8='1'; .venv\Scripts\python.exe -m pytest <file test của phase> -q -p no:faulthandler`,
   rồi toàn bộ `.venv\Scripts\python.exe -m pytest server/tests spike -q -p no:faulthandler` (~9 phút).
   Vài test tốc độ hay trượt vì máy chậm: chạy lại riêng, báo cả hai kết quả, **không nới ngưỡng**.
   Không bao giờ nới/xoá assertion cũ; nếu test cũ mã hoá hành vi cũ đã được duyệt thay đổi thì sửa và giải thích.
5. Tự review diff theo checklist: đúng yêu cầu phase; mọi lệnh ghi vào LR có khôi phục (snapshot/`revert_last`)
   kể cả khi lỗi; không ghi khi chưa có cổng/guard; xử lý error dict của tool; không lộ dữ liệu; test đủ nhánh.
6. Phần cần Lightroom thật: **không tự chạy** — viết hướng dẫn tiếng Việt từng bước cho người dùng
   (lệnh PowerShell, chọn ảnh nào, nhìn gì, gửi lại gì). Đợi kết quả, ghi số đo vào `spike.md`/`eval/results.md`.
7. Đạt hết acceptance của phase → `feature_list.json` `passing` + evidence một dòng, cập nhật Session Notes cuối
   `plan.md` (ghi đè), **commit một commit cho mỗi phase** (`type(scope): ...`). **Không push** trừ khi người dùng bảo.

## Quy tắc cứng

- Không mạng. Không sửa `docs/`, `reports/`, `research_notes/` (chưa commit, của người dùng), `eval/ref_pairs.json`.
- Sửa bất kỳ file Lua nào → tăng version plugin: `Info.lua` (revision), chuỗi version trong `Bridge.lua`,
  `Commands.lua`, và tuple trong `spike/test_plugin_lua.py`. Người dùng phải **thoát và mở lại Lightroom**.
- Sửa server → người dùng phải **thoát hẳn app Codex** rồi mở lại (Codex giữ tiến trình MCP cũ).
- Thêm key develop mới: `plugin/StyleMatch.lrplugin/keys.json` + `server/tests/data/keys-toy.json`
  (plugin và server đều từ chối key lạ).
- Test thật trên LR: `$env:LRSM_TEST_ALLOW_WRITES='1'`, `-m lr`, `LRSM_REF_DIR=E:\lr-test\refs`, catalog thử
  `E:\lr-test\StyleMatchTest\StyleMatchTest.lrcat`, ảnh thật ở `E:\lr-test\demo14\`, `E:\lr-test\eval\anh\`.
- Log plugin: `C:\Users\khang\OneDrive - khangdeptrai23\Documents\LrClassicLogs\StyleMatch.log`.

## Sự thật đã đo (đừng đoán lại)

- Mask People (`mask_person`): chỉ đổi thông số qua `mask_set`; ghi đè thô entry People làm mask mất tác dụng.
  LR cần Update AI (plugin `ai_update` tự chạy `UpdateAI.ps1`). `PEOPLE_UNAVAILABLE` khi LR không thấy người (d14_2).
- Curve trong mask: `RedCurve/GreenCurve/BlueCurve` **và** `ExtendedRedCurve…`, cùng điểm, dạng chuỗi `"x,y"`.
- `CropAngle` SDK +2 = UI −2 (nội dung xoay ngược chiều kim đồng hồ); LR tự thu crop và không nở lại → ghi lại
  `CropLeft/Right/Top/Bottom`. Upright 1–4 dùng được một mình; 5 vô dụng. Key mới chưa có giới hạn bước.
- `MASK_LIMIT` = 10 (vòng ≈ 1,3 s với 10 mask). Mask môi trường = bản sao Subject với `MaskInverted`.
- Gain trên da (mỗi đơn vị slider local): mask People Temp → 0,38 b*, Tint → 0,11 a*, Sat → 0,25 C,
  Exposure → 16 L/EV; mask Color Range ≈ 1/3 mức đó.
- Range mask: blend 0 = cộng, 1 + MaskValue 0 = trừ; LR chuẩn hoá theo ảnh nên `mask_range` dò ở −2 EV.
- Alpha đo bằng −1 EV không tin được trên nền tối (vùng mơ hồ 40–50%).
- Codex E2E: skill tự kích hoạt không tin được (catalog > 300 skill) → định tuyến qua `instructions` của MCP.

## Người dùng

- Thợ chỉnh ảnh; ghét nhất: da/chủ thể ám vàng, da trắng hồng bệch, áp màu lên cả ảnh như preset.
- Đánh giá bằng mắt là thước đo cuối; luôn cho xem ảnh (composite) khi báo kết quả.
- Thời gian mục tiêu ≤ 10 phút/ảnh (không tính chờ duyệt), một điểm dừng duyệt thẻ phong cách.
