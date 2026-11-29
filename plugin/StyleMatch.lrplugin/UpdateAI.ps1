# Press Ctrl+Alt+U (Update AI Settings) in Lightroom Classic. Run by the plugin, so it has Lightroom's privileges
# (a sandboxed MCP server may not send input to Lightroom). Keys are sent only if Lightroom is really in front.
Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class StyleMatchWin {
    public delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc f, IntPtr l);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, IntPtr p);
    [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint a, uint b, bool f);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
    [DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, uint f, UIntPtr e);
    public static IntPtr Find() {
        IntPtr found = IntPtr.Zero;
        EnumWindows((h, l) => {
            var title = new StringBuilder(512);
            GetWindowText(h, title, 512);
            if (found == IntPtr.Zero && IsWindowVisible(h) && title.ToString().Contains("Lightroom Classic")) found = h;
            return true;
        }, IntPtr.Zero);
        return found;
    }
}
"@
$lr = [StyleMatchWin]::Find()
if ($lr -eq [IntPtr]::Zero) { Write-Output 'no-window'; exit 2 }
$front = [StyleMatchWin]::GetForegroundWindow()
$mine = [StyleMatchWin]::GetCurrentThreadId()
$theirs = [StyleMatchWin]::GetWindowThreadProcessId($front, [IntPtr]::Zero)
$attached = $theirs -ne 0 -and $theirs -ne $mine -and [StyleMatchWin]::AttachThreadInput($mine, $theirs, $true)
if ([StyleMatchWin]::IsIconic($lr)) { [void][StyleMatchWin]::ShowWindow($lr, 9) }
[StyleMatchWin]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero)
[StyleMatchWin]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)
[void][StyleMatchWin]::BringWindowToTop($lr)
[void][StyleMatchWin]::SetForegroundWindow($lr)
if ($attached) { [void][StyleMatchWin]::AttachThreadInput($mine, $theirs, $false) }
Start-Sleep -Milliseconds 300
if ([StyleMatchWin]::GetForegroundWindow() -ne $lr) { Write-Output 'not-in-front'; exit 3 }
foreach ($k in 0x11, 0x12, 0x55) { [StyleMatchWin]::keybd_event($k, 0, 0, [UIntPtr]::Zero) }
foreach ($k in 0x55, 0x12, 0x11) { [StyleMatchWin]::keybd_event($k, 0, 2, [UIntPtr]::Zero) }
Write-Output 'sent'
exit 0
