# Research (Alternative): ref-style AI loop — what else could drive it, and what to change in the Primary

**Date:** 2026-11-27. **Role:** Alternative researcher for `plans/ref-style-ai-loop/spec.md`.

## Approach: "Numbers draft, VLM judges" — deterministic first draft from calibrated gains + zone statistics, VLM loop for regions/subject, target image demoted to a picture
Verdict: **viable with caveats, recommended as a modification of the Primary, not a replacement.** The VLM
loop is the right place for subject harmony and accent decisions. It is the wrong tool for estimating global
WB/grade numbers, and ΔE to a classic-transfer target is the wrong convergence signal.

The codebase changes the premise of spec P2. The project already holds a **measured linear model of the colour
sliders**: `calibration/gains-pv6.json` gives Δa*b* per slider unit in 6 lightness bins for 10 colour sliders
(IncrementalTemperature/Tint, SplitToning*, ColorGrade*). It also holds a DFO-LS optimizer (`match.py:108`,
`dfols.solve` at `:597`) with a measured render cost (`t_eval_p95: 1.61` s at 512 px). So a "first draft" needs
no learned model and no extra render loop: one bounded least-squares solve on the existing gains, then one
render to verify.

---

### How this codebase does it today
- `server/src/lr_style_mcp/server.py:261` `compare`: one side-by-side JPEG (`imaging.py:140`, ≤1024 px, ≤200 KB;
  quality steps down to **30** before it shrinks) plus JSON of both full fingerprints, hints, `tint_delta` and
  `median_l_delta`. Measured on `E:\lr-test\anh\02_jpeg.jpg`: **~10.3 k chars ≈ 2.6 k tokens** before any FR-01..04
  additions. That alone is most of the spec's 4 k-token round budget.
- `fingerprint.py`: 6 L-bins of neutral tint, 8 hue bands (`BandFingerprint`), chroma mean/P90, skin share/hue.
  FR-01 is an extension of this, not a new module.
- `match.py`: DFO-LS on fingerprint residuals, anchor penalties toward the start, slider barriers, and a stop
  after three non-improving evaluations with a noise floor of 0.5 (`noise_floor`). That is the stopping pattern
  the literature also converged on (below).
- `calibration/README.md`: HSL band centres were **not** calibrated. Gains exist for WB and grading only.
- `plans/lightroom-style-match/research-algorithm.md:40-44,102-104` already rejected Reinhard, Pitié/MKL and
  histogram matching as *targets*, plus learned proxies and slider regressors. That rejection was for an
  optimizer objective. FR-04 brings Reinhard/MKL back as a **guide**, so its risks (section 3) still apply.
- `eval/results.md`: Codex (gpt-6-luna, codex-cli 0.171.0) read the compare image correctly and respected
  `revert_last` confirmation. Spike D4 confirmed Codex receives images directly.

---

### Option analysis

#### 1. Prior art: VLM/LLM loops that drive real editor parameters

| System | Loop | What worked / failed | Relevance |
|---|---|---|---|
| **PhotoArtAgent** (arXiv 2505.23130; CVPR 2026 F) | VLM analyses content and a histogram, emits Lightroom Basic + HSL JSON, renders, reflects, repeats until "satisfactory" | Only **23.8 %** of >1000 runs were satisfactory first time. Shown failures: overshoot then correct (Exposure, Temp 7000→5500→5700, Blacks +30→+20→−20), and persistent casts flagged over several rounds. There is **no step limit and no iteration cap**; the authors list a cap as future work. The ablation without reflection showed no advantage over non-LLM baselines. | Same setup as ours (VLM + Lightroom). Shows oscillation is the default without damping. |
| **RetouchLLM** (arXiv 2510.08054) | Training-free and **reference-guided**. Each round, a critic VLM writes N=3 edit descriptions, a generator turns them into code, and the candidates plus the current image go into a pool. A metric (CLIP-prompt KL to the reference) picks the best. | Budget **T=10**; early stop when **the same image is picked 3× in a row** or the critic says stop. Keeping the current image in the pool makes the score non-increasing. Ablations (PSNR/ΔE): critic+generator 22.19/10.07 vs statistics-only generator 19.74/13.78. N=1→3 candidates: 21.27→22.19. Gains are small beyond ~10 iterations. Staged order: global brightness → local → colour. | **Closest prior art.** Lessons: best-so-far selection by a metric, not "keep the last state"; a few candidates per round; ~10 rounds is the knee. |
| **JarvisArt** (arXiv 2506.17612, NeurIPS 2025) | Fine-tuned MLLM (SFT on 50 K samples + GRPO-R on A100s) plans 200+ Lightroom tools, including object/portrait masks, **single shot** | Authors name the lack of intermediate visual feedback as a limitation. Against GPT-4o: global L1 12.44 vs 22.84, so GPT-4o kept content fidelity worse when editing freely. | Not reproducible here (training). Confirms that an off-the-shelf VLM's own slider guesses are imprecise. |
| **MonetGPT** (arXiv 2505.06176, SIGGRAPH 2025) | MLLM trained on "puzzles" to learn what each operation does, then proposes procedural edits (GIMP) | Global operations only, no regional edits. | Points to the same gap: untrained VLMs don't know slider→colour effects. Our gains table supplies that knowledge numerically. |
| **RetouchIQ** (arXiv 2602.17558, CVPR 2026) | MLLM agent + RL-tuned reward model → Lightroom edits | Instruction-based, not reference-based. Argues that rewards against one fixed reference edit are limiting. | Same warning as section 3: don't make one synthetic target the reward. |

