# E2E

Người dùng chạy trên catalog thử với bản sao ảnh, ghi kết quả để supervisor điền vào đây.

## Codex – 2026-11-27 (PASS)

- Ngày / Lightroom Classic: 2026-11-27, LrC 13.0.1, plugin 0.5.0.
- `codex --version`: codex-cli 0.171.0 (app Codex, model gpt-6-luna).
- Ảnh được chọn / ảnh mẫu: `04_crop.jpg` / `E:\lr-test\anh\03_trong_nha - Copy.jpg`.
- Config README, `lr_status` và thời gian cài đặt: config README dán nguyên, chỉ một server Lightroom.
  Lần đầu Codex không thấy tool vì venv chưa chạy `pip install -e server` (bước 5 README) và còn server
  Lightroom khác (`tonerelay-lightroom`) trong config; sửa hai việc này thì chạy được. Chưa đo cài mới ≤ 15 phút.
- `compare` trước: Codex mô tả đúng ảnh: ảnh hiện tại tối hơn ở vùng trung gian, nền tối hơn; ảnh mẫu
  khung toàn thân, ảnh đang mở khung cận mặt.
- `match_style`: Codex chọn `brightness: match`; 6,7 s, 4 lần đánh giá, Exposure +0.65, dừng
  `no_comparable_bins` (stages wb, brightness), Codex báo lại cảnh báo. Không timeout.
- `compare` sau match: mũ và mặt sáng hơn; nền vẫn tối, khác biệt khung hình còn.
- `mask_create(sky)` và `mask_set`: sky → `NO_DETECTION` (cảnh không có trời), Codex chuyển sang `subject`
  (`8E38E403-EA35-479A-A09D-9817CF48736B`), `mask_set` Exposure −0.2.
- `compare` sau mask: Codex thấy chủ thể giảm sáng nhẹ, nền gần như không đổi.
- `revert_last`: Codex dừng và hỏi; chỉ hoàn tác sau khi người dùng đồng ý. Kết quả `restored` 100%,
  `masks_restored` 100%. Không tự gọi `confirm=true`.
- Lỗi / ghi chú: với `brightness: match`, `no_comparable_bins` xuất hiện ngay sau bước sáng nên không khớp
  WB/grading (cùng cặp ảnh với `keep` khớp được 19 slider) → phase 10.

# Phase 10

Chưa chạy đánh giá trên 10 cặp ảnh thật. Client được đánh giá là Codex; không dùng Gemini theo quyết định D4.
Nếu dùng catalog thật: ghi đường dẫn bản sao lưu và xác nhận đã tắt XMP auto-write trước khi ghi vào catalog.

Điền `eval/pairs.json`, chạy `check`, rồi chốt file trước khi tinh chỉnh trên 5 cặp `tune`.
Trước khi chỉnh cặp `tuyet_rung`, chạy `python eval/run_eval.py capture <id> before`.
Đo `neutral_roi` phía ảnh trên ảnh Lightroom đã render và crop, ví dụ ảnh từ lệnh `capture <id> before`,
không đo trên file gốc. Đóng MCP client (Codex) trước khi chạy `capture`: plugin chỉ phục vụ một client
mỗi lần, nếu không sẽ gặp `LR_BUSY`.

### Thay đổi matcher trước khi chốt pairs.json

- R1/R2: vẫn áp dụng các khóa CRS khi mất bin, đồng thời giữ kết quả WB và độ sáng đã hoàn thành.
- Khi WB đã đạt ngưỡng nhưng có CRS, matcher vẫn áp dụng các khóa CRS được chọn trước khi dừng.
Sau `blind`, điền `eval/scores.json`: `pass` là boolean cho từng ảnh mù; `us3` và `revert` là
boolean cho từng cặp, `descriptions` là mô tả nguyên văn của AI. Chỉ đánh dấu hoàn tác đúng khi
đã kiểm tra toàn bộ trường và mask. Ghi kết quả cặp #12, nguyên nhân và đề xuất cho tiêu chí trượt
sau khi chạy đánh giá. Mẫu 5 cặp chấm điểm nhỏ; một cặp làm thay đổi tỷ lệ 20%.

