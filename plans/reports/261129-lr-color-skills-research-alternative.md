# Research (alternative) — server-driven per-element pipeline, 2026-11-29

Verdict: rejected as a replacement; borrow its rule-based parts (skin guard, cast QC, light-variant preview).

## Key evidence
- `target.build_target` (`target.py:50-157`) falls back to the whole reference distribution (`all_ref`, ~lines 64-76) when the reference lacks a region → numeric pull toward the reference median = the phase 22 "dominant colour on the whole image" failure. On skin only hue is limited (±4°); chroma still moves (pale path); subject gets 0.6 of the reference subject colour.
- `style_draft` (`server.py:1777-1895`) writes global WB, Grading, Curve, HSL toward that target; skin is excluded from the fit but global sliders still land on skin.
- The spec's out-of-scope line "don't change target/style_draft" should be revisited: evidence says they are a cause (user decision).
- region_render supports only subject/sky; MASK_LIMIT 4 (`server.py:135-137`); LOCAL_PARAMS has no grading/HSL; fake plugin's toy_render ignores masks except the −4 EV hack (`fake_plugin.py:470-475`) → per-mask quality testable only on real LR.

## Options
1. Full server planner (segment, match, local-param calibration, apply draft): ~1,000+ lines + new local calibration on LR; fewer Codex rounds (~40K tokens, ~3 min saved) but repeats median-pull at element level; semantic matching is what numbers get wrong.
2. Primary (skills orchestrate tools) + hard QC flags blocking "done": small, unit-testable on synthetic Lab.
3. Hybrid (recommended): Codex owns the correspondence decisions; server owns skin guard, neutral/skin QC, environment-limited draft, light-variant preview.

## Skin: (a) global grade then skin counter-mask vs (b) look only via environment masks
- (b) is the default: one environment mask (whole image minus person: subject subtract via MaskBlendMode 1 + MaskValue 0, eval/results.md) carries Temp/Tint/Hue/Sat; global layer only shared light/contrast/small WB (skin "takes a little"). Global HSL only on bands without skin (Green/Aqua/Blue/Purple/Magenta); Red/Orange/Yellow, Grading Mid/High and Calibration Red are skin-risky → through the mask or a skin check.
- (a) fails: a uniform mask shift can't undo a tone-dependent global grade; removing yellow leaves a* → pink; lowering Sat → pale; needs People detection (failed on p2).
- Weak points of (b): no grading in masks (weaker split toning), subject-edge halo, mask budget. Spike: per-channel Curve inside a mask.

## Two light variants at the approval stop
- Recommended: numpy preview — build_target already supports brightness keep/match; build both from round-0 arrays, add a 4th panel to compose_panels; no LR writes, ~hundreds of ms, testable on fake. Label as "intended look".
- Snapshots after approval only (accurate, but writes + 2 renders); virtual copies rejected.

## Risks
1. Median pull reproduced (any auto matching or all_ref fallback) → no fallback; elements missing from the reference are skipped.
2. Skin guard fails when People detection fails (p2) → mask_range on skin within a subject radial.
3. Mask budget 4 runs out (environment + facial + body + lips + region).
4. Range-mask lightness drift on dark photos (partly solved).
5. AI masks not refreshed with several People parts.

## Borrow into the primary plan
1. Server skin guard after the subject step: capped counter-correction (|Temp/Tint|≤8, chroma ≥ start−20%, L ≤ +4); Codex may override.
2. Server refuses/flags global Grading Mid/High, HSL R/O/Y, Calibration Red when skin is present unless justified.
3. Limit style_draft to non-skin keys; remove the all_ref fallback.
4. Light variants as a numpy 4th panel.
5. One-call environment mask (whole image minus person).
