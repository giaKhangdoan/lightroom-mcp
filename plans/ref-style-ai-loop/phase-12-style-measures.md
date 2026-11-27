# Phase 12 — Số đo phối màu theo vùng, bảng màu, gam, alpha vùng

**Cần người dùng:** KHÔNG (chỉ pytest; test ảnh thật tự `skip` nếu thiếu `LRSM_REF_DIR`).

## Objective

Đo được phối màu của mọi ảnh, **không cần vật xám**, theo vùng ảnh (subject / sky / background) × 3 vùng sáng (FR-01), kèm bảng màu 8 màu, gam của ảnh mẫu và danh sách màu của ảnh hiện tại nằm ngoài gam (FR-03). Thêm hàm tính alpha vùng từ hai render (dùng ở phase 17). Mọi thứ là hàm thuần numpy/scipy, ≤ 300 ms cho ảnh 512 px.

## Stories covered

US4, US3 (danh sách ngoài gam + % trùng da), US1 (nền).

## Scenarios covered

S5 (ảnh xám, ảnh < 256 px, ảnh chụp màn hình có UI, không có subject/sky).

## Việc người dùng phải làm

Không. (Tuỳ chọn: đặt `LRSM_REF_DIR` trỏ tới thư mục có `14.jpg`, `13.jpg` để chạy test ảnh thật.)

## Tasks

1. `server/src/lr_style_mcp/imaging.py`:
   - Chuyển `delta_e2000` từ `eval/run_eval.py` sang đây (giữ nguyên code, thêm tham số `chroma_only=False`: khi bật thì đặt L2 := L1); `eval/run_eval.py` import lại từ `imaging`.
   - Thêm `lab_to_srgb(lab)` (nghịch đảo `srgb_to_lab`, D65, cắt [0,1]) — cần cho ảnh đích.
2. `server/src/lr_style_mcp/style.py` (mới), hằng số ở đầu file:
   - `zone_weights(L)`: 3 vùng mềm theo **hạng phần trăm L của chính ảnh** (tâm 1/6, 1/2, 5/6, trọng số tam giác, tổng = 1).
   - `region_weights(alpha, shape)`: `alpha` là `dict` kind → mảng [0,1] hoặc `None`. Subject = α_s; sky = α_k·(1−α_s); background = (1−α_s)·(1−α_k). `None` → một vùng `all`. Tổng = 1 mỗi pixel.
   - `zone_stats(lab, regions)`: mỗi ô (vùng × vùng sáng) và mỗi vùng: diện tích, trung bình a*b*, tâm chroma thấp (trung bình 15% pixel chroma thấp nhất — "tâm bảng màu chủ quan"), chroma trung vị + P90, `valid` (ô ≥ 2% diện tích và ≥ 2000 px); `split` = tâm vùng sáng − tâm vùng tối (ấm/lạnh). Độ sáng (median L, P5/P95) chỉ báo kèm.
   - `palette(lab, rgb, regions, k=8)`: lấy mẫu lưới ≤ 20k pixel, `scipy.cluster.vq.kmeans2(..., minit='++', rng=np.random.default_rng(0))`, gộp tâm < ΔE 5, sắp theo diện tích; mỗi màu: Lab, LCh, % diện tích, tỉ lệ theo vùng, dải LR (dùng `fingerprint._band_weights` / `_hue_degrees`, không viết lại).
   - `gamut(lab)`: 24 sector × 15° trên a*b*, mỗi sector = chroma P95 có trọng số diện tích của pixel trong sector (sector < 0,5% diện tích → sàn C = 6), max-filter vòng ±1 sector.
   - `out_of_gamut(lab, rgb, regions, envelope)`: `excess = C − env(h) − 4`; giữ `excess > 0`; mở hình thái 3×3 trên ảnh thu nhỏ, `scipy.ndimage.label`, bỏ cụm < 0,5% diện tích; gom theo dải LR × vùng; trả `{band, region, area_pct, mean_excess_C, max_C, centroid_xy, skin_overlap_pct}` (da theo `SKIN_*` có sẵn trong `fingerprint.py`), sắp theo `area_pct·mean_excess_C`, tối đa 6 dòng.
   - `region_alpha(base_rgb, masked_rgb)`: d = L_base − L_masked; tự chuẩn hoá alpha = clip(d / P95(d | bin L_base), 0, 1) trên ~10 bin L_base (bin thưa dùng P95 toàn ảnh); pixel L_base < 3 lấp từ pixel gần nhất (`distance_transform_edt(..., return_indices=True)`); trả `alpha, confidence` với `confidence = {area, ambiguous_pct (alpha ∈ [0,2;0,8]), filled_pct}`.
   - `measure(image, regions=None)`: gom `zone_stats`, `palette`, `gamut`, cờ `grayscale` (dùng `is_grayscale`), `low_confidence` (cảnh báo < 256 px có sẵn trong `load_image`), `skin` (hue + tỉ lệ da trong subject).