### ref-style token

2026-11-28, app Codex (gpt-6-luna), LrC 13.0.1, ảnh `d14_1.jpg`, mẫu `D:\ảnh chỉnh\IMG_9891.png`:
- Ngữ cảnh: 89% → 78% còn lại (cửa sổ 258K) cho vòng 0 + 1 lần `lr_set_settings` + vòng 1, tức khoảng
  28K token (gồm 2 ảnh ghép, JSON và suy nghĩ của model); tổng phiên 55,8K. Không tách được riêng vòng 0/1.
- Thời gian: 3 phút 9 giây cho vòng 0 → chỉnh (Vibrance −10, Saturation −3) → vòng 1, gồm suy nghĩ.
- Kết quả: `chroma_de` toàn ảnh 1,5 → 0,8 (chủ thể 2,1 → 1,3; nền 1,4 → 0,7); da ổn; độ sáng gần như không đổi.
- Nhận xét của Codex: phong cách mẫu là chân dung tối, tương phản cao, tách chủ thể khỏi nền; khác biệt lớn nhất
  là khung hình và ánh sáng (chỉnh toàn ảnh không làm được), về màu thì ảnh hiện tại bão hoà hơn.
- Hệ quả cho phase 20: ~1,5 phút và ~14K token mỗi vòng → 10 phút ≈ 6 vòng; ngân sách ngữ cảnh đủ cho ~10 vòng.

### ref-style draft (phase 19)

2026-11-28, LrC 13.0.1, ảnh `d14_1.jpg`, mẫu `14.jpg` (`test_draft.py -m lr`):
- `style_draft` 2,2 s, giữ bản nháp (5 slider Color Grading, saturation 5, không đụng WB/Exposure).
- `zone_distance` 1,61 → 0,47 (−71%); `chroma_de` toàn ảnh 1,82 → 0,94 (chủ thể 1,59 → 1,08; nền 1,84 → 0,92).
- `revert_last` khôi phục 100% slider và mask. Chưa đo trên 5 cặp ảnh thật (để phase 22).

### ref-style E2E (phase 21, 21b)

2026-11-28, app Codex (gpt-6-luna), LrC 13.0.1, `14.jpg` → `d14_1.jpg`, cùng một prompt mỗi lần:
- Lần 1 (rulebook 5K ký tự): chỉnh quá nhỏ (HSL ±5–12, mask ±2–8), hiểu "đậm" thành hạ sáng; người dùng: "chưa đạt".
- Lần 2 (thêm sổ công thức, nới bước vòng đầu, Calibration): Codex vẫn quay lui mỗi lần `chroma_de` tăng; nguyên
  nhân: ảnh đích quá yếu (ảnh gốc chỉ cách đích 1,8 ΔE). Ngữ cảnh 89% → 31%.
- Lần 3: Codex app vẫn chạy MCP server cũ (tiến trình từ lần 2) và tự nạp plugin Ponytail ("smallest change") cùng
  skill ToneRelay cũ → tắt cả hai, khởi động lại Codex.
- Lần 4 (phase 21b: ảnh đích mạnh, bản nháp có curve + HSL, hue grading không còn bị kẹp, `subject_qc`, luật nhìn ảnh
  ghép): 6 phút 45 giây, 7 vòng, 2 lần `style_draft` đều được giữ, Codex hiển thị ảnh ghép ở mọi lần
  `style_compare`, có dùng HSL; Exposure 0; da đạt; revert 100%; không tự `confirm=true`; ngữ cảnh ≈ 87K token.
  Người dùng: "tổng thể không còn đỏ như gốc, gần giống 60–70% ảnh mẫu, đỡ tối chủ thể; tạm chấp nhận".
- Còn lại: Point Color chỉ làm được qua computer-use (lần 3); chỉnh màu một vật làm ám vàng chủ thể (lần 3, chưa rõ
  nguyên nhân); quy trình theo spec `plans/lr-color-skills/` (bộ skill) để sau.

