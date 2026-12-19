# Real footage benchmark

The source clips are [Intel sample videos](https://github.com/intel-iot-devkit/sample-videos/tree/57978890822836f2b4743852f04f62fc511757e4) under CC BY 4.0. Credit goes to Intel and the original contributors. No footage or model weights are redistributed. The JSON files contain measurements and clip names only.

## Reproduce

Use Python 3.12, uv, FFmpeg and ffprobe. From the checkout, put these five original MP4 files in one directory.

```powershell
$revision = "57978890822836f2b4743852f04f62fc511757e4"
$base = "https://raw.githubusercontent.com/intel-iot-devkit/sample-videos/$revision"
$clips = "bottle-detection","car-detection","classroom","fruit-and-vegetable-detection","person-bicycle-car-detection"
New-Item -ItemType Directory -Force media
foreach ($clip in $clips) {
    Invoke-WebRequest "$base/$clip.mp4" -OutFile "media/$clip.mp4"
}
uv run python benchmarks/real_video.py media
```

Compare SHA-256 values against [the recorded measurements](windows.json). No API key is needed. For optional visual retrieval, provide a local copy of [CLIP ViT-B/32](https://huggingface.co/sentence-transformers/clip-ViT-B-32/tree/327ab6726d33c0e22f920c83f2ff9e4bd38ca37f).

```sh
uv run --with "sentence-transformers<6" --with "transformers<5" --with torchvision python benchmarks/visual_search.py media models/clip
```

## Results

Windows x64, CPython 3.12.13, FFmpeg 8.1. Timings are wall seconds for in-process analysis including probe and video processing, excluding CLI startup. Each row uses medians over three trials. Cold means an empty application cache. The operating system file cache was not flushed. Warm runs immediately follow cold runs. Batch and motion runs use no application cache. Other processes and downloads were active during the measurements. These results are local observations, not hardware guarantees.

| Video | Duration | Cold | Warm | Motion | Batch |
|---|---:|---:|---:|---:|---:|
| Bottles | 39.85 | 0.4384 | 0.0691 | 0.5065 | 0.3664 |
| Parking | 30.16 | 0.4895 | 0.0809 | 0.5613 | 0.3813 |
| Classroom | 32.80 | 1.9165 | 0.1575 | 2.3518 | 1.6004 |
| Produce | 60.61 | 1.1016 | 0.0917 | 1.8765 | 1.5534 |
| Mixed traffic | 53.92 | 0.5689 | 0.0789 | 0.6346 | 0.4734 |

- Cold and warm sums were 4.5149 and 0.4781 seconds for about 217.34 seconds of footage. The warm run made zero new description calls. This is the offline signal provider. It excludes vision inference.
- Each method sampled three frames per clip. At one-second labeling resolution, a manual inspection marked nine approximate windows of visible cars and pineapples across three of the clips. Uniform selection touched 2/9 windows. Motion selection touched 8/9. Interval inclusion is a sampling metric only. The other two clips had no window labels. All clips were short, single-shot examples. No generalization to other cameras or domains is implied.
- Batch decode was slower on the produce clip. Keep it optional for long, sparsely sampled takes.
- The [visual retrieval run](visual.json) embedded 15 frames. The top retrieved file matched the expected category on 4/4 English probes. Both traffic clips count as valid for the car probe. This is a smoke test with known categories.
- The separate SQLite test generated 10,000 numbered captions alongside three example annotations. Ten selective queries after a warm-up took median 61.704 ms by full scan and 1.175 ms using the index. Peak traced Python allocations on one additional probe were 420,302 and 19,756 bytes. The test excludes index build time, native memory and generic high-frequency terms.

## Additional integration checks

A local MobileNet-SSD VOC run sampled 54 frames from the parking clip. Association generated seven candidate tracks. They are short-term hypotheses, not seven confirmed vehicles. The source audio was effectively silent. Tempo estimation was separately checked against a known 120 BPM signal and a real music excerpt. Tesseract 5.5.4 recovered a controlled “TOKYO 2026” overlay on parking footage. That test measures an inserted caption, not natural-scene OCR accuracy. An RTX 4070 Laptop GPU rendered a five-second NVENC preview. The real-media timeline passed an OTIO round trip and [FCPXML 1.10 DTD validation](https://github.com/CommandPost/CommandPost/blob/develop/src/extensions/cp/apple/fcpxml/dtd/FCPXMLv1_10.dtd). Final Cut Pro application import was not tested on Windows.


A local Moondream trial on the bottle clip repeated objects when given a contact sheet. The adapter now uses one center frame. Descriptions remain unverified. YAMNet returned Music on 25 overlapping windows of a 12-second test mix made from the traffic clip and a [music excerpt from librosa data](https://github.com/librosa/data/tree/main/audio). No source audio was redistributed. These adapter checks do not measure accuracy across the class vocabulary.

## Desktop vision profiles

The packaged desktop worker used llama.cpp build 10831 on loopback with a laptop RTX 4070. Each run requested the model list and sent a synthetic white image with a red disk before analyzing two Intel clips. Both models received identical JPEG bytes at the same six timestamps per clip. Each timing includes starting the embedded Python worker, decoding, model requests and local report export. Both rows use warmed-up runs. The first Qwen pass on the car clip took 41.01 s even after loading the model and testing the smaller synthetic image. SmolVLM returned English text despite a Chinese prompt. Qwen described the changing bottle count in Chinese but mistook empty asphalt for a night sky at 20.2 s. These are individual observations, with no accuracy score or cloud latency estimate.

| Model and quantization | car-detection (30.16 s) | bottle-detection (39.85 s) |
| --- | ---: | ---: |
| [SmolVLM-500M-Instruct Q8_0](https://huggingface.co/ggml-org/SmolVLM-500M-Instruct-GGUF) | 2.56 s | 1.38 s |
| [Qwen2.5-VL-3B-Instruct Q4_K_M](https://huggingface.co/ggml-org/Qwen2.5-VL-3B-Instruct-GGUF) | 3.02 s | 2.15 s |

To reproduce, extract the desktop ZIP and start a local multimodal server with its corresponding Q8_0 projector. For example, run these commands in separate PowerShell terminals from the repository root. Supply a new output directory for each run.

```powershell
llama-server -m SmolVLM-500M-Instruct-Q8_0.gguf --mmproj mmproj-SmolVLM-500M-Instruct-Q8_0.gguf --alias SmolVLM-500M --host 127.0.0.1 --port 18435 -c 4096 -np 1 --no-webui
python benchmarks/desktop_vision.py C:\SemanticVideo-Desktop\runtime media build\smol-results --model SmolVLM-500M
```

The runner checks for timestamped captions, thumbnail files and Studio reports, and records elapsed seconds in `measurements.json`. The response language and visual accuracy vary by model. Review the frames before relying on a caption.

## Desktop session performance

Windows x64, Core i7-13650HX, RTX 4070 Laptop GPU, llama.cpp b10831.
The original `bottle-detection.mp4` lasts 39.85 seconds. Each run generated
20 descriptions with Qwen3.5-0.8B Q4_K_M and a two-second sampling interval.
All 20 preview JPEG hashes and annotation time ranges matched the baseline.
Inference used the same 256-pixel image bound, instruction and 96-token limit.
Different backends and chat formatting can produce different caption lengths.

| Worker | Initial test | Packaged retest | Initial speedup |
| --- | ---: | ---: | ---: |
| Per-frame CPU baseline | 70.60 s | — | 1.00× |
| Vulkan first | 20.92 s | 55.26 s | 3.37× |
| Vulkan repeat | 5.56 s | 4.95 s | 12.70× |
| CPU first | 43.16 s | 33.54 s | 1.64× |
| CPU repeat | 34.95 s | 33.34 s | 2.02× |

Times cover client startup on the first job, decoding, inference and report writing.
The baseline at `ae18c05` launched a model process per frame. The new worker
loaded the model once per pair of videos. The packaged GPU retest overlapped
with other GPU activity and had very little free VRAM. Treat these as individual
measurements, not guaranteed latencies. Initial driver and shader setup can add
substantial cost. CPU and GPU caption content was not scored for accuracy.

To repeat, use extracted desktop packages and a fresh results directory. Omit
`--baseline` to test the new package alone. The runner checks each repeated job
for a single model load, matching timestamps, preview bytes and nonempty captions.

```powershell
python benchmarks/desktop_session.py C:\New\runtime media\bottle-detection.mp4 build\timing --baseline C:\Old\runtime
```

## v0.5.0 Windows release check

Intel clips from the revision above, Windows x64, RTX 4070 Laptop GPU, bundled Qwen3.5-0.8B Q4_K_M. One new worker per source, then a second request in that worker. Wall time includes startup, decoding, inference, JSON, Studio and timeline export. The second pass reused every cached observation. These are individual measurements under variable desktop load, including concurrent packaging, not averages or a hardware speed guarantee.

| Source | Duration | Interval | Frames | Cold | Cached | Label groups | Highlights | Edit clips |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| bottle-detection | 39.85 s | 2 s | 20 | 32.86 s | 0.76 s | 7 | 4 | 9 |
| car-detection | 30.16 s | 5 s | 6 | 16.02 s | 0.23 s | 7 | 2 | 4 |
| person-bicycle-car-detection | 53.92 s | 10 s | 6 | 22.21 s | 0.23 s | 7 | 2 | 4 |

Run `python benchmarks/desktop_session.py <runtime> <video.mp4> <new-directory> --interval 2` for a full GPU-auto and forced-CPU comparison. The table uses only the auto pair from `measure`. All three loaded the model once. The repeat figures measure cache reuse, not fresh inference.

- Validated the documents, recomputed each evidence digest and re-imported OTIO with matching clip counts. All 20 bottle windows had environment, subject and object labels. Fifteen had action labels. Field presence does not measure correctness.
- At the same six-frame budget the parking clip yielded subjects in three windows versus one with fixed starts. The 45.9 s image shows a car and bicycle, both present in the subject list. The person is missed. Label groups do not establish physical identity.
- Car footage at 16.5 s showed the silver and red cars described. OCR also returned an unsupported number and a generic plate label in two windows. Verify text and inferred motion against the source.
- A separate six-second composite from bottle and car footage used an artificial TEST42 overlay, sine tone and SRT cue. The pipeline located the cut at 3.04 s, read both overlays, measured audio and imported the cue. FCPXML was skipped for the variable-rate composite. Remote transcription was tested with a loopback fixture only.

## Checkout compared with the v0.5.0 runtime

### Interval analysis without a vision model

On Windows x64, the same Python runtime and bundled FFmpeg were used for both SDKs. We looped the real Intel bottle clip for 120 seconds, resized it to 320 × 180 at 12 fps and added a synthetic 600 Hz tone. This tests decoder and cache overhead. It does not measure Qwen inference or natural audio classification.

```powershell
ffmpeg -stream_loop -1 -i media/bottle-detection.mp4 -f lavfi -i sine=frequency=600:sample_rate=16000 -t 120 -vf scale=320:180,fps=12 -c:v mpeg4 -q:v 4 -c:a aac loop.mp4
python benchmarks/compare_interval.py C:\SemanticVideo\runtime loop.mp4
```

Three paired runs with alternating order, each with a fresh SQLite cache and one repeat. Times include analysis and evidence writes. Verification runs outside the timer. Cold means an empty analysis cache, not an empty OS disk cache.

| SDK | First pass, seconds | Median | Cached median | FFmpeg processes, first / cached |
| --- | --- | ---: | ---: | ---: |
| v0.5.0 | 16.859, 23.484, 23.703 | 23.484 | 1.261 | 123 / 1 |
| Checkout | 5.668, 5.769, 6.770 | 5.769 | 0.647 | 17 / 0 |

Every run produced 60 identical timestamp and JPEG checksum pairs. FFprobe runs are excluded from the process counts. Automatic frame batching applies only to nearby, aligned, low-resolution constant-rate samples. Compressed audio peak measurements may vary slightly with decoder seek position.

### Qwen desktop worker

Each original Intel clip ran through a fresh worker using the v0.5.0 runtime, then through its copy with checkout code, on an RTX 4070 Laptop GPU. Each worker immediately repeated its own job once. The two workers had separate analysis caches. Results below include startup and export. Workstation load varied considerably during these single trials.

| Source | Interval | Frames | Release first | Checkout first | Checkout repeat |
| --- | ---: | ---: | ---: | ---: | ---: |
| bottle-detection | 2 s | 20 | 21.99 s | 19.55 s | 0.46 s |
| car-detection | 5 s | 6 | 48.96 s | 39.01 s | 0.19 s |
| person-bicycle-car-detection | 10 s | 6 | 9.70 s | 20.73 s | 0.97 s |

The last clip regressed in wall time. These figures do not establish faster model inference. All 32 evidence files matched across implementations. All repeats hit every visual cache entry. Re-imported OTIO clip counts matched the JSON plans.

The original car clip generated two unsupported OCR labels, a two-digit number and a generic name for a license plate. Both were suppressed. A separate two-second bottle excerpt with a synthetic TEST42 overlay and an SRT cue retained both the overlay and the caption on two uncached jobs with one model load. Short real numbers can also be suppressed. This small comparison cannot establish OCR accuracy.

A catalog built from these three sidecars returned the car frame at 5.9 s for `video:car-detection 主体:汽车 after:4 before:7 kind:scene`. We corrected its summary, regenerated a six-second plan and rendered 6.02 s of MP4 with the bundled FFmpeg. We also verified that the restricted share omitted the corrected text by default.
