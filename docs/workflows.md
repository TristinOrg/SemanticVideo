# From one clip to a searchable library

Run the examples from the repository root. Python 3.12+ and uv are sufficient for
the checked-in manifest. Put FFmpeg and ffprobe on PATH for media operations.
Use a new output path for Studio, timelines and stories. Make a copy of important
sidecars before running commands that edit them.

## Choose where frames go

| Provider | Input and behavior |
| --- | --- |
| `offline` | Measures exposure, sharpness and change with Pillow. No captions about objects or people. |
| `ollama` | Sends images to the local loopback chat endpoint. Pass an installed vision model with `--model`. |
| `local-auto` | Checks the local model list and uses offline measurements if the requested model is unavailable. |
| `agent` | Imports a [verified task bundle](agent-workflow.md). |
| `json` | Imports reviewed shot descriptions. |
| `openai` | Uses the optional OpenAI SDK and sends sampled frames to the configured service. |

The default `auto` uses supplied agent or JSON inputs first and otherwise selects
OpenAI. Specify `offline` explicitly for a keyless signal-only run. The separate
`--transcribe-openai` option sends audio to a remote service even with local vision.

```sh
uv run semanticvideo analyze clip.mp4 --provider offline --include checksum --evidence-dir clip.frames --cache private/cache.db
uv run semanticvideo verify clip.semantic.json
uv run semanticvideo studio clip.semantic.json -o review.html
```

Open the HTML file and choose the matching video. Search, select an observation,
inspect its source, approve or reject it, then save a new sidecar. The HTML embeds
the full manifest including any private metadata. Video stays on disk. Playback
depends on browser codec support. Review decisions apply to annotations. Rebuild
indexes after review. Derived summaries are independent and may still quote older
material.

```sh
uv run semanticvideo analyze walk.mp4 --provider ollama --model gemma3 --language zh-CN --dynamic-frames --workers 2 --max-requests 100 --cache private/cache.db
uv run semanticvideo gaps walk.semantic.json --field moments.actions --start 3 --duration 4
uv run semanticvideo focus walk.semantic.json --start 3 --duration 4 --count 5 --ocr eng+jpn
```

Use `--rpm 30` to space visual requests. With `--request-cost 0.02 --budget 1`
the engine reserves an estimated 0.02 units per uncached description and stops
before exceeding 1 unit. Model usage, retries and audio charges can differ.
Inspect `analysis_runs[].parameters` in a completed manifest for the estimate.

Dynamic sampling adds a sensitive scene pass and retains the nine-frame budget.
Use it separately from the agent bundle workflow. The focus command reports
selected observations on stdout. Omit `--ocr` for quality alone. OCR needs the
Tesseract executable and named language packs. Use `enrich` with a validated
supplement to persist reviewed findings. See [coverage rules](reusable-understanding.md).

## Find and review passages

```sh
uv run semanticvideo library private/library.sqlite examples
uv run semanticvideo search private/library.sqlite "涩谷"
uv run semanticvideo ask examples/japan-trip/GX010231.semantic.json "When does Shibuya appear?"
uv run semanticvideo evaluate examples/japan-trip/GX010231.semantic.json examples/japan-trip/judgments.json --limit 1
```

Library updates entries by document ID and resolved path. Rebuild after deleting
or moving files. Search streams the catalog, so query work still scales with row
count. Answers quote indexed text. An unknown result cannot establish absence.
The example contains three judgments for a smoke test. For a meaningful benchmark,
use your own footage and independently annotated source IDs and time intervals.
`evaluate` reports recall, reciprocal rank and mean best temporal IoU.

For dense search install Sentence Transformers separately and supply a local
model directory. Use a joint image-text model for `--images`, which requires
checksummed representative frames. Use the same directory at query time.
Rebuild the index whenever weights change.

```sh
uv run --with sentence-transformers semanticvideo embed clip.semantic.json --images --model models/clip -o private/clip.vectors
uv run --with sentence-transformers semanticvideo similar private/clip.vectors "city lights" --model models/clip
```

## Edit and exchange

```sh
uv run semanticvideo plan clip.semantic.json --target-duration 30 --bpm 120 --protect-speech
uv run semanticvideo render clip.semantic.json --proxy -o preview.mp4
uv run --extra interchange semanticvideo timeline clip.semantic.json cut.otio
uv run --extra interchange semanticvideo timeline clip.semantic.json cut.otio --import-otio
uv run semanticvideo timeline clip.semantic.json cut.fcpxml
uv run semanticvideo story a.semantic.json b.semantic.json --beat street --beat sunset --seconds 4 --render sequence.mp4
```

Pacing uses a supplied constant tempo and available transcript ranges. It can
shorten the plan. Hardware options are `h264_nvenc`, `h264_qsv` and `h264_amf` on
compatible installations. Software H.264 is the default. The OTIO round trip
accepts a single cuts-only track retaining source URLs and SemanticVideo metadata.
FCPXML export needs a known constant frame rate. Stories use ordered search cues
or `*` for an unused shot. They render a normalized 720p30 MP4. Omit `--render`
to inspect the proposed beats.

## Maintain a project

```sh
uv run semanticvideo duplicates a.mp4 b.mp4
uv run semanticvideo duplicates --frames a.semantic.json b.semantic.json
uv run semanticvideo tracks a.semantic.json b.semantic.json
uv run semanticvideo relink clip.semantic.json moved/clip.mp4
uv run semanticvideo migrate legacy.semantic.json -o upgraded.semantic.json
uv run semanticvideo review clip.semantic.json annotation.scene.0001 approve --note "Checked against source"
```

Duplicate checking compares exact bytes. With `--frames` it reports similar
average hashes of verified frames for manual review. Simple images can collide.
Tracks follow explicit entity references within each document. Relinking requires the original checksum.
Migration accepts compatible 0.1–0.3 documents and preserves legacy descriptions.
Review, plan, relink, OTIO import and enrich can update the selected sidecar.
Reanalysis writes a fresh document. Keep manual edits in a separate version.

## Connect an agent

Configure a stdio client with an absolute repository directory and manifest path.

```json
{
  "mcpServers": {
    "semanticvideo": {
      "command": "uv",
      "args": ["--directory", "/path/to/SemanticVideo", "run", "--extra", "agent", "semanticvideo", "mcp", "/path/to/clip.semantic.json"]
    }
  }
}
```

The server offers `video_list`, `video_summary`, `video_moments`, `video_search`,
`video_gaps` and `video_evidence`. It reads selected documents at startup. Restart
after edits. No tool writes files or reads arbitrary source media.
