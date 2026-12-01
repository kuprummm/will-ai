using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

// Native WinForms controls: ordinary Edit/Button HWNDs for the filling application.
internal static class ArchiveDesktop
{
    [DllImport("user32.dll")] private static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] private static extern bool ShowWindow(IntPtr window, int command);

    [STAThread]
    private static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string db = Path.Combine(root, "archive_demo", "data", "archive.sqlite3");
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--db" && i + 1 < args.Length) db = Path.GetFullPath(args[++i]);
            else { MessageBox.Show("Параметры: --db <путь>", "Электронный архив"); return; }
        }
        string identity;
        using (SHA256 hash = SHA256.Create()) identity = BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(db.ToLowerInvariant()))).Replace("-", "");
        bool first;
        using (Mutex mutex = new Mutex(true, "Local\\WillAIArchive-" + identity, out first))
        {
            if (!first)
            {
                foreach (Process process in Process.GetProcessesByName("WillArchive"))
                    if (process.MainWindowHandle != IntPtr.Zero)
                    { ShowWindow(process.MainWindowHandle, 9); SetForegroundWindow(process.MainWindowHandle); return; }
                return;
            }
            try { using (ArchiveForm form = new ArchiveForm(root, db)) Application.Run(form); }
            catch (Exception error) { MessageBox.Show(error.Message, "Электронный архив — ошибка запуска", MessageBoxButtons.OK, MessageBoxIcon.Error); }
            finally { mutex.ReleaseMutex(); }
        }
    }
}

internal sealed class ArchiveApi : IDisposable
{
    private Process process;
    private HttpClient client;
    private readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 32 * 1024 * 1024 };
    private readonly object logLock = new object();
    private readonly string root, database;
    private StreamWriter log;
    private bool disposed;

    public ArchiveApi(string root, string database)
    { this.root = root; this.database = database; }

    public async Task Start()
    {
        string python = Path.Combine(root, "runtime", "python.exe");
        string server = Path.Combine(root, "archive_demo", "server.py");
        if (!File.Exists(python) || !File.Exists(server)) throw new FileNotFoundException("Сохраните всю папку проекта: не найдены runtime/python.exe или archive_demo/server.py.");
        Directory.CreateDirectory(Path.GetDirectoryName(database));
        log = new StreamWriter(Path.Combine(Path.GetDirectoryName(database), "desktop-" + Process.GetCurrentProcess().Id + ".log"), true, new UTF8Encoding(false));
        log.AutoFlush = true;
        TaskCompletionSource<string> started = new TaskCompletionSource<string>();
        process = new Process();
        process.StartInfo = new ProcessStartInfo {
            FileName = python,
            Arguments = "-B \"" + server + "\" --port 0 --db \"" + database + "\"",
            WorkingDirectory = Path.Combine(root, "archive_demo"), UseShellExecute = false,
            CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        process.StartInfo.EnvironmentVariables["PYTHONUTF8"] = "1";
        process.EnableRaisingEvents = true;
        process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e) {
            if (e.Data == null) return;
            WriteLog(e.Data);
            Match match = Regex.Match(e.Data, @"http://127\.0\.0\.1:\d+/");
            if (match.Success) started.TrySetResult(match.Value);
        };
        process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e) { if (e.Data != null) WriteLog(e.Data); };
        process.Exited += delegate { started.TrySetException(new IOException("Служба архива завершилась. Подробности находятся в desktop-*.log рядом с базой.")); };
        process.Start(); process.BeginOutputReadLine(); process.BeginErrorReadLine();
        if (await Task.WhenAny(started.Task, Task.Delay(30000)) != started.Task) throw new TimeoutException("Служба архива не запустилась за 30 секунд. Проверьте desktop-*.log рядом с базой.");
        string address = await started.Task;
        client = new HttpClient(new HttpClientHandler { UseProxy = false }) { BaseAddress = new Uri(address), Timeout = TimeSpan.FromSeconds(30) };
    }

    private void WriteLog(string line) { lock (logLock) { if (log != null) log.WriteLine(line); } }

    public async Task<Dictionary<string, object>> Json(string path, object value = null, byte[] pdf = null, Dictionary<string, string> headers = null)
    {
        using (HttpRequestMessage request = new HttpRequestMessage(value == null && pdf == null ? HttpMethod.Get : HttpMethod.Post, path))
        {
            if (value != null) request.Content = new StringContent(json.Serialize(value), Encoding.UTF8, "application/json");
            if (pdf != null) request.Content = new ByteArrayContent(pdf);
            request.Headers.Add("X-Archive-Demo", "1");
            if (headers != null) foreach (KeyValuePair<string, string> entry in headers) request.Headers.Add(entry.Key, entry.Value);
            using (HttpResponseMessage response = await client.SendAsync(request).ConfigureAwait(false))
            {
                string body = await response.Content.ReadAsStringAsync().ConfigureAwait(false);
                Dictionary<string, object> result = json.Deserialize<Dictionary<string, object>>(body);
                if (!response.IsSuccessStatusCode) throw new InvalidOperationException(Data.Str(result, "error"));
                return result;
            }
        }
    }

    public async Task<byte[]> Bytes(string path)
    { return await client.GetByteArrayAsync(path).ConfigureAwait(false); }

    public void Dispose()
    {
        if (disposed) return;
        disposed = true;
        if (client != null) client.Dispose();
        if (process != null)
        {
            try { if (!process.HasExited) { process.Kill(); process.WaitForExit(5000); } } catch (InvalidOperationException) { }
            process.Dispose();
        }
        lock (logLock) { if (log != null) { log.Dispose(); log = null; } }
    }
}

internal static class Data
{
    public static Dictionary<string, object> Dict(object value) { return value as Dictionary<string, object> ?? new Dictionary<string, object>(); }
    public static object Get(Dictionary<string, object> value, string key) { object result; return value.TryGetValue(key, out result) ? result : null; }
    public static string Str(Dictionary<string, object> value, string key) { return Convert.ToString(Get(value, key)) ?? ""; }
    public static int Id(Dictionary<string, object> value, string key) { object item = Get(value, key); return item == null ? 0 : Convert.ToInt32(item); }
    public static List<Dictionary<string, object>> Rows(object value)
    {
        List<Dictionary<string, object>> result = new List<Dictionary<string, object>>();
        IEnumerable entries = value as IEnumerable;
        if (entries != null) foreach (object entry in entries) result.Add(Dict(entry));
        return result;
    }
}