### mask_range (hướng B, 2026-11-29)

Spike trên LrC 13.0.1: ghi được Point Color (toàn ảnh, trong mask) và tạo Range mask từ đầu qua SDK. Color Range
(PointModels) giải trên chart: c1 ≈ 0,0119·L − 0,078, c2 ≈ 0,535 + 0,0107·a, c3 ≈ 0,458 + 0,0108·b; LumRange ≈ L/100
trên chart nhưng Lightroom đo tương đối theo dải sáng của ảnh → tool đo vùng thực chọn rồi hiệu chỉnh. Ghép mask:
mode 0 cộng, mode 1 + MaskValue 0 trừ; giao = trừ vùng đảo. Point Color: ghi được nhưng chưa giải được SrcHue.
Đánh giá `eval/mask_range_eval.py` (9 ảnh, 81 mask): trước hiệu chỉnh mask màu trúng điểm 28/54, độ sáng 12/27; sau
hiệu chỉnh trên 2 ảnh tối khó nhất (d14_1, p10): màu 8/10, độ sáng 6/6, `within` 2/2; revert 100%. Plugin 0.5.12 thêm
dải cổng dự phòng (Windows giữ 58718–58817 sau khi khởi động lại).
Point Color (spike/point_range_spike.py, chart): ghi được; SatRange/LumRange chọn đúng chroma/độ sáng, nhưng quét
HueRange hoặc SrcHue 0→1 chỉ dời vùng chọn trong cung đỏ→vàng (h0°–h100°), chưa chọn được xanh lá/lam/tím → thang hue
của Adobe chưa giải xong. Không đưa Point Color vào tool; dùng HSL (toàn ảnh) và `mask_range` + `mask_set` (từng vật).
Tự thu hẹp refine (×0,5) trên d14_1 làm điểm mẫu yếu đi nên không được giữ; đổi ×0,65; ảnh một tông dùng `within`.

### mask_person (mask People theo bộ phận, 2026-11-29)

Spike LrC 13.0.1: SDK `createNewMask('aiSelection','people')` chỉ mở bảng chọn người. Mask bộ phận là thành phần
`Mask/Image` với `MaskSubCategoryID` (2 da mặt, 3 lông mày, 4 da thân, 5 tóc, 6 môi, 8 lòng trắng mắt, 9 mống mắt,
11 áo); dựng được từ mask Subject (SDK tạo được), bỏ `MaskDigest`; Lightroom chỉ tính lại khi chạy Update AI Settings
(render hay áp preset không kích hoạt trên 13.0.1; từ 13.3 có `updateAISettings`). Server gửi Ctrl+Alt+U khi cửa sổ
Lightroom ở trên cùng. Test thật trên d14_1: 4 bộ phận (da mặt, môi, tóc, áo) tính xong không cần bấm, revert 100%.
E2E Codex (plugin 0.5.16): server trong sandbox của Codex không gửi được phím vào Lightroom (UIPI) → plugin chạy
`UpdateAI.ps1` với quyền của Lightroom. Codex gọi `mask_person(['facial_skin','lips'])` → `ai_masks_pending: 0`, không
phải bấm tay; chỉnh riêng da mặt (Temp −6, Tint +3) và môi (Tint +7, Sat +3). Lần E2E trước Codex dùng mask chủ thể
cho da → rulebook giờ bắt buộc mask bộ phận cho yêu cầu về da/mặt/môi/tóc/áo.


### ref_pairs.json (phase 22)

Khoá 2026-11-29 trước mọi chỉnh hằng số: p1, p2 tune; p3, p4, p5 score (xem eval/ref_pairs.json).

Khoá 2026-11-30 cho lr-color-skills (D5): p4 (quá giống ảnh mẫu) thay bằng p6 = refs/13.jpg → IMG_0575.png (demo14), score. Bộ chấm: p1, p2 tune; p3, p5, p6 score.

### ref-style (phase 22)

