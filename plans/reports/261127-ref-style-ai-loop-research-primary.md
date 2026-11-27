# Research (Primary): ref-style AI loop — SDK facts, region maps, colour transfer, gamut

**Date:** 2026-11-27 · **Spec:** `plans/ref-style-ai-loop/spec.md` · Target: LrC 13.0.1 (build 202310121438), PV 15.4
Marked **[verified]** = official SDK reference / repo evidence; **[repo-measured]** = spike data in this repo; **[guess]** = needs spike.

## Approach: LR-assisted region maps + zone/region affine (MKL) target + hue-sector gamut
Verdict: **viable with caveats** — everything in FR-01..06 is buildable on 13.0.1 **except** "remove the
reference from the catalog afterwards" (FR-02): the SDK has no removal API before LrC 14.3.

### Premise conflict (lead item)
- `LrSelection.removeFromCatalog` is **first supported in 14.3** [verified, lrc.mcor.dev/modules/LrSelection.html].
  `LrCatalog` has `addPhoto` (2.0) but **no** `removePhoto(s)`/`deletePhoto` [verified, lrc.mcor.dev/modules/LrCatalog.html].
  `LrCollection:removePhotos` only removes from a collection, not the catalog. Repo already recorded this
  (`plans/lightroom-style-match/research-sdk.md:200`), and Automaat gates its removal handler on the 14.3 check
  (`.codex-runs/ref/automaat-plugin/LightroomMCP.lrplugin/HandlerRemoveFromCatalog.lua:88`).
