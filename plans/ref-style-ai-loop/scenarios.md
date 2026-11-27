# Scenarios: ref-style-ai-loop (one-shot, inline fallback of the `scenario` skill)

Only CRITICAL and HIGH rows travel to the plan.

| # | Dimension | Scenario | Severity | Test anchor |
|---|---|---|---|---|
| S1 | Data integrity | Selection is switched to the reference for masking and the plugin crashes/LR is closed mid-way → user's photo is no longer selected; a later write lands on the reference | CRITICAL | After a forced failure mid region-map, `get_selected_photo` is the user's photo again or the next write returns TARGET_CHANGED; no write ever targets a reference-collection photo |
| S2 | Data integrity | Region-map masks/exposure −4 left on the reference photo (render trick) | HIGH | After region mapping the reference's develop settings equal its import state (snapshot/compare) |
| S3 | State | Reference imported twice (same file re-downloaded, renamed) | HIGH | Hash-named copy; second call reuses the catalog photo and cached map, no new import |
| S4 | Authorization | Catalog not in allowlist, or the real catalog with XMP auto-write on | CRITICAL | Import/collection creation refused with CATALOG_NOT_ALLOWED before any write |
| S5 | Input extremes | Reference is grayscale, tiny (< 256 px), screenshot with UI, or has no subject/sky | HIGH | Measurements still returned with low-confidence flags; NO_DETECTION handled; no crash |
| S6 | Failure | Codex loops forever / oscillates / overedits | HIGH | Round cap (~10), per-round step limits, direction-reversal halving, plateau stop; best-so-far kept |
| S7 | Integrity | Codex pushes skin off-hue or magenta while "harmonising" the subject | HIGH | Skin guard check each round; final skin hue 45–55° or ≤ 4° further than start |
| S8 | Integrity | Target image leaks reference content colour (yellow wall → yellow skin) or brightness | HIGH | Target keeps photo L; per-cell clamps; skin cells guarded; strength ≈ 0.6 |
| S9 | Scale/perf | ≤ 4 masks on the user photo + region map make `compare` > 15 s | HIGH | Measured per round on real LR; cap masks at 4 |
| S10 | Timing | Mask setValue reaches settings 2–3 s late → region-map render shows no effect | HIGH | Wait for settings change (stable_settings with `before`) before rendering |
| S11 | Revert | Feedback round after user review, then revert → must restore original, including masks created in both rounds | HIGH | `revert_last` 100% slider + mask after two-stage session |
| S12 | Concurrency | User clicks in LR while selection is temporarily on the reference | HIGH | Operation lock + TARGET_CHANGED; README/prompt warns not to touch LR for ~10 s |