| cặp | split | vòng | phút | chroma_de mỗi vòng | hue da đầu→cuối | da đạt | slider | mask | góp ý | trạng thái |
|---|---|---|---|---|---|---|---|---|---|---|
| p1 | tune | 8 | 10.9 | 2.9 1.9 1.9 3.3 2.5 2.4 2.4 2.5 | 56→59 | đạt | 17 | 4 | có | reverted |
| p2 | tune | 32 | 146.7 | 6.9 5.5 5.5 4.9 4.1 4.1 4.1 4.1 4.1 3.8 3.9 5.2 5.1 4.1 4.1 4.1 5.2 5.2 5.2 4.7 4.7 5.5 5.5 4.5 4.5 4.5 4.5 4.3 4.1 4.1 4.1 4.1 | 51→58 | đạt | 23 | 4 | có | reverted |
| p3 | score | 12 | 7.1 | 5.0 5.0 5.0 4.6 4.7 4.8 4.8 5.4 5.1 4.9 4.9 4.9 | 56→58 | đạt | 5 | 3 | không | reverted |
| p4 | score | 9 | 7.4 | 0.2 0.2 1.3 1.5 0.9 1.0 1.0 0.7 0.7 | 64→66 | đạt | 10 | 2 | không | reverted |
| p5 | score | chưa chạy | | | | | | | | |

### Phase 22 — chấm của người dùng (2026-11-29)

| cặp | kết quả | ghi chú |
|---|---|---|
| p1 (tune) | tạm ổn | lỗi ánh sáng, các lỗi giống p2 nhưng nhẹ hơn |
| p2 (tune) | không đạt, **chủ thể kỳ** | góp ý lần 2: da ám tím/hồng, bệch; lần 3 sửa riêng đỡ hơn nhưng chủ thể lệch tông so với tổng thể; 32 vòng, 147 phút (vượt 10 phút); Lightroom không nhận ra người trong ảnh (mask People không dùng được) |
| p3 (score) | tạm ổn | lỗi ánh sáng, lỗi giống p2 nhẹ hơn |
| p4 (score) | không khác biệt | ảnh mẫu và ảnh cần chỉnh gần như cùng tông (chroma_de 0,2 ngay từ đầu) → cặp không kiểm được gì |
| p5 (score) | tạm ổn, chủ thể chưa tự nhiên | style_compare lỗi SELECTION_FAILED nên Codex dùng match_style/compare cũ; không có phiên style (không vào bảng) |

Tiêu chí phase 22 (≥ 4/5 đạt, 0/5 chủ thể kỳ, ≤ 10 phút) **chưa đạt**. Người dùng: **cả 5 cặp đều mắc các lỗi dưới đây, p2 nặng nhất**. Nguyên nhân theo nhóm, từ nhận xét người dùng:
- Áp màu tổng thể như preset: màu chiếm diện tích lớn của ảnh mẫu (tường vàng/xanh rêu) ám lên cả ảnh, gần như vẫn kéo về
  "trung vị"; chưa tinh chỉnh từng chi tiết.
- Thiếu phân tích tương ứng từng chi tiết: màu cột/sàn/tường trong mẫu là do thẻ phong cách; chi tiết tương ứng trong ảnh
  cần chỉnh đang màu gì, đổi thì có hợp tổng thể không; chi tiết có ở mẫu mà ảnh cần chỉnh không có (và ngược lại).
- Chủ thể so với tổng thể: chủ thể lệch tông, da bị kéo trắng hồng/bệch khi "bớt ám"; môi, mắt, tóc chưa chỉnh riêng.
- Ánh sáng chưa chỉnh cho hợp tổng thể; chưa phân tích crop/cân bằng (thẳng hình) khi ảnh cần.
- Codex có xem ảnh nhưng vẫn giống chỉnh theo quy trình hơn là nhìn và hiểu lệch ở đâu → khớp với spec bộ skill
  `plans/lr-color-skills/spec.md` (để sau) cần mở rộng.
- Lỗi phụ: SELECTION_FAILED khi chuyển sang ảnh mẫu (p5); p4 chọn cặp quá giống nhau.


### Phase 23b — p5 selection + vòng 0 + hoàn tác (2026-12-01)

