# Research: style-fingerprint and optimizer algorithm (Alternative researcher)

**Date:** 2026-11-24
**Scope:** FR-05 to FR-08 of `spec.md`. Covers prior art, existing tools, surrogate vs measured models, optimizer choice, how to compute the fingerprint, an offline test harness, and Python libraries.
**Codebase today:** none. The repo holds only `plans/` (spec plus brainstorm). No code conventions exist to match, so every recommendation below is greenfield.

---

## 0. Finding that contradicts the spec (read first)

**FR-05b as written ("mean a*, b* of the X% lowest-chroma pixels per zone") is biased toward neutral by design.** Under a colour cast, the pixels with the lowest chroma are the coloured surfaces whose own colour cancels the cast, for example blue shadows under yellow light. The actual neutral surfaces sit at the cast colour, so they are not the lowest-chroma pixels. The estimator therefore reports too little tint, and the shortfall depends on scene content. That is exactly the content leakage the spec is trying to avoid.

I ran a quick simulation (`bias.py` in the scratchpad: 100k pixels in a*b*, with a neutral cluster plus coloured surfaces and an additive cast on b*).

| Scene | True cast b* | Lowest 10% | Lowest 20% | Median | Mean-shift seeded at lowest-10% |
|---|---|---|---|---|---|
| 60% neutral, hues uniform | 12 | **4.8** | 6.6 | 12.0 | 12.0 |
| 30% neutral, hues uniform | 20 | **2.2** | 5.1 | 20.0 | 20.0 |
| 40% neutral, 60% foliage | 12 | 8.2 | n/a | **29.4** | 12.0 |
| 5% neutral, 95% foliage | 0 | **7.4** | n/a | n/a | 0.0 |
| 5% neutral, hues uniform | 12 | n/a | n/a | n/a | **0.7** (fails) |

What the table shows:
- Lowest-X% recovers only 10 to 70% of the real tint. This would break the "nắng vàng / trắng ngà" acceptance test: the user's yellow cast is under-measured, so it is under-corrected.
- The median is unbiased only when hues are balanced. Dominant foliage or sky drags it away.
- **Mode-seeking fixes both cases:** seed at the lowest-X% mean, then run a mean-shift with a small window (radius about 6 Δab) on the local neutral cluster. It fails only when almost nothing in the image is neutral, and a reliability score detects that case (section 5).

This model is additive in a*b*, while real casts are multiplicative in linear RGB. The direction of the conclusion holds. The exact numbers need confirming on real images in the harness (section 5).

**Recommendation:** change FR-05b to "the centre of the near-neutral cluster found by mean-shift seeded from the lowest-chroma X%, with a reliability score". If it tests better on the harness, use grey-pixel weighting instead (Q1).

---

## Q1. Prior art: separating illuminant and content from grading

**Answer.** No published method separates "grade" from "illuminant + content" given only one reference image. Every method below either copies whole-image statistics (and so copies content) or needs training. The cheap ideas worth borrowing are listed after the table.

