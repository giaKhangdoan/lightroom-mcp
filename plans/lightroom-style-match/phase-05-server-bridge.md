# Phase 05 — Client socket Python, fake plugin, MCP tools đọc/xem/so sánh

**Cần người dùng:** Có, cho smoke test cuối phase: mở LR với catalog thử, chọn đúng một ảnh, không chạm LR khi `pytest -m lr` đang chạy, thoát/mở lại LR khi test yêu cầu.

## Objective

Dựng MCP server stdio (`python -m lr_style_mcp`) với client socket tới plugin, và các tool không cần vòng tối ưu: `lr_status`, `lr_get_settings`, `lr_set_settings`, `analyze_image`, `analyze_current`, `view_current`, `compare`. Viết fake plugin nói đúng giao thức phase 04 (render bằng `toy_render`) để mọi phase sau test được không cần Lightroom; cùng các file test chạy được với plugin thật qua `pytest -m lr`.

## Stories covered

US3 (`compare`, `view_current`), nền cho US1/US4/US6.

## Scenarios covered

#5, #6, #8, #10 (UTF-8 qua socket), #16, #17, #19, #21, #22, #23, #24, #30, #33.

## Tasks

1. `bridge.py`: client asyncio, 2 kết nối TCP (`127.0.0.1`). Đường dẫn `bridge.json` lấy từ biến môi trường `LRSM_BRIDGE_FILE` (mặc định `%APPDATA%\lr-style-mcp\bridge.json`); đọc lại file mỗi lần nối (cổng + token).
   - Nối ở tool call đầu tiên; lỗi socket → đóng cả hai, nối lại ở request sau (#23). **Không heartbeat khi rảnh.**
   - Ghép response theo `id`. Mỗi request nhận `timeout` = min(mặc định, thời gian còn lại do caller truyền); mặc định 10 s, render 30 s, mask 45 s.
   - JSON `ensure_ascii=False`, mã hoá UTF-8 (#10).
   - Timeout trên lệnh có thể đang bị modal chặn → lỗi `LR_BLOCKED` với hint "kiểm tra hộp thoại trong Lightroom". Plugin trả `BUSY`, hoặc kết nối bị từ chối/đóng theo đúng hành vi D10 ghi → lỗi `LR_BUSY` với hint "chỉ chạy một client MCP một lúc".
   - `bridge.set_settings()` **làm tròn mỗi giá trị theo step** của bảng `keys` (mà plugin trả trong `ping`, một nguồn duy nhất là `plugin/StyleMatch.lrplugin/keys.json`) trước khi gửi; mọi đường ghi (tool, vòng lặp, finalize, revert) đi qua đây. Key dạng mảng (`ToneCurvePV2012*`): làm tròn và so dung sai **theo từng phần tử**.
2. `server.py` (`MCPServer` từ `mcp.server.mcpserver`, log ra stderr, không ghi pixel vào log #33):
   - **Khoá toàn cục** `asyncio.Lock`: tool ghi hoặc render đang chạy thì tool ghi/render khác trả `BUSY` ngay (#24). Tool chỉ đọc (`lr_status`, `analyze_image`) không cần khoá.
   - `lr_status`: kết nối được không, phiên bản LR/plugin, `catalog_path` + được phép ghi không, ảnh đang chọn, trạng thái phiên gần nhất (phase 07 điền). Không nối được → lỗi `LR_NOT_CONNECTED` + hướng dẫn mở LR/bật plugin (#22).
   - `lr_get_settings`, `lr_set_settings`: `lr_set_settings` gọi `bridge.set_settings` (làm tròn ở đó); từ chối `MaskGroupBasedCorrections` và key không có trong bảng ngay ở server (`UNKNOWN_KEY`).
   - **Process Version cũ** = `process_version` không nằm trong danh sách PV chấp nhận của D9 (trường `accepted_pv` của `keys.json`) → `OLD_PROCESS_VERSION` + đề nghị nâng cấp, không tự đổi, không ghi (#17). Trạng thái hiện tại luôn lấy từ `readback`, không từ thứ đã gửi (#5).
   - `analyze_image(path)`, `analyze_current()`: dấu vân tay dạng JSON đọc được (tông tối/giữa/sáng kèm `neutral_support`, median L, cảnh báo) + `hints` (fade, trần, tương phản, chroma, dải HSL: chênh lệch so với mẫu, ghi rõ "phụ thuộc nội dung, chỉ để AI tham khảo"; theo quyết định phạm vi A).
   - `view_current()`: render 1024 → JPEG ≤ 1024 px, q≈0.8 → `Image(data, format="jpeg")`.
   - `compare(reference_path)`: ghép (mẫu | hiện tại) cùng chiều cao, cạnh dài ảnh ghép ≤ 1024 px, kèm JSON chênh lệch từng thành phần.
   - Dọn file tạm cũ hơn 1 giờ trong `%TEMP%\lr-style-mcp\` lúc khởi động (#30); xoá preview sau mỗi tool.
3. `server/tests/conftest.py`: fixture `backend` = fake plugin (mặc định) hoặc plugin thật (khi chạy `-m lr`). Không có `-m lr` thì **assert `LRSM_BRIDGE_FILE` nằm trong `tmp_path`** trước mọi test, để test thường không bao giờ chạm plugin thật.
4. `server/tests/fake_plugin.py`: server TCP hai cổng + `bridge.json` trong `tmp_path`, giữ develop settings trong RAM, `render_preview` = `toy_render(scene, settings)` ghi JPEG, đọc bảng key từ chính `plugin/StyleMatch.lrplugin/keys.json`; với client thứ hai khi đang có request thì **làm đúng như D10 ghi** (gửi `BUSY`, hoặc từ chối/đóng kết nối). Có cờ hành vi: `wrong_token`, `delay_readback_s`, `partial_apply`, `switch_target_after_n`, `is_raw`, `old_pv`, `render_delay_s`, `restart()`, `port_taken`, `snapshot_fails`, `export_fails`, `catalog_not_allowed`.
5. Tests `test_bridge.py` (gồm các dòng của phase 04 `verify-plugin`, chạy với cả hai backend), `test_server_tools.py` (gọi tool qua client MCP trong-tiến-trình).

## Nhánh theo spike

- **D4:** cả hai client thấy ảnh → chỉ trả `Image`, **không có code fallback**. Client nào không thấy → thêm biến môi trường `LRSM_IMAGE_FALLBACK=1` (đặt trong config của client đó ở README): `view_current`/`compare` trả thêm đường dẫn JPEG (`fallback_path`) trong text; file giữ tới khi tool kế tiếp chạy.
- **D10:** nếu dòng 100 KB bị cắt → server từ chối gửi request > giới hạn đo được (ảnh luôn đi bằng đường dẫn).
- **D9:** server không giữ bản sao bảng key; lấy từ `ping`. Fake plugin đọc cùng file `keys.json` của plugin.

## Files / modules

- `server/src/lr_style_mcp/{__main__.py, server.py, bridge.py}`, `imaging.py` (thêm `compose_side_by_side`)
- `server/tests/{conftest.py, fake_plugin.py, test_bridge.py, test_server_tools.py}`

## Dependencies

Phase 02 (dấu vân tay), phase 04 (giao thức). Fake plugin có thể viết song song với phase 04 vì giao thức đã cố định trong file phase 04.

## Acceptance criteria

`pytest server/tests -q` (fake) và `pytest server/tests -m lr -q` (LR thật, catalog thử):
- [ ] `conftest.py`: đặt `LRSM_BRIDGE_FILE` ra ngoài `tmp_path` rồi chạy `pytest` không `-m lr` → test fail ngay ở guard.
- [ ] `wrong_token` → tool trả `UNAUTHORIZED`, settings trong backend không đổi (#8); `catalog_not_allowed` → `CATALOG_NOT_ALLOWED`.
- [ ] `port_taken` → server đọc cổng mới từ `bridge.json` và nối được (#21).
- [ ] `delay_readback_s=2` → `lr_set_settings` chờ và trả trạng thái đúng; `delay_readback_s=4` → `READBACK_TIMEOUT`, không render (#6).
- [ ] `partial_apply` → kết quả tool liệt kê key thất bại và trạng thái hiện tại = readback (#5).
- [ ] `bridge.set_settings({"Exposure2012": 0.123456})` → giá trị gửi đi đã làm tròn theo step; `ToneCurvePV2012` lẻ → từng phần tử được làm tròn, readback lệch < step/2 ở mỗi phần tử thì coi là khớp; `lr_set_settings({"MaskGroupBasedCorrections": ...})` → `UNKNOWN_KEY`, không có lệnh nào tới backend.
- [ ] `is_raw=false` + `Temperature=5500` → `WRONG_KEY_FAMILY` (#16).
- [ ] PV: test bảng — mọi chuỗi PV chấp nhận của D9 → cho chạy; chuỗi PV cũ từ dump D9 và chuỗi lạ → `OLD_PROCESS_VERSION`, không có `set` nào tới backend (#17).
- [ ] Không có plugin → `lr_status` trả `LR_NOT_CONNECTED` có hint trong ≤ 2 s (#22); `restart()` fake giữa hai lệnh → lệnh sau thành công (#23).
- [ ] Hai tool ghi gọi đồng thời → một cái `BUSY` (#24). Hai client `bridge.py` (giả lập hai MCP server) nối cùng một fake plugin, client hai gửi khi client một đang chờ render → client một nhận kết quả không bị ảnh hưởng; client hai nhận `LR_BUSY` (từ `BUSY` hoặc lỗi kết nối, theo hành vi D10 mà fake mô phỏng).
- [ ] `compare` trả đúng 1 image block + 1 text JSON; ảnh ghép cạnh dài ≤ 1024 px, file ≤ 200 KB.
- [ ] Đường dẫn mẫu và thư mục temp có tiếng Việt đi qua socket đúng (#10).
- [ ] File tạm cũ trong thư mục temp bị xoá khi server khởi động (#30).
- [ ] stdout chỉ chứa giao thức MCP (test: chạy server bằng subprocess, gửi `initialize`, mọi dòng stdout parse được là JSON-RPC).
- [ ] `-m lr`: `lr_status`, `view_current`, `compare` chạy, mỗi lệnh ≤ 5 s (NFR); các dòng của phase 04 đạt lại.

## Risks / open questions

- `MCPServer` API v2 có thể khác tài liệu cũ; viết theo tài liệu migration, pin `<3`.
- Huỷ tool call từ client (`notifications/cancelled`) phải tới được task dưới dạng huỷ của anyio; phase 07 dựa vào điều này. Kiểm sớm ở đây trong test (huỷ `view_current` đang chờ `render_delay_s`), không đăng ký tool giả.
- Test `-m lr` cần người dùng thao tác (đổi ảnh, mở catalog khác); test in hướng dẫn và chờ Enter, bỏ qua (`skip`) nếu không có TTY.
