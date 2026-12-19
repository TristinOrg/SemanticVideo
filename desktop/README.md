# SemanticVideo Desktop

完整解压到本地文件夹，双击 SemanticVideo.exe，将本地视频拖入窗口。请保留旁边的 runtime 目录。
适用于 Windows 10/11 x64 和 .NET Framework 4.8。无需额外安装 Python、FFmpeg 或下载模型。

## 离线中文描述

唯一内置模型为 Qwen3.5-0.8B Q4_K_M，随包提供视觉投影组件和 Vulkan、CPU 两套 llama.cpp 运行库。首次启动不需要下载。旧版的本地模式会自动切换到 Qwen，已有外部服务配置仍可使用。

第一次分析时自动选择显卡。优先使用有足够空闲显存的 Vulkan 独立显卡，再尝试可用的集成显卡。没有合适的显卡或驱动、显卡初始化或推理失败时，自动用 CPU 运行。结果摘要会显示使用的设备。

同一个窗口连续分析视频时复用模型。首次启动可能需要编译显卡着色器。模型会占用内存或显存，关闭窗口或取消正在分析的本地任务即可释放。内置推理程序只监听本机随机端口，每次启动生成临时访问密钥，无需联网。外部服务沿用单独的请求流程。

打开「模型设置」，选择「离线中文描述」，输入 0.5 到 300 秒的采样间隔，点击「保存并使用」。默认每 2 秒采样一次，检测到切镜后重新开始计时。超过 3 秒的区间优先选择有持续运动的画面，缩略图时间为采样点。40 秒的视频按 1、2、5 秒间隔分别约有 40、20、8 条描述。间隔越短，推理耗时和结果占用的磁盘空间越多。实际时间点取决于视频帧率。修改设置只影响新任务，已有报告需要重新分析才能更新。

每条描述来自该时间点的单张缩略图，送入模型的图片最长边为 384 像素。报告中的时长为到下一次采样或视频结束的间隔。期间的短暂事件可能漏掉，数量、动作、颜色也可能判断错误。点击缩略图可以核对画面。

## 找回历史任务

点击窗口顶部「历史记录」，程序会在后台读取 `%LOCALAPPDATA%\SemanticVideo\Results` 下的本地任务，最近更新的排在前面。查阅记录不会启动推理或调用网络服务。搜索框可以输入视频文件名、画面描述、主体、动作、画面文字或字幕。多个词用空格隔开，如 `旅行 汽车 机场`，每个词都需命中文件名或同一片段。清空搜索框恢复全部片段。

点击缩略图复核证据，点击「打开报告」进入 Studio。「返回任务」可切回当前队列。查看历史期间分析仍会继续，完成后点击「刷新」。在任一视图拖入新视频都会切回分析队列。原片移动后仍可查看结果目录中的描述和缩略图。预览图缺失或无法读取时，时间和描述仍然保留。

「打开结果根目录」可查看所有目录。历史列表只读取每个任务的 `video.semantic.json`，另存的审核副本请在 Studio 中单独打开。未完成、损坏、没有可用场景或清单超过 64 MiB 的任务会跳过。程序不会根据清单读取外部路径的预览，也不跟随链接目录。

## 结果与缓存

报告和缩略图可能包含本地文件路径和画面，分享前请先检查。各任务目录包含原始尺寸证据帧、video.semantic.json 和 Studio.html。可用素材默认生成目标 15 秒的粗剪计划和 rough-cut.otio，恒定帧率素材还可导出 rough-cut.fcpxml。报告可按主体、动作、时间和高光筛选。实体仅按标签关联，无法确认同一人物。运动来自低分辨率帧间位移估计，文字、场景与剪辑建议均需人工核对。

在「模型设置」中为当前配置勾选「跳过分析缓存」即可让新任务不读取或更新缓存。仍会保存任务报告、证据帧和粗剪。旧缓存不会被清除，外部服务复跑可能重新计费。

结果根目录 .semanticvideo.sqlite 还会缓存画面、描述和字幕。清理时请先退出，再删除任务目录和该缓存文件。缓存不会保存 API 密钥。间隔变更可复用相同画面。

