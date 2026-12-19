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
