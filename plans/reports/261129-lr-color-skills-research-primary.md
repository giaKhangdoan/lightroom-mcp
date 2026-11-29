# Research (primary) — lr-color-skills, 2026-11-29

Verdict: Codex skills + server-side element split + server QC measures, with caveats.

## Spec contradictions found
1. Skill auto-trigger by `description` is unreliable here: the 2026-11-29 Codex session catalog lists 306 skills with names/paths only (no descriptions); on 11-27 (273 skills) descriptions were cut to ~90 chars. The only reliable signals are the skill **name** and the MCP server `instructions` (`server.py:62`, always in context).
2. Renaming a skill folder to `.disabled` does not disable it (`~/.agents/skills/tonerelay-lightroom.disabled` still listed). Use `[[skills.config]] path=… enabled=false` in `~/.codex/config.toml` (pattern at lines 636-638).

## 1. Skills (FR-01, FR-09)
- Roots: `~/.codex/skills` (r0), `~/.agents/skills` (r1); no repo-level root for cwd E:\lightroom-mcp. Links resolve relative to the SKILL.md folder; folders without SKILL.md are not listed.
- Format: frontmatter `name`, `description`; optional `agents/openai.yaml` with `policy.allow_implicit_invocation: true`; big files in `references/`.
- Layout: repo `skills/lr-style-copy/`, `skills/lr-photo-fix/`, `skills/lr-feedback-tweak/` (SKILL.md + agents/openai.yaml) and `skills/lr-shared/references/` (recipes, VN phrase table, QC checklist, tool map/limits, knowledge-index.md); `scripts/install-skills.ps1` copies to `~/.codex/skills`, copies docs/color-knowledge into `lr-shared/knowledge/`, prints (never writes) `[[skills.config]] enabled=false` lines for ToneRelay/duplicates.
- Knowledge chapters are 25–102K chars; `knowledge-index.md` maps topic → file + heading; Codex reads only that range (`rg -n "^#+ "`).
- FR-09 routing: replace most of `WORKFLOW`/`REF_STYLE_WORKFLOW` (`server.py:41-59`) with a routing line ("style copy → read skill lr-style-copy at <path>") + minimal fallback.

## 2. Element split (FR-11)
- Reuse: reference subject/sky maps via `region_render` (cached by sha1, `refs.py:119-150`), target via `user_regions` (`server.py:140`), `style.region_weights`/`zone_stats`, `style.palette` (kmeans2).
- No new LR renders: on the 512 px renders cluster background `(1−subject)(1−sky)` in Lab + weak x,y (k≈6), merge ΔE<8, drop <3% area, `scipy.ndimage.label` for centroid/bbox; pair with `scipy.optimize.linear_sum_assignment` (cost: HSL band, lightness rank, region role, weak position); over-threshold → `only_ref` / `only_target`. Cost: tens of ms.
- Reference skin: `style._skin` inside subject alpha (no mask_person on the reference — photo switch + Update risks SELECTION_FAILED). Target people parts optional (p2: LR found no person).
- Data shape (round 0 of style_compare + numbered-element image):
  `elements: [{id, side, region, area_pct, centroid_xy, bbox, lab_median, lch, band, sample_xy}]`,
  `pairs: [{ref, target, cost, delta:{dL,dC,dh}}]`, `only_ref`, `only_target`; `sample_xy` feeds `mask_range`.

## 3. Environment grading via masks (FR-12)
- LrC 13.0.1 masks: Temp, Tint, Hue, Saturation, Color, Curve (12.3+), Point Color; no Color Grading (`04_cong_cu_lightroom_13.md`).
- Plugin `LOCAL_PARAMS` (`server.py:742-750`) has no Curve; no per-channel local curve key seen yet → spike (draw curve in a mask, dump, write back via masks_write).
- Fallback: local Temp/Tint/Hue/Saturation per element mask.
- MASK_LIMIT is 4 (`server.py:135-137`) — too few; raise only after re-measuring round time with 8–10 masks.
- Neutral-cast QC: freeze pixels C<8, 20<L<90, not skin, from round-0 `start_lab`; flag `neutral_cast` if mean Δab > 6.

## 4. Skin QC (FR-13)
- Skin mask frozen at round 0: `S = _skin(start_lab) & subject>0.5` (eroded), ∩ facial_skin when available.
- Medians of L, a*, b*, C, h on S, start vs now (pattern of `measure_subject_qc`, `server.py:1461-1471`). Starting thresholds (tune on 5 pairs):
  skin_yellow h>60 and (Δh>+6 or Δb*>+6); skin_pink h<42 or (Δh<−6 and Δa*>+4); skin_pale ΔL>+4 and C<0.9·C0;
  skin_desaturated C<0.8·C0; skin_flat Laplace ratio<0.85 or (p90−p10) ratio<0.8; skin_clipped share L>97 or channel≥0.98 rises >0.5 pp;
  skin_smooth from settings: a mask overlapping S with Texture/Clarity < −30.
- "Skin takes 20–30% of scene warmth": Δscene = Δ(b*, a*) of low-chroma background (`low_chroma_ab` in zone_stats); r = Δb_skin/Δb_scene when |Δscene|≥2; target 0.2–0.3, flag outside 0.1–0.45. `subject_offtone` (FR-16) when dot(Δab_subject, Δab_scene) < 0 with |Δscene|≥2.

## 5. Light (FR-14) and tilt (FR-15)
- Light (numpy): subject−background ΔL from zone_stats medians; subject contrast p95−p5; light direction = centroid → centroid of top-10% L; background falloff via lstsq plane on L(x,y) → `add_light` linear gradient. Report ref − target.
- Tilt: Sobel on the 1024 render, magnitude-weighted orientation histogram within ±10° of vertical/horizontal, weighted median; confidence = share of edge energy in band; null below threshold. ≤0.5° plausible, unverified.
- Write: add `CropAngle` (−45..45, 0.01) and `PerspectiveUpright` (0..5) to keys.json; existing set_settings + journal + revert cover it. Spike: does LR shrink the crop for CropAngle; does Upright work without UprightVersion/transform keys; sign convention; add_light CropAngle path untested on real LR.

## Risks
1. Skills not triggered (catalog >300) → route via MCP instructions, distinctive names.
2. Mask count beyond 4 and 15 s rounds → 10-minute budget.
3. Two light variants before approval → numpy preview vs write-then-revert.
4. Thresholds tuned on tune pairs (p1/p2) → overfit risk.
5. Crop after round 0 invalidates region maps → tilt fix before round 0.

## Spikes needed on real LR
Local per-channel Curve keys; CropAngle/Upright behaviour; round time with 8–10 masks.