- So on 13.0.1, "import temporarily, then remove" means **the reference stays in the catalog** unless the user removes it by hand.
  The planner needs a user decision (see Open questions #1). Recommended fallback in §1.

---

### How this codebase does it today (reuse map, Q5)
| Need | Existing piece | Reuse / gap |
|---|---|---|
| Load ref, ICC→sRGB, EXIF, 512 px | `server/src/lr_style_mcp/imaging.py:46` `load_image` | Reuse as is (ref and renders share the grid at 512). |
| Lab | `imaging.py:97` `srgb_to_lab` | Reuse. **Gap:** no `lab_to_srgb` (needed to show the target image, ~15 lines). |
| ΔE2000 | `eval/run_eval.py:183` `delta_e2000` (vectorised) | Move it to `imaging.py`, then the server and eval share one copy. |
| 8 HSL bands, band membership, skin gates | `fingerprint.py:28` `HSL_BANDS`, `:101` `_band_weights`, `:86` `_hue_degrees`, `:14-16` `SKIN_*`, chroma stats `:273-310` | Reuse for FR-01 band stats and to label out-of-gamut colours by LR band. Band hue uses RGB-HSV hue, which matches LR HSL bands better than Lab hue. Keep it. |
| Tint by L bins (needs neutrals) | `fingerprint._estimate_tints` | **Do not reuse** for the new path. It is the `no_comparable_bins` cause. |
| Compare image | `imaging.py:140` `compose_side_by_side(ref_path, cur_path)` | Generalise to N arrays: ref, current and target panels plus a palette strip. Keep the 1024 px / 200 KB loop. |
| compare tool shape | `server.py:261` (Image + TextContent JSON, `operation_lock`, temp cleanup) | Reuse the pattern. Add region/palette/gamut/target fields. |
| Render | `Commands.lua:226` `render_preview(long_edge)`, `server.py:84` `preview()` | Reuse. D2: 512 and 1024 cost the same, ~1.0 s, because `waitForRender` has a ~0.5 s floor [repo-measured]. |
| AI masks | `Masks.lua:61` `mask_create` (subject/sky/background, ID diff, 10 s → `NO_DETECTION`), `:80` `mask_set`, `:110` `mask_delete` | Reuse. **All of them require `getTargetPhoto()==photo_id` and Develop** (`Commands.lua:59` `findPhoto(...,true)`, `Masks.lua:7` `selected`). A ref photo therefore has to become the target first (§1). |
| Local params | `Masks.lua:81` limits table; `server.py:440` `LOCAL_PARAMS` | Extend (§2). Stored-format scaling for `masks_write` is at `server.py:635`: `LocalExposure2012=slider/4`, others /100. |
| Mask revert | `server.py:651` `revert_last`, `tool_masks`, `masks_write replace`, snapshot (D3: 100% only in Develop) | Reuse. Masks made on the **user** photo for region maps must be recorded in `tool_masks`. |
| Selection/source switch + restore | Not in repo. Automaat `DevelopSession.lua:52-80`, `HandlerRemoveFromCatalog.lua:18-71` (retry until `getTargetPhoto()==photo`, restore sources + selection) | Port the pattern only (MIT). |
| Clustering / hull | scipy 1.17.0, numpy 1.26.4, Pillow 10.4.0 installed [verified, .venv] | `scipy.cluster.vq.kmeans2`, `scipy.ndimage.label`, `distance_transform_edt` cover Q2/Q4. **No new dependency needed.** |

---

## 1. Import / remove the reference (Q1)
**Facts**
- `catalog:addPhoto(path, stackWithPhoto, position, metadataPresetUUID, developPresetUUID)` (2.0) must run inside
  `withWriteAccessDo`/`withProlongedWriteAccessDo` [verified]. It adds the file **in place** (no copy). It fails if the path
  is already in the catalog, so call `catalog:findPhotoByPath(path)` first. Automaat also notes a case-insensitive
  path clash that gives "failed to import photo" (`HandlerImport.lua:265`).
- The SDK doc does not say whether `addPhoto` changes selection or active source. **[guess]** It does neither,
  though "Previous Import" may update. → spike.
- Mask tools need the ref to be the **target photo in Develop**. `setSelectedPhotos(active, others)` (3.0) only sticks if
  the photo is in the current source. Automaat therefore calls `catalog:setActiveSources(...)` first, then retries
  `setSelectedPhotos` until `getTargetPhoto()==photo`, and restores the user's sources, selection and module afterwards.
  This **changes what the user sees for ~10 s**. If the restore fails, later tools return `TARGET_CHANGED`, which is safe
  but confusing.
- Writes must go through `h.write` (`Commands.lua:77`), so the catalog allowlist applies to import as well.

**Options when removal is impossible (13.0.1)**
| Option | Buys | Costs |
|---|---|---|
| **A. Keep refs in a dedicated collection** ("Style Match – references", `createCollection(name,nil,true)` is idempotent) + copy the file to a stable dir (`%LOCALAPPDATA%\lr-style-mcp\refs\<sha1>.<ext>`) before `addPhoto`; dedupe by hash | Idempotent, reusable cache, no missing-file entries when Downloads is cleaned. The user can bulk-remove later: collection → Ctrl+A → Remove from Catalog → choose **Remove**. | One catalog entry per distinct ref. Violates the FR-02 wording. **Recommended.** |
| B. Gate on `type(LrSelection.removeFromCatalog)=='function'` (≥14.3) and use A as the fallback | Correct on newer LR. | Needs Library grid + exact selection (Automaat's 70 lines). **[guess]** may show a confirm dialog. Only helps if the user upgrades. |
| C. Flag ref as Rejected → user runs "Delete Rejected Photos" | One keystroke for the user. | Mixes with the user's own rejects. The dialog also offers "Delete from Disk". Rejected. |
| D. Edit `.lrcat` SQLite / second catalog | — | Corrupts the catalog / needs an LR restart. Rejected. |
| E. Do nothing (no ref regions; global-only transfer + subject guard) | Zero catalog impact. | Loses bg/subject separation on the ref. Keep as the fallback when import fails or the catalog is not allowed. |

## 2. Local mask parameters on 13.0.1 (Q2)
**SDK names** (LrDevelopController "Localized Adjustments", grouped by **process version**; PV6 = current) [verified]:
PV3/4: `local_Temperature, local_Tint, local_Exposure, local_Contrast, local_Highlights, local_Shadows, local_Clarity,
local_Saturation, local_ToningHue, local_ToningSaturation, local_Sharpness, local_LuminanceNoise, local_Moire,
local_Defringe, local_Blacks, local_Whites, local_Dehaze, local_PointColors`. PV5 adds `local_Texture, local_Hue,
local_Amount, local_Maincurve/Redcurve/Greencurve/Bluecurve`. PV6 adds `local_Grain, local_RefineSaturation`.
→ The SDK names are **`local_Whites`/`local_Blacks`**, not `local_Whites2012`. Only the stored keys carry "2012".

**Stored keys present in a real 13.0.1 `MaskGroupBasedCorrections` entry** [repo-measured, `spike/out/results.jsonl`]:
`LocalExposure2012, LocalContrast2012, LocalHighlights2012, LocalShadows2012, LocalWhites2012, LocalBlacks2012,
LocalClarity2012, LocalTexture, LocalDehaze, LocalTemperature, LocalTint, LocalHue, LocalSaturation,
LocalToningHue, LocalToningSaturation, LocalCurveRefineSaturation (=100), LocalSharpness, LocalLuminanceNoise,
LocalMoire, LocalDefringe, LocalGrain`, plus legacy `LocalExposure/Contrast/Clarity/Brightness`, and `CorrectionAmount` (=1).
No `LocalPointColors` key appears (it is empty). Point Color ships in 13.0 per `docs/color-knowledge/04_cong_cu_lightroom_13.md:37`.

| Priority (spec) | SDK param | Range | Stored key / scale | Settable via `setValue`? |
|---|---|---|---|---|
| Hue | `local_Hue` | **unknown**. Adobe blog: "about a 30° range" design intent; UI −100…100 or ±180 per reports **[guess]** | `LocalHue` | Doc-listed for PV5+. Not yet tested on 13.0.1 → spike |
| Color overlay (tint swatch) | `local_ToningHue` + `local_ToningSaturation` | **[guess]** 0–360 / 0–100 | `LocalToningHue/Saturation` | Doc-listed; untested |
| Whites/Blacks | `local_Whites`, `local_Blacks` | ±100 (Automaat `LocalSliders.lua`, tested on 15.6) | `LocalWhites2012/Blacks2012` /100 | Very likely; untested on 13 |
| Texture | `local_Texture` | ±100 | `LocalTexture` /100 | likely |
| Amount | `local_Amount` | **[guess]** 0–200, default 100 | `CorrectionAmount` (1 = 100) | untested |
| Refine saturation | `local_RefineSaturation` | **[guess]** 0–100 | `LocalCurveRefineSaturation` | low value here |
| Already working | `local_Exposure` ±4, `local_Temperature`/`local_Tint` ±100 (D6), Contrast/Highlights/Shadows/Saturation/Clarity/Dehaze ±100 | — | — | yes (D6) |
| Skip | `local_PointColors`, curves | structured tables, format undocumented | — | high risk, out of scope |

**Spike recipe (≈15 min):** on one mask, for each param call `getRange(p)`, `setValue(p, v)`, then `getValue(p)`, and
diff the stored key after `stable_settings` (`server.py:470`). Record the min, max, step and stored scale. Also note:
`Masks.lua:96` `differs()` assumes step 1 (0.01 for exposure). Hue/Toning may be fractional, so take the step from the spike.

**Region map by render-diff (FR-02)** — no SDK call exports a mask bitmap, so diff two renders:
1. Baseline render B (no mask effect). For each AI mask, set `local_Exposure = −4` (darkening keeps highlights
   detectable; +4 would be invisible on clipped sky), render M, then reset to 0, or keep it if the user will later use the mask.
2. `d = L_B − L_M` per pixel. LR's exposure is not linear after tone mapping, so self-calibrate: `alpha = clip(d / P95(d | L_B bin), 0, 1)`
   using ~10 L_B bins, with a global P95 fallback for sparse bins.
3. Pixels with `L_B < 3` are undetectable (black stays black). Fill them from the nearest known pixel
   (`scipy.ndimage.distance_transform_edt(..., return_indices=True)`).
4. Confidence = share of pixels with alpha ∈ [0.2, 0.8] (ambiguous) and the share that needed filling. Report region area.
- Only **subject** and **sky** are needed: background = `1 − subject` (LR's Background is the subject inverse) and sky ⊂ background.
  This saves one mask (~2 s) and one render (~1 s).
- **Pitfalls:** (a) `setValue` reaches `getDevelopSettings` only ~2–3 s later (`server.py:471` comment); export renders from the
  catalog, so a render before that commit shows **no effect** → wait with `stable_settings(before=...)`, or write
  `LocalExposure2012=-1` into the entry with `masks_write replace` (D1 d2 proved a rewrite keeps AI masks). (b) AI masks are soft
  (feathered hair/edges), so use alpha as a weight and do not threshold. (c) Sky on an indoor ref: no detection, up to 10 s timeout
  (D6: 40 s without the timeout); let Codex pass `regions=['subject']`. (d) Model first-load is slower than 1.7–2.5 s.
  (e) Each `setValue` adds a History step. That is harmless on the ref; on the user photo it adds +2 per mask.
- **Time per ref** (estimate from D2/D6): import <1 s + source/select/Develop 1–2 s + 2 masks × ~2 s + 3 renders × ~1 s ≈ **9–11 s**.
  This exceeds nothing in the NFR only if it runs once: **cache region maps by ref sha1** (npz in TEMP), and by `photo_id + mask_id` for
  the current photo. Geometry does not change with colour edits, so each later `compare` costs 1 render.

## 3. Colour transfer for the same-scene target (Q3, FR-04)
| Method | Robustness on content mismatch | Artifacts | numpy cost (512 px) | Verdict |
|---|---|---|---|---|
| Reinhard 2001 (lαβ mean/std per channel; IEEE CG&A 21(5)) | medium; ignores a–b correlation | none (affine), but a std ratio blows up on desaturated inputs → needs clamping | trivial | fallback |
| **Linear Monge–Kantorovich (MKL)**, Pitié & Kokaram, CVMP 2007: `A = Σc^-½ (Σc^½ Σr Σc^½)^½ Σc^-½` | medium+; keeps channel correlation; minimal displacement | none (affine) | trivial (2×2 per cell) | **recommended per cell** |
| Per-channel CDF/histogram match | low: area mismatch (ref 60% sky vs cur 10%) pushes everything | posterisation, hue shifts on JPEG | cheap | reject |
| Pitié IDT / sliced OT (CVIU 2007; Rabin et al. 2011) | exact distribution = copies content too | grain; needs a regrain pass | 10–20 iterations, ~0.3–1 s | reject as default (P3 idea) |
| Region-aware (Tai et al. 2005 EM segmentation) | good | depends on segmentation | — | we get regions from LR instead (§2) |

**Recommendation (parameters):**
- Work in CIELAB with the existing `srgb_to_lab`. **Transfer a*b* only and keep the current L** ("trầm ≠ tối", FR-01). An optional L
  transfer stays out of scope.
- Cells = regions {background, sky, subject} (soft alpha from §2) × 3 soft L-zones defined by **each image's own L percentile rank**
  (centres 1/6, 1/2, 5/6, triangular weights). A dark ref's shadows then map onto the user's shadows, so the transfer copies
  relations, not absolute brightness.
- Per cell: weighted mean/cov of (a,b); `cov += 4·I` (≈ΔE 2 noise floor); MKL `A`; clamp A's singular values to **[0.6, 1.5]** and
  the mean shift to **|Δμ| ≤ 25**. If a ref cell has < 2% area or < 2000 px, fall back to the ref global zone stats.
- Output `ab' = Σ_cells w_region·w_zone·(μr + A(ab − μc))`. This is a smooth partition of unity, so there is no banding. Strength: bg/sky 1.0,
  subject 0.5. Skin pixels (`SKIN_*` gates) get 0.3, and the skin hue change is capped at ±4° to match the spec criterion.
- **Freeze the target** from the session's first render. Recomputing it from each new render would chase a moving goal.
  Recompute only on user feedback.
- Convergence signal: per-region mean **chromatic ΔE2000** (set L1:=L2 before `delta_e2000`, because brightness is not copied).
  Also report plain ΔE2000.
- Cost measured here: a 9-cell weighted affine pass on 393k px takes **~250 ms** (float32, unoptimised). At 512 px long edge
  (~200k px) that is ~130 ms, within the 1 s NFR.

## 4. Palette and gamut mask (Q4, FR-03)
- **Palette:** `scipy.cluster.vq.kmeans2(lab_sample, k=8, minit='++', rng=np.random.default_rng(0))` on ~20k pixels sampled on a
  stride grid (measured **~19 ms** for 20k×3). Use `rng=`; the signature has both `rng` and `seed`, and `seed` is the legacy one.
  Merge centres closer than ΔE 5 and sort by area. Pillow `quantize(MEDIANCUT)` is cheaper but works in RGB and is not
  perceptual. Weighted Lab histogram modes split clusters at bin edges. kmeans in Lab is the best fit.
  Report per swatch: Lab, LCh, area %, region share (bg/subject/sky from §2 alpha), LR band (`_band_weights`).
- **Gamut (Gurney):** a **hue-sector chroma envelope** in a*b*: 24 sectors × 15°, each holding the area-weighted **P95 chroma** of ref
  pixels with sector share ≥ 0.5%. Otherwise use the floor C = 6, so near-neutrals are always in gamut. Then apply a circular max-filter
  over ±1 sector to close gaps. Draw it as a polygon on a small a*b* wheel in the compare image.
  - Convex hull (`scipy.spatial.ConvexHull`, available) overstates bimodal/trimodal palettes. It fills hues the ref never uses,
    which hides exactly the "áo đỏ rực" case. Alpha-shape needs shapely/alphashape (new dependency) and is sensitive to its parameter.
    Rejected both.
- **Out-of-gamut list:** for current pixels, `excess = C − env(h) − 4`, where the margin is 4. Keep `excess > 0` and group by
  LR band × region. Run `scipy.ndimage.label` on the downsampled mask after a 3×3 opening and drop components < 0.5% of the area.
  Emit `{band, region, area_pct, mean_excess_C, max_C, centroid_xy, bbox, skin_overlap_pct}` sorted by `area_pct·mean_excess`.
  Small area + high excess = accent candidate (Gurney). Large area = pull into gamut (HSL band, or mask Saturation/Hue).

### Risks (ranked)
1. **Selection hijack while preparing the ref.** Trigger: restoring sources/selection fails or the user clicks during the ~10 s.
   Effect: later tools act on the wrong photo, or `TARGET_CHANGED`. Mitigation: do the prep once per ref (cache), verify
   `getTargetPhoto()` uuid after restore, and fail closed.
2. **Ref stays in the catalog** (13.0.1 has no removal API). Trigger: always. Needs the user's acceptance of option A.
3. **Render before mask commit** shows no mask effect, which yields an empty region map. Trigger: rendering < 2–3 s after `setValue`.
   Mitigation: wait with `stable_settings` or write through `masks_write`.
4. **`local_Hue`/Toning ranges/scales differ from guesses.** Trigger: spike `getRange` disagrees. Effect: wrong clamps in `Masks.lua:81`.
5. **Content mismatch in the target** (e.g. ref bg = yellow wall, user bg = foliage) gives a plausible but odd target. Trigger: very
   different bg hue distributions. Mitigation: singular-value and |Δμ| clamps. Codex treats the target as a hint, not an answer.
6. **AI mask absent on ref** (landscape ref with no subject, indoor with no sky). Effect: region missing. Fall back to global
   cells and report `confidence`.

### Open questions for the planner
1. **User decision:** accept "ref stays in a 'Style Match – references' collection" (option A) instead of removal, or require an upgrade to
   LrC ≥ 14.3 (option B, still keeping A as the fallback)? What would settle it: one question to the user.
2. Spike on 13.0.1: `getRange`/`setValue` readback and stored key/scale for `local_Hue, local_ToningHue, local_ToningSaturation,
   local_Whites, local_Blacks, local_Texture, local_Amount`.
3. Spike: do `addPhoto` + `setActiveSources` + `setSelectedPhotos` + restore leave the user's view identical, and does
   `addPhoto` touch the selection or "Previous Import"? Time the full ref prep (target ≤ 12 s).
4. Region-map quality: run §2 on `14.jpg` and `13.jpg` and eyeball the alpha maps. Is the self-calibrated −4 EV diff clean near
   clipped highlights?
5. Current-photo regions: create subject/sky masks once and **keep them as Codex's working masks** (counted in the ≤ 4 budget and in
   `tool_masks`), or delete them after mapping? Reusing them saves time and History steps.

Sources: https://lrc.mcor.dev/modules/LrSelection.html · https://lrc.mcor.dev/modules/LrCatalog.html ·
https://lrc.mcor.dev/modules/LrDevelopController.html ·
https://blog.adobe.com/en/publish/2020/06/16/from-the-acr-team-introducing-the-hue-adjustment-tool ·
https://lightroomkillertips.com/explore-the-new-hue-controls-in-the-local-adjustment-tools/ ·
Reinhard et al., "Color Transfer between Images", IEEE CG&A 21(5), 2001 · Pitié & Kokaram, "The linear Monge-Kantorovitch
linear colour mapping for example-based colour transfer", IET CVMP 2007 · Pitié, Kokaram, Dahyot, "Automated colour grading using
colour distribution transfer", CVIU 107, 2007 · Rabin, Peyré, Delon, Bernot, "Wasserstein barycenter and its application to texture
mixing", SSVM 2011 · Tai, Jia, Tang, "Local color transfer via probabilistic segmentation by EM", CVPR 2005 (papers cited from
knowledge, not re-fetched).
