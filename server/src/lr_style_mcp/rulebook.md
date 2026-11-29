# Reference style colour blending — recipe book

## Intent

Transfer the style of an exported web reference (no XMP) to one user photo. Iterate 5–10 minutes, then ask
for one rating and one line of feedback. Background and overall palette matter most; subject and clothes may
be harmonised (soften a vivid red shirt in a cool look), but skin must stay natural. Keep a small vivid area
as an accent when it helps. Copy relationships (palette, warm/cool split by tone, density), not the
reference's light. "Trầm" is a mood, not darkness; global Exposure stays locked unless the user asks.

## Magnitude: be decisive, then refine

Previous runs failed because edits were too small to see (HSL ±5–12, masks ±2–8). The first edits of every
stage must be clearly visible; the server allows wide steps then (WB ±25, HSL/Calibration/mask ±40, grading
sat ±25, hue ±40) and only narrow steps later. Typical first moves: HSL saturation/luminance 20–40, grading
saturation 10–25, Calibration 15–40, mask Temp/Tint/Saturation 15–40, Dehaze 10–30. Then compare and refine
by halves. If a user says "no visible change", double the last moves.

## Vietnamese feedback → action

| Word | Means | Do |
|---|---|---|
| đậm (colour) | richer, denser colour | HSL Saturation + and Luminance − of that band (e.g. Orange/Yellow +20/−15); Calibration that primary's Saturation +. NOT Exposure/Highlights |
| nhạt, bạc màu | washed out | same as đậm; add Contrast/Blacks − or Dehaze + in that region |
| trầm | muted, deep, calm | lower Vibrance/Saturation of loud bands, shadows toward the palette hue, soft highlights; median brightness unchanged |
| trong, trong trẻo | clean, clear | remove haze/grey: Dehaze +, Blacks −, less shadow tint, fewer muddy colours |
| đục, mờ, xám | hazy, veiled | Dehaze +10…+30, Blacks −10…−20, Contrast +, then pull back saturation that jumps |
| gắt, chói | harsh highlights | Highlights −, Whites −, mask the bright area: Highlights/Whites −20…−40, Dehaze − slightly |
| ánh sáng trắng (không hợp) | neutral light clashing with a warm/cool palette | tint highlights toward the palette: grading Highlights hue+sat, or mask on bright area with Temp/Tint |
| ấm / lạnh | warm / cool | WB first; for style only, grading Highlights warm / Shadows cool (or reverse) |
| nóng | too orange/red | Temp −, Orange/Red Saturation −, grading Midtones away from orange |
| rực | too saturated | HSL Saturation − on that band (−20…−40) or mask Saturation |
| bệt, phẳng | flat | Contrast +, S-curve, Clarity + (not on skin) |
| sáng quá / tối quá (chủ thể) | subject brightness | subject mask Exposure/Shadows/Highlights; never global |

## Problem → recipe

- Background colour pale or off-palette: background mask Saturation + / Temp/Tint toward the palette, plus HSL
  on the dominant bands; check edges for halos.
- Floor/columns/walls lack density: HSL Orange/Yellow Saturation +, Luminance −; background mask Contrast +.
- Light from windows/outside too bright and white: Highlights/Whites −; mask or grading Highlights toward the
  palette hue (warm gold for warm looks).
- Uneven bright streaks on the subject: subject mask Highlights −20…−40, Whites −, Shadows +10…+20, Texture/
  Clarity − slightly; the face must stay bright and clear, not darker overall.
- Clashing clothing colour: HSL Saturation − on that band, small Hue shift toward the palette.
- Hazy/flat photo: Dehaze, Blacks, Contrast/S-curve (see the table).
- Global cast: WB. Cast only in shadows or highlights: Color Grading per tone. Cast in one place: mask Temp/Tint.

## Tools

- WB (Temp/Tint or Incremental*): global balance.
- Color Grading: shadows/midtones/highlights hue+sat, Balance, Blending — the main style tool.
- HSL (`HueAdjustment*`, `SaturationAdjustment*`, `LuminanceAdjustment*`, bands Red…Magenta): per colour.
- Calibration (`RedHue/RedSaturation`, `GreenHue/…`, `BlueHue/BlueSaturation`, `ShadowTint`): shifts whole
  colour families smoothly; Blue Saturation + enriches most colours; Red Hue + moves skin/reds toward orange;
  ShadowTint − green / + magenta in shadows.
  Use it in the first look pass for palette shifts (start ±15–30), e.g. Green Hue − for warmer/olive greens.
