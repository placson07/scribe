// Unintegrated fixture-only UI Automation experiment. Field content is read in memory to hash, never logged.
using System;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Windows.Automation;
using System.Windows.Automation.Text;

internal static class NovaTargetProbe {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] static extern uint GetClipboardSequenceNumber();
    private static int[] id;
    private static int pid;
    private static IntPtr foreground;
    private static TextPatternRange caret;
    private static byte[] fingerprint;
    private static volatile bool invalid;
    private static long generation;

    private static bool FixtureForeground() {
        int allowed;uint fgPid;
        GetWindowThreadProcessId(GetForegroundWindow(),out fgPid);
        return Environment.GetEnvironmentVariable("NOVA_PROBE_TEST")=="1" &&
            int.TryParse(Environment.GetEnvironmentVariable("NOVA_FIXTURE_PID"),out allowed) && fgPid==allowed;
    }
    private static AutomationElement Focused() {
        if(!FixtureForeground())return null;
        var e=AutomationElement.FocusedElement;
        if(e==null)return null;
        int fixturePid;
        if(!int.TryParse(Environment.GetEnvironmentVariable("NOVA_FIXTURE_PID"),out fixturePid) || e.Current.ProcessId!=fixturePid || !FixtureForeground())return null;
        object password=e.GetCurrentPropertyValue(AutomationElement.IsPasswordProperty,true);
        if(!(password is bool) || (bool)password || !e.Current.IsEnabled || !e.Current.HasKeyboardFocus) return null;
        uint fgPid;GetWindowThreadProcessId(GetForegroundWindow(),out fgPid);
        if(fgPid!=e.Current.ProcessId)return null;
        if(e.Current.ControlType!=ControlType.Edit && e.Current.ControlType!=ControlType.Document) return null;
        object value, text;
        if(!e.TryGetCurrentPattern(ValuePattern.Pattern,out value) || ((ValuePattern)value).Current.IsReadOnly) return null;
        if(!e.TryGetCurrentPattern(TextPattern.Pattern,out text)) return null;
        var ranges=((TextPattern)text).GetSelection();
        if(ranges==null || ranges.Length!=1 || ranges[0].CompareEndpoints(TextPatternRangeEndpoint.Start,ranges[0],TextPatternRangeEndpoint.End)!=0) return null;
        return e;
    }
    private static TextPatternRange GetCaret(AutomationElement e) {
        return ((TextPattern)e.GetCurrentPattern(TextPattern.Pattern)).GetSelection()[0];
    }
    private static byte[] Fingerprint(AutomationElement e) {
        string value=((ValuePattern)e.GetCurrentPattern(ValuePattern.Pattern)).Current.Value;
        if(value==null||value.Length>1000000)throw new InvalidOperationException();
        using(var hash=SHA256.Create())return hash.ComputeHash(Encoding.UTF8.GetBytes(value));
    }
    private static string Capture() {
        long captureGeneration=System.Threading.Interlocked.Increment(ref generation);
        Automation.RemoveAllEventHandlers();
        id=null;caret=null;fingerprint=null;invalid=true;
        var e=Focused(); if(e==null)return "unsupported";
        id=e.GetRuntimeId();pid=e.Current.ProcessId;foreground=GetForegroundWindow();caret=GetCaret(e).Clone();fingerprint=Fingerprint(e);
        invalid=false;
        AutomationFocusChangedEventHandler focusChanged=(sender,args)=>{if(System.Threading.Interlocked.Read(ref generation)==captureGeneration)invalid=true;};
        AutomationEventHandler textChanged=(sender,args)=>{if(System.Threading.Interlocked.Read(ref generation)==captureGeneration)invalid=true;};
        Automation.AddAutomationFocusChangedEventHandler(focusChanged);
        Automation.AddAutomationEventHandler(TextPattern.TextChangedEvent,e,TreeScope.Element,textChanged);
        Automation.AddAutomationEventHandler(TextPattern.TextSelectionChangedEvent,e,TreeScope.Element,textChanged);
        if(Check()!="same")return "changed";
        return foreground==IntPtr.Zero ? "unsupported" : "ready";
    }
    private static string Check() {
        if(invalid||id==null||caret==null||GetForegroundWindow()!=foreground){invalid=true;return "changed";}
        var e=Focused(); if(e==null||e.Current.ProcessId!=pid||!e.GetRuntimeId().SequenceEqual(id)||!Fingerprint(e).SequenceEqual(fingerprint)){invalid=true;return "changed";}
        var now=GetCaret(e);
        bool same=now.CompareEndpoints(TextPatternRangeEndpoint.Start,caret,TextPatternRangeEndpoint.Start)==0 &&
                  now.CompareEndpoints(TextPatternRangeEndpoint.End,caret,TextPatternRangeEndpoint.End)==0;
        if(!same)invalid=true;
        return same ? "same" : "changed";
    }
    private static string Inspect() {
        if(!FixtureForeground())return "blocked";
        var e=AutomationElement.FocusedElement; if(e==null)return "none";
        int fixturePid;
        if(!int.TryParse(Environment.GetEnvironmentVariable("NOVA_FIXTURE_PID"),out fixturePid) || e.Current.ProcessId!=fixturePid || !FixtureForeground())return "blocked";
        object a,b;
        bool vp=e.TryGetCurrentPattern(ValuePattern.Pattern,out a);
        bool tp=e.TryGetCurrentPattern(TextPattern.Pattern,out b);
        uint foregroundPid; GetWindowThreadProcessId(GetForegroundWindow(),out foregroundPid);
        var selections=tp?((TextPattern)b).GetSelection():null;
        return "enabled="+e.Current.IsEnabled+" password="+e.Current.IsPassword+
               " keyboard="+e.Current.HasKeyboardFocus+" edit="+(e.Current.ControlType==ControlType.Edit)+
               " document="+(e.Current.ControlType==ControlType.Document)+" value="+vp+
               " readonly="+(vp?((ValuePattern)a).Current.IsReadOnly:true)+" text="+tp+
               " selections="+(selections==null?-1:selections.Length)+" foreground_process="+(foregroundPid==e.Current.ProcessId);
    }
    [STAThread] static void Main() {
        string cmd;
        while((cmd=Console.ReadLine())!=null) {
            try { Console.WriteLine(cmd=="capture"?Capture():cmd=="check"?Check():cmd=="inspect"?Inspect():cmd=="clipboard-seq"?GetClipboardSequenceNumber().ToString():"invalid"); }
            catch { invalid=true;id=null;caret=null;fingerprint=null;Console.WriteLine("unavailable"); }
        }
    }
}



