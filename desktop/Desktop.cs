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
using Microsoft.Win32;

public class Frame {
    public string image { get; set; }
    public string labels { get; set; }
    public double time { get; set; }
    public string File { get; set; }
    public string Stamp { get { return TimeSpan.FromSeconds(time).ToString(@"hh\:mm\:ss\.f"); } }
    public string Caption { get { return Stamp + "     " + (String.IsNullOrEmpty(labels) ? "该帧未检测到目标" : labels); } }
}

public class Update {
    public int progress { get; set; }
    public int frames { get; set; }
    public double duration { get; set; }
    public string size { get; set; }
    public string summary { get; set; }
    public Frame[] cards { get; set; }
}

public class Job : INotifyPropertyChanged {
    public string Source { get; set; }
    public string Title { get { return Path.GetFileName(Source); } }
    public string Output;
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

class Desktop {
    readonly Window window;
    readonly ListBox jobs, frames;
    readonly string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SemanticVideo", "Results");
    readonly string runtime = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "runtime");
    readonly Queue<Job> queue = new Queue<Job>();
    Job running;
    bool closing;

    T Get<T>(string name) where T : class { return (T)window.FindName(name); }
    Job Selected { get { return jobs.SelectedItem as Job; } }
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

    Desktop() {
        using (var stream = typeof(Desktop).Assembly.GetManifestResourceStream("Main.xaml"))
            window = (Window)XamlReader.Load(stream);
        window.Height = Math.Min(window.Height, SystemParameters.WorkArea.Height);
        jobs = Get<ListBox>("Jobs");
        frames = Get<ListBox>("Frames");
        jobs.SelectionChanged += delegate { Render(); };
        frames.SelectionChanged += delegate {
            var f = frames.SelectedItem as Frame;
            if (f == null) return;
            Get<TextBlock>("Caption").Text = f.Caption;
            Get<Image>("Preview").Source = new System.Windows.Media.Imaging.BitmapImage(new Uri(f.File));
            frames.ScrollIntoView(f);
        };
        Get<Button>("Pick").Click += delegate { Pick(); };
        Get<Button>("Action").Click += delegate {
            Job j = Selected;
            if (j == null) Pick();
            else if (j.Failed || j.Cancelled) Add(new [] {j.Source});
            else { j.Stop(); Render(); }
        };
        Get<Button>("Folder").Click += delegate { Open(root); };
        Get<Button>("Open").Click += delegate { Open(Selected.Output); };
        Get<Button>("Report").Click += delegate { Open(Path.Combine(Selected.Output, "Studio.html")); };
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
        window.Closing += delegate { closing = true; if (running != null) running.Stop(); };
    }

