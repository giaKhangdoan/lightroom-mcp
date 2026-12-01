# Spike Lightroom Classic 13.0.1

Dùng catalog thử `E:\lr-test\StyleMatchTest.lrcat`, tắt XMP auto-write, bật GPU và tải model AI mask.
Cài plugin 0.5.17, thoát và mở lại Lightroom. Chọn bản sao ảnh trong Develop. Mỗi lần chạy ghi JSONL
trong `spike/out/lr-color/`; kiểm tra `restored_exact` và báo ngay nếu là `false`.

Trong PowerShell tại thư mục dự án:

```powershell
$env:PYTHONUTF8='1'
$env:LRSM_TEST_ALLOW_WRITES='1'
```

- **S1:** Chọn bản sao d14_1, tạo mask Brush hoặc Linear và vẽ curve Đỏ, Xanh lam trong mask.
  Chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s1 dump`, rồi
  `.venv\Scripts\python.exe spike/lr_color_spike.py s1 write`. Quan sát panel curve và màu ảnh;
  gửi ảnh màn hình và `spike/out/lr-color/s1.jsonl`.
- **S2:** Chọn bản sao ảnh nghiêng, chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s2`.
  Thứ tự: CropAngle +2, −2, 0 → Upright 1..5 → Upright 0 → CropAngle +2 rồi một gradient tối.
  Mỗi lần dừng, quan sát chiều xoay, viền trắng, crop tự thu và hiệu ứng Upright; nhấn Enter để tiếp tục.
  **Không bấm sang ảnh khác** trong lúc chạy; nếu lỡ bấm, script nhắc chọn lại.
  Gửi ghi chú, `spike/out/lr-color/s2.jsonl` và thư mục `s2/`.
- **S3:** Chọn bản sao d14_1, chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s3` (vài phút),
  không chạm Lightroom. Gửi `s3.jsonl` (dòng `summary` có `MASK_LIMIT`).
- **S4:** Chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s4` lần lượt trên bản sao d14_1 và
  d14_2. Xem `s4/<tên ảnh>/subtract_alpha.png`, `inverted_alpha.png` (trắng = vùng được phủ): có phải
  "toàn ảnh trừ người" không; chấm OK/kém cho từng ảnh.
