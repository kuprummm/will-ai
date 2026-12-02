using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

// Small source patcher for existing installations; never replaces a screen profile.
internal static class NoneFixUpdate
{
    private const string Fix = "none-birth-date-20261202";
    private static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 };
    private const string OldBirth = "    if 'fio' in evidence and values['birth_date']:";
    private const string NewBirth = "    if 'fio' in evidence and values['birth_date'] and values['birth_date'] != 'None':";
    private const string OldLoop = "        for field in FIELDS:\n            if not confirmed[field] or normalize(field, confirmed[field]) != normalize(field, values.get(field)):";
    private const string NewLoop = "        for field in FIELDS:\n            if field == 'birth_date' and canonical(field, values.get(field)) == 'None':\n                # None is an allowed model answer, not an OCR claim about the scan.\n                evidence[field] = {'status': 'skipped', 'reason': 'model_returned_none'}\n                continue\n            if not confirmed[field] or normalize(field, confirmed[field]) != normalize(field, values.get(field)):";

    [STAThread]
    private static int Main(string[] args)
    {
        bool commandLine = args.Length > 0;
        if (commandLine) Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), Utf8) { AutoFlush = true });
        try
        {
            string root = null;
            bool apply = !commandLine;
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--root" && i + 1 < args.Length) root = args[++i];
                else if (args[i] == "--apply") apply = true;
                else if (args[i] != "--check") throw new ArgumentException("Parameters: --root <WillAI folder> --check|--apply");
            }
            if (!commandLine)
            {
                Application.EnableVisualStyles();
                MessageBox.Show("Поправка: если модель вернула None для даты рождения, проверка её отсутствия по OCR пропускается.\n\nЗакройте Will AI перед обновлением. Затем выберите папку, где находятся WillAI.exe и screen_automation.\n\nКоординаты, настройки, модели, архив и сохранённые сеансы не заменяются.", "Will AI — поправка None", MessageBoxButtons.OK, MessageBoxIcon.Information);
                string candidate = AppDomain.CurrentDomain.BaseDirectory;
                if (IsRoot(candidate)) root = candidate;
                else if (Directory.GetParent(candidate.TrimEnd(Path.DirectorySeparatorChar)) != null && IsRoot(Directory.GetParent(candidate.TrimEnd(Path.DirectorySeparatorChar)).FullName))
                    root = Directory.GetParent(candidate.TrimEnd(Path.DirectorySeparatorChar)).FullName;
                else using (FolderBrowserDialog picker = new FolderBrowserDialog { Description = "Выберите папку WillAI с WillAI.exe и screen_automation", ShowNewFolderButton = false })
                {
                    if (picker.ShowDialog() != DialogResult.OK) return 2;
                    root = picker.SelectedPath;
                }
            }
            if (root == null || !IsRoot(root)) throw new IOException("Не найдена установленная программа: нужны WillAI.exe, runtime/python.exe и screen_automation. Выберите папку программы, а не папку обновления.");
            root = Path.GetFullPath(root);
            Dictionary<string, object> result = Patch(root, apply);
            if (commandLine) Console.WriteLine(Json.Serialize(result));
            else MessageBox.Show((string)result["status"] == "already_installed"
                ? "Поправка уже установлена.\n\nЗапустите WillAI.exe. Координаты и настройки сохранены."
                : "Поправка установлена.\n\nЗапустите WillAI.exe. Если обработка была остановлена, выберите «Продолжить сеанс» и прежний session.json.\n\nНастраивать координаты заново не нужно. Резервные копии и протокол находятся в updates внутри папки WillAI.",
                "Will AI — готово", MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 0;
        }
        catch (Exception error)
        {
            if (commandLine) Console.WriteLine(Json.Serialize(new { status = "error", error = error.Message }));
            else MessageBox.Show(error.Message + "\n\nНе распаковывайте старое полное обновление поверх своей настройки экрана. Передайте эту ошибку своему ИИ.", "Will AI — обновление не выполнено", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static bool IsRoot(string root)
    {
        return File.Exists(Path.Combine(root, "WillAI.exe")) && File.Exists(Path.Combine(root, "runtime", "python.exe"))
            && File.Exists(Path.Combine(root, "screen_automation", "checks.py")) && File.Exists(Path.Combine(root, "screen_automation", "document_checks.py"));
    }

    private static string Edit(string source, string before, string after, string relative)
    {
        string normalized = source.Replace("\r\n", "\n");
        if (normalized.Contains(after)) return source;
        int at = normalized.IndexOf(before, StringComparison.Ordinal);
        if (at < 0 || normalized.IndexOf(before, at + before.Length, StringComparison.Ordinal) >= 0)
            throw new IOException("Неизвестный вариант " + relative + ": нужный фрагмент не найден однозначно. Ни один файл не изменён. Нужна проверка вашим ИИ.");
        string edited = normalized.Substring(0, at) + after + normalized.Substring(at + before.Length);
        return source.Contains("\r\n") ? edited.Replace("\n", "\r\n") : edited;
    }

    private static Dictionary<string, object> Patch(string root, bool apply)
    {
        Dictionary<string, byte[]> replacements = new Dictionary<string, byte[]>();
        Dictionary<string, byte[]> originals = new Dictionary<string, byte[]>();
        Dictionary<string, object> protectedBefore = Protected(root);
        foreach (string relative in new[] { "screen_automation/checks.py", "screen_automation/document_checks.py" })
        {
            string path = Path.Combine(root, relative);
            byte[] original = File.ReadAllBytes(path);
            string source = File.ReadAllText(path, Encoding.UTF8);
            string updated = relative.EndsWith("/checks.py") ? Edit(source, OldLoop, NewLoop, relative) : Edit(source, OldBirth, NewBirth, relative);
            originals[relative] = original;
            if (updated != source)
            {
                byte[] content = Utf8.GetBytes(updated);
                if (original.Length >= 3 && original[0] == 239 && original[1] == 187 && original[2] == 191)
                    content = new byte[] { 239, 187, 191 }.Concat(content).ToArray();
                replacements[relative] = content;
            }
        }
        CheckSyntax(root, replacements);
        // Refresh only the two code hashes if the old delivery manifest is present.
        string manifest = Path.Combine(root, "UPDATE_MANIFEST.json");
        if (replacements.Count > 0 && File.Exists(manifest))
        {
            Dictionary<string, object> parsed = Json.Deserialize<Dictionary<string, object>>(File.ReadAllText(manifest, Encoding.UTF8));
            object entries;
            if (parsed.TryGetValue("files", out entries) && entries is Dictionary<string, object>)
            {
                Dictionary<string, object> fileMap = (Dictionary<string, object>)entries;
                foreach (KeyValuePair<string, byte[]> item in replacements)
                    if (fileMap.ContainsKey(item.Key)) fileMap[item.Key] = new Dictionary<string, object> { { "sha256", Hash(item.Value) }, { "bytes", item.Value.Length } };
                originals["UPDATE_MANIFEST.json"] = File.ReadAllBytes(manifest);
                replacements["UPDATE_MANIFEST.json"] = Utf8.GetBytes(Json.Serialize(parsed));
            }
        }
        Dictionary<string, object> result = new Dictionary<string, object> {
            { "fix", Fix }, { "status", replacements.Count == 0 ? "already_installed" : apply ? "installed" : "compatible" },
            { "changed_files", replacements.Keys.ToArray() }, { "protected_before", protectedBefore },
            { "python_syntax", "PASS" }, { "screen_profile_and_settings_unchanged", true }
        };
        if (!apply || replacements.Count == 0) return result;
        string backup = Path.Combine(root, "updates", Fix + "-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(backup);
        foreach (KeyValuePair<string, byte[]> item in replacements)
        {
            string copy = Path.Combine(backup, item.Key);
            Directory.CreateDirectory(Path.GetDirectoryName(copy));
            File.WriteAllBytes(copy, originals[item.Key]);
        }
        List<string> written = new List<string>();
        try
        {
            foreach (KeyValuePair<string, byte[]> item in replacements)
            {
                string path = Path.Combine(root, item.Key);
                // Refuse to overwrite a file another agent edited during preflight.
                if (Hash(File.ReadAllBytes(path)) != Hash(originals[item.Key])) throw new IOException("Файл изменился во время обновления: " + item.Key);
                AtomicWrite(path, item.Value);
                written.Add(item.Key);
            }
            Dictionary<string, object> after = Protected(root);
            if (Json.Serialize(protectedBefore) != Json.Serialize(after)) throw new IOException("Настройки экрана изменились во время обновления. Код возвращён к прежнему состоянию; проверьте настройки.");
            result["protected_after"] = after;
            result["new_code_sha256"] = replacements.ToDictionary(p => p.Key, p => Hash(p.Value));
            result["backup"] = "updates/" + Path.GetFileName(backup);
            File.WriteAllText(Path.Combine(backup, "update-result.json"), Json.Serialize(result), Utf8);
            return result;
        }
        catch
        {
            foreach (string relative in written) AtomicWrite(Path.Combine(root, relative), originals[relative]);
            throw;
        }
    }

    private static void AtomicWrite(string path, byte[] bytes)
    {
        string temporary = path + ".none-fix-" + Guid.NewGuid().ToString("N");
        File.WriteAllBytes(temporary, bytes);
        try { File.Replace(temporary, path, null); }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }

    private static Dictionary<string, object> Protected(string root)
    {
        Dictionary<string, object> result = new Dictionary<string, object>();
        foreach (string relative in new[] { "settings.json", "screen_automation/archive_screen_profile.json", "screen_automation/screen_driver.py", "WillAI.exe", "WillArchive.exe" })
        {
            string path = Path.Combine(root, relative);
            result[relative] = File.Exists(path) ? Hash(File.ReadAllBytes(path)) : null;
        }
        return result;
    }

    private static string Hash(byte[] bytes)
    {
        using (SHA256 algorithm = SHA256.Create()) return BitConverter.ToString(algorithm.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
    }

    private static void CheckSyntax(string root, Dictionary<string, byte[]> replacements)
    {
        if (replacements.Count == 0) return;
        ProcessStartInfo start = new ProcessStartInfo {
            FileName = Path.Combine(root, "runtime", "python.exe"),
            Arguments = "-B -c \"import ast,json,sys; [ast.parse(s.lstrip(chr(65279)),filename=n) for n,s in json.load(sys.stdin).items()]\"",
            WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardErrorEncoding = Encoding.UTF8
        };
        start.EnvironmentVariables["PYTHONUTF8"] = "1";
        using (Process process = Process.Start(start))
        {
            byte[] input = Utf8.GetBytes(Json.Serialize(replacements.ToDictionary(p => p.Key, p => Utf8.GetString(p.Value))));
            process.StandardInput.BaseStream.Write(input, 0, input.Length);
            process.StandardInput.Close();
            string error = process.StandardError.ReadToEnd();
            process.WaitForExit();
            if (process.ExitCode != 0) throw new IOException("Проверка Python не пройдена. Файлы не изменены. " + error);
        }
    }
}
