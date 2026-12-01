using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;

// Independent target application. Recognition and screen automation live outside it.
internal sealed class ArchiveForm : Form
{
    private static readonly Color Green = Color.FromArgb(24, 88, 70), Canvas = Color.FromArgb(244, 246, 242), Ink = Color.FromArgb(29, 42, 39);
    private readonly ArchiveApi api;
    private readonly Panel sidebar = new Panel(), content = new Panel();
    private readonly ToolStripStatusLabel status = new ToolStripStatusLabel();
    private readonly Button casesButton;
    private Dictionary<string, object> state = new Dictionary<string, object>();
    private bool busy;
    private int cardId, previewDocument, pageNumber = 1, pageCount = 1;
    private TextBox fio, birthDate, willDate, registryNumber, filePath;
    private CheckBox absent;
    private Button saveButton, chooseButton, previousPage, nextPage;
    private PictureBox picture;
    private Label pageLabel;

    public ArchiveForm(string root, string database)
    {
        api = new ArchiveApi(root, database);
        Name = "WillArchive"; Text = "Электронный архив"; AccessibleName = Text;
        Font = new Font("Segoe UI", 10); ForeColor = Ink; BackColor = Canvas;
        AutoScaleMode = AutoScaleMode.Dpi; ClientSize = new Size(1320, 840); MinimumSize = new Size(1160, 780);
        StartPosition = FormStartPosition.CenterScreen; KeyPreview = true;
        sidebar.Dock = DockStyle.Left; sidebar.Width = 205; sidebar.BackColor = Green;
        sidebar.Controls.Add(new Label { Text = "Электронный\nархив", Font = new Font(Font.FontFamily, 16, FontStyle.Bold), ForeColor = Color.White, Location = new Point(20, 30), AutoSize = true });
        casesButton = Button("nav_cases", "Дела", delegate { Run(async delegate { await ReloadState(); ShowList(); }); });
        casesButton.SetBounds(16, 145, 173, 44); sidebar.Controls.Add(casesButton);
        sidebar.Controls.Add(new Label { Text = "Учебный макет\nэлектронного архива", ForeColor = Color.FromArgb(215, 232, 219), AutoSize = true, Location = new Point(23, 710), Anchor = AnchorStyles.Left | AnchorStyles.Bottom });
        content.Dock = DockStyle.Fill; content.Padding = new Padding(24);
        StatusStrip strip = new StatusStrip(); strip.Items.Add(status); status.Text = "Открытие архива…";
        Controls.Add(content); Controls.Add(sidebar); Controls.Add(strip);
        Shown += delegate { Run(async delegate { await api.Start(); await ReloadState(); ShowList(); status.Text = "Готово"; }); };
        FormClosing += delegate(object sender, FormClosingEventArgs e) {
            if (busy && MessageBox.Show(this, "Идёт сохранение или открытие скана. Закрыть архив?", Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) e.Cancel = true;
        };
        KeyDown += delegate(object sender, KeyEventArgs e) {
            if (busy) return;
            if (e.Control && e.KeyCode == Keys.N) { ShowEditor(null); e.SuppressKeyPress = true; }
            else if (e.Control && e.KeyCode == Keys.S && saveButton != null && !saveButton.IsDisposed) { saveButton.PerformClick(); e.SuppressKeyPress = true; }
            else if (e.Control && e.KeyCode == Keys.O && chooseButton != null && !chooseButton.IsDisposed) { chooseButton.PerformClick(); e.SuppressKeyPress = true; }
            else if (e.KeyCode == Keys.F5) { Run(async delegate { await ReloadState(); ShowList(); }); e.SuppressKeyPress = true; }
            else if (e.KeyCode == Keys.Escape) { ShowList(); e.SuppressKeyPress = true; }
        };
    }

    private async void Run(Func<Task> action)
    {
        if (busy) return;
        busy = true; sidebar.Enabled = false; content.Enabled = false; UseWaitCursor = true;
        try { await action(); }
        catch (Exception error) { if (!IsDisposed) { status.Text = "Ошибка: " + error.Message; MessageBox.Show(this, error.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning); } }
        finally { busy = false; if (!IsDisposed) { sidebar.Enabled = true; content.Enabled = true; UseWaitCursor = false; } }
    }

    private async Task ReloadState()
    {
        state = await api.Json("/api/state");
        casesButton.Text = "Дела · " + Cards().Count;
    }
    private List<Dictionary<string, object>> Cards() { return Data.Rows(Data.Get(state, "cards")); }
    private Dictionary<string, object> Document(int id) { return Data.Rows(Data.Get(state, "documents")).FirstOrDefault(d => Data.Id(d, "id") == id); }

    private static Button Button(string id, string text, EventHandler action, bool primary = false)
    {
        Button result = new Button { Name = id, AccessibleName = text, Text = text, AutoSize = true, MinimumSize = new Size(100, 36), Padding = new Padding(10, 3, 10, 3), FlatStyle = FlatStyle.Flat, BackColor = primary ? Green : Color.White, ForeColor = primary ? Color.White : Ink };
        result.FlatAppearance.BorderColor = Color.FromArgb(210, 222, 213); result.Click += action; return result;
    }

    private TableLayoutPanel Page(string title, string subtitle)
    {
        foreach (Control control in content.Controls.Cast<Control>().ToArray()) control.Dispose();
        content.Controls.Clear(); saveButton = null; chooseButton = null;
        TableLayoutPanel page = new TableLayoutPanel { Dock = DockStyle.Fill, RowCount = 3, ColumnCount = 1 };
        page.RowStyles.Add(new RowStyle(SizeType.Absolute, 86)); page.RowStyles.Add(new RowStyle(SizeType.Absolute, 50)); page.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        Panel header = new Panel { Dock = DockStyle.Fill };
        header.Controls.Add(new Label { Text = title, AutoSize = true, Font = new Font(Font.FontFamily, 23, FontStyle.Bold), Location = new Point(0, 0) });
        header.Controls.Add(new Label { Text = subtitle, AutoSize = true, ForeColor = Color.FromArgb(82, 99, 93), Location = new Point(2, 54) });
        page.Controls.Add(header, 0, 0); content.Controls.Add(page); return page;
    }

    private FlowLayoutPanel Toolbar() { return new FlowLayoutPanel { Dock = DockStyle.Fill, WrapContents = false, Padding = new Padding(0), Margin = new Padding(0) }; }

    private void ShowList()
    {
        TableLayoutPanel page = Page("Дела", "Электронный архив завещаний");
        FlowLayoutPanel tools = Toolbar();
        DataGridView grid = new DataGridView { Name = "case_list", AccessibleName = "Список дел", Dock = DockStyle.Fill, ReadOnly = true, AllowUserToAddRows = false, AllowUserToDeleteRows = false, AllowUserToResizeRows = false, MultiSelect = false, SelectionMode = DataGridViewSelectionMode.FullRowSelect, AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill, BackgroundColor = Color.White, BorderStyle = BorderStyle.None, RowHeadersVisible = false, ColumnHeadersHeight = 42, EnableHeadersVisualStyles = false };
        grid.RowTemplate.Height = 48; grid.ColumnHeadersDefaultCellStyle.BackColor = Color.FromArgb(232, 239, 232);
        grid.DefaultCellStyle.SelectionBackColor = Color.FromArgb(219, 235, 223); grid.DefaultCellStyle.SelectionForeColor = Ink; grid.DefaultCellStyle.Padding = new Padding(6);
        grid.Columns.Add("id", "Дело №"); grid.Columns.Add("fio", "Завещатель"); grid.Columns.Add("will_date", "Дата составления"); grid.Columns.Add("number", "Реестровый номер"); grid.Columns.Add("scan", "Скан");
        grid.Columns[0].FillWeight = 45; grid.Columns[1].FillWeight = 170; grid.Columns[2].FillWeight = 85; grid.Columns[3].FillWeight = 120; grid.Columns[4].FillWeight = 70;
        foreach (DataGridViewColumn column in grid.Columns) column.SortMode = DataGridViewColumnSortMode.NotSortable;
        Action open = delegate {
            if (grid.CurrentRow == null) return;
            Dictionary<string, object> row = Data.Dict(grid.CurrentRow.Tag);
            Run(async delegate { ShowEditor(row); if (previewDocument > 0) await Preview(); });
        };
        tools.Controls.Add(Button("open_case", "Открыть дело", delegate { open(); }));
        tools.Controls.Add(Button("new_case", "Создать новое дело", delegate { ShowEditor(null); }, true));
        tools.Controls.Add(Button("refresh", "Обновить", delegate { Run(async delegate { await ReloadState(); ShowList(); status.Text = "Список обновлён"; }); }));
        TextBox search = new TextBox { Name = "search_cases", AccessibleName = "Поиск дела", Width = 260, Margin = new Padding(16, 6, 0, 0) };
        tools.Controls.Add(new Label { Text = "Поиск:", AutoSize = true, Margin = new Padding(18, 10, 0, 0) }); tools.Controls.Add(search);
        Action populate = delegate {
            string query = search.Text.Trim(); grid.Rows.Clear();
            foreach (Dictionary<string, object> card in Cards())
            {
                Dictionary<string, object> fields = Data.Dict(Data.Get(card, "fields"));
                string line = Data.Id(card, "id") + " " + Data.Str(fields, "fio") + " " + Data.Str(fields, "number");
                if (query.Length > 0 && line.IndexOf(query, StringComparison.CurrentCultureIgnoreCase) < 0) continue;
                int index = grid.Rows.Add(Data.Id(card, "id"), Data.Str(fields, "fio"), Data.Str(fields, "will_date"), Data.Str(fields, "number"), Data.Id(card, "document") > 0 ? "Прикреплён" : "Нет скана");
                grid.Rows[index].Tag = card;
            }
        };
        search.TextChanged += delegate { populate(); }; populate();
        grid.CellDoubleClick += delegate(object sender, DataGridViewCellEventArgs e) { if (e.RowIndex >= 0) open(); };
        page.Controls.Add(tools, 0, 1); page.Controls.Add(grid, 0, 2);
    }

    private TextBox Field(Panel panel, string id, string label, string value, ref int y, int tab)
    {
        panel.Controls.Add(new Label { Text = label, AutoSize = true, Location = new Point(16, y) }); y += 24;
        TextBox box = new TextBox { Name = id, AccessibleName = label, Text = value, Location = new Point(16, y), Width = 422, Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right, TabIndex = tab, MaxLength = 100 };
        panel.Controls.Add(box); y += 43; return box;
    }

    private void ShowEditor(Dictionary<string, object> card)
    {
        cardId = card == null ? 0 : Data.Id(card, "id");
        Dictionary<string, object> saved = card == null ? null : Document(Data.Id(card, "document"));
        previewDocument = saved == null ? 0 : Data.Id(saved, "id"); pageNumber = 1;
        pageCount = Math.Max(1, Data.Id(Data.Dict(saved == null ? null : Data.Get(saved, "data")), "pages"));
        Dictionary<string, object> fields = Data.Dict(card == null ? null : Data.Get(card, "fields"));
        TableLayoutPanel page = Page(card == null ? "Новое дело" : "Дело № " + cardId, "Реквизиты дела и скан завещания");
        FlowLayoutPanel tools = Toolbar(); tools.Controls.Add(Button("back_to_cases", "К списку дел", delegate { ShowList(); }));
        if (saved != null)
        {
            int doc = previewDocument; string filename = Data.Str(saved, "filename");
            tools.Controls.Add(Button("save_pdf", "Сохранить PDF", delegate {
                using (SaveFileDialog dialog = new SaveFileDialog { Filter = "Документ PDF (*.pdf)|*.pdf", FileName = filename, AddExtension = true, DefaultExt = "pdf" })
                    if (dialog.ShowDialog(this) == DialogResult.OK)
                    {
                        string destination = dialog.FileName;
                        Run(async delegate { byte[] bytes = await api.Bytes("/api/scan/" + doc + "/download"); File.WriteAllBytes(destination, bytes); status.Text = "PDF сохранён: " + destination; });
                    }
            }));
        }
        page.Controls.Add(tools, 0, 1);
        SplitContainer split = new SplitContainer { Dock = DockStyle.Fill, FixedPanel = FixedPanel.Panel1, SplitterWidth = 12 };
        split.Size = new Size(1000, 640); split.Panel1MinSize = 440; split.Panel2MinSize = 280; split.SplitterDistance = 470;
        split.Panel1.BackColor = Color.White; split.Panel1.AutoScroll = true; split.Panel2.BackColor = Color.FromArgb(226, 232, 226);
        page.Controls.Add(split, 0, 2);
        Panel form = new Panel { Width = 456, Height = 590, Dock = DockStyle.Top, BackColor = Color.White }; split.Panel1.Controls.Add(form);
        int y = 15;
        fio = Field(form, "fio", "ФИО", Data.Str(fields, "fio"), ref y, 0);
        birthDate = Field(form, "birth_date", "Дата рождения · ДД.ММ.ГГГГ", Data.Str(fields, "birth_date") == "None" ? "" : Data.Str(fields, "birth_date"), ref y, 1);
        absent = new CheckBox { Name = "birth_date_absent", AccessibleName = "Дата рождения отсутствует", Text = "Дата рождения отсутствует", AutoSize = true, Location = new Point(16, y - 6), TabIndex = 2, Checked = Data.Str(fields, "birth_date") == "None" };
        birthDate.Enabled = !absent.Checked; absent.CheckedChanged += delegate { birthDate.Enabled = !absent.Checked; if (absent.Checked) birthDate.Clear(); }; form.Controls.Add(absent); y += 27;
        willDate = Field(form, "will_date", "Дата составления · ДД.ММ.ГГГГ", Data.Str(fields, "will_date"), ref y, 3);
        registryNumber = Field(form, "number", "Реестровый номер", Data.Str(fields, "number"), ref y, 4);
        filePath = Field(form, "pdf_path", "Путь к PDF", "", ref y, 5); filePath.MaxLength = 32767; filePath.Enabled = saved == null;
        FlowLayoutPanel files = new FlowLayoutPanel { Location = new Point(12, y - 4), Size = new Size(430, 45), Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right, TabIndex = 6 };
        chooseButton = Button("choose_pdf", "Выбрать PDF", delegate {
            using (OpenFileDialog dialog = new OpenFileDialog { Filter = "Документ PDF (*.pdf)|*.pdf", Title = "Выберите скан завещания", CheckFileExists = true, Multiselect = false })
                if (dialog.ShowDialog(this) == DialogResult.OK) { filePath.Text = dialog.FileName; pageNumber = 1; Run(Preview); }
        });
        chooseButton.Enabled = saved == null; files.Controls.Add(chooseButton);
        files.Controls.Add(Button("preview_pdf", "Просмотреть скан", delegate { pageNumber = 1; Run(Preview); })); form.Controls.Add(files); y += 47;
        if (saved != null) { form.Controls.Add(new Label { Text = "Скан: " + Data.Str(saved, "filename"), AutoEllipsis = true, Location = new Point(16, y), Size = new Size(420, 24) }); y += 31; }
        saveButton = Button("save_case", "Сохранить дело", delegate { Run(Save); }, true); saveButton.Location = new Point(16, y); saveButton.TabIndex = 7; form.Controls.Add(saveButton);
        BuildPreview(split.Panel2);
        BeginInvoke((Action)delegate { if (!fio.IsDisposed) fio.Focus(); });
    }

    private void BuildPreview(Panel panel)
    {
        picture = new PictureBox { Name = "scan_page", AccessibleName = "Полная страница скана", Dock = DockStyle.Fill, SizeMode = PictureBoxSizeMode.Zoom, BackColor = Color.FromArgb(226, 232, 226) };
        picture.Disposed += delegate(object sender, EventArgs e) { PictureBox box = (PictureBox)sender; if (box.Image != null) box.Image.Dispose(); };
        FlowLayoutPanel navigation = new FlowLayoutPanel { Dock = DockStyle.Top, Height = 50, Padding = new Padding(8, 4, 0, 0) };
        previousPage = Button("previous_page", "Предыдущая", delegate { pageNumber--; Run(Preview); }); previousPage.Enabled = false;
        nextPage = Button("next_page", "Следующая", delegate { pageNumber++; Run(Preview); }); nextPage.Enabled = pageCount > 1;
        pageLabel = new Label { Name = "page_number", Text = "Страница " + pageNumber + " / " + pageCount, AutoSize = true, Margin = new Padding(8, 10, 8, 0) };
        navigation.Controls.Add(previousPage); navigation.Controls.Add(pageLabel); navigation.Controls.Add(nextPage); panel.Controls.Add(picture); panel.Controls.Add(navigation);
    }

    private byte[] SelectedPdf()
    {
        string path = filePath.Text.Trim().Trim('"');
        if (path.Length == 0 || !File.Exists(path)) throw new InvalidOperationException("Выберите существующий PDF.");
        if (!string.Equals(Path.GetExtension(path), ".pdf", StringComparison.OrdinalIgnoreCase)) throw new InvalidOperationException("Выберите файл PDF.");
        FileInfo info = new FileInfo(path);
        if (info.Length == 0 || info.Length > 16 * 1024 * 1024) throw new InvalidOperationException("Допустим PDF размером не более 16 МБ.");
        return File.ReadAllBytes(path);
    }

    private async Task Preview()
    {
        status.Text = "Открытие страницы…";
        byte[] png;
        if (previewDocument > 0) png = await api.Bytes("/api/scan/" + previewDocument + "/page?n=" + pageNumber);
        else
        {
            Dictionary<string, object> result = await api.Json("/api/preview?n=" + pageNumber, pdf: SelectedPdf());
            pageCount = Data.Id(result, "page_count"); png = Convert.FromBase64String(Data.Str(result, "png_base64"));
        }
        using (MemoryStream stream = new MemoryStream(png)) using (Image image = Image.FromStream(stream))
        { Image previous = picture.Image; picture.Image = new Bitmap(image); if (previous != null) previous.Dispose(); }
        pageLabel.Text = "Страница " + pageNumber + " / " + pageCount; previousPage.Enabled = pageNumber > 1; nextPage.Enabled = pageNumber < pageCount;
        status.Text = "Скан открыт · страница " + pageNumber + " из " + pageCount;
    }

    private async Task Save()
    {
        status.Text = "Сохранение дела…";
        Dictionary<string, string> fields = new Dictionary<string, string> { { "fio", fio.Text.Trim() }, { "birth_date", absent.Checked ? "None" : birthDate.Text.Trim() }, { "will_date", willDate.Text.Trim() }, { "number", registryNumber.Text.Trim() } };
        Dictionary<string, object> values = new Dictionary<string, object> { { "fields", fields }, { "card_id", cardId == 0 ? null : (object)cardId } };
        if (previewDocument == 0 && filePath.Text.Trim().Length > 0)
        { values["pdf_base64"] = Convert.ToBase64String(SelectedPdf()); values["filename"] = Path.GetFileName(filePath.Text.Trim().Trim('"')); }
        Dictionary<string, object> result = await api.Json("/api/cards/save", values);
        int selected = Data.Id(result, "card_id"); await ReloadState(); ShowEditor(Cards().First(c => Data.Id(c, "id") == selected));
        if (previewDocument > 0) await Preview();
        status.Text = "Дело № " + selected + " сохранено";
    }

    protected override void Dispose(bool disposing) { if (disposing) api.Dispose(); base.Dispose(disposing); }
}
