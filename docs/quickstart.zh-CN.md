# SemanticVideo 中文快速上手

一段视频对应一个 `.semantic.json` 文件。里面包含带时间位置的观察、语音、画面质量和证据引用。你可以用同一份文件搜索素材、审阅结果和生成粗剪。

## Windows 桌面预览版

登录 GitHub，在 [Windows Desktop 构建页](https://github.com/TristinOrg/SemanticVideo/actions/workflows/desktop.yml) 打开成功的构建，下载 Artifacts 中的 SemanticVideo-Qwen-windows-x64。完整解压外层和内层 ZIP，保留 runtime 文件夹，双击 **SemanticVideo.exe**。

拖入一段或多段本地视频即开始分析。程序自带解码器、Python 和模型，首次启动可断网。内置 Qwen3.5-0.8B 默认每 2 秒生成一条中文描述，可在「模型设置」调整采样间隔（0.5–300 秒）。点击缩略图查看时间点与描述，点击「所有结果」找回历史任务。配置较低的电脑可以在「模型设置」中选择 OpenAI、Claude、Gemini、兼容接口或另一台电脑上的 Ollama。打开模型下拉框获取列表，用「测试连接」验证图片识别。保存后会加密记录配置并在下次启动恢复。使用外部服务发送采样画面前需确认，每段默认最多 12 帧。支持的目标和限制见[桌面版说明](../desktop/README.md)。

## v0.4.0 便携工具包

从 [GitHub 正式版](https://github.com/TristinOrg/SemanticVideo/releases/tag/v0.4.0) 下载 Windows x64 ZIP，完整解压后打开 Studio.html。用 Open JSON 切换清单，用 Open video 选择原片。整个过程无需启动网站或登录。

要分析新视频，请将 FFmpeg 和 ffprobe 加入 PATH，再把视频拖到 Review.cmd 上。程序在原片旁新建结果目录。压缩包包含 Python 及基础依赖，不含 FFmpeg、模型权重和可选集成。实拍测试和限制见[评测记录](../benchmarks/README.md)。

## 先体验样例

安装 Python 3.12+ 和 uv，在仓库根目录执行以下命令。这个步骤无需模型、密钥或视频原件。

```powershell
uv run semanticvideo ask examples/japan-trip/GX010231.semantic.json "涩谷"
uv run semanticvideo studio examples/japan-trip/GX010231.semantic.json -o review.html
```

打开 `review.html`，搜索“涩谷”，可以看到 42.1 秒开始的台词。点击记录查看时间和依据，选择通过或驳回后另存一份 JSON。样例没有附带视频。

![离线审阅界面](studio.png)

## 使用自己的视频

将 FFmpeg 和 ffprobe 加入 PATH。先试纯本地流程。

```powershell
uv run semanticvideo analyze clip.mp4 --provider offline --include checksum --cache private/cache.db --evidence-dir clip.frames
uv run semanticvideo verify clip.semantic.json
uv run semanticvideo studio clip.semantic.json -o clip.html
```

打开生成的 HTML，点击 Open video，选择同一段原片。离线测量只提供画质、音量等信号。若希望识别具体内容，可以使用已安装的 Ollama 视觉模型。

```powershell
uv run semanticvideo analyze clip.mp4 --provider ollama --model gemma3 --language zh-CN --cache private/cache.db --dynamic-frames -o described.semantic.json
uv run semanticvideo ask described.semantic.json "东京塔"
uv run semanticvideo library private/library.sqlite .
uv run semanticvideo search private/library.sqlite "东京塔"
```

也可以使用[外部 Agent 任务](agent-workflow.md)。保留任务目录和模板中的 task_digest。导入时使用与生成时相同的语言和采样参数。

## 需要注意的边界

- 默认在本地运行。只有显式选择 --provider openai 才会调用云端视觉服务。--transcribe-openai 会独立发送音频，离线使用时请勿开启。
- 重新分析会生成新文档。人工审阅后的文件请单独保存。缓存可能包含图片和转录，HTML 内含完整清单，分享前请检查隐私信息。
- 缓存中断后用相同参数重跑即可。模型权重或 FFmpeg 原地更新后建议使用新缓存。
- 搜索结果来自已有记录。没有命中时仍可能需要回看原片。用 `focus` 复查指定时间段，用 `gaps` 查询哪些字段尚未覆盖。

更多示例见[命令指南](workflows.md)。