**Takeaways for FR-05/FR-07.**
- Hard round cap of ~10 with plateau stopping.
- Best-so-far snapshot plus "revert to best" inside the session. This is separate from the user-facing `revert_last`.
- Damping: when a slider's change reverses sign, the next change on it is at most half the previous one.
- Staged order: WB/grade → HSL → masks → subject.
- The judge may be the VLM, but **pick candidates by a measured score**, not by VLM narration.

#### 2. Parameter estimation alternatives for the first draft (spec P2)

| Option | Buys | Costs | Breaks / limits |
|---|---|---|---|
| **A. Do nothing** (VLM starts from the user's state) | Zero code | PhotoArtAgent shows multi-round overshoot. It burns 3–5 of ~10 rounds on global WB/grade a solver could set. | Fits the 10-min budget only if VLM turns are fast. |
| **B. Closed-form draft from calibrated gains** (recommended) | **0 renders, <10 ms**, reuses `gains-pv6.json` and `scipy.optimize.lsq_linear` (scipy is already a dependency). Solve `G·Δs ≈ Δzone` with bounds, where Δzone = (ref − cur) zone a*b* *relationships*: centroid offset per L-zone, damped by a strength of ~0.6. Then 1 render to verify. | ~40–60 lines. Needs a mapping from FR-01 zones to the 6 gain bins. | Gains come from neutral chart patches, so chromatic pixels respond somewhat differently (linear approximation). No HSL/Saturation gains. Large moves are non-linear, so cap the draft and let the loop refine. |
| **C. DFO-LS to zone statistics** (match.py machinery, new residual = FR-01 relative stats) | Exact through the real LR render; the stop/noise logic already exists | 1.6 s per eval; 15–25 evals ≈ 25–40 s; the residual must be redesigned to avoid copying content | This is what `match_style` already does for neutral bins. Most code exists. |
| **D. DFO-LS to the target image** (spec P2 as written) | Uses the FR-04 target | Same render cost as C | **Optimizes toward the transfer's artifacts** (section 3). The ΔE floor is unknown because the target may be unreachable by sliders. Goodhart risk: ΔE falls while the look drifts. |
| **E. Learned regressor: Deep Preset** (Ho & Zhou, WACV 2021; repo `minhmanho/deep_preset`) | Predicts Lightroom preset JSON (69 settings) from a reference + input | PyTorch ≥1.1 (the CPU wheel alone is far over the 50 MB NFR), **non-commercial licence** for code and weights, GPU-oriented scripts, trained on its own LR version's presets | Global only. Output keys come from an older LR/ACR schema and would need mapping to PV 15.4 keys. **Rejected.** |
| **F. PREEN** (arXiv 2610.36896, Samsung, 2026) | CLIP-conditioned regressor → 29 smartphone-editor sliders; beats Deep Preset (PSNR 24.63 vs 23.29 per a secondary summary) | CLIP + LoRA weights, its own editor's parameters, not Lightroom | **Rejected** (wrong parameter space). |
| **G. Neural Photo-Finishing / learned ACR proxies** | Differentiable | Already rejected in `research-algorithm.md:102` (no code; proxy PSNR 21.7 vs CMA-ES 28.5) | — |

**Answer to Q2.** A learned regressor is not feasible offline on CPU under the dependency and licence limits. B
is a better first draft than D. It costs no renders, uses the project's own measured physics, and copies
*relationships* (zone offsets) rather than a synthesized picture. Polish with C only if B plus the VLM still
needs >8 rounds (the spec's P2 trigger). Make B **P1**: it is small, and it removes the most oscillation-prone
part of the VLM's job.

#### 3. Risks of the classic colour-transfer target image (FR-04)

| Risk | Trigger | Mitigation (cheap) |
|---|---|---|
| **Content leakage**: the reference's dominant object colour (yellow wall, green foliage) becomes a global cast | Reinhard or MKL on whole-image or whole-zone statistics when one hue band covers >30–40 % of the reference | Weight the statistics with a **per-band area cap** (no 8-band hue band >~30 % of the weight). Transfer the **low-chroma centroid** (the "subjective neutral centre", Gurney/idea B) plus a chroma *ratio*, not the full mean. This copies relationships, consistent with FR-05. |
| **Brightness copied** ("trầm ≠ tối" violated) | Transfer includes L* | Transfer **a*b* only, keep the user's L*** (luminance preservation). Compute ΔE as **ΔE00 with ΔL forced to 0**, or as Δab/ΔC/ΔH. Otherwise the retained brightness difference dominates the convergence number. |
| **Skin pushed out of 45–55°** | Subject zone gets background statistics | Exclude skin pixels (the `skin_share` detector already exists) or clamp their hue to the 45–55° window with strength ≤0.3. Use the subject region at strength 0.3–0.5 and the background at 0.6–0.8. |
| **Seams, banding, hue flips** | Hard L-zone or mask boundaries, per-channel histogram matching | Soft zone weights (overlapping, as the fingerprint bins already do) and a linear map (MKL 2×2 on a*b*) per zone. Never use 1-D histogram matching (already rejected). Clip to the sRGB gamut and report the clipped share. |
| **Over-strong look** | Strength 1.0 | Strength ~0.6 by default. Photoshop Match Color needs "Fade", and its "Neutralize" checkbox is Adobe's own fix for copied casts (`research-algorithm.md:74`). |
| **Unreachable target** (sliders can't do local or nonlinear mappings) → ΔE plateaus high, and the VLM keeps pushing | Always to some degree | Use ΔE-to-target as a **plateau detector** (relative improvement < noise over 2 rounds), never an absolute goal. Show the target as a *picture*, labelled "guide, not answer". |
| **Geometry mismatch** (crop, orientation, LR rendering vs source file) | Target computed from the source file while LR renders a cropped/rotated preview | Build the target from the **first LR render** (`render_preview` at 512 px). That gives the same crop, orientation and profile, so the ΔE is pixel-aligned. Compute ΔE on a blurred ~64–128 px version to ignore noise and texture. |

Recommended convergence signal: the **FR-01 zone-relationship distance** (the same quantity option B solves for)
as primary, with ΔE-to-target as secondary and the VLM's verdict as the gate. Using two independent signals
reduces gaming of either one.

#### 4. What helps a VLM judge colour (evidence)
- **ColorBench** (arXiv 2504.10514, NeurIPS 2025 D&B): VLMs cannot read colour values. RGB/HSV extraction was
  40.6 % for GPT-4o (55.2 % with CoT). Colour *proportion* estimation was ~58 %, "slightly better than random",
  and humans scored 59.6 %. Robustness to recolouring ranged from 46 % (GPT-4o) to 86 % (InternVL-78B).
  Illusion tasks improved in grayscale. ⇒ **Give the numbers; ask the VLM for judgement, not measurement.**
  Never ask it to estimate area shares or Lab values from the picture.
- PhotoArtAgent's qualitative histogram reading led to repeated cast-correction rounds. RetouchLLM fed numeric
  Lab/RGB statistics plus ΔE, and its critic did better than statistics alone. ⇒ Use both: numbers and pictures.
- Practical layout, matching the current code:
  - One composite of **ref | current | target** at equal height, long edge ≤1024. A thin **palette strip**
    under each panel, with segment widths proportional to area (this turns proportion estimation into length
    comparison).
  - Keep **JPEG ≥70 with `subsampling=0` (4:4:4)**. Shrink pixels before dropping quality.
    `compose_side_by_side` currently goes down to q30 with PIL's default 4:2:0, which smears small
    accent colours, exactly the ones FR-03 asks about. This is a one-parameter fix in `imaging.py:157`.
  - A grey/neutral separator between panels, because surrounding colour biases judgement (the illusion results).
  - A chroma-only view (L* flattened) can help with "is the background greener" questions, but ColorBench
    shows grayscale/simplified views help only on illusion-type tasks. Keep it P2 and on demand, not in every
    round.
- **Pre-digest the numbers into signed, slider-unit sentences.** Gains convert Δb* into ΔTemp, for example
  "background b* +6 vs ref ≈ Temp −8". That spares the VLM arithmetic and matches how `hints()` already works.

#### 5. Token/context budget for ~10–20 tool calls
- The current `compare` text is ~2.6 k tokens without FR-01..04. **Do not return raw fingerprints every round.**
  Return a fixed **delta table of ≤~40 numbers (≤~600 tokens)**: per region (bg/subject/sky) × per zone
  (shadow/mid/high), giving a*b* centroid delta, chroma ratio, top 3 out-of-gamut colours with area and region,
  zone distance, ΔE-to-target and the round delta. Return the full fingerprint once, at round 0, or on request
  (`detail=true`).
- **Images:** one composite per round, plus none from `lr_set_settings` or `mask_set`. ~10 rounds × 1 image is
  the main cost. The tokens per image depend on gpt-6-luna's (undocumented) patch scheme. OpenAI's own guidance
  says newer models are patch-based and the old 85+170/tile rule doesn't apply. **Measure it once** with Codex's
  token usage on a 1024×384 composite versus a 768-px one before fixing the size.
- Send the rulebook (FR-05, ≤3 k tokens) **once** as an MCP prompt/resource, not inside every tool description.
  Today `WORKFLOW` is appended to the `compare` and `match_style` descriptions. Keep the per-round prompt to a
  short "style card + last delta + budget left".
- **Time:** render ~1.6 s, compare with ≤4 masks ≤15 s, VLM turn unknown (likely 10–30 s). That gives a
  realistic **8–12 rounds in 10 min**, which matches RetouchLLM's T=10 knee. Cap at 10 rounds plus 1 summary.

---

### Risks (ranked)
1. **VLM oscillation / over-editing on global WB and grade.** Trigger: no step caps or damping (PhotoArtAgent
   pattern). Mitigation: draft B; per-round caps (e.g. Temp ±10, Tint ±8, grade sat ±10, HSL ±15); halve on a
   sign flip; best-so-far revert.
2. **Target image leaks content or brightness, and ΔE becomes the goal.** Trigger: whole-image or L-inclusive
   transfer at strength 1. Mitigation: section 3 (a*b* only, band cap, strength 0.6, ΔL-free ΔE, secondary
   signal only).
3. **Context blow-up past 4 k tokens per round.** Trigger: returning full fingerprints for 2 images × 3 regions.
   Mitigation: the delta table plus round-0 full dump.
4. **Gains extrapolation error in draft B.** Trigger: large moves, strongly chromatic scenes, or a different
   profile/PV than calibrated (`process_version 15.4`). Mitigation: cap draft magnitude, verify with 1 render,
   fall back to C.
5. **Small accents miscoloured by JPEG 4:2:0 at low quality.** Trigger: the 200 KB cap with a 3-panel
   composite. Mitigation: `subsampling=0`, shrink before dropping quality.
6. **VLM misreads proportions or casts from the image.** Trigger: asking it to estimate. Mitigation: palette
   strips with areas, numbers in text (ColorBench).

### Open questions for the planner
- **Does draft B reach the right direction on real refs?** Settle it by running B offline on the 5 eval pairs
  (`eval/pairs.json`) and measuring the zone distance before and after with one LR render each. This takes
  about 1 hour and needs no VLM.
- **Image token cost per composite for gpt-6-luna:** settle it with one Codex session that reads token usage for
  2 composite sizes.
- **Which FR-01 zone↔gain-bin mapping?** Gains use 6 L-bins; FR-01 uses 3 zones. Aggregate the 6 bins
  pairwise, which needs no recalibration.
- **Should the loop render N=2–3 candidate variants per round** (RetouchLLM: +0.9 dB from N=1→3) and let the
  VLM pick, rather than one proposal? Each extra variant costs ~2–3 s (set + render) plus image tokens.
  Decide after the token measurement.
- **HSL band moves** have no calibrated gains. Either the VLM handles them, or the planner adds HSL to the
  calibration chart run (`calibrate.py`, about 3 minutes of machine time).

### Sources
- PhotoArtAgent: https://arxiv.org/abs/2505.23130
- RetouchLLM: https://arxiv.org/abs/2510.08054
- JarvisArt: https://arxiv.org/abs/2506.17612
- MonetGPT: https://arxiv.org/abs/2505.06176 · https://github.com/niladridutt/monetgpt
- RetouchIQ: https://arxiv.org/abs/2602.17558
- Deep Preset: https://arxiv.org/abs/2007.10701 · https://github.com/minhmanho/deep_preset (non-commercial licence)
- PREEN: https://arxiv.org/abs/2610.36896
- Neural Photo-Finishing: https://light.princeton.edu/publication/neural-photo-finishing/
- ColorBench: https://arxiv.org/abs/2504.10514
- Faridul et al., Colour Mapping review, CGF 35 (2016): https://doi.org/10.1111/cgf.12671
- OpenAI images/vision guide (patch vs tile token accounting): https://developers.openai.com/api/docs/guides/images-vision
