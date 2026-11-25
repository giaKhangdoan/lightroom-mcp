# Research: Lightroom Classic SDK + MCP clients (Primary researcher)

**Date:** 2026-11-24 · **Target:** LrC 13.x (Windows 11), Python MCP over stdio, Codex CLI + Gemini CLI
**Scope:** answers FR-00 questions from public sources. Nothing here was run on the user's machine; every "spike must verify" line is a test for FR-00.

## Approach: Lua plugin (2x LrSocket) <-> Python MCP (stdio)
Verdict: **recommended, with two plan changes** — (1) render with `LrExportSession` to a temp file and pass the path, not base64; (2) write global settings with `photo:applyDevelopSettings` and use `LrDevelopController` only for AI masks. Gradient geometry (`add_light`) works only through an undocumented mask format. One prior project has confirmed it works, but only on LrC 15.6/16.0. Treat it as **P2 unless the FR-00d spike passes on 13.x**.

### How this codebase does it today
Greenfield. `E:\lightroom-mcp` contains only `plans/` (spec + brainstorm). There is no code to match, so the conventions below come from prior art.

### Prior art (read before writing the plugin)
| Project | License | What it gives us |
|---|---|---|
| [Automaat/lightroom-mcp](https://github.com/Automaat/lightroom-mcp) (230★, pushed 2026-11-24) | **MIT** (copying allowed with notice) | Full Lua plugin: dual LrSocket bridge (58763 request / 58764 response, `\n`-delimited JSON, heartbeat, Windows reconnect workarounds); snapshots; previews; AI masks via `createNewMask`; **gradient geometry via `applyDevelopSettings{MaskGroupBasedCorrections}`** (gated to LrC 15.6/16.0); local slider ranges. Its server is Node/TS. Its `match_photo_style` only copies settings between catalog photos and does no pixel matching. |
| [rsjaffe/MIDI2LR](https://github.com/rsjaffe/MIDI2LR) `src/plugin/Client.lua` | **GPL-3.0** (pattern only, do not copy) | The original two-socket pattern: receive 58763 / send 58764, `socket:reconnect()` on `timeout`, and on receive-close it closes and rebinds the send socket (`SERVER:reconnect` "causes LR to hang"). |
| [LrGenius/LrGeniusAI](https://github.com/LrGenius/LrGeniusAI) `AgentCommands.lua` `render_preview` | AGPL-3.0 (reference only) | Has a vision-model edit loop that renders with **LrExportSession** to temp JPEG (settings below). Creates a snapshot per edit. Uses two white-balance key families. |
| [ReefRuan/tonerelay-lightroom-mcp](https://github.com/ReefRuan/tonerelay-lightroom-mcp) | AGPL-3.0 (reference only) | Closest product idea (reference-photo color matching + subject masks). The AI judges by eye and works on virtual copies. No numeric fingerprint loop. |
| Others: noopz/lightroom_mcp (Apache-2.0), par4987 (MIT), synthet (no license), varunkumar (no license) | — | Not inspected in depth. |

**Port clash:** Automaat and MIDI2LR both use 58763/58764. Pick different defaults (e.g. 58801/58802) so the user can run them side by side.

---

## Q1. LrSocket: modes, two sockets, framing, reconnect, pitfalls
**Answer**
- `LrSocket.bind{ functionContext, plugin, port, mode = "send"|"receive", onConnecting, onConnected, onMessage, onClosed, onError }` (SDK 6.0). There is **no address parameter**: it listens on localhost only, which meets the NFR. `port = 0` picks a free port. Fixed ports are simpler.
- Each socket works in **one direction only**, so request/response needs **two sockets on two ports**. The plugin is the **listener** for both. The Python server connects as a TCP **client** to both: it writes requests to the `receive` port and reads replies from the `send` port.
- Framing: **one line = one message**. The plugin's `send()` must append `"\n"` itself (MIDI2LR and Automaat both do `send(payload .. "\n")`), and Python must terminate each request with `\n`. The size limit is undocumented, so send file paths, never base64 images.
- Reconnect: `onError(socket, "timeout")` fires while no client is attached, which is normal; call `socket:reconnect()`. `close()` is final. The socket closes automatically when the plugin is disabled.
- Windows pitfalls Automaat hit and fixed (issue numbers are in its `PluginInfoProvider.lua`):
  - `onClosed` is unreliable on Windows (#134).
  - Send mode does not notice a client disconnect, so `send()` writes into nothing (#110). Fix: when a new client connects to the request socket, close and rebind the response socket.
  - Callbacks from a closed listener fire late, so a generation counter is needed.
  - "Reload Plug-in" can leave the old instance holding the ports (#225; seen on 15.5.1).
  - Start the server with `LrTasks.postAsyncTaskWithContext`, not `startAsyncTask`, or the task dies when `LrInitPlugin` returns (#128).
  - `xpcall`/`debug.traceback` are unreliable in LR's sandbox. Use `LrTasks.pcall`.
- Python side: add a heartbeat (Automaat pings every 30 s) plus a per-request timeout, and reconnect both sockets when either fails.

**Confidence:** high for modes, two sockets and framing (official doc plus two working implementations). Medium for the Windows quirks (one project's issues).
**Sources:** https://lrc.mcor.dev/modules/LrSocket.html · https://community.adobe.com/questions-675/working-with-lrsocket-receiving-942963 · MIDI2LR `src/plugin/Client.lua` L981-1067 · Automaat `plugin/LightroomMCP.lrplugin/PluginInfoProvider.lua` L540-720, README "How it works". The SDK download also includes the `remote_control_socket_example.lrdevplugin` sample.
**Spike must verify:** round-trip `ping` latency. Kill and restart the Python server 3 times and check that the plugin recovers with no LR restart. Send a 100 KB JSON line and confirm it arrives intact.

## Q2. Writing develop settings: speed, history, batching, param names
**Answer**
- **Two APIs, two name sets.** This is the main trap.

| | `LrDevelopController.setValue/getValue` | `photo:getDevelopSettings` / `applyDevelopSettings` |
|---|---|---|
| Needs Develop module + target photo shown | yes | **no** (needs an LrTasks task; apply inside `catalog:withWriteAccessDo`) |
| Basic names | `Exposure, Contrast, Highlights, Shadows, Whites, Blacks, Clarity, Texture, Dehaze, Vibrance, Saturation, Temperature, Tint` | `Exposure2012, Contrast2012, Highlights2012, Shadows2012, Whites2012, Blacks2012, Clarity2012`, `Texture, Dehaze, Vibrance, Saturation` |
| White balance | `Temperature`/`Tint` (Kelvin and logarithmic for raw/DNG, linear −100..100 for others) | raw: `WhiteBalance="Custom"`, `Temperature` (K), `Tint`. **Non-raw: `IncrementalTemperature`/`IncrementalTint`**. Never send both families. |
| Batch | one call per param | many keys in one call; `optHistoryName` labels the step |

- Names shared by both APIs (from the LrDevelopController reference):
  - HSL: `HueAdjustment{Red,Orange,Yellow,Green,Aqua,Blue,Purple,Magenta}`, `SaturationAdjustment…`, `LuminanceAdjustment…`.
  - Color grading: `SplitToningShadowHue`, `SplitToningShadowSaturation`, `ColorGradeShadowLum`, `ColorGradeMidtoneHue/Sat/Lum`, `SplitToningHighlightHue`, `SplitToningHighlightSaturation`, `ColorGradeHighlightLum`, `ColorGradeGlobalHue/Sat/Lum`, `SplitToningBalance`, `ColorGradeBlending`.
  - Parametric tone: `ParametricShadows/Darks/Lights/Highlights`, `Parametric{Shadow,Midtone,Highlight}Split`.
  - Point curve: `ToneCurvePV2012` (+`Red/Green/Blue`) is a **flat array `{x1,y1,x2,y2,…}` on 0–255**. A fade is a lifted first point, e.g. `{0,20, 255,255}`. With `applyDevelopSettings`, also send `ToneCurveName2012="Custom"` (unverified). An old bug where `setValue` ignored PV2012 curves (LR 6.9) was fixed in 6.12.
- Ranges: read them at runtime with `LrDevelopController.getRange(param)`. Automaat's table: Exposure2012 ±5, Temperature −100..50000 (covers both families), Tint ±150, most sliders ±100.
- Process version: `LrDevelopController.getProcessVersion()` returns `"Version 6"`. Use that for FR-02, not the catalog's `ProcessVersion` string, which is `"15.4"` on current LrC.
- **History**
  - `setValue`: the docs don't say. Forum reports say changes to different params within `setMultipleAdjustmentThreshold` (default 0.5 s) merge into one "Multiple Settings" step, but the grouping is inconsistent.
  - `startTracking` suppresses history for **one param**, and `stopTracking` writes one step.
  - Automaat's grouping trick: `setTrackingDelay(10)` + `setMultipleAdjustmentThreshold(10)`, then the `setValue` calls, then `stopTracking()`, then restore the defaults (2 s / 0.5 s).
  - `applyDevelopSettings`: **one history step per call** (a plugin author saw "many history steps" when calling it repeatedly; `setMultipleAdjustmentThreshold` did not help).
  - So a `match_style` run with about 12 probes and 20 iterations leaves about 30 history steps. Snapshots handle undo. There is no API to delete history.
- **Visibility:** `withWriteAccessDo` commits **only after its callback returns**, so never render inside the gate. Pass `{timeout = 5}`, or the call fails when another task holds the catalog.
- Speed: no published numbers. MIDI2LR drives `setValue` at MIDI rates, so it should take milliseconds. Automaat polls `getValue` to confirm each write.

**Recommendation:** in the global loop, use **one `applyDevelopSettings` call per iteration** (all changed keys, history name "Style match"). Read back with `photo:getDevelopSettings()`, which reads the catalog the export renders from, not the controller's state. Use `setValue` only for mask-local params (Q3).
**Confidence:** high for names (official reference + Automaat + LrGeniusAI). Medium for history behavior.
**Sources:** https://lrc.mcor.dev/modules/LrDevelopController.html · https://lrc.mcor.dev/modules/LrPhoto.html · https://lrc.mcor.dev/modules/LrCatalog.html · https://community.adobe.com/questions-675/limiting-history-step-creation-when-using-photo-applydevelopsettings-979738 · https://community.adobe.com/t5/lightroom-classic-bugs/p-sdk-lrdevelopcontroller-no-longer-works-with-tonecurvepv2012-settings/idc-p/14198792 · Automaat `HandlerDevelop.lua` L120-160, `HandlerMaskCreate.lua` L206-221 · LrGeniusAI `plugin/spec/native_wire_format_spec.lua` L619-625
**Spike must verify (FR-00e):**
- Dump `getDevelopSettings()` for one raw and one JPEG; record the exact keys (2012 suffixes, `IncrementalTemperature`, curve format).
- Time 1 `applyDevelopSettings` call with 12 keys. Count the history steps it creates, and the steps from 12 `setValue` calls with and without the grouping trick.
- Check whether `ToneCurvePV2012` applies without `ToneCurveName2012`.

## Q3. Masks via SDK on 13.x
**Answer**
- `LrDevelopController` (SDK 11.0) has:
  - `createNewMask(maskType, maskSubtype)`, `addToCurrentMask`, `subtractFromCurrentMask`, `intersectWithCurrentMask`
  - `getAllMasks()` (a table of masks, each holding its tools), `getSelectedMask()`, `selectMask(id)`, `deleteMask(id)`, `resetMasking()`, `toggleHideMask`
  - `invertMask` and `duplicateAndInvertMask` (11.4)
  - Mask types: `brush, gradient, radialGradient, rangeMask, aiSelection`. Subtypes: `subject, sky, background, objects, people, landscape`. `people` and `objects` arrived in 12.0; `landscape` is newer than 13.x.
- `createNewMask` **returns nothing**. Find the new mask by diffing `getAllMasks()` before and after, and poll for it, because AI detection is asynchronous. Automaat waits up to **30 s**.
- Local params (PV6): `local_Exposure` (±4), `local_Contrast`, `local_Highlights`, `local_Shadows`, `local_Whites`, `local_Blacks`, `local_Clarity`, `local_Dehaze`, `local_Texture`, `local_Temperature`, `local_Tint` (±100, **not Kelvin**), `local_Saturation`, `local_Hue`, `local_ToningHue/Saturation`, `local_Amount`, curves, `local_PointColors`, `local_Grain`, `local_RefineSaturation`. Set them with `selectMask(id)` and then `setValue`, with the masking tool active (`selectTool("masking")`).
- Pitfalls:
  - (a) If AI finds no sky or subject, LR shows a **modal alert** ("No sky detected") that blocks the next Develop call until the user clicks OK.
  - (b) `aiSelection`/`people` opens LR's person picker (2022 report). Automaat supports People only on 15.6+ through the stored format, so **drop `people` from P1**.
  - (c) The add/subtract calls can dismiss the masking panel while a tool is uncommitted.
  - (d) The first AI mask in a session can take well over the 5 s NFR, because the model loads.
- **Gradient geometry**
  - `LrDevelopController` has **no** call to set center, size, angle or feather (the docs list none). `createNewMask("radialGradient")` takes no geometry.
  - The only route is `photo:applyDevelopSettings{ MaskGroupBasedCorrections = entries }` (read-modify-write of the whole array). Each correction entry has `What="Correction"` and `CorrectionMasks = { component… }`.
  - Radial component: `What="Mask/CircularGradient"`, `Top/Left/Bottom/Right`, `Angle`, `Feather` 0–100, `Midpoint=50`, `Roundness=0`, `Flipped`, `Version=2`, `MaskValue`, `MaskBlendMode`.
  - Linear component: `What="Mask/Gradient"`, `FullX/FullY` (100 % end), `ZeroX/ZeroY` (0 % end).
  - Coordinates are normalized 0–1 on the **full uncropped image in stored (sensor) orientation**. The spec's "normalized to the cropped image" needs a conversion using `CropLeft/Top/Right/Bottom/CropAngle` and `orientation`.
  - Local values on the entry are stored **scaled**, e.g. `LocalExposure2012` = slider/4, plus `LocalTemperature`, `LocalContrast2012`.
  - The format is **undocumented**. Automaat only allows writes on LrC **15.6/16.0** with stored ProcessVersion "15.4". It validates the schema, writes, polls `getDevelopSettings` for up to 3 s, and **rolls back** on mismatch.
- **Safer hybrid to test:** let LR create the component (`createNewMask("radialGradient")`, if that alone adds a tool), then rewrite only its geometry fields through `applyDevelopSettings`, copying every other entry verbatim.

**Confidence:** high for the controller mask API (official reference). Medium for the stored gradient format (one MIT implementation, tested only on 15.6/16.0). **Unverified on 13.x.**
**Sources:** https://lrc.mcor.dev/modules/LrDevelopController.html · https://community.adobe.com/questions-675/changes-to-the-lightroom-12-0-sdk-965518 · https://community.adobe.com/questions-675/lua-script-to-create-new-mask-with-mask-preset-970603 · https://community.adobe.com/questions-675/masking-panel-dismissed-when-using-api-add-subtract-intersect-and-a-tool-is-uncommitted-973777 · Automaat `GradientGeometry.lua`, `GuardedMaskWrite.lua` (L8-14, L383-460), `HandlerMaskCreate.lua`, `MaskTypes.lua`, `MaskCreationAdjustments.lua`, server instructions on coordinates (`server/src/server-instructions.ts` L5)
**Spike must verify (FR-00c/d):**
- (c) Create Subject, Sky and Background masks. Time each one (first and second call). Set `local_Exposure` and `local_Temperature`, and check that the panel shows them. Check what happens on a no-sky photo.
- (d1) Does `createNewMask("radialGradient")` add a tool without a mouse drag?
- (d2) On a photo with an AI mask, write `MaskGroupBasedCorrections` back **unchanged**. Does the AI mask still render with no "Update AI settings" prompt?
- (d3) Add a radial gradient via `applyDevelopSettings` at center (0.25, 0.25) and check the position against a render (≤ 5 % error).
- (d4) Repeat d3 on a cropped and on a portrait-rotated photo.
- **If d2 or d3 fails, `add_light` goes to P2.**

## Q4. Rendering a preview
**Answer**
- **Use `LrExportSession`.** LrGeniusAI's edit loop uses these settings:
  `LR_format="JPEG", LR_jpeg_quality=0.85, LR_export_colorSpace="sRGB", LR_size_doConstrain=true, LR_size_resizeType="longEdge", LR_size_maxWidth=N, LR_size_maxHeight=N, LR_size_units="pixels", LR_size_doNotEnlarge=true, LR_outputSharpeningOn=false, LR_minimizeEmbeddedMetadata=true, LR_useWatermark=false, LR_includeVideoFiles=false, LR_export_destinationType="specificFolder", LR_export_destinationPathPrefix=<temp>, LR_export_useSubfolder=false, LR_renamingTokensOn=true, LR_tokens="{{custom_token}}", LR_tokenCustomString=<unique>, LR_collisionHandling="overwrite", LR_export_postProcessing="doNothing"`
  - Then `for _, r in session:renditions() do local ok, path = r:waitForRender() end`.
  - Always set `LR_collisionHandling`. The default "ask" opens a modal that wedges the bridge (Automaat).
  - Never hold catalog read access across the export.
- Timing: no single-photo benchmark exists. johnrellis reports 4–5 photos/s for 1024 px from raw with a GPU (batched), and a plugin author got ~2/s. Expect roughly **0.3–1 s per 512 px render plus session overhead** (estimate). The ≤2 s per iteration NFR is plausible but unproven.
- `photo:requestJpegThumbnail(w, h, cb)` (SDK 5.0):
  - It serves the **preview cache**. Sizes are **minimums** (512 returned 855 px, 1024 returned 1710 px).
  - It is slow (~2x export) when settings just changed, **cannot be cancelled**, and the docs don't say whether it reflects the latest settings. An Adobe bug thread says LR defers computation and the SDK doesn't always force it.
  - The request object must be held until the callback fires.
  - **Don't use it for measurement.** It is acceptable at most for a quick look.
- Race: commit with `applyDevelopSettings` → leave the write gate → confirm `getDevelopSettings()` matches → export. Export reads catalog settings. The `getValue` readback that FR-02 asks for is not enough if you write via `setValue`.

**Confidence:** high for export settings (working code). Low for timing.
**Sources:** LrGeniusAI `plugin/LrGeniusAI.lrdevplugin/AgentCommands.lua` L1305-1350 · Automaat `HandlerExport.lua` L14-30, L210-230, `HandlerPreview.lua` L11-90 · https://lrc.mcor.dev/modules/LrExportSession.html · https://community.adobe.com/questions-675/fastest-way-to-generate-small-jpegs-for-entire-catalog-using-the-sdk-974475 · https://community.adobe.com/questions-675/p-sdk-photo-requestjpegthumbnail-slow-if-thumbnails-not-already-exist-981726 · https://community.adobe.com/bug-reports-674/p-photo-getdevelopsettings-does-not-always-return-all-valid-values-664177
**Spike must verify (FR-00a/b):**
- Median and p95 time for 512 px and 1024 px exports of a 24 MP raw, 20 runs each, with GPU on.
- Apply Exposure +2, export immediately, and check the mean L of the JPEG moved. Repeat 10 times.
- Check whether reusing one export session for repeated renders is faster.

## Q5. Snapshots
**Answer:** yes, documented.
- `photo:createDevelopSnapshot(name, updateInPlace)` (SDK 3.0) must run inside `withWriteAccessDo`. It returns false when the name exists and `updateInPlace` is false.
- `photo:getDevelopSnapshots()` returns `{snapshotID, name, id_global}` (3.2).
- `photo:applyDevelopSnapshot(snapshotID)` (3.2) and `photo:deleteDevelopSnapshot(id_global)` (5.0). An older forum note says these only work in Develop.
- Automaat and LrGeniusAI both use them, inside write gates.
- Snapshots store the full develop state, masks included (LR behavior; not stated in the SDK docs).

**Confidence:** high for the API. Medium for "restores masks 100 %".
**Sources:** https://lrc.mcor.dev/modules/LrPhoto.html · Automaat `HandlerSnapshots.lua` L26-84 · https://community.adobe.com/questions-675/lr-5-functions-methods-and-properties-not-in-lr-4-docs-943164
**Spike must verify (FR-00f):**
- Create a snapshot on a photo with AI and gradient masks. Change everything, apply the snapshot, then diff `getDevelopSettings()` field by field. AI masks must render with no recompute prompt.
- Test apply from both Library and Develop.

## Q6. Module switch and target photo
**Answer:**
- `LrApplicationView.switchToModule("develop")` and `getCurrentModuleName()` (SDK 6.0).
- `catalog:getTargetPhoto()` returns the "most selected" photo, or nil. `catalog:getTargetPhotos()` returns the selection, or the **whole filmstrip** when nothing is selected, so check `#getTargetPhotos()` and refuse when more than one is selected.
- After switching modules, poll until Develop shows the photo before calling `LrDevelopController` (Automaat `DevelopSession.lua` waits).
- With the `applyDevelopSettings` path, global edits don't need Develop at all. Only mask tools do.

**Confidence:** high.
**Sources:** https://lrc.mcor.dev/modules/LrApplicationView.html · https://lrc.mcor.dev/modules/LrCatalog.html · Automaat `DevelopSession.lua` L50-200
**Spike must verify:** how long the switch takes until `LrDevelopController.getValue` works on the target photo.

## Q7. MCP side: Python SDK, image content, client timeouts and config
**Answer**
- **Python SDK:** PyPI `mcp` is at **2.3.0** (requires Python ≥3.10). v2 **renamed `FastMCP` to `MCPServer`**: `from mcp.server.mcpserver import MCPServer, Image`, and the old `mcp.server.fastmcp` import raises `ModuleNotFoundError`.
  - A tool can return `Image(data=jpeg_bytes, format="jpeg")`, or a list mixing it with text/JSON. Ready-made content blocks pass through unchanged.
  - Pin one major version (`mcp>=2.3,<3`). Most tutorials online are still v1.
  - Do not use the separate `fastmcp` package (4.x, a different project).
  - Log to stderr only, because stdout carries the stdio protocol.
- **Codex CLI:**
  - Since PR #5600 (merged 2025-10-27, issue #4819) the **model sees MCP image blocks**. The TUI shows only `<image content>`. Images are sanitized for text-only models (#11346).
  - Large image results can turn into truncated text in rollout events (#44126, open). Keep JPEGs small; the 1024 px, quality ~0.8 cap in the spec is fine.
  - Config in `~/.codex/config.toml`:
    ```toml
    [mcp_servers.lightroom]
    command = "python"
    args = ["-m", "lr_style_mcp"]
    startup_timeout_sec = 20   # default 10
    tool_timeout_sec = 120     # default 60
    ```
- **Gemini CLI:**
  - Image support landed with issue #2136 (closed 2025-08-05). Text goes in the `functionResponse` and the image as a separate `inlineData` part, so the model sees it while the CLI shows a summary.
  - The MIME type must be right (2026 fixes sniff it). Send `image/jpeg`.
  - Default **`timeout` is 600000 ms**.
  - Don't use underscores in the server name: tools are named `mcp_{server}_{tool}`, and the policy parser splits on the first `_` after `mcp_`.
  - MCP prompts become slash commands, so FR-12's `style_match_workflow` is directly usable.
  - Config in `~/.gemini/settings.json` or `.gemini/settings.json`:
    ```json
    { "mcpServers": { "lightroom": { "command": "python", "args": ["-m", "lr_style_mcp"], "timeout": 120000 } } }
    ```
- `match_style` with a 45 s budget fits under both defaults. Still recommend `tool_timeout_sec = 120` for Codex, because the first AI mask or a cold export can exceed 60 s.

**Confidence:** high for timeouts and config (official docs). Medium-high for image-to-model (merged PRs, closed issues; client versions vary).
**Sources:** https://learn.chatgpt.com/docs/extend/mcp?surface=cli · https://github.com/openai/codex/issues/4819 · https://github.com/openai/codex/issues/44126 · https://raw.githubusercontent.com/google-gemini/gemini-cli/main/docs/tools/mcp-server.md · https://github.com/google-gemini/gemini-cli/issues/2136 · https://py.sdk.modelcontextprotocol.io/migration/ · https://pypi.org/pypi/mcp/json
**Spike must verify (FR-00g):** on the user's installed Codex and Gemini versions, a tool returns a red/blue split JPEG and the model answers "left red, right blue". Record `codex --version` and `gemini --version`.

---

### Option analysis (where the plan has a real choice)
- **Write path for the global loop**
  - `applyDevelopSettings` (recommended): batched, no Develop needed, catalog readback, one history step per iteration.
  - `setValue`: needs Develop and focus. Its history grouping is unpredictable, and readback goes through the controller, not the catalog.
  - Iterating on a virtual copy would keep the master's history clean, but you can't delete the copy afterwards on 13.x (`removePhotos` needs LrC 14.3+). Rejected.
- **Render path**
  - Export (recommended): deterministic size and sRGB.
  - `requestJpegThumbnail`: risk of a stale cache, non-exact size, cannot be cancelled. Rejected for measurement.
- **Gradients**
  - Stored-format write (only route). Undocumented, version-fragile, and needs a read-modify-write of all masks.
  - Do nothing: `add_light` goes to P2, and the AI suggests the user draw the gradient by hand.
- **Plugin code**
  - Write from scratch.
  - **Fork Automaat's MIT Lua plugin** (bridge, snapshots, masks, export, guarded mask writes already solved) and keep our own Python server. Its wire protocol carries a token per message. This saves most of FR-01. Cost: a large codebase to trim, plus its 15.6/16.0 version gates.
- **Revert**
  - Snapshot (recommended).
  - Saving `getDevelopSettings()` and re-applying it: same mask round-trip risk as gradients.

### Risks (ranked)
1. **Gradient geometry fails on 13.x, or rewriting the mask array breaks AI masks.** Trigger: spike d2/d3 fails. Effect: `add_light` goes to P2.
2. **Export takes more than 1.5 s per render.** Trigger: spike (a) p95 > 1.5 s at 512 px. Effect: fewer loop iterations; cut sensitivity probes or reuse the Jacobian.
3. **A modal dialog blocks the plugin.** Trigger: no sky/subject found, `LR_collisionHandling` left unset, or the AI Updates dialog. Effect: requests hang. Mitigation: set collision handling, add a per-request timeout, and add an FR-14 error telling the user to click OK in LR.
4. **Windows LrSocket half-open connections.** Trigger: MCP client restarts. Effect: replies are lost. Mitigation: rebind the send socket when a client connects, and use a heartbeat.
5. **First AI mask exceeds 5 s.** Trigger: cold model. Effect: breaks the NFR. Mitigation: relax the NFR for the first call.
6. **History clutter** (~30 steps per match). Trigger: always. Mitigation: label the steps and rely on the snapshot.
7. **Using the wrong key family.** Trigger: sending `Exposure` to `applyDevelopSettings`, or `Temperature` to a JPEG. Effect: silently ignored. Mitigation: readback diff fails loudly.

### Open questions for the planner
- Fork Automaat's MIT plugin or write a lean one? A ~30-minute review of `PluginInfoProvider.lua` would settle it.
- Is `people` dropped from FR-09 P1? Recommended: yes.
- For `add_light`, do coordinates follow the cropped frame (spec) or the stored frame? The crop/orientation conversion is in scope either way.
- Check whether the user's LrC is really 13.x (`LrApplication.versionTable()` in the spike). Everything we need is SDK ≤ 11, but the gradient format evidence is from 15.6+.