    void ResetBorder() { Get<Border>("Panel").BorderBrush = new SolidColorBrush(Color.FromRgb(51,64,81)); }
    void Import(IDataObject data) {
        var paths = data.GetData(DataFormats.FileDrop) as string[];
        if (paths != null) Add(paths);
    }
    void Open(string path) {
        try {
            if (path == root) Directory.CreateDirectory(root);
            Process.Start(new ProcessStartInfo(path) { UseShellExecute = true }); }
        catch (Exception) { MessageBox.Show(window, "无法打开，请检查结果目录和默认浏览器。\n" + path); }
    }
    void Pick() {
        var dialog = new OpenFileDialog { Multiselect = true, Filter = "视频|*.mp4;*.mov;*.mkv;*.avi;*.webm;*.m4v;*.ts;*.flv;*.wmv;*.mpg;*.mpeg" };
        if (dialog.ShowDialog(window) == true) Add(dialog.FileNames);
    }
    void Add(string[] paths) {
        if (paths.Length == 0) return;
        int first = jobs.Items.Count;
        foreach (string path in paths) {
            if (!System.Text.RegularExpressions.Regex.IsMatch(path, @"^[a-zA-Z]:[\\/].+\.(mp4|mov|mkv|avi|webm|m4v|ts|flv|wmv|mpg|mpeg)\z",
                System.Text.RegularExpressions.RegexOptions.IgnoreCase) || !File.Exists(path)) continue;
            var j = new Job { Source = path, Output = Path.Combine(root,
                DateTime.Now.ToString("yyyyMMdd-HHmmss") + "-" + Guid.NewGuid().ToString("N").Substring(0,12)) };
            jobs.Items.Add(j);
            queue.Enqueue(j);
        }
        if (first == jobs.Items.Count) {
            MessageBox.Show(window, "请拖入本地视频文件，例如 MP4、MOV 或 MKV。");
            return;
        }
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
            j.Status = "正在加载本地模型";
            if (Selected == j) Render();
            try {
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
                    try { Directory.Delete(j.Output, true); }
                    catch (IOException) {}
                    catch (UnauthorizedAccessException) {}
                }
                if (!closing && Selected == j) Render();
            }
        }
    }

    async Task Analyze(Job j) {
        var info = new ProcessStartInfo(Path.Combine(runtime, "python.exe"),
            "-I -B -m worker \"" + j.Source + "\" \"" + j.Output + "\"") {
            WorkingDirectory = runtime, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8,
            RedirectStandardError = true
        };
        info.EnvironmentVariables["PATH"] = runtime + ";" + Environment.SystemDirectory;
        var decoder = new JavaScriptSerializer();
        using (var process = Process.Start(info)) {
            j.Worker = process;
            try {
                process.BeginErrorReadLine();
                string line;
                Update data = null;
                while ((line = await process.StandardOutput.ReadLineAsync()) != null) {
                    if (j.Cancelled) break;
                    data = decoder.Deserialize<Update>(line);
                    if (data.cards != null) break;
                    j.Status = (data.progress < 0 ? "分析中" : data.progress + "%") + "  ·  已采样 " + data.frames + " 帧";
                    if (Selected == j) {
                        Get<TextBlock>("Hint").Text = j.Status;
                        Get<ProgressBar>("Bar").IsIndeterminate = data.progress < 0;
                        Get<ProgressBar>("Bar").Value = Math.Max(0,data.progress);
                    }
                }
                await Task.Run(() => process.WaitForExit());
                if (j.Cancelled) return;
                if (process.ExitCode != 0 || data == null || data.cards == null || data.cards.Length == 0)
                    throw new InvalidDataException();
                foreach (var f in data.cards) f.File = Path.Combine(j.Output, f.image);
                j.Data = data;
                j.Status = "已完成  ·  " + data.frames + " 帧";
            } finally {
                j.Worker = null;
                if (!process.HasExited) process.Kill();
            }
        }
    }

    void Render() {
        Job j = Selected;
        if (j == null) return;
        var data = j.Data;
        Show("Intro",data == null);
        Show("Result",data != null);
        if (data == null) {
            bool retry = j.Failed || j.Cancelled;
            Show("Bar",!retry);
            Get<ProgressBar>("Bar").IsIndeterminate = true;
            Get<TextBlock>("Heading").Text = retry ? j.Status : running == j ? "正在分析视频" : "等待分析";
            Get<TextBlock>("Hint").Text = j.Failed ? "请检查视频是否可播放、磁盘空间是否充足，以及程序目录是否已完整解压。" : j.Status;
            Get<Button>("Action").Content = retry ? "重新分析" : "取消分析";
            return;
        }
        Get<TextBlock>("Info").Text = data.size + "   /   " + TimeSpan.FromSeconds(data.duration).ToString(@"hh\:mm\:ss");
        var summary = Get<TextBlock>("Summary");
        summary.Text = String.IsNullOrEmpty(data.summary) ? "采样帧中未检测到支持的目标" : "出现帧数     " + data.summary;
        summary.ToolTip = summary.Text;
        frames.ItemsSource = data.cards;
        frames.SelectedItem = data.cards.FirstOrDefault(f => !String.IsNullOrEmpty(f.labels)) ?? data.cards[0];
    }
}
