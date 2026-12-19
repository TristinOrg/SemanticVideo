# SemanticVideo Desktop

完整解压到本地文件夹，双击 SemanticVideo.exe，将本地视频拖入窗口。请保留旁边的 runtime 目录。
适用于 Windows 10/11 x64 和 .NET Framework 4.8。无需额外安装 Python、FFmpeg 或下载模型。

## 两种离线模式

增强包（SemanticVideo-Qwen）内置 Qwen3.5-0.8B Q4_K_M 和 CPU 版 llama.cpp，无需外部服务、显卡或额外下载。新用户默认得到中文画面描述。已有用户保留上次选择，可在「模型设置」选「离线中文描述 · Qwen3.5」。切换回小包时缺少的内置模型会回退到快速检测。

中文描述每段最多采样 4 帧，约每 5 秒一帧，长视频拉大间隔。每个采样画面最长边 256 像素，单独推理。短暂事件可能漏掉，数量、动作、颜色也可能判断错误。不会处理音频或总结连续剧情。小包不包含 Qwen。

## 快速检测

点击缩略图查看检测框和时间点。「出现帧数」统计有该目标的采样帧数，不代表对象数量。
默认约每秒采样一次，使用 MobileNet-SSD VOC 识别 20 类目标，可能漏掉短暂出现或较小的对象。
长视频仅展示部分预览。所有检测记录保存在 video.semantic.json。内置离线模式不含语音转写或生成式描述。

「所有结果」打开 %LOCALAPPDATA%\SemanticVideo\Results。每个任务单独保存。
报告和缩略图可能包含本地文件路径和画面，分享前请先检查。删除对应结果子目录即可清理，无需删除原视频。

## Bundled components

See SOURCES.txt for exact URLs and SHA-256 digests. Python, NumPy, Pillow and other
dependency notices are in runtime and its dist-info folders. The CPU detector is
from chuanqi305/MobileNet-SSD (runtime/MobileNet-LICENSE.txt). OpenCV includes
its FFmpeg video backend. See runtime/cv2/LICENSE*.txt, the
[wheel build sources](https://github.com/opencv/opencv-python) and
[OpenCV third-party sources](https://github.com/opencv/opencv_3rdparty).

The enhanced ZIP includes an [Unsloth GGUF quantization](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF)
of [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B) with its F16 vision projector,
and the [llama.cpp b10831](https://github.com/ggml-org/llama.cpp/releases/tag/b10831)
CPU runtime. See runtime/caption for bundled licenses and SOURCES.txt for hashes.

## 可选视觉服务

打开「模型设置」选择服务。网络服务模式在本机解码和缩放画面，跳过 MobileNet-SSD，请求逐帧中文描述，实际语言和质量取决于模型。需要支持图片输入的模型。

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

每批发送前会请求确认。默认每段最多 12 张 JPEG，可设为 1–60。约每 5 秒一张，长视频按预计帧数拉大间隔。每张一次请求，可能产生费用。取消无法撤回已发送的画面。不会发送原文件、音轨或文件名。选用外部服务时，请先确认该服务的数据处理方式。

配置只对后续任务生效，重试使用当前配置。密钥通过标准输入交给子进程，不写入报告。设置和密钥经 Windows DPAPI 当前用户加密后保存在 %LOCALAPPDATA%\SemanticVideo\profiles.dat。重启时恢复上次选择。同一 Windows 账户下的其他程序也可能解密该文件。关闭程序后删除此文件可清空所有配置。切换服务不会自动转移密钥，修改地址后需重新输入。
