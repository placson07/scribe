// Read-only Windows UI Automation inspection probe for desktop apps (Teams, Outlook, Notepad).
// Never types, clicks, modifies focus, alters clipboard, or reads private message contents.
// Returns JSON describing only process/window metadata, control type, and editability flags.
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Automation;

class DesktopUiaProbe {
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern IntPtr OpenProcess(uint access, bool inherit, uint pid);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool CloseHandle(IntPtr h);
    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool OpenProcessToken(IntPtr proc, uint access, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool GetTokenInformation(IntPtr token, int kind, out uint info, int len, out int ret);

    static string IsElevated(int pid) {
        IntPtr h = OpenProcess(0x1000, false, (uint)pid);
        if (h == IntPtr.Zero) return "null";
        IntPtr tok = IntPtr.Zero;
        try {
            if (!OpenProcessToken(h, 8, out tok)) return "null";
            uint val; int ret;
            if (!GetTokenInformation(tok, 20, out val, 4, out ret)) return "null";
            return val != 0 ? "true" : "false";
        } finally {
            if (tok != IntPtr.Zero) CloseHandle(tok);
            CloseHandle(h);
        }
    }

    static string Esc(string s) {
        if (s == null) return "";
        return s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", " ").Replace("\n", " ");
    }

    static int Main(string[] args) {
        string targetProc = args.Length > 0 ? args[0].ToLowerInvariant() : "";
        Console.WriteLine("[");
        bool first = true;
        foreach (var proc in Process.GetProcesses()) {
            try {
                string name = proc.ProcessName.ToLowerInvariant();
                if (!string.IsNullOrEmpty(targetProc)) {
                    if (name != targetProc) continue;
                } else {
                    if (name != "ms-teams" && name != "outlook" && name != "olk" && name != "notepad") continue;
                }
                if (proc.MainWindowHandle == IntPtr.Zero) continue;
                var root = AutomationElement.FromHandle(proc.MainWindowHandle);
                string cls = root.Current.ClassName ?? "";
                string fw = root.Current.FrameworkId ?? "";
                string elev = IsElevated(proc.Id);

                // Count visible edit/document controls WITHOUT reading their text/values
                int editCount = 0;
                bool hasPassword = false;
                bool hasRecipientControl = false;
                try {
                    var cond = new OrCondition(
                        new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit),
                        new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Document)
                    );
                    var found = root.FindAll(TreeScope.Descendants, cond);
                    editCount = found.Count;
                    for (int i = 0; i < Math.Min(found.Count, 40); i++) {
                        if (found[i].Current.IsPassword) hasPassword = true;
                        var n = (found[i].Current.Name ?? "").ToLowerInvariant();
                        if (n == "to" || n.Contains("recipient") || n.Contains("subject")) hasRecipientControl = true;
                    }
                } catch {}

                // Assess whether atomic non-clipboard recipient+caret binding is supported
                string policy = "unsupported-fail-closed";
                string reason = "desktop_uia_cannot_atomically_bind_recipient_and_caret_without_race";
                if (name == "notepad") {
                    if (elev == "true") {
                        policy = "blocked-elevated";
                        reason = "elevation_safeguard_rejects_elevated_process";
                    } else if (elev == "false") {
                        policy = "win32-direct-candidate";
                        reason = "non_elevated_notepad_uses_keys21_direct_sendmessage";
                    }
                } else if (name == "ms-teams" || name == "olk") {
                    reason = "webview2_host_requires_browser_adapter_or_manual_held_draft";
                } else if (name == "outlook") {
                    reason = "classic_outlook_requires_com_or_manual_held_draft_no_blind_sendinput";
                }

                if (!first) Console.WriteLine(",");
                first = false;
                Console.Write(
                    "  {\"process\":\"" + Esc(proc.ProcessName) +
                    "\",\"pid\":" + proc.Id +
                    ",\"class\":\"" + Esc(cls) +
                    "\",\"framework\":\"" + Esc(fw) +
                    "\",\"elevated\":" + elev +
                    ",\"edit_controls\":" + editCount +
                    ",\"has_password\":" + (hasPassword ? "true" : "false") +
                    ",\"has_recipient_hint\":" + (hasRecipientControl ? "true" : "false") +
                    ",\"policy\":\"" + Esc(policy) +
                    "\",\"reason\":\"" + Esc(reason) + "\"}"
                );
            } catch {}
        }
        Console.WriteLine("\n]");
        return 0;
    }
}