- **S5:** Chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s5` lần lượt trên bản sao d14_1 và
  d14_2 (ảnh lưu ở `s5/<tên ảnh>/`); không chạm Lightroom. Gửi `s5.jsonl`.
- **S6:** Đặt `E:\lr-test\refs\IMG_6431.png`, chọn `p09_IMG_6420.png`, chạy
  `.venv\Scripts\python.exe spike/lr_color_spike.py s6`. Nếu lỗi, gửi `s6.jsonl` và log plugin
  (`Documents\LrClassicLogs\StyleMatch.log`, dòng `SELECTION_FAILED`).
- **S7:** Kiểm tra các file phiên phase 22 trong `%LOCALAPPDATA%\lr-style-mcp\sessions`;
  chạy `.venv\Scripts\python.exe spike/lr_color_spike.py s7`.
  Chọn đúng ảnh khi được nhắc; gửi JSONL và thư mục `s7/`.

## Ngưỡng và kết quả người dùng điền

- S1: GO nếu có key curve kênh và readback khớp 100% điểm.
- S2: GO khi xác định được dấu, crop, tác dụng Upright và revert khớp 100% key.
- S3: chọn N lớn nhất trong 4, 6, 8, 10 có tổng trung vị ba phép đo ≤ 15 giây.
- S4: GO khi người bị phủ ≤ 5% và nền được phủ ≥ 90% trên d14_1; ghi thêm số p2.
- S5: ghi gain của bốn tham số trên hai ảnh và phần trăm thay đổi độ phủ sau Temp +20.
- S6: tái hiện có log nguyên nhân hoặc không tái hiện sau ba lượt.
- S7: có số đo ít nhất hai cặp, gồm p2; nếu thiếu ghi `file phiên đã bị xoá`.

| Spike | Số đo | GO/NO-GO | Phase rẽ nhánh | Ghi chú người dùng |
| --- | --- | --- | --- | --- |
| S1 | Key trong mask: `RedCurve`/`GreenCurve`/`BlueCurve` + bản `Extended*` cùng điểm, dạng chuỗi `"x,y"` (vd. `["0,0","65,72","255,255"]`); ghi qua `masks_write` 5 điểm vào cả `RedCurve` và `ExtendedRedCurve` → readback 100% cả hai, panel Curve của mask hiện curve mới; revert khớp 100% | GO | 29a | |
| S2 | `CropAngle` +2 → nội dung xoay ngược chiều kim đồng hồ (tương quan 0,91 vs 0,80), ô Angle trên UI hiện −2 (dấu ngược UI); crop **tự thu** (CropLeft/Top 0,021 ở +2, 0,046 ở −2) và **không nở lại** khi về 0 → phase 28 phải ghi lại `Crop*`; Upright 1–4 đổi ảnh (\|Δ\| ≈ 10/255), 5 (Guided) không đổi, không cần key khác, `Perspective*` giữ 0; `add_light` linear (0,5; 0,5) sau CropAngle +2: mép ở x = 0,503, nghiêng −0,4° theo khung crop; revert khớp 100% | GO | 28 | UI hiện −2 khi ghi +2 |
| S3 | Trung vị (ms) masks_write / render 1024 / get_settings: N=4: 156/1031/15; 6: 141/1047/15; 8: 188/1047/16; 10: 172/1063/16; JSON 5,6–9,8 KB → tổng ≈ 1,25 s ≪ 15 s | GO, `MASK_LIMIT` = 10 | 29a (D8) | |
| S4 | Cả hai phương án (Subject trừ khỏi toàn ảnh / Subject `MaskInverted`) được LR nhận, cho kết quả **giống hệt**; bản sao Subject giữ `MaskDigest`, không cần Update AI (`ai_masks_pending` 0). Số đo (alpha từ −1 EV): d14_1 người 2,4%, nền 62%; d14_2 người 13,8%, nền 86% — **không tin được**: vùng mơ hồ 43–51% vì nền tối gần như không đổi ở −1 EV. Mắt người dùng: đúng phần lớn cả hai ảnh, hụt vài chi tiết nhỏ sát chủ thể (vùng Subject AI ôm thêm), d14_2 phần gần chủ thể chưa trọn | GO có điều kiện: dùng `MaskInverted` (1 thành phần); 29a cho Codex bù vùng sát chủ thể bằng `mask_range`, và đổi cách đo nghiệm thu (không dùng alpha −1 EV trên nền tối) | 29a | d14_1, d14_2: đúng phần lớn, hụt chi tiết nhỏ sát người |
| S5 | Đo trên da mà mask thực phủ, đổi qua `mask_set`. **d14_1, People** (1.160 px phủ / 4.177 px da): Temp +20 → Δb* +7,7, Δa* +1,5 (0,38 b*/đv); Temp −20 → Δb* −8,4; Tint +20 → Δa* +2,2, Δb* −2,2 (0,11 a*/đv); Sat −20 → ΔC −5,0 (0,25/đv); Exposure +0,2 → ΔL +3,3 (16 L/EV). **d14_2, `mask_range` da** (People không có; 2.419/4.013 px): Temp +20 → Δb* +2,4; Tint +20 → Δa* +0,7; Sat −20 → ΔC −1,3; Exposure +0,2 → ΔL +1,0 — chỉ ≈ 1/3 mask People vì mask Color Range mềm. Độ phủ `mask_range` da sau Temp toàn ảnh +20: d14_1 +1,3%, d14_2 −3,8% (< 10%); revert 100% | GO | 29b | |
| S6 | 0.5.17: lỗi sau 2,1 s, import reused, restore 100%. **0.5.18 (2026-12-01 10:56:55):** `select_photo.timeout attempts=1`, tổng 1.658,1 ms; `restored=true`, snapshot `restored_exact=true`. Root cause trong `select_photo`: target khớp tạm → break, lần đọc ngoài loop mất khớp → fail sớm trước deadline 5 s. Test Lua tái hiện đỏ; 0.5.19 chuyển xác nhận sau Develop settle vào retry loop | GO: p5 vòng 0 sạch + hoàn tác 100% (2026-12-01) | 23b | 1 passed, 42,06 s |
| S7 | p1, p2, p3 phát lại vòng cuối phase 22 → `s7/p{1,2,3}.npz` (start_lab, final_lab, subject_alpha 512×341); p6, p5 không có file phiên; revert khớp 100% cả 3 | GO (3 cặp, có p2) | 25a | |

## Kết luận cho các phase sau (2026-11-30)

- **28:** ghi `CropAngle` được; UI hiện dấu ngược (SDK +2 = UI −2, nội dung xoay ngược chiều kim đồng hồ). LR tự thu crop và **không nở lại** khi về 0 → khi xoay/bỏ xoay phải ghi lại `CropLeft/Right/Top/Bottom`. Upright 1–4 dùng được một mình; 5 (Guided) vô dụng qua SDK. `add_light` sau xoay vẫn đúng khung crop. Key mới chưa có giới hạn bước → 28 tự chặn trong `lr_set_settings`.
- **29a:** curve kênh trong mask dùng key `RedCurve`/`GreenCurve`/`BlueCurve` **và** `ExtendedRedCurve`… (cùng điểm, chuỗi `"x,y"`). `MASK_LIMIT` = 10 (vòng ≈ 1,3 s). Mask môi trường = bản sao Subject `MaskInverted`, không cần Update AI; vùng sát chủ thể Codex bù bằng `mask_range`; nghiệm thu bằng mắt + cách đo khác (alpha −1 EV không tin được trên nền tối).
- **29b:** mask People ghi lại thô bị "chết" → chỉ đổi thông số qua `mask_set`. Với trần đề xuất |Temp|,|Tint| ≤ 8: mask People dịch da ≈ Δb* 3, Δa* 0,9; mask Color Range chỉ ≈ 1/3 → dùng gain theo loại mask, hoặc nới trần khi rơi về `mask_range`.
- **23b (cập nhật 2026-12-01):** log 0.5.18 xác định `select_photo.timeout`, attempts=1,
  tổng 1.658,1 ms < deadline 5 s. Lỗi retry: target khớp tạm làm thoát vòng lặp, lần đọc
  ngay sau mất khớp thì fail sớm. 0.5.19 xác nhận lại sau Develop settle trong vòng retry;
  đã qua cổng LR thật ngày 2026-12-01: vòng 0 p5 sạch, `revert_last` settings/masks 100%, selection đúng.
- **25a:** dữ liệu thật p1, p2, p3 ở `spike/out/lr-color/s7/*.npz`.

## Phase 23b — Điều tra S6 (2026-11-30, chưa chốt nguyên nhân)

- `spike/out/lr-color/s6.jsonl`: lỗi `SELECTION_FAILED`, hint rỗng; trước/sau cùng ảnh
  `p09_IMG_6420.png`, `restored_exact=true`. `StyleMatch.log:12327–12328`:
  `ref_import status=ok ms=8.4` → `region_render status=SELECTION_FAILED ms=2116.2`.
- `ref_copy` đổi PNG thành JPEG theo SHA1 trước import; log import thành công nên chưa có
  bằng chứng lỗi do đuôi PNG/tên file/chuẩn hoá đường dẫn. Chưa loại lỗi chọn nguồn hoặc chờ selection.
- Không có `selected.error` trong log chưa đủ loại nhánh pcall: log cũ đọc metadata `path`
  trong `pcall` thường trước khi ghi, có thể tự lỗi/yield và mất log. Hai guard target rỗng
  trước khi chọn cũng chưa có log. **Root cause gate chưa đạt; chưa sửa logic.**
- Bản chẩn đoán 0.5.18 thêm nhãn nhánh tại mọi `SELECTION_FAILED`, log qua `LrTasks.pcall`,
  không ghi path/nội dung ảnh. Chờ người dùng chạy lại S6; test root bug đỏ→xanh và cổng
  vòng 0 p5 sạch + revert 100% còn chờ bằng chứng này.

### Thu log S6 với 0.5.18 (đã chạy; xem kết quả 2026-12-01 bên dưới)

1. Trong Plug-in Manager, kiểm tra plugin trỏ tới `E:\lightroom-mcp\plugin\StyleMatch.lrplugin`.
   Thoát hẳn Lightroom rồi mở lại, kiểm tra version 0.5.18. Mở catalog thử
   `E:\lr-test\StyleMatchTest\StyleMatchTest.lrcat`, tắt XMP auto-write.
2. Chọn `p09_IMG_6420.png` trong Develop; bảo đảm ảnh mẫu `E:\lr-test\refs\IMG_6431.png` có sẵn.
3. Trong PowerShell chạy:

   ```powershell
   Set-Location E:\lightroom-mcp
   $env:PYTHONUTF8='1'
   $env:LRSM_TEST_ALLOW_WRITES='1'
   $env:LRSM_REF_DIR='E:\lr-test\refs'
   .venv\Scripts\python.exe spike/lr_color_spike.py s6
   ```

4. Không chạm Lightroom khi chạy. Kiểm tra sau khi xong vẫn chọn `p09_IMG_6420.png`;
   dòng `restore` mới nhất trong `s6.jsonl` phải có `restored_exact: true`.
   Nếu `false`, dừng và báo ngay, không chạy lượt tiếp theo.
5. Gửi `spike/out/lr-color/s6.jsonl`, xác nhận ảnh chọn, và các dòng log mới:

   ```powershell
   $logPath = 'C:\Users\khang\OneDrive - khangdeptrai23\Documents\LrClassicLogs\StyleMatch.log'
   Get-Content -LiteralPath $logPath -Tail 180 |
       Select-String 'SELECTION_FAILED|cmd=ref_import|cmd=region_render'
   ```

Script có snapshot và tự khôi phục trong `finally`; không dùng `pytest -k p5` lúc này vì
`test_region_render.py` hiện chưa có test tên p5. Đây là lượt thu bằng chứng, chưa nghiệm thu phase.

### Kiểm chứng offline bản chẩn đoán 0.5.18

- Test chẩn đoán trên code cũ: 6 failed, 2 passed (0,16 s): thiếu nhãn nhánh và log cũ chứa path.
  Sau sửa, `spike/test_refs_diagnostics.py` + `spike/test_plugin_lua.py`: 54 passed (0,30 s).
  Đây là kiểm thử log/cleanup, **chưa phải hồi quy nguyên nhân lỗi p5**.
- Bộ tập trung gồm refs/region_render/Lua: 62 passed, 4 skipped (18,68 s), trước khi bổ sung
  ca SDK exception thứ chín; ca mới đã được kiểm trong bộ Lua và suite đầy đủ.
- `.venv\Scripts\python.exe -m pytest server/tests spike -q -p no:faulthandler`:
  **443 passed, 28 skipped, 2 deselected, 7 xfailed, 3 warnings**, 452,92 s.
  Ba warning DFO-LS `maxfun <= npt` tại test_session; không có test tốc độ trượt, không nới assertion.
- Review độc lập: không thấy lỗi code/guard/cleanup; đã sửa finding tài liệu về kết luận pcall
  quá sớm trong dòng S6 và mục kết luận 23b. `git diff --check` sạch.
- Giữ `phase-23b-p5-selection-fix` active; chưa commit phase vì chưa qua cổng LR thật.

## Phase 23b — Sửa retry chọn ảnh (2026-12-01)

- Bằng chứng người dùng + `StyleMatch.log:13560–13565` (plugin 0.5.18): import ok;
  `select_photo.timeout attempts=1`, `select_photo.restore restored=true`, region_render 1.658,1 ms.
  JSONL mới nhất vẫn chọn đúng p5, `restored_exact=true`.
- Cổng nguyên nhân: deadline 5 s chưa hết mà đã timeout sau một lần thử; code chỉ có thể
  break sớm khi target khớp, rồi query ngoài loop mất khớp. Lua stub tái hiện chính xác:
  `selected=false error=SELECTION_FAILED restored=true attempts=1 elapsed=0`.
  Lỗi là fail ngoài retry khi selection tạm thay đổi, không phải PNG/path. Chưa đoán cơ chế nội bộ LR.
- 0.5.19: sau candidate match, chờ một tick 0,1 s và xác nhận lại target/guard trước
  `ensureDevelop` thật; xác nhận tiếp sau Develop settle ngay trong retry loop. Mất khớp thì
  thử tiếp, chỉ timeout sau deadline hiện có. Không tăng timeout hay bỏ guard/restore.
  `region_probe` dùng chung `select_photo` nên cũng nhận sửa này.
- Hồi quy chạy trực tiếp Lua thật, không mở rộng fake Python vốn không thực thi selection Lua:
  trước sửa **3 failed, 10 passed (0,22 s)**; hai ca ref→user/nil fail
  `Transient reference selection must retry instead of failing early`, ca dao động fail
  `A transient match must not consume the retry deadline early`.
- Review phát hiện bản sửa vòng đầu có thể vào `ensureDevelop` quá sớm rồi chờ hết 5 s;
  regression dùng hàm production thật đỏ **3 failed, 14 passed (0,16 s)** trước khi thêm tick.
  Sau sửa: bộ Lua **63 passed (0,30 s)**; gồm mất target trong settle, target ổn định, giữ lỗi
  `NEEDS_DEVELOP` thật, guard mất quyền tạm/vĩnh viễn và cleanup. Review lại **APPROVED 10/10**.
- Bộ tập trung refs/region_render/Lua: **71 passed, 5 skipped (19,34 s)** trước ca guard candidate
  cuối cùng; ca này đã xanh trong bộ Lua. Cổng LR thật chưa chạy; giữ phase `active`, chưa commit.

### Nghiệm thu phase 23b với plugin 0.5.19 (đã chạy 2026-12-01)

1. Thoát hẳn rồi mở lại **cả Lightroom và app Codex** (server có sửa blocker hoàn tác);
   kiểm tra plugin 0.5.19. Mở catalog thử như trên,
   chọn duy nhất `p09_IMG_6420.png` trong Develop; không có phiên style đang mở.
2. Lệnh dưới đây chủ động cho phép ghi thử và **tự hoàn tác bằng `revert_last(confirm=True)`
   chỉ phiên vừa tạo**. Test tạo snapshot dự phòng trước mọi ghi; không chạm LR lúc chạy.

   ```powershell
   Set-Location E:\lightroom-mcp
   $env:PYTHONUTF8='1'
   $env:LRSM_TEST_ALLOW_WRITES='1'
   $env:LRSM_REF_DIR='E:\lr-test\refs'
   .venv\Scripts\python.exe -m pytest server/tests/test_region_render.py -m lr -k p5 -q -s -p no:faulthandler
   ```

3. Mong đợi: `1 passed`, summary `round=0 restored=100% masks_restored=100% selection_ok=true exact=true`;
   vẫn chọn đúng p5, thông số/mask trở về như trước. Composite ở
   `spike/out/lr-color/p5-round0.jpg` để xem cùng số đo khi báo kết quả.
4. Gửi toàn bộ output test và xác nhận ảnh đang chọn. Nếu lỗi, gửi thêm log theo lệnh ở trên;
   nếu test báo không khôi phục được, dừng và giữ nguyên trạng thái để xử lý recovery.
   Snapshot dự phòng tên bắt đầu `Phase 23b p5 safety`.

### Lượt full suite 2026-12-01 và blocker hoàn tác

- Lượt đầu sau sửa Lua: **451 passed, 2 failed, 29 skipped, 2 deselected, 7 xfailed,
  3 warnings, 525,36 s**. `test_restart_after_process_killed` hết 25 s chờ evaluation;
  chạy lại riêng **1 passed, 6,17 s**, giữ nguyên ngưỡng.
- `test_session_lifecycle_and_detail` vẫn fail khi chạy riêng (3,82 s): mask còn sau revert.
  JSON của pytest-849: style `last_activity_at` và phiên phụ `started_at` cùng
  **1796098367.1549723**. So sánh `>` trong `revert_last` chọn phiên phụ, chỉ hoàn tác
  Saturation và giữ Subject mask đã có trong baseline phiên phụ, dù trả `100%`.
- Đã kiểm bản HEAD `9b460da` giải nén riêng trong TEMP (không chạm working tree):
  test có thể xanh với clock thường (3,83 s), nhưng ép clock cùng tick làm fail đúng
  assertion mask (3,65 s). Python production và test này chưa đổi khi phát hiện lỗi;
  fake Python không chạy Lua. Đây là blocker hoàn tác đã có từ trước, không phải hồi quy Lua.
- Sửa tối thiểu điểm phân xử timestamp bằng nhau là cần thiết để đạt acceptance hoàn tác 100%
  và full suite xanh của phase; thêm hồi quy xác định tại ba phía của ranh giới timestamp.
  Không nới assertion hay chèn sleep vào test để né lỗi.

- Blocker timestamp: `revert_last` ưu tiên phiên style khi thời điểm hoạt động **bằng hoặc sau**
  thời điểm mở phiên phụ (`>=`), vì phiên phụ thừa hưởng chỉnh sửa style. Ranh giới trước giữ
  hành vi chỉ hoàn tác phiên phụ. Hồi quy JSON timestamp cố định: code cũ
  **1 failed, 2 passed (4,66 s)** ở `same-tick` (`assert -20 == 0`); sau sửa nhóm 7 test
  (ba ranh giới + lifecycle/restart/pin/manual drift) **7 passed (12,19 s)**.
- Có sửa server: người dùng phải thoát hẳn app Codex rồi mở lại để bỏ tiến trình MCP cũ,
  ngoài việc khởi động lại Lightroom với plugin 0.5.19.

### Kết quả cuối trước nghiệm thu LR (2026-12-01)

- Full suite sau sửa blocker: **455 passed, 1 failed, 29 skipped, 2 deselected,
  7 xfailed, 3 warnings (570,66 s)**. Chỉ fail test tốc độ
  `test_analyze_512px_is_under_150ms`: median 194,97 ms > 150 ms.
  Chạy lại riêng cùng assertion **1 passed (1,65 s)**; không nới ngưỡng.
  Test lifecycle hoàn tác và subprocess trước đó đều xanh ở lượt full này.
- Bộ Lua cuối: **63 passed (0,30 s)**; 18 ca diagnostics/hồi quy dùng `ensureDevelop`
  production thật. Bộ hoàn tác timestamp: **7 passed (12,19 s)**.
- Review lại aggregate Lua + blocker server: **APPROVED 10/10**; tự review guard,
  error dict, snapshot/finally/revert, log không path; `git diff --check` sạch.
- **Chưa chạy test LR thật**, chưa có composite p5 mới, chưa đánh dấu acceptance cổng LR.
  Phase giữ `active`; chưa commit/push. Lệnh nghiệm thu 0.5.19 ở trên tự hoàn tác phiên vừa tạo.


### Nghiệm thu LR thật và chốt phase 23b (2026-12-01)

Người dùng chủ động chạy `pytest server/tests/test_region_render.py -m lr -k p5 -q -s
-p no:faulthandler` trên catalog thử, plugin 0.5.19, và gửi output:

- **1 passed, 4 deselected in 42.06s**; `p5 round: 0`, không `SELECTION_FAILED`.
- Forced reference render: tổng **14,268488 s**, chọn ảnh **1,610259 s**,
  tạo Subject **7,745754 s**, khôi phục selection **1,293579 s**.
  Test đã xác nhận `restored=true` và selection trước/sau giống nhau, kể cả khi có cache vùng.
- `revert_last`: `restored='100%'`, `differences=[]`, `masks_restored='100%'`,
  `mask_differences=[]`. Summary: `selection_ok=true`, `exact=true`.
  Người dùng xác nhận vẫn chọn đúng `p09_IMG_6420.png`.
- Composite **`spike/out/lr-color/p5-round0.jpg`** đã được xem: đủ mẫu/hiện tại/đích,
  dải màu và inset gamut. Không dùng lượt vòng 0 này để kết luận chất lượng phối màu phase 33.
- Kiểm tra tập trung trước chốt: **68 passed (7,43 s)**, gồm bộ Lua production,
  ba ranh giới timestamp, lifecycle hoàn tác và test tốc độ analyze. Full suite trước đó vẫn
  được ghi đúng là 455 passed/1 fail tốc độ; lượt riêng xanh, không nới ngưỡng.
- Đủ ba acceptance phase 23b; đánh dấu hoàn tất. Phase 24 chưa bắt đầu.

## Phase 24 — Target/draft scope (2026-12-01, passing)

D1 đã duyệt 2026-11-29; spec đưa thuật toán ảnh đích/bản nháp vào phạm vi. Phase 23b
passing ở commit `58d831e`. Không sửa Lua, không thêm dependency, không đổi hằng số theo cặp score.

- `target.py`: khi có bản đồ vùng mẫu, ô mẫu dưới MIN_PIXELS/MIN_AREA không đóng góp chuyển a*b*;
  vùng mẫu thiếu không đóng góp đổi L. Metadata `fallback` đổi thành `skipped`.
  `all_ref` chỉ được tính/dùng khi `ref_regions is None`, giữ nguyên nhánh không có bản đồ vùng mẫu.
- Hồi quy ô subject:highlight (fixture 180×180) đo code cũ max |Δab| **14,23024947**;
  sau sửa <0,01 và có `subject:highlight` trong skipped. Vùng mẫu thiếu toàn bộ giữ L/a*b*.
- Test mốc nền vàng 70% vẫn cho median Δb* **23,81060368** (>5), ghi rõ xử lý ở phase 26b;
  phase 24 không sửa phép ghép nền↔nền MKL theo toàn vùng.
- `SKIN_RISKY_KEYS` ở match.py dùng chung cho phase sau. `style_draft` lọc proposal kết hợp
  trước check_steps, ngân sách 25 key và journal: Midtone/Highlight/Global grading,
  SplitToningHighlight, HSL Red/Orange/Yellow, Red Calibration; skipped lý do `skin_risky`.
  Ảnh không da giữ hành vi cũ. WB incremental Temp/Tint trần ±8 so với hiện tại;
  Temperature RAW Kelvin giữ chính sách cũ vì cổng này áp dụng đơn vị incremental.
- Test WB có origin phần lẻ bắt lỗi bridge làm tròn vượt ±8: biên đã được làm tròn vào
  trong lưới min/step trước khi ghi; kiểm cả proposal, lệnh set_settings và readback.
- RED trước sửa: **9 failed, 3 passed (9,06 s)**; riêng WB quantization RED
  **2 failed (4,55 s)**. GREEN focused target/draft: **32 passed, 1 skipped (24,52 s)**.
  Bao phủ MIN_PIXELS 1999/2000, MIN_AREA 3199/3200, ref_regions=None, có/không da,
  proposal >25 trước lọc, draft rỗng sau lọc, WB ±/phần lẻ, rollback/revert cũ.
- Assertion cũ giữ nguyên; chỉ đổi tên metadata assertion `fallback`→`skipped` đúng D1.
  README cập nhật hợp đồng đầu ra và giới hạn draft; test_readme **6 passed (1,28 s)**.
  Review aggregate **APPROVED 10/10**. Full suite và smoke LR đều đã đạt;
  số đo chốt ở các mục cuối phase 24 bên dưới.

### Hướng dẫn smoke phase 24 trên Lightroom thật (đã chạy ngày 2026-12-01)

1. **Thoát hẳn app Codex rồi mở lại** để dùng server mới. Không sửa plugin Lua trong phase này;
   plugin vẫn 0.5.19. Mở catalog thử `E:\lr-test\StyleMatchTest\StyleMatchTest.lrcat`,
   tắt XMP auto-write và chọn duy nhất `d14_1.jpg` trong Develop. Ảnh mẫu là
   `E:\lr-test\refs\14.jpg`. Kết thúc phiên style đang mở trước khi chạy test.
2. Test dưới đây được người dùng chủ động bật ghi và hoàn tác. Nó tạo snapshot dự phòng,
   chạy vòng 0 + draft, đo da trên mask đóng băng và **dừng để nhìn ảnh trước khi revert**.
   Không thao tác Lightroom khi test đang tính toán.

   ```powershell
   Set-Location E:\lightroom-mcp
   $env:PYTHONUTF8='1'
   $env:LRSM_TEST_ALLOW_WRITES='1'
   $env:LRSM_REF_DIR='E:\lr-test\refs'
   .venv\Scripts\python.exe -m pytest server/tests/test_draft.py -m lr -q -s -p no:faulthandler
   ```

3. Khi test dừng hỏi, xem `spike/out/lr-color/phase24/composite.jpg`:
   **trước draft | sau draft | ảnh đích**. So da ở `before.png`, `after.png` và Lightroom:
   có đổi màu thấy được, vàng/hồng/bệch thêm không. Không chỉnh slider hoặc đổi ảnh.
   Nhấn Enter trong PowerShell để test tự gọi `revert_last` cho phiên vừa tạo.
4. Mong đợi `1 passed`, `skin_chroma_pct >= -10`, `abs(skin_hue_delta) <= 3`,
   revert settings/masks 100%, `selection_ok=true exact=true`; ảnh chọn vẫn d14_1.
   Gửi toàn bộ output, `phase24/metrics.json`, nhận xét mắt về da và xác nhận ảnh chọn.
   Composite lưu cục bộ để Codex xem khi nhận kết quả.
5. Nếu lỗi, test vẫn thử khôi phục snapshot và giữ kết quả fail; nếu không khôi phục được,
   dừng, không chỉnh tiếp và báo output. Snapshot dự phòng bắt đầu `Phase 24 draft safety`.

Cổng trên đã được người dùng chạy và gửi số đo/đánh giá mắt; kết quả chốt ở mục nghiệm thu dưới đây.

### Kiểm tra offline cuối phase 24 (2026-12-01, trước nghiệm thu LR)

- Full suite `.venv\Scripts\python.exe -m pytest server/tests spike -q -p no:faulthandler`:
  **474 passed, 29 skipped, 2 deselected, 7 xfailed, 3 warnings (439,13 s)**.
  Ba warning DFO-LS `maxfun <= npt` ở test_session có sẵn; không có test thất bại
  hay ca tốc độ trượt, không đổi ngưỡng/assertion để lấy xanh.
- Tại thời điểm kết thúc kiểm tra offline, ba acceptance đã kiểm; cổng LR da và hoàn tác
  còn chờ người dùng. Sau đó người dùng đã chạy smoke; kết quả và composite ở mục kế tiếp.

### Nghiệm thu LR thật và chốt phase 24 (2026-12-01)

Người dùng chủ động chạy `pytest server/tests/test_draft.py -m lr -q -s -p no:faulthandler`
trên d14_1, catalog thử; kết quả **1 passed, 17 deselected in 44.61s**.

| Phép đo | Kết quả |
|---|---|
| Draft | 2,312 s; `kept=true`, `status=draft_kept` |
| Settings đã ghi | `SplitToningShadowSaturation=8`, `SplitToningShadowHue=186`, `ToneCurvePV2012` |
| Key rủi ro bị bỏ | 8 key với lý do `skin_risky`; không có key rủi ro trong settings |
| Vùng da đóng băng trong Subject | 4.083 pixel |
| Median ΔC da | +10,191047668% (cổng ≥ −10%: đạt) |
| Median circular Δh da | +1,523605347° (cổng |Δh| ≤ 3°: đạt) |
| `zone_distance` | 2,663550695 → 1,532543050 |
| `chroma_de.all` | 2,408229861 → 1,847685672 |
| `revert_last` | settings 100%, masks 100%; `differences=[]`, `mask_differences=[]` |
| Selection/readback | `selection_ok=true`, `exact=true` |

Người dùng nhận xét: **“tôi thấy da vẫn giữ gốc chưa chỉnh nhiều”**. Composite
`spike/out/lr-color/phase24/composite.jpg` đã được xem: đủ trước draft/sau draft/ảnh đích,
da giữ sắc độ gần gốc; bóng và đường cong tông thay đổi nhẹ. Metrics gốc được đọc tại
`spike/out/lr-color/phase24/metrics.json`. Đây là nghiệm thu an toàn draft, không chấm thay
kết quả xử lý ám màu nền của phase 26b.

Kiểm tra tập trung trước chốt (target/draft/README): **38 passed, 1 skipped (34,52 s)**,
không nới assertion.

Đủ **4/4 acceptance phase 24**: hồi quy đỏ→xanh, full suite 474 passed, bỏ all_ref khi có
bản đồ vùng mẫu, smoke da + hoàn tác 100%. Không sửa Lua/thêm dependency; plugin giữ 0.5.19.
Phase 25a tiếp theo, chưa bắt đầu.

## Phase 25a — QC da/chủ thể và replay S7 (2026-12-01, passing)

- Đã đọc AGENTS.md/phase/spec/Session Notes; phase24 passing. Người dùng yêu cầu push:
  master `1bcbaad..3652bbb` đã lên origin; chỉ dùng mạng cho git push được chỉ định.
- Người dùng **duyệt 2026-12-01** cập nhật cổng S7 p2 sang `skin_yellow` +
  `skin_desaturated` theo dữ liệu thực. Không chỉnh ngưỡng để ép hồng/bệch: giữ nguyên
  định nghĩa `skin_pink`/`skin_pale` và test tổng hợp. Cập nhật đã ghi trong file phase.
- Mask QC đóng băng ở vòng 0: da trong Subject co 2 px, trung tính và cảnh; thiếu Subject
  dùng thành phần da lớn nhất có tâm trong 60% giữa ảnh. Mask fallback/không da bật
  `skin_qc_unavailable`; `skin_check` ≥20 ký tự chỉ gỡ riêng cờ này cho vòng đang đo.
- Mỗi history gồm `qc_blocking`/`qc_advisory`; `best_round` chỉ chọn vòng được QC đo và
  không còn cờ chặn. Cờ legacy skin_ok vẫn là số đo tương thích, không thêm cổng ngoài 5 cờ.
  `lr_set_settings` trả skin_risky_keys + hint, không chặn D6. Draft cũng ghi QC vào history.
- QC thuần chạy đúng định nghĩa tương đối; giữ subject_darker >3 L, subject_softer <0,85
  như code cũ và chốt spec. `_skin_smooth` dùng global hoặc mask xác định chồng da
  (alpha trực tiếp/Subject/People da); không suy coverage cho Brush/Gradient không có alpha.
- Hồi quy/coverage đầu: các ngưỡng bật/tắt và baseline h40 giữ40 đều xanh; integration/CLI
  chưa có thì **14 failed, 82 passed, 2 skipped (19,86 s)**. Test cũ best_round chỉ đổi
  đầu vào mock skin_ok→qc_flags, giữ nguyên assertion vòng tốt nhất/plateau.
- Hiệu năng 1024: bản đầu ~177–187 ms vượt 150 ms. Profile cho thấy gather mảng N×2
  ở mean shift tốn ~90 ms; thay bằng tổng có where trên từng kênh, không đổi phép đo.
  Sau tối ưu median **119,39 ms** (5 mẫu: 119,39; 118,81; 115,39; 120,23; 119,64).
  Không thêm cache/abstraction hay nới ngưỡng.
- JSON stress dùng 24 HSL + Vibrance thực: normal **1.928 ký tự**, đủ 25 caps;
  nhiều cờ **2.072 ký tự** gây test đỏ (3,44 s). Khi cần, chỉ rút gọn caps/outlier/zones
  tùy chọn và ghi *_omitted, giữ đầy đủ QC/cờ/counter và guard ghi. Test sau sửa xanh.
- Review phát hiện QC của draft ở ngoài transaction: fake ép kept rồi QC ValueError
  vẫn giữ Temp 0→5/8, draft_stage còn. Hồi quy đỏ **1 failed (3,13 s)**.
  Đã chuyển QC và số đo hue vào try/rollback trước tăng vòng; test kiểm exact settings,
  journal/round/history không đổi, gỡ draft_stage, retry QC thật và revert100% đều xanh.
- Lượt full suite đầu chủ động dừng sau phát hiện đường rollback này, không tính là nghiệm thu.
  Focused cuối **153 passed, 4 skipped (81,68 s)**; review lại **APPROVED 10/10**.
  Full suite trên source cuối đã hoàn tất; kết quả nghiệm thu cuối ở dưới.

### Phát lại dữ liệu thật S7, không gọi Lightroom

Lệnh `.venv\Scripts\python.exe eval/run_eval.py qc-replay` đã chạy trên p1/p2/p3 và ghi bảng
`Phase 25a — QC replay S7` vào eval/results.md. Không sửa ảnh/catalog/threshold/ref_pairs.

| cặp | da px | L đầu→cuối | C đầu→cuối | h đầu→cuối | chặn | tham khảo |
|---|---|---|---|---|---|---|
| p1 | 833 | 69,69→74,06 | 24,66→21,40 | 59,71→60,75 | skin_pale | neutral_cast |
| p2 | 618 | 58,87→54,56 | 20,48→10,90 | 53,08→63,67 | skin_yellow | neutral_cast, skin_desaturated |
| p3 | 5.873 | 72,76→72,79 | 17,91→18,92 | 54,53→56,54 | — | neutral_cast |

Hue là median góc unwrap quanh baseline, khác median tuyến tính sơ bộ p2 64,60°;
không đổi định nghĩa/hằng số cờ. Fixture p2 tổng hợp kiểm L+6/C−25%/h50→41;
ràng buộc a*+5 bị bỏ vì không thể đồng thời đúng theo a*=Ccos(h), đã giải thích trong phase.

Codex đã xem ba composite `eval/out/qc-replay/p{1,2,3}.jpg`: baseline S7 bên trái,
vòng cuối **phase22 cũ** bên phải. P1 sáng/nhạt hơn; p2 chủ thể/áo và cảnh mất sắc rõ;
p3 đổi ít. Đây là đánh giá QC trên ảnh đã lưu, không phải kết quả chỉnh mới của phase25a.
Ảnh được sinh cục bộ, git-ignored; mắt người dùng vẫn là thước đo cuối ở phase33.

### Nghiệm thu cuối phase 25a (2026-12-01)

- Full suite trên source cuối: **543 passed, 29 skipped, 2 deselected, 7 xfailed,
  3 warning DFO-LS có sẵn (462,25 s)**. Không có test thất bại hay tốc độ trượt;
  các lượt RED và lượt full cũ chủ động dừng ở trên là lịch sử phát triển, không phải kết quả cuối.
- Focused cuối **153 passed, 4 skipped (81,68 s)**, gồm hồi quy transaction QC/draft:
  error khôi phục exact settings, journal và history/round; gỡ draft_stage; retry QC thật
  thành công và revert100%. Review lại aggregate **APPROVED 10/10**.
- QC1024 median **119,39 ms** ≤150 ms; JSON vòng≥1 ≤2.000 ký tự trong ca stress,
  ưu tiên đủ QC/cờ/counter và chỉ lược bớt gợi ý tùy chọn khi cần. Không nới assertion.
- S7 đạt tiêu chí **người dùng đã duyệt**: p2 skin_yellow + skin_desaturated, p1 không skin_pink.
  Ngưỡng hồng/bệch giữ nguyên và được kiểm bằng fixture tổng hợp; không ép ngưỡng theo S7.
  Ngưỡng subject_darker >3 L, subject_softer giảm>15% đã chốt trong spec.
- Đã xem đủ composite baseline/vòng cuối phase22 p1/p2/p3 và ghi bảng replay eval/results.md.
  **Không gọi Lightroom thật, không chỉnh ảnh mới**, không sửa hằng số theo p3 hay các cặp score.
- Đủ **4/4 acceptance**; phase25a passing. Phase25b chưa bắt đầu. Source server đổi nên
  người dùng cần thoát hẳn app Codex rồi mở lại trước khi dùng tool mới; plugin vẫn0.5.19.
  Chốt một commit cho phase; push theo yêu cầu đã có trong lượt này.