| Method | What it does | Usable for us? |
|---|---|---|
| Reinhard et al. 2001, "Color Transfer between Images" | Matches the mean and standard deviation per channel in lαβ | **No as a target.** It is whole-image statistics, so it copies content (the failure mode the spec already describes). |
| Pitié et al. 2005/2007, IDT and MKL linear transfer | Matches the full 3-D distribution (iterative 1-D projections, or the closed-form Monge-Kantorovich linear map) | No as a target, for the same reason. MKL is a closed-form 3×3 map, which could serve as a P2 "target image" for idea G. Package: `python-color-transfer` 0.1.2a0 (2022, unmaintained). |
| Histogram matching (e.g. `skimage.exposure.match_histograms`) | Matches the 1-D CDF per channel | **Rejected.** It produces banding and hue shifts and copies the scene's brightness distribution. The spec's FR-05c already rejects it. |
| Neural Preset (Ke et al., CVPR 2023) | Two stages: *normalize* (strip the style), then *stylize* with a per-image deterministic colour matrix (DNCM) | Conceptually the closest match to our goal: "style = the transform from a normalized image to the styled image". It needs a trained network, and I found no official training code. **Not usable cheaply.** The design lesson is useful: a deterministic, global, per-pixel mapping avoids artifacts, and Lightroom sliders are that kind of mapping. |
| Deep Photo Style Transfer (Luan 2017), learned 3D LUTs (Zeng 2020) | Uses a CNN or learned LUT; the LUT work targets enhancement, not a reference image | No. Heavy, GPU-bound, and the output is not sliders. |
| Gray-world, Shades-of-Gray (Finlayson & Trezzi 2004), Gray-Edge (van de Weijer 2007), White-patch | Estimate the illuminant from image statistics | These estimate "the tint of neutral surfaces in this image", which is what we want per L bin. They are content-biased in the same way as the median (dominant foliage). **Usable only as fallbacks.** |
| FFCC (Barron & Tsai 2017) | Learned colour constancy | Needs camera-specific training data. **No.** |
| Grey pixels / Grayness Index (Yang et al. CVPR 2015; Qian et al. CVPR 2019, "On Finding Gray Pixels") | Finds neutral *surfaces* from equal local log-contrast across R, G and B. This holds under any per-channel gain, so it **works regardless of cast strength or scene hue mix** | **Best principled candidate** for the FR-05b selector. Weight pixels by greyness, then read their output a*b* per L bin. It costs a few Gaussian-derivative filters on a 512px image (milliseconds). Caveats: it needs texture (flat sky and walls get no weight), JPEG blocking adds noise, and strong split-toning slightly violates its per-channel-gain assumption. Official code is MATLAB. The unofficial `grayness-index-python` 0.0.5 is unverified, so porting the roughly 30 lines is safer. |

**Is "lowest-chroma X% per zone" sound?** No as written (section 0). Mean-shift seeded from it is sound and simple. Grey-pixel weighting is the principled upgrade. Both should go through the same harness test, and the winner ships.

**Confidence:** high on the bias, medium on grey-pixel beating mean-shift on real screenshots, since that is untested.

