# SemanticVideo Desktop

完整解压到本地文件夹，双击 SemanticVideo.exe，将本地视频拖入窗口。请保留旁边的 runtime 目录。
适用于 Windows 10/11 x64 和 .NET Framework 4.8。无需额外安装 Python、FFmpeg 或下载模型。

点击缩略图查看检测框和时间点。「出现帧数」统计有该目标的采样帧数，不代表对象数量。
默认约每秒采样一次，使用 MobileNet-SSD VOC 识别 20 类目标，可能漏掉短暂出现或较小的对象。
长视频仅展示部分预览。所有检测记录保存在 video.semantic.json。此版本不包含语音转写或生成式描述。

「所有结果」打开 %LOCALAPPDATA%\SemanticVideo\Results。每个任务单独保存。
报告和缩略图可能包含本地文件路径和画面，分享前请先检查。删除对应结果子目录即可清理，无需删除原视频。

## Bundled components

See SOURCES.txt for exact URLs and SHA-256 digests. Python, NumPy, Pillow and other
dependency notices are in runtime and its dist-info folders. The CPU detector is
from chuanqi305/MobileNet-SSD (runtime/MobileNet-LICENSE.txt). OpenCV includes
its FFmpeg video backend. See runtime/cv2/LICENSE*.txt, the
[wheel build sources](https://github.com/opencv/opencv-python) and
[OpenCV third-party sources](https://github.com/opencv/opencv_3rdparty).

## 可选视觉服务

打开「模型设置」选择服务。默认使用内置离线模型。其他模式在本机解码和缩放画面，跳过 MobileNet-SSD，返回逐帧中文描述。需要支持图片输入的模型。

| 服务 | 基础地址 | 说明 |
| --- | --- | --- |
| OpenAI | https://api.openai.com/v1 | 填写 API Key 和可用的视觉模型名 |
| OpenAI 兼容接口 | 按服务商提供的地址填写，通常以 /v1 结尾 | 程序追加 /chat/completions |
| Ollama | http://127.0.0.1:11434 或自有服务器根地址 | 程序追加 /api/chat，需提前在服务端准备视觉模型 |

低配置电脑建议使用托管服务或另一台机器上的 Ollama。本机 Ollama 仍消耗本机内存和算力。公网使用 HTTPS。仅本机或无密钥的私有局域网 IPv4 地址可用 HTTP，明文传输只适合可信环境。

每批发送前会请求确认。默认每段最多 12 张 JPEG，可设为 1–60。约每 5 秒一张，长视频按预计帧数拉大间隔。每张一次请求，可能产生费用。取消无法撤回已发送的画面。不会发送原文件、音轨或文件名。选用外部服务时，请先确认该服务的数据处理方式。

配置只对后续任务生效，重试使用当前配置。密钥通过标准输入交给子进程，不写入报告。关闭程序后清除会话设置，下次启动恢复离线。切换服务不会自动转移密钥，修改地址后需重新输入。
