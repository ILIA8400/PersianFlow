using System;
using System.IO;
using System.Diagnostics;
using System.Windows.Forms;

class Launcher {
    [STAThread]
    static void Main(string[] args) {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string flags = Array.IndexOf(args, "--tray") >= 0 ? " --tray" : "";
        try {
            var start = new ProcessStartInfo(Path.Combine(root, @"runtime\pythonw.exe"),
                @"-E -s -B desktop\main.py" + flags);
            start.WorkingDirectory = root;
            start.UseShellExecute = false;
            Process.Start(start);
        } catch (Exception e) { MessageBox.Show(e.Message, "PersianFlow"); }
    }
}