**Sources:**
- Reinhard 2001 (IEEE CG&A 21(5))
- Pitié, Kokaram & Dahyot 2005/2007 (ICCV / CVIU)
- [Neural Preset, CVPR 2023](https://openaccess.thecvf.com/content/CVPR2023/html/Ke_Neural_Preset_for_Color_Style_Transfer_CVPR_2023_paper.html)
- [On Finding Gray Pixels, CVPR 2019](https://openaccess.thecvf.com/content_CVPR_2019/html/Qian_On_Finding_Gray_Pixels_CVPR_2019_paper.html), [MATLAB code](https://github.com/yanlinqian/Grayness-Index), [unofficial Python port](https://pypi.org/project/grayness-index-python/)
- Finlayson & Trezzi 2004 (CIC)
- van de Weijer et al. 2007 (TIP)
- Barron & Tsai 2017 (CVPR)

**Recommendation:**
1. Use mean-shift per L bin as the default.
2. A/B test grey-pixel weighting in the harness.
3. Never use the median or the mean of the whole image or of a zone.

---

## Q2. Existing tools that map a reference to sliders

| Tool | Mechanism | Accuracy and relevance |
|---|---|---|
| **Lightroom Classic "Match Total Exposures"** | Reads EXIF only (ISO, shutter, aperture) and sets Exposure so the computed EV matches. It does not look at pixels. | Irrelevant to style. Its "the light changed" failure is the same trap our brightness feature faces. ([Adobe help](https://helpx.adobe.com/lightroom/help/develop-module-options.html), [community](https://community.adobe.com/t5/lightroom-classic-discussions/am-i-misunderstanding-match-total-exposure/m-p/14338810)) |
| **Photoshop Match Color** | Transfers image statistics, with Luminance, Color Intensity and Fade controls plus a **Neutralize** checkbox. It changes pixels, not sliders, and the algorithm is undocumented. | Tutorials consistently say it "goes extreme" and needs Fade. Neutralize is Adobe's own admission that raw statistics matching copies casts. ([Peachpit](https://www.peachpit.com/articles/article.aspx?p=706213)) |
| **Capture One "Match Look"** (16.5, Oct 2024) | AI sets *existing* Capture One tools from one or more references, weighting multiple references by similarity. It is closed source. | Closest commercial analogue to our goal. Reviewers say it "captures the feel" but comes out less saturated and with less contrast than the true preset, so it is not exact. Adobe has an open feature request for an equivalent, so Lightroom has none. ([C1 support](https://support.captureone.com/hc/en-us/articles/22188770298269-Match-Look-Tool), [Adobe idea](https://community.adobe.com/t5/lightroom-classic-ideas/match-look-feature/idi-p/14943471)) |
| **Imagen AI** | A personal profile trained on 2,000+ of the user's own edits (about 24 h of training), or a "Lite" profile from an .xmp. Writes sliders into the Lightroom Classic catalog. | Not reference-image based. It learns from the user's edit history. ([Imagen support](https://support.imagen-ai.com/hc/en-us/articles/18209970972061)) |
| **Neurapix SmartPreset** | Learns from about 20+ edited images. Lightroom Classic plugin. | Same as Imagen: learns from edits, not from one reference. ([Shotkit](https://shotkit.com/news/neurapix-offers-remarkably-rapid-ai-powered-image-editing/)) |
| **filmRecipeWizard** (open source) | Generates XMP presets and LUTs from a reference using an OpenAI vision model | This is the "LLM guesses numbers" approach the spec measured at about 60%. I could not reach the repo (404 from the mirror). |
| **LightDetective** and similar "recover preset from JPEG" tools | Read embedded `crs:` XMP develop settings | **Cheap win (see below).** ([PetaPixel](https://petapixel.com/2025/03/27/a-photographer-built-a-free-tool-to-recover-lightroom-presets-from-exported-jpegs)) |
| chromapair, preset-from-pair | Learn a LUT or transform from *aligned* before/after pairs | Not applicable: our two images have different content. |

**Answer.** No open tool measures a single reference and fits Lightroom sliders in a closed loop. Capture One Match Look shows the product is feasible and that an inexact but "on-feel" result is acceptable to users.

**Plan-changing idea, the zero-render fast path.** Many Lightroom or ACR exports keep `crs:` XMP (the develop settings) when exported with "All metadata". Screenshots and social-media images strip it.
- If `crs:` is present: read HSL, ColorGrade*, ToneCurvePV2012*, SplitToning*, Vibrance and Saturation directly. Treat them as the closed-form init, or as the answer.
- Exposure, WB and Highlights/Shadows are content-specific, so they still go through the loop.

The check costs one regex over the file bytes, or `PIL.Image.getxmp()`.

**Confidence:** high for Lightroom, Photoshop, Imagen and Neurapix. Medium for Capture One internals, which are closed.

**Recommendation:** add "read embedded crs XMP if present" as Step 0 of `match_style`. Do not copy any of the tools above.

---

## Q3. Approximating Lightroom offline: surrogate vs measured Jacobian

**Options:**

| Option | Buys | Costs and what breaks |
|---|---|---|
| **A. Learned differentiable proxy** (Neural Photo-Finishing, Tseng et al. SIGGRAPH Asia 2022: per-block neural proxies of Adobe Camera Raw) | Gradients for free | No public code was found. Training needs thousands of real Lightroom renders across many slider combinations. The proxy drifts when the Process Version or profile changes. In the GCRL paper, proxy-based tuning scored **21.7 dB PSNR vs 28.5 for CMA-ES** on a 9-parameter pipeline, so proxies are inaccurate even when trained. **Rejected.** |
| **B. White-box analytic filters** (Hu et al. 2018, "Exposure": differentiable exposure, gamma, WB, saturation, curves, contrast) | No training needed | It is a different pipeline from Lightroom PV2012+. In particular, Highlights/Shadows in Lightroom are *local adaptive* tone mapping, so the model mismatch is large. Useful only inside the **test harness** as a stand-in renderer. **Rejected for production.** |
| **C. Learned slider regressors** (FiveK or PPR10K datasets) | Predict sliders from an image | They predict an expert's enhancement, not a reference style. FiveK does include the experts' Lightroom catalog (`fivek.lrcat`, with real slider values), which is valuable as **test data**, not as a model. |
| **D. Measured Jacobian from real renders, done in-session** (the spec's plan) | Exact for this photo, this profile and this Process Version | About 12–13 renders before the first useful step. |
| **E. Offline calibrated gain table plus in-session refinement** (recommended) | Run once per Process Version on a synthetic chart (grey ramp plus hue wheel at several L and C) in real Lightroom. Store Δfingerprint per slider unit as JSON. This gives the "closed-form" init its missing gains: the spec's FR-07 Step 1 needs ΔC per HSL unit and Δab per Color Grading unit, and no formula provides them. It also gives the band hue centres. | Gains for local-adaptive sliders (Highlights, Shadows, Whites, Blacks) depend on content, so those still need in-session measurement. |

**Recommendation:** use E plus D.
- Take **E** for the init and for the low-coupling parameters (HSL, Color Grading hue/sat, curve black point). These are close to per-pixel and nearly content-independent.
- Spend the real-render budget only on the coupled ≤12 parameters, through the optimizer in Q4.
- Do not build any learned surrogate.

**Confidence:** high that A and B are not worth it. Medium on how much E saves; measure that in the spike.

**Sources:**
- [Neural Photo-Finishing](https://light.princeton.edu/publication/neural-photo-finishing/)
- [GCRL photo-finishing tuning, arXiv 2503.07300](https://arxiv.org/html/2503.07300v1)
- Hu et al. 2018, "Exposure" (ACM TOG)
- [FiveK, including the Lightroom catalog](https://data.csail.mit.edu/graphics/fivek), [catalog note](https://www.github.com/yuanming-hu/exposure/wiki/Preparing-data-for-the-MIT-Adobe-FiveK-Dataset-with-Lightroom)

---

## Q4. Optimizer for about 12 bounded parameters with about 20 noisy, expensive evaluations

| Optimizer | Fit at a budget of about 20 | Verdict |
|---|---|---|
| `scipy.optimize.least_squares` with `jac='2-point'` | **Trap:** it re-estimates the full finite-difference Jacobian *every iteration* (n+1 = 13 evaluations), so 20 evaluations allow only one Gauss-Newton step | **Rejected** unless you pass your own Jacobian callable. |
| Hand-rolled Levenberg-Marquardt with **Broyden rank-1 updates** | 12 probes, then 1 evaluation per iteration. The Jacobian improves for free on every step and can be seeded from the Q3-E gain table (0 probes). | Viable. About 60 lines of custom numerics to test. Use it only if DFO-LS turns out too slow in the harness. |
| **DFO-LS 1.6.5** (NAG / Oxford, Cartis & Roberts): derivative-free *least-squares*, Gauss-Newton on interpolated linear residual models inside a trust region | n+1 initial evaluations (the spec's "12 probes"), then about 1 evaluation per iteration. It supports bounds, has an `objfun_has_noise` mode, and since v1.6 accepts `x0` as an `EvaluationDatabase`, so probe and init renders are reused. `growing.ndirs_initial` lets it start with fewer than n+1 points. Ridge penalty is supported as extra residuals (the docs recommend √λ·x). | **Recommended.** It is literally "Gauss-Newton with an interpolated Jacobian, made robust", so the spec's FR-07 intent comes without writing an optimizer. |
| Py-BOBYQA 1.5.0 | Same family, but it treats the objective as a scalar and loses the least-squares structure, so it builds quadratic models from a scalar and converges more slowly per evaluation | Second choice. Use it only if the objective stops being a sum of squares. |
| CMA-ES (`cma` 4.6.0) | Default population for n=12 is 4+⌊3 ln 12⌋ = 11, so 20 evaluations is under 2 generations. GCRL used **200 queries** for 9 parameters. | **Rejected.** |
| Bayesian optimisation | A Gaussian process in 12-D with 20 points has fewer points than are needed to learn a 12-D surface. Overhead also grows. | **Rejected.** |
| Nelder-Mead | 13 evaluations just to build the simplex, then slow | Rejected. |

**Supporting rules:**
- **Complexity penalty:**
  - Tikhonov residuals √λ·(x_i − x_init,i)/range_i handle "far from 0".
  - "Number of sliders touched" is L0 and cannot be optimized. Handle it by *active-set selection* before the loop: free only the parameters whose gain against the current residual is largest, at most 8 if the budget is tight.
  - Shrink bounds to about ±70% of each slider's range, which meets the success criterion that no slider hits a bound.
- **Probe step size:** about 10–15% of each slider's range, so Δfingerprint is well above render noise. The spike must measure render repeatability (same settings rendered twice) to set this and DFO-LS's noise level.
- **Smoothness:** hard top-X% selections make the fingerprint jump as pixels cross the cutoff, which poisons finite differences. Use soft (Gaussian-weighted) memberships everywhere, for L bins, HSL bands and the neutral cluster.

**Confidence:** high on rejecting CMA-ES and BO and on the scipy trap. Medium-high on DFO-LS; it is unproven on this problem, so verify in the harness.

**Sources:**
- [DFO-LS user guide](https://numericalalgorithmsgroup.github.io/dfols/build/html/userguide.html), [advanced options](https://numericalalgorithmsgroup.github.io/dfols/build/html/advanced.html)
- [Py-BOBYQA](https://numericalalgorithmsgroup.github.io/pybobyqa/build/html/index.html)
- [GCRL paper (CMA-ES at 200 queries)](https://arxiv.org/html/2503.07300v1)

**Recommendation:** use DFO-LS on the residual vector: weighted fingerprint differences plus penalty residuals. Set `maxfun` from the time budget and seed it with an `EvaluationDatabase` containing the init and probe renders. Fall back to LM with Broyden updates only if the harness shows DFO-LS needs more than 25 evaluations.

---

## Q5. Computing the fingerprint robustly, plus a test harness without Lightroom

### Pipeline
Downscale to a 512px long edge, convert sRGB to CIELAB (D65), and drop clipped pixels (any channel ≤1 or ≥254) from the colour features.

### (a)+(b) Tint as a function of L, replacing 3 zones
Lightroom applies Color Grading and split tone by the pixel's *actual* luminance. So model the neutral-axis path a(L), b(L) instead of three normalized zones:

- **Bins:** 6 soft bins (Gaussian, σ=8) centred at L* = 15, 30, 45, 60, 75, 90, on **un-normalized** L.
- **Per bin:**
  1. Seed with the mean a*b* of the lowest-chroma **15%** of the bin's pixels.
  2. Run Gaussian-kernel mean-shift with bandwidth **4 Δab** for up to 10 iterations.
  3. The tint is the converged centre.
  4. Reliability is the weight inside 2 bandwidths divided by the bin's weight. Drop the bin if reliability is below **3%** or the bin holds fewer than **300 pixels** in either image.
- **Comparison:** compare only bins that are valid in both images. Report "shadows / mids / highlights" by grouping bins (15+30 / 45+60 / 75+90) for the human report and for initializing Color Grading.
- Median-L normalization applies only to tone features (c), not to tint. Normalizing L for tint would compare the wrong luminances once `brightness="keep"`.

### (c) Tone features (grading-intrinsic first)

| Feature | Definition | Weight | Notes |
|---|---|---|---|
| Fade / black floor | P0.5 of L | high | Strongly style-intrinsic |
| Highlight ceiling | P99.5 of L | high | A matte or rolled-off look keeps this well under 100 |
| Mid-contrast slope | (P75 − P25) after shifting the median to 50 | **low** | Honestly content-dependent, since scene dynamic range drives it. Consider a `contrast="keep"` toggle mirroring `brightness`. |

### (d) Median L
Measured separately. Used only when `brightness="match"`, as the spec says.

### (e) The 8 HSL bands
- **Which pixels:** only those with C* > **10**.
- **Band membership:** soft triangular, by HSV hue of sRGB. Lightroom's band centres are undocumented; nominal values are R 0, O 30, Y 60, G 120, Aqua 180, B 225, Purple 270, M 315. Calibrate the real centres in Q3-E.
- **Per band:** pixel share, mean C*, circular-mean h, and mean L*. Lightroom HSL also has Luminance sliders, which the spec's FR-05e omits; include band L at low weight.
- **Exclusion:** drop the band if its share is below **3% of chromatic pixels** or it has fewer than **1,500 pixels** in either image.

### (f) Global chroma
Mean C* and P90 C*.

### Units and weights
Put every residual in ΔE-like units:
- tint: Δa and Δb
- hue: ΔH = 2·√(C₁C₂)·sin(Δh/2)
- chroma: ΔC
- L features: ΔL

Starting weights, to tune on the 5 tuning pairs only:

| Component | Weight |
|---|---|
| tint, mid and high bins | 2.0 |
| tint, shadow bins | 1.5 |
| fade and ceiling | 1.0 |
| mid slope | 0.3 |
| HSL chroma | 0.5 |
| HSL hue | 0.5 |
| HSL L | 0.25 |
| global chroma | 1.0 |
| penalty λ (per normalized slider) | 0.05 |

**Confidence:** medium. These numbers are reasoned defaults, not fitted. The harness is what makes them trustworthy.

### Synthetic harness (no Lightroom)

**Toy renderer `toy_render(img_linear, params)`**, with a deliberately non-trivial set of operations:
- exposure gain
- von Kries WB (temp/tint in linear RGB)
- filmic S-curve contrast
- *local* Highlights/Shadows using a blurred-luminance mask, to mimic Process Version locality
- black-point lift (fade) and white roll-off
- vibrance and saturation
- 3-way colour grading (tint added, weighted by luminance masks)
- 8-band HSL with soft hue weights
- 8-bit quantization and an optional JPEG q=85 round-trip (screenshot realism)

The optimizer must treat it as a **black box**, exactly as it will treat Lightroom.

**Test images:** about 10 varied photos (foliage-heavy, sky-heavy, snow, night, portrait), each with a synthetic grey patch pasted in, or a ColorChecker rendered via `colour` data. The pasted grey provides ground truth for "neutral b*".

**Tests and pass criteria:**

| # | Test | Pass |
|---|---|---|
| T1 | **Tint estimator:** apply a known cast or grade (b* +3…+20) to each image and compare the estimated per-bin tint with the grey-patch truth | Mean error ≤ 1.0 Δab. Lowest-X% should fail this, which is a regression guard. |
| T2 | **Content invariance:** d(img A + grade G, img B + grade G) compared with d(img A + G1, img A + G2) across all pairs | Same-style/different-content distance is less than 0.5 × different-style/same-content distance |
| T3 | **Closed-loop recovery:** reference = img A + G; target = img B starting at default; run the full `match_style` against `toy_render` with `maxfun=22` | Fingerprint distance drops ≥ 60%; grey-patch b* within ±3 of the reference; no slider at a bound; ≤ 25 non-default sliders. These mirror the spec's success criteria. |
| T4 | **Spec pairs, synthetically:** "warm sun + ivory edit / mildly warm user" and "snow / dark forest, `brightness=keep`" | b* ≤ ±3, and median L changes ≤ 5 |
| T5 | **Noise:** add ±0.5 L Gaussian render noise | T3 still passes. This sets DFO-LS noise and the probe step. |
| T6 | *(Optional, real data, still no Lightroom)* FiveK expert tiffs: nearest-neighbour expert identification from the fingerprint across different photos | Clearly above chance (20%). Validates "fingerprint = style" on human grades. |

**Caveat:** passing on the toy renderer validates the fingerprint and the optimizer logic, not Lightroom fidelity. The 5 real scoring pairs remain the final judge.

---

## Q6. Python libraries (checked on PyPI, 2026-11-24)

| Package | Latest | Python | Windows | Notes |
|---|---|---|---|---|
| numpy | 2.5.5 | **≥3.12** | wheels | On the user's **Python 3.11.9**, pip resolves to **2.4.6**, which is fine. |
| scipy | 1.18.1 | **≥3.12** | wheels | Resolves to **1.17.1** on 3.11. Provides `ndimage` filters for grey-pixel and blur work. |
| Pillow | 13.0.0 | ≥3.11 | wheels | Covers load, resize, JPEG and `getxmp()`. |
| DFO-LS | 1.6.5 (2026-03) | any | pure-python wheel | Pulls **pandas** as a hard dependency (heavy, but wheels are fine). |
| Py-BOBYQA | 1.5.0 (2024-09) | ≥3.8 | pure-python | Also pulls pandas. Not needed if DFO-LS is used. |
| cma | 4.6.0 | n/a | pure-python | Not needed. |
| scikit-image | 0.26.0 | ≥3.11 | cp311 win wheels | Optional; only `color.rgb2lab` would be used. |
| colour-science | 0.4.7 | 3.11–3.14 | pure-python | Needs numpy ≥2. Optional (ColorChecker data for the harness); not needed at runtime. |
| opencv-python-headless | **5.1.0.95** (OpenCV **5** since 2026-07) | n/a | wheels | **Major-version change.** It is not needed at all. If someone adds it, pin `<5` (4.14.0.94) until verified. |

**Recommendation (ponytail):** the runtime dependencies are `numpy`, `scipy`, `Pillow` and `DFO-LS`.
- sRGB to Lab is about 10 lines of numpy (the sRGB EOTF, the D65 matrix and the Lab formula). That avoids both skimage and colour-science at runtime.
- `colour-science` is used only in tests, if wanted.
- No known Windows install issues for any of these on CPython 3.11 or 3.12 x64; all are wheels or pure Python.
- Consider Python 3.12 so the latest numpy and scipy are available. Not required.

**Confidence:** high (queried the PyPI JSON directly).

---

## Risks (ranked)

1. **Tint estimator content bias** (section 0). Triggered by any reference with few neutral surfaces or a dominant hue. Mitigation: mean-shift or grey-pixel weighting, a reliability gate, and T1/T2.
2. **Render budget eaten by probes.** Triggered when a render takes more than 1.8 s, which leaves about 20 evaluations, of which 13 are init. Mitigation: the Q3-E gain table for the init, free at most 8 parameters, and `growing.ndirs_initial`.
3. **Non-smooth fingerprint breaks finite differences.** Triggered by hard thresholds or band cut-offs. Mitigation: soft memberships everywhere.
4. **Mid-contrast copies scene content.** Triggered by a low-dynamic-range reference matched to a high-dynamic-range target. Mitigation: low weight or a `contrast="keep"` flag.
5. **Toy-renderer overfitting.** Triggered by tuning weights on the harness instead of on real pairs. Mitigation: the harness tests logic only; weights are tuned on the 5 real tuning pairs.

## Open questions for the planner

- **Render repeatability and noise** (same settings rendered twice gives what Δfingerprint?). This sets the probe step and DFO-LS noise. Add it to the FR-00 spike.
- **Does one offline calibration (Q3-E) transfer across photos and profiles?** Settle it with two different photos through the same calibration chart and compare gains, inside the spike.
- **Lightroom HSL band centres and widths:** settled by the calibration chart.
- **How often do user references carry `crs:` XMP?** Check by sampling the user's typical sources. If it is rare, keep Step 0 as a one-line check anyway.
- **Mean-shift vs grey-pixel on real screenshots** (JPEG, flat areas): settled by T1 on real pairs with a pasted grey card.