3. `server/tests/test_style.py` (dùng `scenes.py` nếu có cảnh phù hợp, nếu không thì cảnh numpy nhỏ trong test):
   - Ảnh mẫu xanh lạnh + ảnh hiện tại có mảng đỏ bão hoà trong vùng subject → `out_of_gamut` có dòng dải Red/region subject, `skin_overlap_pct` ≈ 0; mảng da cam nhạt → `skin_overlap_pct` cao.
   - `zone_weights`: ảnh tối và ảnh sáng cùng phân bố hạng → trọng số giống nhau (chứng minh "trầm ≠ tối").
   - `region_weights`: tổng = 1; `None` → vùng `all`.
   - `palette` chạy hai lần cho kết quả giống hệt (xác định); ảnh 3 màu phẳng → 3 màu sau khi gộp.
   - `gamut`: ảnh một hue → sector khác về sàn 6; ảnh xám → mọi sector = 6 và `grayscale=true`.
   - `region_alpha`: render giả lập −4 EV qua đường cong tông phi tuyến có highlight cắt + mask mềm → sai số alpha trung bình ≤ 0,1; vùng L < 3 được lấp, `filled_pct` > 0.
   - S5: ảnh 200 px → có `low_confidence`, không lỗi; ảnh chụp màn hình giả (nền xám phẳng + chữ) → không lỗi, ô vắng có `valid=false`.
   - `measure` trên ảnh 512 px ≤ 300 ms (`@pytest.mark.slow`, theo kiểu test tốc độ ở `test_fingerprint.py`).
   - Ảnh thật (`skipif` không có `LRSM_REF_DIR`): `measure` trên `14.jpg`, `13.jpg` trả đủ trường, ≥ 3 màu bảng màu.

## Files / modules

- `server/src/lr_style_mcp/{imaging.py, style.py (mới)}`
- `eval/run_eval.py` (import `delta_e2000`)
- `server/tests/test_style.py`

## Dependencies

Không. Chạy song song với phase 11.

## Acceptance criteria

- [ ] `pytest server/tests/test_style.py -q` xanh < 60 s (gồm các ca ở task 3).
- [ ] `pytest server/tests/test_eval.py -q` vẫn xanh sau khi chuyển `delta_e2000`.
- [ ] `measure` ảnh 512 px ≤ 300 ms (median 5 lần).
- [ ] Không thêm phụ thuộc (`server/pyproject.toml` không đổi).

## Risks / open questions

- Hue dải LR dùng hue RGB-HSV như `fingerprint.py` (khớp HSL của LR hơn hue Lab) trong khi gam dùng hue Lab; chấp nhận, vì danh sách ngoài gam chỉ dùng dải để gợi ý slider.
- Hằng số (P95, sàn 6, lề 4, 0,5%) là điểm bắt đầu; phase 22 có thể chỉnh trên cặp tune, ghi lý do.
