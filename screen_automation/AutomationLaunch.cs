using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class AutomationLaunch
{
    [STAThread]
    private static void Main()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        try
        {
            string script = Path.Combine(root, "automation_app.py");
            if (!File.Exists(script)) throw new FileNotFoundException("Сохраните папку программы целиком: не найден automation_app.py");
            Process.Start(new ProcessStartInfo {
                FileName = Path.Combine(root, "runtime", "pythonw.exe"), Arguments = "-B \"" + script + "\"",
                WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true });
        }
        catch (Exception error) { MessageBox.Show(error.Message, "Will AI — автоматизация", MessageBoxButtons.OK, MessageBoxIcon.Error); }
    }
}