Người dùng chạy `test_real_p5_round_zero` trên LrC 13.0.1, plugin 0.5.19, catalog thử;
ảnh mẫu `IMG_6431.png`, ảnh chọn `p09_IMG_6420.png`. Kết quả **1 passed, 4 deselected,
42,06 s**; `round=0`, không `SELECTION_FAILED`.

| Phép đo | Kết quả |
|---|---|
| Forced reference render (không phụ thuộc cache) | 14,268 s |
| Chọn ảnh mẫu | 1,610 s |
| Tạo Subject | 7,746 s |
| Render base / Subject | 0,531 / 0,501 s |
| Ghi exposure mask đo vùng | 2,171 s |
| Dọn mask / khôi phục selection | 0,416 / 1,294 s |
| `revert_last` slider / mask | 100% / 100%, hai danh sách khác biệt rỗng |
| Readback toàn bộ baseline / selection | `exact=true`, `selection_ok=true`; người dùng xác nhận vẫn chọn p5 |

Composite vòng 0: `spike/out/lr-color/p5-round0.jpg` (ảnh sinh cục bộ, git-ignored).
Codex đã xem: đủ mẫu (toàn thân) / hiện tại (cận cảnh) / ảnh đích cùng cảnh,
phần áo/hoa/chủ thể và dải palette render được; ô trắng góc trái là biểu đồ gamut của compositor.
Đây là nghiệm thu đường chạy và khôi phục, chưa phải lượt chấm chất lượng phối màu phase 33;
không cập nhật điểm p5 của phase 22 và không chỉnh hằng số trên cặp score.

Phase 23b đạt cổng LR thật. Chi tiết nguyên nhân, hồi quy đỏ→xanh và test offline trong
`plans/lr-color-skills/spike.md`; full suite trước có một ca tốc độ trượt rồi xanh khi chạy riêng,
giữ nguyên ngưỡng; lượt focused cuối **68 passed (7,43 s)**. Review aggregate **10/10**.

### Phase 24 — Target/draft scope, smoke d14_1 (2026-12-01)

Người dùng chạy `test_real_draft` trên LrC 13.0.1, catalog thử, d14_1.jpg và ảnh mẫu 14.jpg;
plugin giữ 0.5.19 vì phase này chỉ sửa server. Kết quả **1 passed, 17 deselected (44,61 s)**.
Draft được giữ (`draft_kept`), chạy **2,312 s**.

| Phép đo | Trước → sau / kết quả |
|---|---|
| `zone_distance` | 2,66355 → 1,53254 |
| Chroma ΔE toàn ảnh so với ảnh đích | 2,40823 → 1,84769 |
| Chroma ΔE chủ thể | 1,82243 → 1,74726 |
| Chroma ΔE nền | 2,47849 → 1,85973 |
| Mask da đóng băng trong Subject | 4.083 pixel |
| Median thay đổi chroma da theo pixel | +10,19105% (ngưỡng ≥ −10%) |
| Median thay đổi hue da theo góc vòng | +1,52361° (ngưỡng trị tuyệt đối ≤ 3°) |
| Hoàn tác settings / masks | 100% / 100%, differences và mask_differences rỗng |
| Selection / readback baseline | `selection_ok=true`, `exact=true` |

Draft chỉ ghi `SplitToningShadowSaturation=8`, `SplitToningShadowHue=186` và
`ToneCurvePV2012=[0,3,34,32,101,90,205,210,255,255]`. Tám key highlight/midtone grading
và HSL đỏ/cam/vàng bị bỏ với lý do `skin_risky`; không ghi các key này lên ảnh.

Người dùng: **“tôi thấy da vẫn giữ gốc chưa chỉnh nhiều”**. Codex đã xem composite
`spike/out/lr-color/phase24/composite.jpg` (**trước draft | sau draft | ảnh đích**):
da giữ sắc độ gần gốc, phần bóng/không khí đổi nhẹ, phù hợp nhận xét người dùng và số đo.
Các ảnh before.png/after.png cùng metrics.json lưu cạnh composite, đều git-ignored.

