using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

// Compile beside the extracted EXE in a temporary test directory.
class Smoke {
    static void Snapshot(Window w, string name) {
        w.Measure(new Size(w.Width,w.Height));
        w.Arrange(new Rect(0,0,w.Width,w.Height));
        w.UpdateLayout();
        var image = new RenderTargetBitmap((int)w.Width,(int)w.Height,96,96,PixelFormats.Pbgra32);
        image.Render((Visual)w.Content);
        var png = new PngBitmapEncoder();
        png.Frames.Add(BitmapFrame.Create(image));
        using(var file = File.Create(name + ".png")) png.Save(file);
    }

    [STAThread]
    public static int Main(string[] args) {
        try { return Check(args); }
        catch (Exception e) {
            for (; e != null; e = e.InnerException)
                Console.WriteLine(e.GetType().Name + " " + e.Message);
            return 9;
        }
    }
    static async System.Threading.Tasks.Task WaitFor(Button button) {
        for (int n = 0; n < 1100 && !button.IsEnabled; n++)
            await System.Threading.Tasks.Task.Delay(100);
        if (!button.IsEnabled) throw new TimeoutException();
    }

    static int Check(string[] args) {
        var assembly = Assembly.LoadFrom(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "SemanticVideo.exe"));
        Type type = assembly.GetType("Desktop", true);
        var app = new Application();
        var saved = Path.GetFullPath(Guid.NewGuid().ToString("N") + ".dat");
        var ui = Activator.CreateInstance(type,BindingFlags.NonPublic | BindingFlags.Instance,null,
            new object[] {saved},null);
        const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
        type.GetField("root",flags).SetValue(ui, Path.GetFullPath("results"));
        var w = (Window)type.GetField("window", flags).GetValue(ui);
        var list = (ListBox)w.FindName("Jobs");
        var frames = (ListBox)w.FindName("Frames");
        var clock = Stopwatch.StartNew();
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(100) };
        var broken = Path.GetFullPath("invalid.mp4");
        File.WriteAllText(broken,"invalid video");
        var data = new DataObject(DataFormats.FileDrop,new [] {args[0],broken,args[0],args[0]});
        var drop = (DragEventArgs)Activator.CreateInstance(typeof(DragEventArgs),flags,null,
            new object[] {data,DragDropKeyStates.None,DragDropEffects.Copy,w,new Point(100,100)},null);
        drop.RoutedEvent = UIElement.PreviewDropEvent;
        app.DispatcherUnhandledException += (s,e) => {Console.WriteLine(e.Exception.GetType().Name + e.Exception.Message); e.Handled = true; app.Shutdown(8); };
        w.ShowInTaskbar = false;
        w.ShowActivated = false;
        w.Left = -5000;
        w.WindowStartupLocation = WindowStartupLocation.Manual;
        w.Show();
        var settings = (Window)type.GetMethod("Settings", flags).Invoke(ui,null);
        var selector = (ComboBox)settings.FindName("Provider");
        if (selector.SelectedIndex != 0 || ((TextBox)settings.FindName("Interval")).Text != "2") return 5;
        ((TextBox)settings.FindName("Interval")).Text = "0.5";
        selector.SelectedIndex = 1;
        var url = (TextBox)settings.FindName("Url");
        var key = (PasswordBox)settings.FindName("Key");
        if (!url.IsReadOnly || url.Text != "https://api.openai.com/v1") return 6;
        key.Password = "fixture";
        selector.SelectedIndex = 3;
        if (key.Password != "" || url.Text != "http://127.0.0.1:11434") return 7;
        selector.SelectedIndex = 2;
        url.Text = "http://127.0.0.1:18435/v1";
        key.Password = "local-test-credential";
        var model = (ComboBox)settings.FindName("Model");
        model.Text = "fixture-model";
        ((TextBox)settings.FindName("Interval")).Text = "1.5";
        settings.ShowInTaskbar = false;
        settings.WindowStartupLocation = WindowStartupLocation.Manual;
        settings.Left = -5000;
        bool live = args.Length == 2 && args[1] == "--live-loopback";
        settings.ContentRendered += async delegate {
            if (live) {
                var test = (Button)settings.FindName("Test");
                ((Button)settings.FindName("List")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                await WaitFor(test);
                if (model.Items.Count == 0) throw new InvalidDataException();
                model.SelectedIndex = 0;
                test.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                await WaitFor(test);
                var response = ((TextBlock)settings.FindName("Error")).Text;
                Console.WriteLine(response);
                if (!response.StartsWith("图片请求成功")) throw new InvalidDataException();
            }
            ((Button)settings.FindName("Apply")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        };
        if (settings.ShowDialog() != true) return 10;
        if (System.Text.Encoding.UTF8.GetString(File.ReadAllBytes(saved)).Contains("local-test-credential")) return 11;
        var restored = Activator.CreateInstance(type,flags,null,new object[]{saved},null);
        var second = (Window)type.GetField("window",flags).GetValue(restored);
        second.ShowInTaskbar = false;
        second.WindowStartupLocation = WindowStartupLocation.Manual;
        second.Left = -5000;
        second.Show();
        var restoredSettings = (Window)type.GetMethod("Settings",flags).Invoke(restored,null);
        var restoredKey = (PasswordBox)restoredSettings.FindName("Key");
        if (((ComboBox)restoredSettings.FindName("Provider")).SelectedIndex != 2 ||
            ((ComboBox)restoredSettings.FindName("Model")).Text != model.Text ||
            ((TextBox)restoredSettings.FindName("Interval")).Text != "1.5" ||
            restoredKey.Password != "local-test-credential") return 12;
        ((TextBox)restoredSettings.FindName("Url")).Text = "https://example.invalid/v1";
        if (restoredKey.Password != "") return 13;
        restoredSettings.Close();
        second.Close();
        var offline = (Window)type.GetMethod("Settings",flags).Invoke(ui,null);
        ((ComboBox)offline.FindName("Provider")).SelectedIndex = 0;
        ((TextBox)offline.FindName("Interval")).Text = "60";
        offline.ShowInTaskbar = false;
        offline.WindowStartupLocation = WindowStartupLocation.Manual;
        offline.Left = -5000;
        offline.ContentRendered += delegate {
            ((Button)offline.FindName("Apply")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        };
        if (offline.ShowDialog() != true) return 14;
        Snapshot(w,"start");
        w.Dispatcher.BeginInvoke(new Action(delegate {
            w.RaiseEvent(drop);
            if (list.Items.Count != 4) { app.Shutdown(2); return; }
            ((Button)w.FindName("Action")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            list.SelectedIndex = 2;
        }));
        Process firstWorker = null;
        timer.Tick += delegate {
            if (clock.Elapsed.TotalSeconds > 200) { app.Shutdown(3); return; }
            if (Status(list.Items[2]) == "分析失败" || Status(list.Items[3]) == "分析失败") {
                app.Shutdown(17);
                return;
            }
            if (frames.Items.Count == 0) return;
            var worker=(Process)type.GetField("localWorker",flags).GetValue(ui);
            if (firstWorker == null) {
                firstWorker = worker;
                list.SelectedIndex = 3;
                return;
            }
            if (!Status(list.Items[3]).StartsWith("已完成")) return;
            if (firstWorker != worker || worker.HasExited) { app.Shutdown(16); return; }
            foreach (var item in list.Items) Console.WriteLine(Status(item));
            Snapshot(w,"finish");
            Console.WriteLine(((TextBlock)w.FindName("Summary")).Text);
            Console.WriteLine(clock.Elapsed);
            app.Shutdown(Status(list.Items[0]) == "已取消" && Status(list.Items[1]) == "分析失败"
                && Status(list.Items[2]).StartsWith("已完成") && Status(list.Items[3]).StartsWith("已完成") && ((Image)w.FindName("Preview")).Source != null ? 0 : 4);
        };
        timer.Start();
        return app.Run();
    }

    static string Status(object job) {
        return (string)job.GetType().GetProperty("Status").GetValue(job,null);
    }
}