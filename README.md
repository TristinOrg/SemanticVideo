# SemanticVideo

Search video by what happened, inspect the evidence and take selected shots into an edit.

[中文快速上手](docs/quickstart.zh-CN.md) · [CLI recipes](docs/workflows.md) · [Format](docs/semantic-format.md) · [Agent workflow](docs/agent-workflow.md)

SemanticVideo stores timed descriptions, speech, quality signals and evidence in
a portable JSON file next to each video. Reuse the same observations from Python,
a terminal, an MCP client or an offline browser.

## On main since v0.5.0

Search saved Windows tasks, filter across videos, correct scenes and transcripts in Studio and share a restricted timing report. New source changes also reduce repeated decoding and enforce human decisions during export. See the [eight completed stages](ROADMAP.md), [review and sharing commands](docs/workflows.md#review-correct-and-share-on-main) and [measured results](benchmarks/README.md#checkout-compared-with-the-v050-runtime). The release links below still point to the original v0.5.0 build.

## Windows Desktop

[Download Windows x64](https://github.com/TristinOrg/SemanticVideo/releases/download/v0.5.0/SemanticVideo-0.5.0-windows-x64.zip) · [Desktop guide in Chinese](desktop/README.md)

Extract the ZIP. Keep `runtime` beside **SemanticVideo.exe**. Double-click
the EXE and drop one or more local videos into the window. The Chinese-language
desktop app includes Python, FFmpeg, ffprobe and Qwen3.5-0.8B Q4_K_M with its vision projector.
It runs offline on Windows x64, selecting a suitable Vulkan GPU automatically
and falling back to CPU. The model stays loaded between videos in the same
window. Closing the window or cancelling a running local job frees the model.
The app saves previews, JSON and Studio reports
under `%LOCALAPPDATA%\SemanticVideo\Results`. Use **模型设置** to switch to OpenAI Chat or Responses, Claude Messages, Gemini, Ollama, Azure or a compatible vision service for timestamped captions. Save named profiles with Windows user encryption, fetch model IDs and test a synthetic image before using your footage. Each batch requires confirmation before sharing sampled JPEGs. The default interval is two seconds. A detected cut starts a fresh window.
Set the interval to 0.5–300 seconds under **模型设置**. External profiles
default to five seconds and keep a separate request cap.

To build on Windows with Python 3.12 and .NET Framework 4.8, run
`python tools/desktop.py`. The first build downloads verified assets to
`build/desktop`. Subsequent builds can reuse that cache offline. Add
`--video C:\clips\sample.mp4` to exercise the packaged UI with real footage.
The build writes `dist/SemanticVideo-Qwen-windows-x64.zip` after testing.

## Download v0.5.0

[Windows x64 portable ZIP](https://github.com/TristinOrg/SemanticVideo/releases/download/v0.5.0/SemanticVideo-0.5.0-windows-x64.zip) · [Standalone Studio HTML](https://github.com/TristinOrg/SemanticVideo/releases/download/v0.5.0/SemanticVideo-Studio.html) · [Python wheel and source](https://github.com/TristinOrg/SemanticVideo/releases/tag/v0.5.0) · [Real footage benchmarks](benchmarks/README.md)

Open the standalone HTML locally. Use **Open JSON** to inspect a sidecar and **Open video** for playback. Search for `subject:car`, `ocr:EXIT` or `after:10 before:30`. Select Highlights to review ranked intervals. The Windows application writes a draft OTIO timeline when usable material exists, plus FCPXML for compatible sources.

The desktop worker runs the same `analyze_video` pipeline as Python. Use `interval_seconds=2`, `rough_cut_seconds=15` and a persistent `cache_path` for the same analysis profile. The SDK accepts a `ShotDescriber` and optional transcript or transcriber. The Python wheel excludes model weights. A cached run with `--refresh-missing visible_text` rechecks only windows lacking that field, subject to your request budget. Empty fields mean unknown.

**Upgrading from 0.3** — Unqualified `analyze` now measures local signals. Add `--provider openai` explicitly for remote descriptions. The portable sidecar schema remains 0.3.0. Rebuild disposable search indexes after updating.

## Try it without a video or an API key

With Python 3.12+ and [uv](https://docs.astral.sh/uv/) installed, run

```sh
git clone https://github.com/TristinOrg/SemanticVideo.git
cd SemanticVideo
uv run semanticvideo ask examples/japan-trip/GX010231.semantic.json "When does Shibuya appear?"
uv run semanticvideo studio examples/japan-trip/GX010231.semantic.json -o review.html
```

Open `review.html` in a browser. Select the scene at **41.20 s** or search for
**涩谷** to jump to the timed speech. The sample includes annotations only.
Choose a local video for playback when working with your own sidecars.

![Offline Studio showing a timed scene, speech, quality and review controls](docs/studio.png)

## Analyze your first video

With FFmpeg and ffprobe on PATH, try the offline workflow first.

```sh
uv run semanticvideo analyze clip.mp4 --provider offline --include checksum --cache private/cache.db
uv run semanticvideo verify clip.semantic.json
uv run semanticvideo studio clip.semantic.json -o clip.html
```

Offline mode measures picture and audio signals. For descriptions of objects
and actions, use a local vision model, a verified agent bundle or an optional
cloud provider. Read [the workflow guide](docs/workflows.md) for privacy,
model selection, search, timeline exchange and integration examples.

> [!IMPORTANT]
> SemanticVideo is an early specification and reference implementation. The
> `0.x` schema may change while real-world editing workflows are validated.

## Why

Traditional media containers store pixels, audio, subtitles, and technical
metadata. They do not provide a common representation of time-aligned scenes,
speech, subjects, events, locations, quality, evidence, or editing value.
Consequently, every AI application has to inspect the original media again.

SemanticVideo persists those observations as a sidecar manifest:

```text
GX010231.MP4
GX010231.semantic.json
```

The media remains the source of truth for pixels and audio. The manifest
describes what is known about the media, when it is true, and where that claim
came from.

## Design principles

- Every observation is explicitly time-aligned.
- Structural segments and overlapping semantic annotations are separate.
- Machine-generated claims carry confidence, evidence, and provenance.
- Time is represented exactly as integer ticks and a rate, not float seconds.
- Core schemas are provider-neutral and human-editable.
- Analysis is incremental, cacheable, and replaceable.
- Semantic understanding, edit decisions, timeline interchange, and rendering
  remain separate responsibilities.

## Current scope

Milestones 0 through 5 establish the reusable semantic cache layer and one
reference rough-cut consumer:

- Pydantic models for media, streams, exact time, segments, annotations,
  entities, evidence, and provenance
- JSON serialization and JSON Schema export
- cross-reference and temporal validation
- an example `.semantic.json` manifest
- deterministic `ffprobe` inspection for real video files
- a scriptable `semanticvideo inspect` command with JSON output
- FFmpeg scene-change detection and representative-frame extraction
- provider-neutral shot descriptions with an OpenAI adapter and reviewed JSON import
- deterministic multi-frame quality, audio-level, location, similarity, and editing
  signals that do not require an AI service
- one editing-oriented `.semantic.json` containing media, shots, descriptions,
  provenance, and analysis parameters
- validated, explainable `EditPlan` objects generated from structured editing signals
- deterministic FFmpeg trim-and-concatenate rendering with atomic output handling
- adaptive representative-frame sampling for long shots
- optional persistent keyframe evidence linked from semantic claims
- video/shot summary hierarchy and time-aligned moments inside shots
- explicit capability fields and covered source ranges
- focused supplements that preserve human-confirmed claims
- rebuildable JSONL search indexes across one or many manifests
- tests, linting, typing, CI, documentation, and architectural decisions

Optional local embeddings, read-only MCP tools and cuts-only OpenTimelineIO
exchange are available in the [workflow guide](docs/workflows.md).

## Developer setup

Requirements: Python 3.12+, [`uv`](https://docs.astral.sh/uv/), and FFmpeg's
`ffprobe` executable for media inspection.

```bash
uv sync --all-groups
uv run pytest
uv run ruff check .
uv run mypy src
uv run semanticvideo-schema --output semanticvideo.schema.json
```

Inspect a real video without invoking an AI model:

```bash
uv run semanticvideo inspect GX010231.MP4
uv run semanticvideo inspect GX010231.MP4 --output GX010231.inspect.json
```

The command reports source identity, exact duration, container, bitrate, video/audio/
subtitle streams, codecs, dimensions, frame rate, time base, rotation, color
metadata, audio layout, language, timestamps, and filesystem facts as JSON.

Generate the required editing information in one file:

```bash
export OPENAI_API_KEY=your_key
uv run --extra openai semanticvideo analyze GX010231.MP4 --provider openai --language zh-CN
```

No API key is required when Codex or another agent drives the analysis:

```bash
uv run semanticvideo prepare-agent GX010231.MP4 --output GX010231.task
# Ask the agent to complete GX010231.task/response.json.
uv run semanticvideo analyze GX010231.MP4 \
  --agent-response GX010231.task/response.json
```

The default `GX010231.semantic.json` contains core media facts, contiguous
shot ranges, three representative times per shot, structured scene descriptions,
editing fitness, audio levels when available, and segment relations.
The command fails instead of silently writing an incomplete manifest if description
generation is unavailable.

Persist reusable evidence and increase coverage for long shots:

```powershell
uv run semanticvideo analyze GX010231.MP4 `
  --adaptive-frames `
  --maximum-frame-interval 8 `
  --evidence-dir GX010231.semantic\keyframes
```

Before reopening the source, ask whether the manifest already covers a question:

```powershell
uv run semanticvideo gaps GX010231.semantic.json `
  --field moments.actions --start 30 --duration 10
```

If a focused agent inspection produces a validated supplement, merge it without
overwriting human-authored or human-reviewed claims:

```powershell
uv run semanticvideo enrich GX010231.semantic.json response.supplement.json
```

Build and query a disposable index (the manifests remain authoritative):

```powershell
uv run semanticvideo index GX010231.semantic.json -o semantic.index.jsonl
uv run semanticvideo search semantic.index.jsonl "Tokyo Tower Conan"
```

Turn the analysis into a reviewable rough cut:

```bash
uv run semanticvideo plan GX010231.semantic.json \
  --target-duration 60 --maximum-clip-duration 8
uv run semanticvideo render GX010231.semantic.json --output GX010231.roughcut.mp4
```

Optional information is opt-in and remains in that same JSON:

```bash
uv run semanticvideo analyze GX010231.MP4 --include technical --include metadata
uv run semanticvideo analyze GX010231.MP4 --include checksum --include raw
```

Descriptions produced elsewhere or reviewed by a person can be imported from an
object keyed by shot ID:

```bash
uv run semanticvideo analyze GX010231.MP4 --descriptions descriptions.json
```

Load and validate a manifest:

```python
from pathlib import Path

from semanticvideo import SemanticVideoDocument

document = SemanticVideoDocument.model_validate_json(
    Path("examples/japan-trip/GX010231.semantic.json").read_text()
)
print(document.media.duration.seconds)
```

See [agent workflow](docs/agent-workflow.md),
[reusable understanding](docs/reusable-understanding.md),
[editing and rendering](docs/editing-and-rendering.md),
[video analysis](docs/video-analysis.md),
[media inspection](docs/media-inspection.md),
[the semantic format](docs/semantic-format.md), [architecture](docs/architecture.md),
and [roadmap](ROADMAP.md) for details.

## Project status

SemanticVideo is pre-alpha. Contributions and concrete media workflows are
welcome, but consumers should pin an exact schema version and retain their
original media.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes use Conventional Commits, for
example `feat(schema): add exact time ranges`.

## License

Licensed under the [Apache License 2.0](LICENSE).