Phase 24 đạt đủ 4/4 acceptance. Test offline: focused target/draft **32 passed, 1 skipped**;
full suite **474 passed, 29 skipped, 2 deselected, 7 xfailed (439,13 s)**, không có fail.
Review **10/10**. Không dùng smoke này để chấm E2E chép phong cách hoàn chỉnh:
phép ghép màu nền toàn vùng vẫn dành cho phase 26b; không sửa cặp score hay hằng số.

### Phase 25a — QC replay S7

| cặp | nguồn da | L đầu→cuối | C đầu→cuối | h đầu→cuối | chặn | tham khảo |
|---|---|---|---|---|---|---|
| p1 | subject | 69.69→74.06 | 24.66→21.40 | 59.71→60.75 | skin_pale | neutral_cast |
| p2 | subject | 58.87→54.56 | 20.48→10.90 | 53.08→63.67 | skin_yellow | neutral_cast, skin_desaturated |
| p3 | subject | 72.76→72.79 | 17.91→18.92 | 54.53→56.54 | — | neutral_cast |

### Phase 25a — Nghiệm thu QC (2026-12-01)

Bảng replay S7 ở trên dùng baseline/vòng cuối phase22 đã lưu; **không chỉnh ảnh mới, không gọi Lightroom**.
Có đủ p1/p2/p3. Cờ được đo trên mask da trong Subject đóng băng/co 2 px: 833 / 618 / 5.873 pixel.
Codex đã xem các composite cục bộ `eval/out/qc-replay/p1.jpg`, `p2.jpg`, `p3.jpg`
(trái baseline, phải vòng cuối cũ): p1 sáng/nhạt hơn; p2 chủ thể và cảnh mất sắc; p3 thay đổi ít.

Người dùng duyệt 2026-12-01 cập nhật cổng S7 p2 thành **skin_yellow + skin_desaturated** theo
số đo thực; không chỉnh ngưỡng hay ép cờ pink/pale để khớp nhãn cũ. P1 không bật skin_pink.
Giữ định nghĩa skin_pink/skin_pale; ca tổng hợp L+6/C−25%/h50→41 kiểm cả hai bật.
Hue hiện tại là median góc unwrap quanh baseline; p2 h53,08→63,67, không phải median tuyến tính
sơ bộ64,60. Chroma p2 C20,48→10,90, L58,87→54,56, không thỏa định nghĩa pale ΔL>4.
Không dùng cặp score để chỉnh hằng số; p3 chỉ báo số/cờ theo plan.

- **Test cuối:** full suite 543 passed, 29 skipped, 2 deselected, 7 xfailed, 3 warning DFO-LS
  có sẵn, 462,25 s. Không có test thất bại hoặc tốc độ trượt; không nới assertion.
- **Focused:** 153 passed, 4 skipped, 81,68 s; review APPROVED 10/10.
- **Hiệu năng:** QC ảnh1024 median119,39 ms ≤150 ms. Bản đầu~177–187 ms đã tối ưu
  giảm cấp phát mean-shift theo mask, không thêm dependency/cache hay đổi phép đo.
- **JSON:** normal1.928 ký tự giữ25caps; stressnhiềucờ trước2.072 làm testđỏ, sau sửa≤2.000.
  Chỉ rút gọn hints tùy chọn với *_omitted; giữ đủ QC/cờ/counter, guard ghi không thay đổi.
- **Rollback:** test QC error sau kept-write đỏ Temp0→5 còn giữ; sau chuyển hậu kiểm vào
  transaction, settings/journal/history giữ nguyên khi lỗi, gỡ draft_stage, retry và revert100% xanh.

Đủ 4/4 acceptance phase25a theo tiêu chí S7 đã được duyệt. Thêm skin_check vào style_compare,
mask QC lưu .style.npz, best_round bỏ vòng có cờ chặn, lr_set_settings cảnh báo skin_risky_keys
không chặn D6. Không sửa Lua; cần thoát hẳn app Codex rồi mở lại để dùng server/tool schema mới.
