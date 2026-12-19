using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;

public class Frame {
    public string image { get; set; }
    public string labels { get; set; }
    public double time { get; set; }
    public string File { get; set; }
    public string Details;
    public string Root;
    public BitmapImage Thumbnail { get { return Load(136); } }
    public BitmapImage Load(int width) {
        try {
            if (File == null || !History.IsTask(Root,Path.GetDirectoryName(File))
                || !History.PlainFile(File)) return null;
            using (var input = System.IO.File.OpenRead(File)) {
                var image = new BitmapImage();
                image.BeginInit();
                image.CacheOption = BitmapCacheOption.OnLoad;
                image.StreamSource = input;
                image.DecodePixelWidth = width;
                image.EndInit();
                image.Freeze();
                return image;
            }
        } catch (Exception) { return null; }
    }
    public string Stamp { get { return TimeSpan.FromSeconds(time).ToString(@"hh\:mm\:ss\.f"); } }
    public string Caption { get { return Stamp + "     " + (String.IsNullOrEmpty(labels) ? "该帧没有描述" : labels) + (String.IsNullOrEmpty(Details) ? "" : "\n" + Details); } }
}

public class Update {
    public string backend { get; set; }
    public string error { get; set; }
    public int progress { get; set; }
    public int frames { get; set; }
    public double duration { get; set; }
    public string size { get; set; }
    public string summary { get; set; }
    public Frame[] cards { get; set; }
}

public class Provider {
    public string title { get; set; }
    public string provider { get; set; }
    public string url { get; set; }
    public string model { get; set; }
    public string key { get; set; }
    public int limit { get; set; }
    public bool noCache { get; set; }
    public bool speech { get; set; }
    public double interval { get; set; }
}

public class Job : INotifyPropertyChanged {
    string source;
    public string Source {
        get { return source; }
        set {
            source = value;
            Title = value.Substring(Math.Max(value.LastIndexOf('/'),value.LastIndexOf('\\')) + 1);
        }
    }
    public string Title { get; private set; }
    public DateTime Saved;
    public string Output, Error;
    public Provider Profile;
    public bool Cancelled, Failed;
    public Update Data;
    public Process Worker;
    public event PropertyChangedEventHandler PropertyChanged;
    string status = "等待分析";
    public string Status {
        get { return status; }
        set {
            status = value;
            if (PropertyChanged != null) PropertyChanged(this, new PropertyChangedEventArgs("Status"));
        }
    }
    public void Stop() {
        Cancelled = true;
        Status = "已取消";
        try { if (Worker != null && !Worker.HasExited) Worker.Kill(); }
        catch (InvalidOperationException) {}
        catch (Win32Exception) { Status = "正在停止"; }
    }
}

