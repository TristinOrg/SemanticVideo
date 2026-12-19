using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;

// Read existing task results on demand. Source URIs are display text only.
static class History {
    // Only immediate local children of Results are eligible. Do not trust paths
    // embedded in JSON, shortcuts, junctions or symbolic links.
    public static bool LocalDirectory(string path) {
        return !String.IsNullOrEmpty(path) && Regex.IsMatch(path, @"\A[A-Za-z]:[\\/]")
            && Directory.Exists(path)
            && (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0;
    }

    public static bool PlainFile(string path) {
        return File.Exists(path) && (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0;
    }

    public static bool IsTask(string root, string folder) {
        return LocalDirectory(root) && String.Equals(Path.GetDirectoryName(folder),root,StringComparison.OrdinalIgnoreCase)
            && LocalDirectory(folder);
    }

    public static string ImagePath(string folder, string file) {
        if (file == null || !Regex.IsMatch(file, @"\A(?:shot\.[0-9]{4,10}\.[0-9]{2}|[0-9]{1,14})\.jpg\z"))
            return null;
        return Path.Combine(folder,file);
    }

    public class Time {
        public double value { get; set; }
        public double rate { get; set; }
        public double Seconds {
            get {
                var t = value / rate;
                if (!(rate > 0 && t >= 0 && t < 1000000000)) throw new InvalidDataException();
                return t;
            }
        }
    }
    public class Range {
        public Time start { get; set; }
        public Time duration { get; set; }
    }
    public class Stream {
        public string kind { get; set; }
        public int width { get; set; }
        public int height { get; set; }
    }
    public class Media {
        public string uri { get; set; }
        public Time duration { get; set; }
        public Stream[] streams { get; set; }
    }
    public class Artifact {
        public string id { get; set; }
        public string uri { get; set; }
        public string type { get; set; }
        public Range time_range { get; set; }
    }
    public class Evidence {
        public string artifact_id { get; set; }
    }
    public class Value {
        public string summary { get; set; }
        public string description { get; set; }
        public string text { get; set; }
        public string location_hint { get; set; }
        public string shot_type { get; set; }
        public string camera_movement { get; set; }
        public string[] environment { get; set; }
        public string[] subjects { get; set; }
        public string[] objects { get; set; }
        public string[] actions { get; set; }
        public string[] visible_text { get; set; }

        public string Details() {
            return String.Join(" · ",new [] {environment,subjects,actions,objects,visible_text,
                new [] {location_hint,shot_type,camera_movement}}
                .Where(group => group != null).SelectMany(group => group)
                .Where(s => !String.IsNullOrWhiteSpace(s)).Distinct());
        }
    }
    public class Annotation {
        public string kind { get; set; }
        public string status { get; set; }
        public Value value { get; set; }
        public Range time_range { get; set; }
        public Evidence[] evidence { get; set; }
    }
    public class Parameters {
        public string model { get; set; }
        public string backend { get; set; }
    }
    public class AnalysisRun {
        public Parameters parameters { get; set; }
    }
    public class Manifest {
        public AnalysisRun[] analysis_runs { get; set; }
        public Media media { get; set; }
        public Artifact[] artifacts { get; set; }
        public Annotation[] annotations { get; set; }
    }

    static Job ReadTask(string folder, CancellationToken cancel) {
        var file = Path.Combine(folder,"video.semantic.json");
        const int limit = 64 * 1024 * 1024;
        if (!PlainFile(file) || new FileInfo(file).Length > limit) throw new InvalidDataException();
        var serializer = new JavaScriptSerializer { MaxJsonLength = limit, RecursionLimit = 48 };
        var doc = serializer.Deserialize<Manifest>(File.ReadAllText(file,Encoding.UTF8));
        var video = doc.media.streams.First(s => s.kind == "video");
        var duration = doc.media.duration.Seconds;
        if (duration <= 0 || String.IsNullOrWhiteSpace(doc.media.uri)) throw new InvalidDataException();
        var artifacts = (doc.artifacts ?? new Artifact[0])
            .Where(a => a.type == "representative_frame").ToDictionary(a => a.id);
        var annotations = doc.annotations.Where(a => a.status != "rejected").ToArray();
        var scenes = annotations.Where(a => a.kind == "scene").OrderBy(a => a.time_range.start.Seconds);
        var speech = annotations.Where(a => a.kind == "speech").OrderBy(a => a.time_range.start.Seconds).ToArray();
        var cursor = 0;
        int remainingCharacters = limit;
        var cards = new List<Frame>();
        foreach (var scene in scenes) {
            cancel.ThrowIfCancellationRequested();
            var start = scene.time_range.start.Seconds;
            var end = start + scene.time_range.duration.Seconds;
            if (start >= duration || end <= start) continue;
            var card = new Frame {
                Root = Path.GetDirectoryName(folder),
                labels = scene.value.summary ?? scene.value.description,
                time = start, Details = scene.value.Details()
            };
            foreach (var reference in scene.evidence ?? new Evidence[0]) {
                Artifact evidence;
                if (reference.artifact_id == null || !artifacts.TryGetValue(reference.artifact_id,out evidence))
                    continue;
                var t = evidence.time_range.start.Seconds;
                if (t < start || t >= end) continue;
                card.time = t;
                card.File = ImagePath(folder,evidence.uri);
                break;
            }
            while (cursor < speech.Length && speech[cursor].time_range.start.Seconds
                + speech[cursor].time_range.duration.Seconds <= start) cursor++;
            var detail = new StringBuilder(card.Details);
            for (int i=cursor; i<speech.Length && speech[i].time_range.start.Seconds < end; i++) {
                var cue = speech[i];
                if (cue.time_range.start.Seconds + cue.time_range.duration.Seconds > start) {
                    remainingCharacters -= (cue.value.text ?? "").Length + 5;
                    if (remainingCharacters < 0) throw new InvalidDataException();
                    if (detail.Length > 0) detail.Append("  ·  ");
                    detail.Append(cue.value.text);
                }
            }
            card.Details = detail.ToString();
            cards.Add(card);
        }
        if (cards.Count == 0) throw new InvalidDataException();
        var date = File.GetLastWriteTime(file);
        var model = (doc.analysis_runs ?? new AnalysisRun[0]).Select(r => r.parameters)
            .FirstOrDefault(p => p != null && !String.IsNullOrWhiteSpace(p.model));
        return new Job {
            Source = doc.media.uri, Output = folder, Saved = date,
            Status = date.ToString("yyyy-MM-dd HH:mm") + "  ·  " + cards.Count + " 条",
            Data = new Update {
                cards = cards.ToArray(), duration = duration, frames = cards.Count,
                size = video.width + " × " + video.height,
                summary = (model == null ? date.ToString("yyyy-MM-dd HH:mm") : model.model)
                    + "  ·  " + cards.Count + " 个片段",
                backend = model == null ? null : model.backend
            }
        };
    }

    public static List<Job> Scan(string root, CancellationToken cancel, out int skipped) {
        var results = new List<Job>();
        skipped = 0;
        if (!LocalDirectory(root)) return results;
        foreach (var folder in Directory.EnumerateDirectories(root)) {
            cancel.ThrowIfCancellationRequested();
            try {
                if (IsTask(root,folder)) results.Add(ReadTask(folder,cancel));
            } catch (OperationCanceledException) {
                throw;
            } catch (Exception) {
                // Skip a damaged or incomplete task without losing its neighbors.
                skipped++;
            }
        }
        return results.OrderByDescending(j => j.Saved).ToList();
    }
}

partial class Desktop {
    bool browsing, filtering;
    ListBox historyList;
    List<Job> records = new List<Job>();
    CancellationTokenSource scan;
    int skippedRecords;
    int searchVersion;
    string[] terms = new string[0];

    void InitHistory() {
        historyList = Get<ListBox>("HistoryJobs");
        Get<Button>("HistoryButton").Click += delegate { Browse(!browsing); };
        Get<Button>("Refresh").Click += delegate { ScanHistory(); };
        historyList.SelectionChanged += delegate { if (browsing && !filtering) Render(); };
        Get<TextBox>("Search").TextChanged += async delegate {
            int version = ++searchVersion;
            await Task.Delay(180);
            if (version == searchVersion && browsing && !closing && scan == null) SearchHistory();
        };
    }

    void Browse(bool enabled) {
        if (browsing == enabled) return;
        browsing = enabled;
        ++searchVersion;
        Get<Button>("HistoryButton").Content = browsing ? "返回任务" : "历史记录";
        Show("Side",browsing || jobs.Items.Count > 0);
        Show("HistoryView",browsing);
        Show("QueueView",!browsing);
        Show("HistoryNotice",false);
        if (browsing) {
            Get<TextBox>("Search").Focus();
            ScanHistory();
        } else {
            if (scan != null) scan.Cancel();
            historyList.ItemsSource = null;
            records.Clear();
            terms = new string[0];
            Render();
        }
    }

    async void ScanHistory() {
        if (scan != null) scan.Cancel();
        using (var request = new CancellationTokenSource()) {
            scan = request;
            var caption = Get<TextBlock>("HistoryCount");
            caption.Text = "正在读取本地记录…";
            historyList.ItemsSource = null;
            Render();
            Get<TextBlock>("HistoryNotice").Text = "正在读取分析记录…";
            Get<Button>("Refresh").IsEnabled = false;
            int skipped = 0;
            try {
                var found = await Task.Run(() => History.Scan(root, request.Token, out skipped));
                if (request.IsCancellationRequested || closing) return;
                records = found;
                skippedRecords = skipped;
                SearchHistory();
            } catch (Exception) {
                if (!request.IsCancellationRequested && !closing) {
                    records.Clear();
                    caption.Text = "无法读取历史记录";
                    Get<TextBlock>("HistoryNotice").Text = "请检查结果目录的读取权限，然后刷新。";
                }
            } finally {
                if (scan == request) {
                    scan = null;
                    Get<Button>("Refresh").IsEnabled = true;
                }
            }
        }
    }

    void SearchHistory() {
        terms = Get<TextBox>("Search").Text.Split((char[])null,StringSplitOptions.RemoveEmptyEntries);
        var matches = records.Where(j => terms.Length == 0 || j.Data.cards.Any(f => Matches(j,f))).ToArray();
        var current = Selected;
        // Replacing the list may preserve the selected item. Refresh its cards
        // even when WPF raises no SelectionChanged event.
        filtering = true;
        try {
            historyList.ItemsSource = matches;
            Get<TextBlock>("HistoryCount").Text = matches.Length + " / " + records.Count + " 条记录" +
                (skippedRecords == 0 ? "" : "  ·  跳过 " + skippedRecords + " 项");
            if (matches.Length > 0) {
                historyList.SelectedItem = matches.Contains(current) ? current : matches[0];
                historyList.ScrollIntoView(historyList.SelectedItem);
            }
        } finally {
            filtering = false;
        }
        Render();
    }

    bool Matches(Job job, Frame frame) {
        return terms.All(term => job.Title.IndexOf(term,StringComparison.OrdinalIgnoreCase) >= 0 ||
            (frame.labels ?? "").IndexOf(term,StringComparison.OrdinalIgnoreCase) >= 0 ||
            (frame.Details ?? "").IndexOf(term,StringComparison.OrdinalIgnoreCase) >= 0);
    }

    bool ReportExists(Job job) {
        try {
            return History.IsTask(root,job.Output) && History.PlainFile(Path.Combine(job.Output,"Studio.html"));
        } catch (Exception) { return false; }
    }

    void OpenTask(bool report) {
        var job = Selected;
        if (job == null) return;
        try {
            if (History.IsTask(root,job.Output)) {
                var file = Path.Combine(job.Output,"Studio.html");
                if (!report || History.PlainFile(file)) {
                    Open(report ? file : job.Output);
                    return;
                }
            }
        } catch (Exception) {}
        MessageBox.Show(window,"未找到可打开的本地文件。请刷新历史记录。");
    }
}