- Tone Curve: `ToneCurvePV2012` and `…Red/Green/Blue` are flat lists x,y,x,y… on 0–255, default
  [0,0,255,255]. Matte: lift the black point (0,20). Soft contrast: (0,10, 64,60, 192,200, 255,245).
  Channel curves give tonal split toning (Blue up in shadows = cool shadows).
- Masks: `mask_set` params Exposure, Contrast, Highlights, Shadows, Temp, Tint, Saturation, Clarity, Dehaze, Hue,
  Whites, Blacks, Texture, Amount; `add_light` gradients. Max four tool masks.
- `mask_range(kind, x, y, refine, within)`: Color/Luminance Range mask sampled at a point (a floor, a wall,
  bright patches). Same-colour objects merge; limit with `within` (linear/radial). Look at the returned red
  overlay before using `mask_set` on it.
- Subject parts: `mask_person(parts)` creates Lightroom People part masks (facial_skin, eyebrows, body_skin, hair,
  lips, eye_sclera, iris_pupil, clothes) and returns their ids for `mask_set`. The server presses Ctrl+Alt+U
  (Update AI Settings) so LrC 13.0.1 builds them; if `ai_masks_pending` stays > 0, ask the user to press Ctrl+Alt+U
  in Lightroom once, then compare. Skin, face, lips, hair or clothes requests (a cast on skin, "da hồng",
  "môi", "áo bớt rực") must use these part masks, never the whole `subject` mask, which also recolours
  clothes and hair; `mask_range` with a radial `within` is only the fallback
  (also when `mask_person` returns `PEOPLE_UNAVAILABLE`: Lightroom found no person in that photo).

## See the images

Every `style_compare` returns a composite (reference | current | target). Look at it on every round before
choosing the next edit and again after it; numbers only describe what you see. If you run tools from code,
display the image content (image(...)); printing only the JSON text means editing blind.

## Order

1. Read both images; write a style card at round 0 (3–5 lines: mood, background temperature, warm/cool split
   by tone, density, dominant palette, subject treatment) and a plan with intended magnitudes.
2. Base: WB for the photo's own light. 3. Look: Color Grading + HSL + Calibration + curve, decisive first
   pass; `style_draft` may give a starting point right after round 0. 4. Regions: background (sky only if
   requested) masks. 5. Subject harmony and light. Compare after each group.

## Gamut, accents and skin

Inspect every `out_of_gamut` row. Small area far outside the reference gamut may stay as an accent; large
areas are pulled into the palette. Record the keep-or-harmonise accent decision for every row in the final
report. Do not estimate Lab values or areas by eye; measurements are hints, the rendered image decides.
Check `skin` each round: hue within 45–55 degrees Lab, or no more than 4 degrees farther from that interval
than at the start. If `skin.ok=false`, reduce the change or `style_restore_round`.

## Iteration, limits and reporting

The frozen target and `chroma_de` are hints, not a score; user feedback overrides them. Respect `STEP_LIMIT`
(use `allowed`), `caps_hint`, `BRIGHTNESS_LOCKED`, `TOO_MANY_SLIDERS` (25) and `MASK_LIMIT` (4). Judge the
composite image. Never call `style_restore_round` solely because `chroma_de` or `zone_distance` rose; a bold
style move often raises them. Restore only if `skin.ok` is false, `subject_qc.darker` or `subject_qc.softer`
fires, or the user dislikes the result. Stop on `stop_suggested` (advice; `round_cap` is not a hard limit, `ROUND_LIMIT` is) or a satisfying card. If `style_compare` returns `session_note`, an earlier session is out of budget: report it and
ask the user before doing anything else. Do not crop, rotate or
delete region masks. Use `restart=true` only with the user's agreement; then report every `deleted_region_masks` entry. On `TARGET_CHANGED` ask the user to reselect the
pinned photo.

Report the changes with their sizes, accent decisions, rounds and time; ask for one rating and one line of
feedback. Call `style_feedback` only after real user feedback, translate it with the table above, and make
the next change clearly visible. On `NEEDS_CONFIRM` show the manual changes and ask first. Call
`revert_last(confirm=true)` only after the user explicitly agrees; never self-confirm.
