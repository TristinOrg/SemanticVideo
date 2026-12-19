using System;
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

partial class Desktop {
    static readonly string[] Kinds = { "openai", "compatible", "ollama", "responses", "anthropic", "gemini", "azure" };
    static readonly string[] Names = { "OpenAI 官方 · Chat", "OpenAI 兼容 · Chat", "Ollama", "OpenAI Responses", "Claude Messages", "Gemini", "Azure OpenAI v1" };
    static readonly string[] Bases = { "https://api.openai.com/v1", "http://127.0.0.1:8080/v1", "http://127.0.0.1:11434",
        "https://api.openai.com/v1", "https://api.anthropic.com/v1", "https://generativelanguage.googleapis.com/v1beta", "https://YOUR-RESOURCE.openai.azure.com/openai/v1" };
    static readonly string[] Routes = { "/chat/completions", "/chat/completions", "/api/chat", "/responses", "/messages", "/models/{id}:generateContent", "/chat/completions" };

    static Provider Preset(string title, int kind, string address = null) {
        return new Provider { title = title, provider = Kinds[kind], url = address ?? Bases[kind],
            key = "", model = "", limit = 12, interval = 5 };
    }
    Provider[] profiles = {
        Local(2),
        Preset("OpenAI", 0), Preset("OpenAI 兼容接口", 1), Preset("Ollama", 2),
        Preset("OpenAI Responses", 3), Preset("Anthropic Claude", 4), Preset("Google Gemini", 5),
        Preset("Azure OpenAI", 6), Preset("LM Studio", 1, "http://127.0.0.1:1234/v1"),
        Preset("llama.cpp", 1), Preset("vLLM", 1, "http://127.0.0.1:8000/v1"),
        Preset("OpenRouter", 1, "https://openrouter.ai/api/v1"),
        Preset("通义千问 · 百炼", 1, "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        Preset("硅基流动", 1, "https://api.siliconflow.cn/v1"),
        Preset("智谱", 1, "https://open.bigmodel.cn/api/paas/v4"),
        Preset("火山方舟", 1, "https://ark.cn-beijing.volces.com/api/v3")
    };
    int active;
    Provider Current { get { return profiles[active]; } }

    static Provider Local(double seconds) {
        return new Provider { provider = "bundled", title = "离线中文描述 · Qwen3.5-0.8B",
            model = "Qwen3.5-0.8B", interval = seconds };
    }

    void MigrateLocal() {
        var selected = Current;
        var previous = profiles.FirstOrDefault(p => p.provider == "bundled");
        var items = profiles.Where(p => p.provider != "bundled" && p.provider != "offline").ToList();
        foreach (var item in items) if (item.interval == 0) item.interval = 5;
        items.Insert(0, Local(previous != null && previous.interval > 0 ? previous.interval : 2));
        items[0].noCache = previous != null && previous.noCache;
        profiles = items.ToArray();
        active = Math.Max(0, items.IndexOf(selected));
        RefreshProfile();
    }

    void RefreshProfile() {
        string label = active == 0 ? "离线中文" : Current.title;
        Get<Button>("SettingsButton").Content = "模型设置  ·  " + (label.Length > 12 ? label.Substring(0,12) + "…" : label);
        Get<TextBlock>("Hint").Text = active == 0 ? "用 Qwen 在本机生成带时间点的中文画面描述。" :
            "将采样画面发送到 " + Current.url + "，生成带时间点的中文描述。";
        Get<TextBlock>("Foot").Text = Current.model + "   ·   采样间隔 " + Current.interval + " 秒" +
            (active == 0 ? "   /   自动选择 GPU 或 CPU" : "   ·   最多 " + Current.limit + " 帧   /   " + Current.url);
        if (Selected != null) Render();
    }

    public class Reply {
        public string[] models { get; set; }
        public string text { get; set; }
        public string error { get; set; }
    }

    async Task<Reply> Probe(Provider p, string action) {
        var info = new ProcessStartInfo(Path.Combine(runtime,"python.exe"), "-I -B -m vision " + action) {
            WorkingDirectory = runtime, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8
        };
        info.EnvironmentVariables["PATH"] = runtime + ";" + Environment.SystemDirectory;
        var json = new JavaScriptSerializer { MaxJsonLength = 8000000 };
        using (var process = Process.Start(info)) {
            var bytes = Encoding.UTF8.GetBytes(json.Serialize(p) + "\n");
            process.StandardInput.BaseStream.Write(bytes,0,bytes.Length);
            process.StandardInput.Close();
            var read = process.StandardOutput.ReadToEndAsync();
            if (await Task.WhenAny(read,Task.Delay(action == "test" ? 100000 : 30000)) != read) {
                process.Kill();
                return new Reply { error = "服务响应超时" };
            }
            return json.Deserialize<Reply>(await read);
        }
    }

    Window Settings() {
        Window dialog;
        using (var stream = typeof(Desktop).Assembly.GetManifestResourceStream("Settings.xaml"))
            dialog = (Window)XamlReader.Load(stream);
        dialog.Owner = window;
        dialog.MaxHeight = Math.Min(dialog.MaxHeight, SystemParameters.WorkArea.Height);
        var selector = (ComboBox)dialog.FindName("Provider");
        var protocol = (ComboBox)dialog.FindName("Protocol");
        var title = (TextBox)dialog.FindName("Label");
        var url = (TextBox)dialog.FindName("Url");
        var model = (ComboBox)dialog.FindName("Model");
        var key = (PasswordBox)dialog.FindName("Key");
        var limit = (TextBox)dialog.FindName("Limit");
        var status = (TextBlock)dialog.FindName("Error");
        var help = (TextBlock)dialog.FindName("Help");
        var remove = (Button)dialog.FindName("Remove");
        var list = (Button)dialog.FindName("List");
        var test = (Button)dialog.FindName("Test");
        var noCache = (CheckBox)dialog.FindName("NoCache");
        var interval = (TextBox)dialog.FindName("Interval");
        var estimate = (TextBlock)dialog.FindName("Estimate");
        Func<double> seconds = delegate {
            double n;
            return Double.TryParse(interval.Text.Trim().Replace(',', '.'), System.Globalization.NumberStyles.AllowDecimalPoint,
                System.Globalization.CultureInfo.InvariantCulture, out n) && n >= 0.5 && n <= 300 ? n : 0;
        };
        interval.TextChanged += delegate {
            var n = seconds();
            estimate.Text = n == 0 ? "请输入 0.5 到 300 之间的秒数" :
                (selector.SelectedIndex == 0 ? "40 秒视频约 " + Math.Ceiling(40 / n) + " 条描述，间隔越短越耗时" : "超过发送上限时将自动拉长间隔");
        };
        var entries = profiles.ToList();
        protocol.ItemsSource = Names;
        foreach (var p in entries) selector.Items.Add(p.title);
        int revision = 0;
        bool loading = false;
        Action reset = delegate {
            ++revision;
            status.Text = "";
            list.IsEnabled = test.IsEnabled = true;
            model.ItemsSource = null;
        };
        var speech = (CheckBox)dialog.FindName("Speech");
        url.TextChanged += delegate { speech.IsChecked = false; key.Clear(); reset(); };
        key.PasswordChanged += delegate { reset(); };
        protocol.SelectionChanged += delegate {
            int n = protocol.SelectedIndex;
            if (n < 0) return;
            speech.Visibility = (n == 0 || n == 1 || n == 3) ? Visibility.Visible : Visibility.Collapsed;
            speech.IsChecked = false;
            url.IsReadOnly = n == 0;
            help.Text = "程序自动追加 " + Routes[n] + "。请仅填写可信服务的基础地址。";
            if (!loading) {
                key.Clear();
                url.Text = Bases[n];
                model.Text = "";
                reset();
            }
        };
        Func<bool,Provider> collect = needModel => {
            int n = protocol.SelectedIndex;
            int count;
            Uri parsed;
            string address = url.Text.Trim().TrimEnd('/');
            if (n < 0 || !Uri.TryCreate(address,UriKind.Absolute,out parsed) ||
                (parsed.Scheme != "https" && parsed.Scheme != "http") ||
                parsed.UserInfo != "" || parsed.Query != "" || parsed.Fragment != "" ||
                address.Contains("\\") || address.Any(c => c > 127 || Char.IsWhiteSpace(c))) {
                status.Text = "请填写有效的 HTTP 或 HTTPS 基础地址。"; return null;
            }
            if (title.Text.Trim() == "" || (needModel && model.Text.Trim() == "") ||
                (n == 0 && key.Password.Trim() == "")) {
                status.Text = "请填写名称、模型 ID 和服务需要的密钥。"; return null;
            }
            if (!Int32.TryParse(limit.Text, out count) || count < 1 || count > 60) {
                status.Text = "每段采样帧数须为 1 到 60。"; return null;
            }
            return new Provider { provider = Kinds[n], title = title.Text.Trim(), model = model.Text.Trim(),
                key = key.Password.Trim(), url = address, speech = speech.IsChecked == true, limit = count };
        };
        Func<bool,Task> query = async testing => {
            status.Foreground = Brushes.SandyBrown;
            var p = collect(testing);
            if (p == null) return;
            int version = ++revision;
            list.IsEnabled = test.IsEnabled = false;
            status.Text = testing ? "正在发送测试图片…" : "正在获取模型列表…";
            try {
                var reply = await Probe(p, testing ? "test" : "list");
                if (version != revision) return;
                if (reply.error != null) { status.Text = reply.error; return; }
                status.Foreground = Brushes.Aquamarine;
                if (testing) {
                    status.Text = model.Text.Trim() == p.model ? "图片请求成功 · " + reply.text : "模型已更改，请重新测试。";
                } else {
                    string before = model.Text;
                    model.ItemsSource = reply.models;
                    model.Text = before;
                    status.Text = "已获取 " + reply.models.Length + " 个模型。请选用支持图片的模型。";
                    if (before == "") model.IsDropDownOpen = true;
                }
            } catch (Exception) {
                if (version == revision) status.Text = "请求失败。请检查运行目录、服务地址和密钥。";
            } finally {
                if (version == revision) list.IsEnabled = test.IsEnabled = true;
            }
        };
        model.DropDownOpened += async delegate {
            if (model.ItemsSource == null && list.IsEnabled) await query(false);
        };
        list.Click += async delegate { await query(false); };
        test.Click += async delegate { await query(true); };
        dialog.Closed += delegate { ++revision; };
        selector.SelectionChanged += async delegate {
            int i = selector.SelectedIndex;
            if (i < 0) return;
            loading = true;
            reset();
            bool bundled = entries[i].provider == "bundled";
            remove.IsEnabled = i > 0 && !bundled;
            ((FrameworkElement)dialog.FindName("Fields")).Visibility = i == 0 || bundled ? Visibility.Collapsed : Visibility.Visible;
            var p = entries[i];
            noCache.IsChecked = p.noCache;
            interval.Text = p.interval.ToString(System.Globalization.CultureInfo.InvariantCulture);
            if (bundled) {
                key.Clear();
                help.Text = "仅使用本机 Qwen3.5-0.8B。按间隔采样至视频结束，无固定条数上限。";
            } else {
                protocol.SelectedIndex = Array.IndexOf(Kinds,p.provider);
                help.Text = "程序自动追加 " + Routes[protocol.SelectedIndex] + "。请仅填写可信服务的基础地址。";
                title.Text = p.title;
                url.Text = p.url;
                key.Password = p.key;
                model.Text = p.model;
                speech.IsChecked = p.speech;
                limit.Text = p.limit.ToString();
            }
            loading = false;
            if (i > 0 && !bundled && !String.IsNullOrEmpty(p.model) && dialog.IsVisible) await query(false);
        };
        selector.SelectedIndex = active;
        bool rendered = false;
        dialog.ContentRendered += async delegate {
            if (rendered) return;
            rendered = true;
            if (selector.SelectedIndex > 0 && entries[selector.SelectedIndex].provider != "bundled" && list.IsEnabled) await query(false);
        };
        ((Button)dialog.FindName("New")).Click += delegate {
            var p = Preset("自定义 " + entries.Count, 1);
            entries.Add(p);
            selector.Items.Add(p.title);
            selector.SelectedIndex = entries.Count - 1;
        };
        remove.Click += delegate {
            int index = selector.SelectedIndex;
            if (index <= 0) return;
            selector.SelectedIndex = 0;
            entries.RemoveAt(index);
            selector.Items.RemoveAt(index);
            status.Text = "点击「保存并使用」后移除该配置和密钥。";
        };
        ((Button)dialog.FindName("Apply")).Click += delegate {
            int i = selector.SelectedIndex;
            status.Foreground = Brushes.SandyBrown;
            if (seconds() == 0) { status.Text = "采样间隔须为 0.5 到 300 秒。"; return; }
            if (i == 0) entries[0] = Local(seconds());
            else {
                var p = collect(true);
                if (p == null) return;
                if (entries.Where((item,index) => index != i).Any(item => item.title == p.title)) {
                    status.Text = "请使用不同的配置名称。"; return;
                }
                p.interval = seconds();
                entries[i] = p;
            }
            entries[i].noCache = noCache.IsChecked == true;
            try {
                new Profiles { Items = entries, Active = i }.Save(settingsPath);
            } catch (Exception) { status.Text = "配置加密保存失败。请检查磁盘权限。"; return; }
            profiles = entries.ToArray();
            active = i;
            RefreshProfile();
            dialog.DialogResult = true;
        };
        return dialog;
    }


}
