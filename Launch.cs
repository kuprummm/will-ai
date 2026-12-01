using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class Launch
{
    [STAThread]
    private static void Main()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, "runtime", "pythonw.exe");
        string script = Path.Combine(root, "automation_app.py");
        try
        {
            if (!File.Exists(python) || !File.Exists(script))
                throw new FileNotFoundException("Не найдены runtime/pythonw.exe или automation_app.py. Сохраните всю папку WillAI целиком.");
            Process.Start(new ProcessStartInfo
            {
                FileName = python,
                Arguments = "\"" + script + "\"",
                WorkingDirectory = root,
                UseShellExecute = false,
                CreateNoWindow = true
            });
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "Will AI — ошибка запуска", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