partial class Desktop {
    readonly Window window;
    readonly ListBox jobs, frames;
    readonly string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SemanticVideo", "Results");
    readonly string runtime = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "runtime");
    readonly Queue<Job> queue = new Queue<Job>();
    Job running;
    bool closing;

    T Get<T>(string name) where T : class { return (T)window.FindName(name); }
    Job Selected { get { return (browsing ? historyList : jobs).SelectedItem as Job; } }
    void Show(string name, bool visible) {
        Get<UIElement>(name).Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
    }

    [STAThread]
    public static void Main(string[] args) {
        var app = new Application();
        var ui = new Desktop();
        ui.window.Loaded += delegate { ui.Add(args); };
        app.Run(ui.window);
    }

    readonly string settingsPath;
    Desktop() : this(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "SemanticVideo", "profiles.dat")) {}
    Desktop(string path) {
        settingsPath = path;
        using (var stream = typeof(Desktop).Assembly.GetManifestResourceStream("Main.xaml"))
            window = (Window)XamlReader.Load(stream);
        window.Height = Math.Min(window.Height, SystemParameters.WorkArea.Height);
        jobs = Get<ListBox>("Jobs");
        frames = Get<ListBox>("Frames");
        InitHistory();
        jobs.SelectionChanged += delegate { if (!browsing) Render(); };
        frames.SelectionChanged += delegate {
            var f = frames.SelectedItem as Frame;
            if (f == null) return;
            Get<TextBlock>("Caption").Text = f.Caption;
            var image = f.Load(1024);
            Get<Image>("Preview").Source = image;
            Show("MissingFrame",image == null);
            frames.ScrollIntoView(f);
        };
        Get<Button>("SettingsButton").Click += delegate { Settings().ShowDialog(); };
        Get<Button>("Pick").Click += delegate { Pick(); };
        Get<Button>("Action").Click += delegate {
            Job j = Selected;
            if (j == null) Pick();
            else if (j.Failed || j.Cancelled) Add(new [] {j.Source});
            else { j.Stop(); Render(); }
        };
        Get<Button>("Folder").Click += delegate { Open(root); };
        Get<Button>("Open").Click += delegate { OpenTask(false); };
        Get<Button>("Report").Click += delegate { OpenTask(true); };
        window.PreviewDragOver += delegate(object sender, DragEventArgs e) {
            bool valid = e.Data.GetDataPresent(DataFormats.FileDrop);
            e.Effects = valid ? DragDropEffects.Copy : DragDropEffects.None;
            Get<Border>("Panel").BorderBrush = valid ? Brushes.Aquamarine : Brushes.SlateGray;
            e.Handled = true;
        };
        window.PreviewDragLeave += delegate { ResetBorder(); };
        window.PreviewDrop += delegate(object sender, DragEventArgs e) {
            ResetBorder();
            Import(e.Data);
            e.Handled = true;
        };
        if (File.Exists(settingsPath)) {
            try {
                var saved = Profiles.Read(settingsPath);
                profiles = saved.Items.ToArray();
                active = saved.Active;
                MigrateLocal();
            } catch (Exception) {
                active = 0;
                Get<TextBlock>("Foot").Text = "配置读取失败。已切换离线模式。请检查 Windows 账户或重新设置。";
            }
        }
        if (!File.Exists(settingsPath)) RefreshProfile();
        window.Closing += delegate {
            closing = true;
            if (scan != null) scan.Cancel();
            if (running != null) running.Stop();
            if (localWorker != null && (running == null || running.Worker != localWorker)) {
                StopWorker(localWorker);
                localWorker = null;
            }
        };
    }

    void ResetBorder() { Get<Border>("Panel").BorderBrush = new SolidColorBrush(Color.FromRgb(51,64,81)); }
    void Import(IDataObject data) {
        var paths = data.GetData(DataFormats.FileDrop) as string[];
        if (paths != null) Add(paths);
    }
    void Open(string path) {
        try {
            if (path == root) {
                Directory.CreateDirectory(root);
                if (!History.LocalDirectory(path)) throw new IOException();
            }
            Process.Start(new ProcessStartInfo(path) { UseShellExecute = true }); }
        catch (Exception) { MessageBox.Show(window, "无法打开，请检查结果目录和默认浏览器。\n" + path); }
    }
    void Pick() {
        var dialog = new OpenFileDialog { Multiselect = true, Filter = "视频|*.mp4;*.mov;*.mkv;*.avi;*.webm;*.m4v;*.ts;*.flv;*.wmv;*.mpg;*.mpeg" };
        if (dialog.ShowDialog(window) == true) Add(dialog.FileNames);
    }
    void Add(string[] paths) {
        if (paths.Length == 0) return;
        var config = Current;
        if (config.provider != "bundled") {
            string notice = "将发送压缩采样画面到以下服务，可能产生费用。\n\n" +
                config.url + "\n模型   " + config.model + "\n最多 " + paths.Length + " 段视频，每段不超过 " +
                config.limit + " 帧。每帧一次请求。" +
                (config.speech ? "\n已启用转写。没有同名字幕时还会上传完整音轨到上述服务，可能另计费。" : "\n不发送音频、文件名或完整视频。");
            if (config.url.StartsWith("http:", StringComparison.OrdinalIgnoreCase))
                notice += "\n当前使用 HTTP，画面未经传输加密。";
            if (MessageBox.Show(window, notice + "\n\n允许本批次发送吗？", "确认画面发送",
                MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes) return;
        }
        int first = jobs.Items.Count;
        foreach (string path in paths) {
            if (!System.Text.RegularExpressions.Regex.IsMatch(path, @"^[a-zA-Z]:[\\/].+\.(mp4|mov|mkv|avi|webm|m4v|ts|flv|wmv|mpg|mpeg)\z",
                System.Text.RegularExpressions.RegexOptions.IgnoreCase) || !File.Exists(path)) continue;
            var j = new Job { Profile = config, Source = path, Output = Path.Combine(root,
                DateTime.Now.ToString("yyyyMMdd-HHmmss") + "-" + Guid.NewGuid().ToString("N").Substring(0,12)) };
            jobs.Items.Add(j);
            queue.Enqueue(j);
        }
        if (first == jobs.Items.Count) {
            MessageBox.Show(window, "请拖入本地视频文件，例如 MP4、MOV 或 MKV。");
            return;
        }
        Browse(false);
        Show("Side",true);
        Get<TextBlock>("Total").Text = "分析队列    " + jobs.Items.Count;
        jobs.SelectedIndex = first;
        jobs.ScrollIntoView(Selected);
        if (running == null) Drain();
    }

    async void Drain() {
        while (queue.Count > 0 && !closing) {
            var j = queue.Dequeue();
            if (j.Cancelled) continue;
            running = j;
            j.Status = j.Profile.provider == "bundled" ? "正在加载本地模型" : "正在请求画面描述";
            if (Selected == j) Render();
            try {
                Directory.CreateDirectory(root);
                if (!History.LocalDirectory(root)) throw new IOException();
                Directory.CreateDirectory(j.Output);
                await Analyze(j);
            } catch (Exception) {
                if (!j.Cancelled) {
                    j.Failed = true;
                    j.Status = "分析失败";
                }
            } finally {
                running = null;
                if (j.Cancelled || j.Failed) {
                    try { if (History.IsTask(root,j.Output)) Directory.Delete(j.Output, true); }
                    catch (IOException) {}
                    catch (UnauthorizedAccessException) {}
                }
                if (!closing && Selected == j) Render();
            }
        }
    }

    Process localWorker;

    static void StopWorker(Process p) {
        if (p == null) return;
        try { if (!p.HasExited) p.Kill(); }
        catch (InvalidOperationException) {}
        catch (Win32Exception) {}
        finally { p.Dispose(); }
    }

    Process StartWorker(string args) {
        var info = new ProcessStartInfo(Path.Combine(runtime, "python.exe"), "-I -B -m worker " + args) {
            WorkingDirectory = runtime, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8,
            RedirectStandardError = true
        };
        info.EnvironmentVariables["PATH"] = runtime + ";" + Environment.SystemDirectory;
        var process = Process.Start(info);
        process.BeginErrorReadLine();
        return process;
    }

    async Task Analyze(Job j) {
        bool local = j.Profile.provider == "bundled";
        if (local && (localWorker == null || localWorker.HasExited)) {
            StopWorker(localWorker);
            localWorker = StartWorker("--session");
        }
        var process = local ? localWorker : StartWorker("\"" + j.Source + "\" \"" + j.Output + "\" --settings");
        var decoder = new JavaScriptSerializer { MaxJsonLength = 128 * 1024 * 1024 };
        bool reusable = false;
        j.Worker = process;
        try {
            string request = local ? decoder.Serialize(new {
                source = j.Source, folder = j.Output, interval = j.Profile.interval, noCache = j.Profile.noCache
            }) : decoder.Serialize(j.Profile);
            var bytes = Encoding.UTF8.GetBytes(request + "\n");
            process.StandardInput.BaseStream.Write(bytes, 0, bytes.Length);
            process.StandardInput.BaseStream.Flush();
            if (!local) process.StandardInput.Close();
            string line, device = "";
            while ((line = await process.StandardOutput.ReadLineAsync()) != null) {
                if (j.Cancelled) return;
                var data = decoder.Deserialize<Update>(line);
                if (data.error != null) {
                    j.Error = data.error;
                    reusable = local;
                    throw new InvalidDataException();
                }
                if (!String.IsNullOrEmpty(data.backend)) device = data.backend;
                if (data.cards != null && data.cards.Length > 0) {
                    if (!local) {
                        await Task.Run(() => process.WaitForExit());
                        if (process.ExitCode != 0) throw new InvalidDataException();
                    }
                    foreach (var f in data.cards) {
                        f.Root = root;
                        f.File = History.ImagePath(j.Output, f.image);
                    }
                    j.Data = data;
                    j.Status = "已完成  ·  " + data.frames + " 条描述";
                    reusable = local;
                    return;
                }
                j.Status = (data.progress < 0 ? "分析中" : data.progress + "%") + "  ·  已生成 " + data.frames + " 条描述";
                if (Selected == j) {
                    Get<TextBlock>("Hint").Text = j.Status + (device == "" ? "" : "\n" + device);
                    Get<ProgressBar>("Bar").IsIndeterminate = data.progress < 0;
                    Get<ProgressBar>("Bar").Value = Math.Max(0,data.progress);
                }
            }
            throw new EndOfStreamException();
        } finally {
            j.Worker = null;
            if (!reusable || j.Cancelled || closing) {
                if (process == localWorker) localWorker = null;
                StopWorker(process);
            }
        }
    }

    void Render() {
        Job j = Selected;
        Show("HistoryNotice",browsing && j == null);
        if (j == null) {
            Show("Intro",!browsing);
            Show("Result",false);
            frames.ItemsSource = null;
            Get<Image>("Preview").Source = null;
            if (browsing) {
                Get<TextBlock>("HistoryNotice").Text = records.Count == 0 ?
                    "暂无可读取的结果。\\n分析完成后，点击刷新查看记录。" :
                    "没有匹配的片段。\\n请尝试其他视频名或关键词。";
            } else {
                Show("Bar",false);
                Get<TextBlock>("Heading").Text = "拖入视频，开始 AI 分析";
                Get<Button>("Action").Content = "选择本地视频";
                RefreshProfile();
            }
            return;
        }
        var data = j.Data;
        Show("Intro",data == null);
        Show("Result",data != null);
        if (data == null) {
            bool retry = j.Failed || j.Cancelled;
            Show("Bar",!retry);
            Get<ProgressBar>("Bar").IsIndeterminate = true;
            Get<TextBlock>("Heading").Text = retry ? j.Status : running == j ? "正在分析视频" : "等待分析";
            Get<TextBlock>("Hint").Text = j.Failed ? j.Error ?? "请检查视频是否可播放、磁盘空间是否充足，以及程序目录是否已完整解压。" : j.Status;
            Get<Button>("Action").Content = retry ? "重新分析" : "取消分析";
            return;
        }
        var report = Get<Button>("Report");
        report.IsEnabled = ReportExists(j);
        report.Content = report.IsEnabled ? "打开报告" : "暂无报告";
        Get<TextBlock>("Info").Text = data.size + "   /   " + TimeSpan.FromSeconds(data.duration).ToString(@"hh\:mm\:ss");
        var summary = Get<TextBlock>("Summary");
        summary.Text = data.summary + (String.IsNullOrEmpty(data.backend) ? "" : "    /    " + data.backend);
        var cards = data.cards;
        if (browsing && terms.Length > 0) {
            cards = cards.Where(f => Matches(j,f)).ToArray();
            summary.Text = "匹配 " + cards.Length + " / " + data.cards.Length + " 个片段   ·   " + j.Title;
        }
        summary.ToolTip = summary.Text;
        frames.ItemsSource = cards;
        frames.SelectedItem = cards.FirstOrDefault(f => !String.IsNullOrEmpty(f.labels)) ?? cards.FirstOrDefault();
    }
}
