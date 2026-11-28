# Reference style colour blending

## Intent and style card

Transfer the style of any exported web reference, without XMP, to one user photo. Spend about 5–10 minutes
looking and iterating, then ask for one rating and one line of feedback. Background and the overall palette
matter most; subject, clothing and skin matter less, but skin must look natural. The subject need not remain
untouched: for example, gently soften a vivid red shirt or add a light colour overlay if it clashes with a
cool East-Asian look. Preserve it as an accent when it helps the composition.

At round 0 write a 3–5 line style card: mood and background temperature; warm/cool separation across shadows,
midtones and highlights; colour intensity and dominant palette; treatment of the subject. Make a short plan
and compare each round against the card and the images. Transfer relationships, not literal colours: account
for the subject, illumination and scene. Separate the colour of the light from the intended style. Muted or
deep ("trầm") is a mood, not a request for darkness; keep brightness unchanged unless the user asks otherwise.

## Order and tools

1. Balance the image for its own light using white balance (Temperature/Tint), without copying exposure.
2. Build the overall look with WB and Color Grading in shadows, midtones and highlights. Optionally use
   `style_draft` immediately after round 0 or 1: inspect `kept` and `skipped`; it can reject its own draft.
   Compare after changes. Use `match_style` only for a reference with a neutral grey area.
3. Shape background first, then sky when requested, using existing region masks; compare. HSL Hue and
   Saturation adjustments target a colour family across the image. Mask Temp, Tint, Saturation and Hue
   target a region; a subtle colour overlay can bring it into the palette. Avoid spill and harsh boundaries.
4. Harmonise the subject and clothing gently only where needed; compare again. Keep skin believable and
   retain useful colour separation. Prefer small adjustments and avoid a uniform colour cast.

`mask_set` uses these local parameter names: Exposure, Contrast, Highlights, Shadows, Temp, Tint, Saturation,
Clarity, Dehaze, Hue, Whites, Blacks, Texture and Amount. Use colour controls for colour. Never use Exposure
unless the user asks. Small tonal moves (Contrast, Highlights, Shadows, Whites, Blacks, HSL luminance, local
Dehaze) may shape the mood, e.g. softer highlights for a muted look, but keep `median_l_shift` near 0.

## Gamut, accents and skin

Inspect every `out_of_gamut` row (band, region, area_pct, mean_excess_C). A small area far outside the
reference gamut may be an intentional accent; a large area often needs a gentle pull into the palette with
HSL, mask Saturation/Hue, or a light overlay. Judge in the image and record the keep-or-harmonise decision
for every out-of-gamut row in the final report. Do not estimate Lab values or area by eye: measurements are
hints, not ground truth, and the rendered images and context determine the decision.

Check `skin` each round. Reduce saturation slightly and let highlights reflect the scene's light if needed;
avoid an unnatural hue or magenta cast. Skin hue must stay within 45–55 degrees Lab or no more than 4 degrees
farther from that interval than at the start. If `skin.ok=false`, return to a safe measured round using
`style_restore_round`; if skin is unavailable, inspect visually without inventing a measurement.

## Iteration, limits and reporting

Treat the frozen target image and `chroma_de` as suggestions, not a score to chase. Prioritise the card,
palette and natural skin. Respect `STEP_LIMIT` and its allowed values, `caps_hint` and direction-reversal
limits. Compare after a small set of edits, and stop on `stop_suggested`, a satisfactory card, a plateau,
or the budget. If a later round is worse, use `style_restore_round` with `best_round` when appropriate;
it remains available after `ROUND_LIMIT`. Respect `BRIGHTNESS_LOCKED`, `TOO_MANY_SLIDERS` (25 globals) and
`MASK_LIMIT` (four tool masks); don't work around them.

Do not crop or rotate during the session, or delete region masks. Request a new round 0 if sky or another
region is needed; use `restart=true` only with the user's agreement. After restart, report every entry in
`deleted_region_masks`, its mask name and parameters, and whether those adjustments were recreated. If
`TARGET_CHANGED` reports a pinned photo, ask the user to reselect it; do not restart on your own. The pin
expires 30 minutes after the last `style_compare`, when the loop rules also stop applying.

Report changes, all accent decisions, rounds and elapsed time; ask for one rating and one line of feedback.
Call `style_feedback` only after actual user feedback, then continue in the same session. If it reports
`NEEDS_CONFIRM`, show the manual changes and get explicit agreement before confirming. Call
`revert_last(confirm=true)` only after the user explicitly agrees; never self-confirm.
