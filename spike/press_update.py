"""Check that the server can bring Lightroom to the front and send Ctrl+Alt+U from the background.

Run it, then within 5 seconds click another window (e.g. Codex). Prints whether the keys were sent.
"""
import ctypes
import time

from lr_style_mcp.server import press_update_ai_settings

print('Bấm vào một cửa sổ khác (ví dụ Codex) trong 5 giây...', flush=True)
time.sleep(5)
user32 = ctypes.windll.user32
title = ctypes.create_unicode_buffer(256)
user32.GetWindowTextW(user32.GetForegroundWindow(), title, 256)
print('cửa sổ đang ở trên cùng:', title.value, flush=True)
print('đã gửi Ctrl+Alt+U vào Lightroom:', press_update_ai_settings(), flush=True)