同名 UTF-8 SRT 或 VTT 优先导入。无字幕时默认不转写。OpenAI、Responses 或兼容接口可手动开启 whisper-1 转写，须支持 /audio/transcriptions，音频超过 24 MB 请使用字幕。确认后会发送完整压缩音轨。音量和节奏分析在本地运行，语义声音分类需在 SDK 单独提供分类器。

## 命令行

运行 SemanticVideo.cmd --help。用 --interval-seconds 2 启用与桌面一致的镜头窗口，用 --rough-cut-seconds 15 生成计划。CLI 需要显式选择视觉提供方，默认只测本地信号。

## Bundled components

FFmpeg and ffprobe are independent executables under runtime/media-tools. See its LICENSE.txt and SOURCES.txt for the source revision, build project and archive checksum.

See SOURCES.txt for exact URLs and SHA-256 digests. Python, NumPy, Pillow and other
dependency notices are in runtime and its dist-info folders. OpenCV includes
its FFmpeg video backend. See runtime/cv2/LICENSE*.txt, the
[wheel build sources](https://github.com/opencv/opencv-python) and
[OpenCV third-party sources](https://github.com/opencv/opencv_3rdparty).

The ZIP includes an [Unsloth GGUF quantization](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF)
of [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B) with its F16 vision projector,
and the [llama.cpp b10831](https://github.com/ggml-org/llama.cpp/releases/tag/b10831)
Vulkan and CPU runtimes. See runtime/caption for bundled licenses and SOURCES.txt for hashes.

## 可选视觉服务

打开「模型设置」选择服务。网络服务模式在本机解码和缩放画面，请求逐帧中文描述，实际语言和质量取决于模型。需要支持图片输入的模型。

| 服务 | 基础地址 | 说明 |
| --- | --- | --- |
| OpenAI | https://api.openai.com/v1 | 填写 API Key 和可用的视觉模型名 |
| OpenAI 兼容接口 | 按服务商提供的地址填写，通常以 /v1 结尾 | 程序追加 /chat/completions |
| Ollama | http://127.0.0.1:11434 或自有服务器根地址 | 程序追加 /api/chat，需提前在服务端准备视觉模型 |
| OpenAI Responses | https://api.openai.com/v1 或代理基础地址 | 追加 /responses |
| Claude Messages | https://api.anthropic.com/v1 | 使用 x-api-key |
| Gemini | https://generativelanguage.googleapis.com/v1beta | 使用 x-goog-api-key |
| Azure OpenAI v1 | https://你的资源名.openai.azure.com/openai/v1 | 使用 api-key，手动填写部署名称 |

### 配置流程

1. 从预设中选择服务，或用「新配置」为同一种协议添加多个地址和账号。LM Studio、llama.cpp、vLLM、OpenRouter、百炼、硅基流动、智谱和火山方舟使用兼容接口。请按实际地域和服务版本核对地址。
2. 填好密钥后打开模型下拉框，或点「获取模型」。已保存的模型在打开设置时自动刷新列表。服务不提供模型列表时可直接输入模型 ID。列表可能包含纯文本模型。
3. 点「测试连接」会实际发送一张白底红圆 JPEG，可能产生一次费用。对照回答确认模型识别了红圆。测试不使用任何视频。
4. 点「保存并使用」。切换另一项前请保存本次修改。移除时点「移除」再保存。取消会放弃未保存的配置更改。

低配置电脑建议使用托管服务或另一台机器上的 Ollama。本机 Ollama 仍消耗本机内存和算力。公网使用 HTTPS。仅本机或无密钥的私有局域网 IPv4 地址可用 HTTP，明文传输只适合可信环境。

每批发送前会请求确认。默认每段最多 12 张 JPEG，可设为 1–60。外部服务的默认间隔为 5 秒，可单独设置。预计超过发送上限时会自动拉长间隔。每张一次请求，可能产生费用。取消无法撤回已发送的画面。不会发送原文件或文件名。仅明确启用转写时发送音轨。选用外部服务时，请先确认该服务的数据处理方式。

配置只对后续任务生效，重试使用当前配置。密钥通过标准输入交给子进程，不写入报告。设置和密钥经 Windows DPAPI 当前用户加密后保存在 %LOCALAPPDATA%\SemanticVideo\profiles.dat。重启时恢复上次选择。同一 Windows 账户下的其他程序也可能解密该文件。关闭程序后删除此文件可清空所有配置。切换服务不会自动转移密钥，修改地址后需重新输入。
