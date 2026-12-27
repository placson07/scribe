// Read-only UIA focused-element password/sensitive-field guard for Nova universal dictation.
// Never clicks, types, modifies focus, alters clipboard, or reads text values.
using System;
using System.Windows.Automation;

class FocusGuard {
    static string Esc(string s) {
        if (s == null) return "";
        return s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", " ").Replace("\n", " ");
    }

    static bool IsSensitiveName(string name) {
        if (string.IsNullOrEmpty(name)) return false;
        string n = name.ToLowerInvariant();
        return n.Contains("password") || n.Contains("passcode") || n.Contains("one-time") ||
               n.Contains("otp") || n.Contains("security code") || n.Contains("cvv") ||
               n.Contains("cvc") || n.Contains("card number") || n.Contains("pin code") ||
               n == "pin" || n.Contains("verification code");
    }

    static int Main() {
        try {
            var el = AutomationElement.FocusedElement;
            if (el == null) {
                Console.WriteLine("{\"safe\":true,\"reason\":\"no_uia_focus_element\",\"is_password\":false,\"pid\":0}");
                return 0;
            }
            var cur = el.Current;
            int pid = cur.ProcessId;
            bool isPw = cur.IsPassword;
            bool enabled = cur.IsEnabled;
            bool isEdit = cur.ControlType == ControlType.Edit;
            string cls = cur.ClassName ?? "";
            string name = cur.Name ?? "";

            if (isPw) {
                Console.WriteLine("{\"safe\":false,\"reason\":\"password_field\",\"is_password\":true,\"pid\":" + pid + "}");
                return 0;
            }
            if (cls.IndexOf("Credential", StringComparison.OrdinalIgnoreCase) >= 0) {
                Console.WriteLine("{\"safe\":false,\"reason\":\"credential_dialog\",\"is_password\":false,\"pid\":" + pid + "}");
                return 0;
            }
            if (isEdit && !enabled) {
                Console.WriteLine("{\"safe\":false,\"reason\":\"disabled_control\",\"is_password\":false,\"pid\":" + pid + "}");
                return 0;
            }
            if (isEdit && name.Length <= 64 && IsSensitiveName(name)) {
                Console.WriteLine("{\"safe\":false,\"reason\":\"sensitive_field_name\",\"is_password\":false,\"pid\":" + pid + "}");
                return 0;
            }
            Console.WriteLine("{\"safe\":true,\"reason\":\"ok\",\"is_password\":false,\"pid\":" + pid + ",\"class\":\"" + Esc(cls) + "\"}");
            return 0;
        } catch (Exception ex) {
            // Fail closed on unexpected UIA error? No — some WebView2/Electron hosts briefly throw during focus settle;
            // report safe=true with warning so elevation/window-class guards still protect credential prompts.
            Console.WriteLine("{\"safe\":true,\"reason\":\"uia_unavailable_" + Esc(ex.GetType().Name) + "\",\"is_password\":false,\"pid\":0}");
            return 0;
        }
    }
}
