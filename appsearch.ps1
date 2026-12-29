# -Text: type into an app's own search box and read it back. -Click: click a control by its name.
# No AI involved, so no guessing. Exit 2 = nothing found and nothing touched.
# Uses MSAA: Chromium apps (EA, Steam, Spotify...) show their controls there.
param([string]$App, [string]$Text, [string]$Click, [long]$Window)
$ErrorActionPreference = "Stop"   # a script that half ran must never report success
Add-Type -AssemblyName Accessibility, System.Windows.Forms
Add-Type -ReferencedAssemblies Accessibility @"
using System; using System.Collections.Generic; using System.Runtime.InteropServices; using System.Text; using Accessibility;
public static class Ui {
  delegate bool Each(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr h, Each p, IntPtr l);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(int f, int x, int y, int d, int e);
  [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr v);   // powershell.exe already set the process one
  [StructLayout(LayoutKind.Sequential)] public struct Point { public int X, Y; }
  [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point p);
  [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h, uint f);
  [DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr h);
  [DllImport("user32.dll")] static extern IntPtr MonitorFromWindow(IntPtr h, uint f);
  [DllImport("shcore.dll")] static extern int GetDpiForMonitor(IntPtr m, int type, out uint x, out uint y);
  // an app that does not handle screen scaling reports its controls in unscaled pixels
  // shortcut: assumes the screen starts at 0,0; a second scaled screen needs its origin taken off first
  public static int[] Real(IntPtr top, int[] at) {
    uint x, y, own = GetDpiForWindow(top);
    if (own == 0 || GetDpiForMonitor(MonitorFromWindow(top, 2), 0, out x, out y) != 0) return at;
    return new[] { (int)(at[0] * x / own), (int)(at[1] * x / own) };
  }
  public static bool Over(int x, int y, IntPtr top) { return GetAncestor(WindowFromPoint(new Point { X = x, Y = y }), 2) == top; }
  [DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, int f, int e);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("oleacc.dll")] static extern int AccessibleObjectFromWindow(IntPtr h, uint id, ref Guid g, [MarshalAs(UnmanagedType.IUnknown)] out object o);
  [DllImport("oleacc.dll")] static extern int AccessibleChildren(IAccessible a, int start, int n, [Out, MarshalAs(UnmanagedType.LPArray, SizeParamIndex=2)] object[] kids, out int got);

  public static string Value(object a) { return ((IAccessible)a).get_accValue(0) ?? ""; }
  public static int[] Middle(object a) { int x, y, w, h; ((IAccessible)a).accLocation(out x, out y, out w, out h, 0); return new[] { x + w / 2, y + h / 2 }; }
  public static IAccessible Box(IntPtr top) {
    var windows = new List<IntPtr> { top };
    EnumChildWindows(top, (c, l) => { windows.Add(c); return true; }, IntPtr.Zero);
    foreach (var w in windows) {
      var id = new Guid("618736e0-3c3d-11cf-810c-00aa00389b71"); object o;
      if (AccessibleObjectFromWindow(w, 0xFFFFFFFC, ref id, out o) != 0) continue;
      int left = 4000;
      var found = Walk(o as IAccessible, ref left);
      if (found != null) return found;
    }
    return null;
  }
  public static string Name(object a) { return ((IAccessible)a).get_accName(0) ?? ""; }
  // every visible control with this name; exact names beat ones that only start with it
  public static object[] Named(IntPtr top, string name) {
    var windows = new List<IntPtr> { top };
    EnumChildWindows(top, (c, l) => { windows.Add(c); return true; }, IntPtr.Zero);
    var exact = new List<object>(); var starts = new List<object>(); var seen = new HashSet<string>();
    foreach (var w in windows) {
      var id = new Guid("618736e0-3c3d-11cf-810c-00aa00389b71"); object o;
      if (AccessibleObjectFromWindow(w, 0xFFFFFFFC, ref id, out o) != 0) continue;
      int left = 4000;
      Collect(o as IAccessible, name.ToLower(), exact, starts, seen, ref left);
    }
    return (exact.Count > 0 ? exact : starts).ToArray();
  }
  static void Collect(IAccessible a, string want, List<object> exact, List<object> starts, HashSet<string> seen, ref int left) {
    if (a == null || --left < 0) return;
    try {
      int role = Convert.ToInt32(a.get_accRole(0));
      // menu item, list item, outline item, link, tab, button, check box, radio, drop-down and split buttons
      if (Array.IndexOf(new[] { 12, 34, 36, 30, 37, 43, 44, 45, 56, 57, 62 }, role) >= 0) {
        string called = (a.get_accName(0) ?? "").Trim().ToLower();
        if (called.StartsWith(want) && (Convert.ToInt32(a.get_accState(0)) & 0x18000) == 0) {   // not hidden or off screen
          int x, y, w, h; a.accLocation(out x, out y, out w, out h, 0);
          if (w > 0 && h > 0 && seen.Add(x + "," + y)) (called == want ? exact : starts).Add(a);
        }
      }
      int n = a.accChildCount, got = 0;
      var kids = new object[n];
      if (n > 0) AccessibleChildren(a, 0, n, kids, out got);
      for (int i = 0; i < got; i++) Collect(kids[i] as IAccessible, want, exact, starts, seen, ref left);
    } catch {}
  }
  static IAccessible Walk(IAccessible a, ref int left) {
    if (a == null || --left < 0) return null;
    try {
      // StartsWith: not the hidden "Address and search bar"
      if (Convert.ToInt32(a.get_accRole(0)) == 42 && (a.get_accName(0) ?? "").ToLower().StartsWith("search")) return a;
      int n = a.accChildCount, got = 0;
      var kids = new object[n];
      if (n > 0) AccessibleChildren(a, 0, n, kids, out got);
      for (int i = 0; i < got; i++) { var found = Walk(kids[i] as IAccessible, ref left); if (found != null) return found; }
    } catch {}
    return null;
  }
}
"@
[Ui]::SetThreadDpiAwarenessContext([IntPtr](-4)) | Out-Null   # real pixels on every screen
$names = @{ ea = 'EADesktop'; 'ea app' = 'EADesktop'; steam = 'steamwebhelper'; spotify = 'Spotify' }
$want = if ($names[$App]) { $names[$App] } else { $App }
$found = $null; $box = $null; $hits = @()
foreach ($i in 1..$(if ($Click) { 6 } else { 30 })) {   # a just-opened app takes a while to draw its window
    # a window handle from JARVIS is used as it is: it need not be its process's main window
    $found = if ($Window) { [pscustomobject]@{ MainWindowHandle = [IntPtr]$Window; Id = 0 } }
             else { Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and ($_.ProcessName -eq $want -or $_.MainWindowTitle -eq $App) } | Select-Object -First 1 }
    if ($found) {
        if ($Click) { $hits = @([Ui]::Named($found.MainWindowHandle, $Click)); if ($hits.Count) { break } }
        else { $box = [Ui]::Box($found.MainWindowHandle); if ($box) { break } }
    }
    Start-Sleep -Milliseconds 500
}
if (-not $found) { "I can't find a $App window"; exit 2 }
if ($Click) {
    if (-not $hits.Count) { "I can't see anything called $Click"; exit 2 }
    if ($hits.Count -gt 1) { "there are $($hits.Count) things called $Click, so I did not guess"; exit 1 }
    $name = [Ui]::Name($hits[0])
    # deleting and spending are never done blind; the model path asks first
    if ($name -match '\b(delete|remove|uninstall|erase|format|reset|buy|purchase|pay|order|checkout|subscribe)\b') { "that one deletes or spends, so please click it yourself"; exit 1 }
    $box = $hits[0]
} elseif (-not $box) { "I can't find a search box in $App"; exit 2 }
if ($found.Id) { (New-Object -ComObject WScript.Shell).AppActivate($found.Id) | Out-Null }
if ([Ui]::IsIconic($found.MainWindowHandle)) { [Ui]::ShowWindow($found.MainWindowHandle, 9) | Out-Null }
foreach ($i in 1..10) {   # an app that was just launched can still be taking focus itself
    if ([Ui]::GetForegroundWindow() -eq $found.MainWindowHandle) { break }
    [Ui]::keybd_event(0x12, 0, 0, 0); [Ui]::keybd_event(0x12, 0, 2, 0)   # Windows only lets a window forward after input
    [Ui]::SetForegroundWindow($found.MainWindowHandle) | Out-Null
    Start-Sleep -Milliseconds 500
}
Start-Sleep -Milliseconds 300
if (-not $Click) { [Windows.Forms.SendKeys]::SendWait('{ESC}') }   # closes a picture viewer or menu covering the box
Start-Sleep -Milliseconds 300
$at = [Ui]::Real($found.MainWindowHandle, [Ui]::Middle($box))
# never click whatever else happens to be at that spot
if (-not [Ui]::Over($at[0], $at[1], $found.MainWindowHandle)) { "something is covering it, or it is off screen"; exit 1 }
[Ui]::SetCursorPos($at[0], $at[1]) | Out-Null
if ($Click -and [Ui]::GetForegroundWindow() -ne $found.MainWindowHandle) { "I couldn't bring that window to the front"; exit 1 }
[Ui]::mouse_event(2, 0, 0, 0, 0); [Ui]::mouse_event(4, 0, 0, 0, 0)
if ($Click) { "clicked:$name"; exit 0 }
Start-Sleep -Milliseconds 300
# keys go wherever the focus is, so never send them to some other window
if ([Ui]::GetForegroundWindow() -ne $found.MainWindowHandle) { "I couldn't bring $App to the front"; exit 1 }
[Windows.Forms.SendKeys]::SendWait('^a{DEL}')
[Windows.Forms.SendKeys]::SendWait(($Text -replace '([+^%~(){}\[\]])', '{$1}'))
Start-Sleep -Milliseconds 700
$now = [Ui]::Value($box)
if ($now -ne $Text) { "the $App search box shows '$now'"; exit 1 }
[Windows.Forms.SendKeys]::SendWait('{ENTER}')
"ok"
