# SemanticVideo 中文快速上手

一段视频对应一个 `.semantic.json` 文件。里面包含带时间位置的观察、语音、画面质量和证据引用。你可以用同一份文件搜索素材、审阅结果和生成粗剪。

## 主分支新增功能（尚未发布）

下面八项已在主分支实现。现有 v0.5.0 安装包不包含这些改动。命令行示例需要在最新源码目录中运行，桌面功能需要用该源码构建的程序。各阶段的验收方法见[路线图](../ROADMAP.md)。

1. **核对分析结果**。区分模型未返回的字段、明确的空值和格式错误。过短的数字也可能被文字过滤规则忽略，请回看证据帧。
2. **处理长视频**。分批读取运动预览，对符合条件的相邻采样点复用解码结果。解码与视觉推理的计时见[实测记录](../benchmarks/README.md#checkout-compared-with-the-v050-runtime)。
3. **找回历史任务**。在桌面「历史记录」中搜索文件名、描述或字幕，打开已有报告无需重新推理。损坏或超过 64 MiB 的报告会被跳过。
4. **跨视频检索**。把多份工作副本加入同一个索引，用主体、动作、文字和时间范围组合定位。时间范围按秒计算，返回与范围重叠的片段。
5. **修正结果**。在 Studio 用 **Edit fields** 修改画面或台词，经 **Apply correction** 确认后，用 **Save reviewed JSON** 另存。用 **Open JSON** 重新打开后仍可用 **Undo review** 撤销。
6. **重新剪辑**。重新生成粗剪时优先考虑已通过的镜头，排除已驳回的素材。渲染时可用 `--encoder auto`，FFmpeg 缺少 libx264 时会尝试 OpenH264。
7. **控制本地数据**。每份模型配置可单独关闭持久缓存。已有缓存、报告和证据图片会保留。对外分享时可单独导出精简副本。
8. **验证完整流程**。用真实视频从检索、校对一路验证到生成粗剪、渲染 MP4 和检查分享副本。导入目标剪辑软件后仍需核对时间线。

将审阅副本另存为 `reviewed.semantic.json`，放在原报告旁以保留相对路径。桌面历史仍读取原报告。更改审阅结果后，请重新生成剪辑计划并更新索引。同一文档的多个版本会相互覆盖，索引中只添加要使用的版本。

```powershell
uv run semanticvideo library catalog.sqlite reviewed.semantic.json
uv run semanticvideo search catalog.sqlite "主体:汽车 after:4 before:7 kind:scene"
uv run semanticvideo plan reviewed.semantic.json --target-duration 6
uv run semanticvideo share reviewed.semantic.json -o timings.json
uv run semanticvideo share timings.json --check
```

`plan` 会更新工作副本。只分享新生成的 `timings.json`。默认保留时间、尺寸和质量等数据，排除原始路径、描述和转录。若要加入已审阅的场景摘要，在导出和检查时都加上 `--reviewed-text`。`--check` 仅校验允许的字段，摘要里的人名、地址等内容仍需人工检查。

## Windows 桌面版

从 [v0.5.0 正式版](https://github.com/TristinOrg/SemanticVideo/releases/tag/v0.5.0) 下载 Windows x64 ZIP，完整解压并保留 runtime 文件夹，双击 **SemanticVideo.exe**。

拖入一段或多段本地视频即开始分析。程序自带解码器、Python 和模型，首次启动可断网。内置 Qwen3.5-0.8B 默认每 2 秒生成一条中文描述，可在「模型设置」调整采样间隔（0.5–300 秒）。点击缩略图查看时间点与描述，点击「所有结果」找回历史任务。配置较低的电脑可以在「模型设置」中选择 OpenAI、Claude、Gemini、兼容接口或另一台电脑上的 Ollama。打开模型下拉框获取列表，用「测试连接」验证图片识别。保存后会加密记录配置并在下次启动恢复。使用外部服务发送采样画面前需确认，每段默认最多 12 帧。支持的目标和限制见[桌面版说明](../desktop/README.md)。

## 审阅和剪辑

打开任务目录里的 Studio.html，可以搜索“什么时候出现汽车”、输入“主体:汽车”或“after:10 before:30”。用 Highlights 筛选高光，点击粗剪条目定位原始片段。用 Open video 加载原片播放。画面描述来自采样帧，并不覆盖整个区间。点击 Inspect source and provenance 核对来源。时长、动作和文字需要复核。可用片段会生成 rough-cut.otio，兼容素材还会生成 FCPXML。

程序读取同名 SRT/VTT。可选在线音轨转写默认关闭，需要另行开启并确认。缓存和清理说明见[桌面版说明](../desktop/README.md)。实拍结果见[评测记录](../benchmarks/README.md)。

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

- 需要离线运行时，请使用桌面内置模型或命令行的本地分析模式。外部视觉服务可能收到采样画面，`--transcribe-openai` 会独立发送音频，离线使用时请勿开启。
- 重新分析会生成新文档。人工审阅后的文件请单独保存。缓存可能包含图片和转录，HTML 内含完整清单，分享前请检查隐私信息。
- 缓存中断后用相同参数重跑即可。模型权重或 FFmpeg 原地更新后建议使用新缓存。
- 搜索结果来自已有记录。没有命中时仍可能需要回看原片。用 `focus` 复查指定时间段，用 `gaps` 查询哪些字段尚未覆盖。

更多示例见[命令指南](workflows.md)。
