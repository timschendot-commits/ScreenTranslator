using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("屏幕实时翻译器")]
[assembly: AssemblyProduct("屏幕实时翻译器")]
[assembly: AssemblyDescription("Offline screen translation · English / 中文")]
[assembly: AssemblyVersion("1.0.0.0")]

internal static class Start {
    [STAThread]
    private static int Main() {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        var runtime = Path.Combine(root, @"runtime\pythonw.exe");
        try {
            if (!File.Exists(Path.Combine(root, "start.pyw")) || !File.Exists(runtime))
                throw new FileNotFoundException("请完整解压后双击启动。\nExtract the entire archive first.");
            var info = new ProcessStartInfo(runtime, "-B -X utf8 start.pyw");
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            using (Process process = Process.Start(info)) {
                if (process.WaitForExit(1800) && process.ExitCode != 0)
                    throw new Exception("启动失败，请确认下载包完整。\nCheck that the runtime and models are present.");
            }
            return 0;
        } catch (Exception exc) {
            MessageBox.Show(exc.Message, "屏幕实时翻译器", MessageBoxButtons.OK,
                            MessageBoxIcon.Error);
            return 1;
        }
    }
}
