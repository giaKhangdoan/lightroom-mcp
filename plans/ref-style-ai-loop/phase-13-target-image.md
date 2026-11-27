# Phase 13 — Ảnh đích cùng cảnh (MKL theo ô, chỉ màu)

**Cần người dùng:** KHÔNG.

## Objective

Tạo "đáp án nháp để nhìn" (FR-04): ảnh của người dùng mang phối màu của ảnh mẫu, chuyển theo từng ô (vùng × 3 vùng sáng), **chỉ a*b*, giữ L của ảnh**, có clamp và guard da để không kéo màu nội dung hay độ sáng của ảnh mẫu sang. Thêm thước đo ΔE2000 chỉ màu theo vùng giữa render hiện tại và ảnh đích (tín hiệu chững). Không bao giờ áp ảnh đích vào Lightroom.

## Stories covered

US4 (ảnh đích trong `style_compare`), US3 (da không kỳ), US1.

## Scenarios covered

S8 (rò màu nội dung / độ sáng), S7 (da trong ảnh đích).

## Việc người dùng phải làm

Không.

## Tasks

1. `server/src/lr_style_mcp/target.py` (mới), hằng số ở đầu file:
   - `build_target(cur_lab, ref_lab, cur_regions, ref_regions, strength=0.6) -> (target_lab, info)`:
     - Ô = vùng (dùng `style.region_weights`) × 3 vùng sáng (`style.zone_weights`, theo hạng L của **mỗi** ảnh).
     - Mỗi ô: trung bình + hiệp phương sai (a,b) có trọng số; **trần diện tích mỗi dải hue 30%** khi tính trọng số (dải từ `fingerprint._band_weights`) để một mảng tường/lá lớn không quyết cả ô; `cov += 4·I`.
     - MKL: `A = Σc^-½ (Σc^½ Σr Σc^½)^½ Σc^-½` (ma trận 2×2, dùng `scipy.linalg.sqrtm` hoặc phân rã trị riêng); clamp trị kỳ dị của A vào [0,6; 1,5]; clamp |μr − μc| ≤ 25.
     - Ô của ảnh mẫu < 2% diện tích hoặc < 2000 px → dùng thống kê vùng sáng toàn ảnh của ảnh mẫu (ghi `fallback` vào `info`). Ảnh mẫu không có vùng (`ref_regions=None`) → mọi ô lấy từ ô toàn ảnh.
     - `ab' = ab + s·(Σ_ô w_vùng·w_sáng·(μr + A(ab − μc)) − ab)` với s = `strength` cho background/sky, `0.5·strength` cho subject.
     - Guard da: pixel da (`SKIN_*` của `fingerprint.py`) dùng s ≤ 0,3 và đổi hue tối đa ±4° (giữ chroma mới, kẹp góc).
     - **L giữ nguyên tuyệt đối** (`target_lab[...,0] = cur_lab[...,0]`).
     - `info`: tỉ lệ pixel bị cắt gam sRGB khi chuyển về RGB (`imaging.lab_to_srgb`), danh sách ô fallback, hue da trước/sau.
   - `chroma_delta_e(cur_lab, target_lab, regions)`: thu nhỏ cả hai về ~128 px (làm mờ nhẹ để bỏ nhiễu/texture), `imaging.delta_e2000(..., chroma_only=True)`, trả trung bình theo vùng + toàn ảnh.
2. `server/tests/test_target.py`:
   - `strength=0` → ảnh đích = ảnh hiện tại (sai số ≤ 1e-4).
   - Ảnh mẫu = ảnh hiện tại → ảnh đích ≈ ảnh hiện tại (ΔE chỉ màu trung bình ≤ 0,5).
   - S8 "tường vàng": ảnh mẫu 60% tường vàng đậm + nền xám; ảnh hiện tại có người (da) trên nền xanh lá → hue da đổi ≤ 4°, trung bình b* của da tăng ≤ 3; L của ảnh đích = L của ảnh hiện tại ở mọi pixel.
   - Ảnh mẫu tối (median L 25) và ảnh hiện tại sáng (median L 65) → median L của ảnh đích = ảnh hiện tại.
   - Ảnh mẫu xám (cov suy biến) → không NaN/inf, kết quả hữu hạn.
   - Ảnh mẫu xanh lạnh → b* trung bình vùng background của ảnh đích giảm theo hướng ảnh mẫu, nhưng không quá `strength·|Δμ|` + 1.
   - Trị kỳ dị của mọi A nằm trong [0,6; 1,5] (đọc từ `info`).
   - `chroma_delta_e` bằng 0 khi hai ảnh chỉ khác L.
   - `build_target` + `chroma_delta_e` trên ảnh 512 px ≤ 1 s (`@pytest.mark.slow`).

## Files / modules

- `server/src/lr_style_mcp/target.py` (mới)
- `server/tests/test_target.py`

## Dependencies

Phase 12 (`style.zone_weights`, `style.region_weights`, `imaging.lab_to_srgb`, `imaging.delta_e2000`).

## Acceptance criteria

- [ ] `pytest server/tests/test_target.py -q` xanh (các ca ở task 2).
- [ ] Ảnh đích 512 px ≤ 1 s.
- [ ] Không thêm phụ thuộc.

## Risks / open questions

- Ảnh mẫu và ảnh người dùng khác nội dung hoàn toàn (tường vàng vs lá) vẫn cho ảnh đích "hợp lý nhưng lạ". Chấp nhận: ảnh đích chỉ để Codex nhìn, ΔE chỉ là tín hiệu chững.
- Hằng số (0,6; 0,5; 0,3; ±4°; [0,6; 1,5]; 25; 30%) chỉnh ở phase 22 nếu cần, chỉ trên cặp tune.
