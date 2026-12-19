# Roadmap

SemanticVideo is developed as independently reviewable milestones. Later work must
not compromise the provider-neutral schema foundation.

## Completed through 0.3.0

- **Milestone 0 — Repository foundation:** packaging, documentation, tests,
  linting, typing, CI, contribution guidance, and ADRs.
- **Milestone 1 — Core schema:** exact time, media identity, streams, structural
  segments, typed annotations, entities, evidence, provenance, validation, JSON
  serialization, and JSON Schema export.
- **Milestone 2 — Media inspection:** safe `ffprobe` execution, technical stream
  metadata, scriptable CLI, fixtures, and synthetic integration testing.
- **Milestone 3 — Content understanding:** FFmpeg shot detection, multi-frame
  evidence, structured scene summaries, quality/audio/location/editing signals,
  relations, optional timestamped transcription, and provider-neutral adapters.
- **Milestone 4 — Agent-native editing slice:** portable evidence bundles for Codex
  or another agent, validated response import without an API key, explainable
  `EditPlan` generation, pacing controls, and atomic FFmpeg rough-cut rendering.
- **Japan trip workflow:** a real source video can now travel from analysis through a
  single semantic manifest to a human-reviewable MP4 rough cut.
- **Milestone 5 — reusable understanding:** adaptive evidence sampling, persistent
  keyframe artifacts, time-aligned moments, summary hierarchy, explicit field/range
  coverage, focused enrichment, and rebuildable semantic text retrieval.

## Released foundation

v0.4.0 added local workflows, a searchable catalog, editing interchange and offline Studio. v0.5.0 connected Windows Desktop to the SDK, bundled one Qwen3.5-0.8B model and introduced shot-aware interval analysis, local subtitles, optional remote transcription and draft timelines. The portable schema remains 0.3.0.

## Completed on main since v0.5.0

These are source changes. They require a checkout or a subsequent release. The existing v0.5.0 download is unchanged.

| Stage | Outcome | Acceptance check |
| --- | --- | --- |
| 1. Observation reliability | Preserve absent, empty and malformed fields across cache reads. Filter ambiguous OCR and unsupported place hints. | Compare a known overlay with footage containing no legible labels. Inspect field coverage after a cache hit. |
| 2. Long inputs | Stream downscaled motion samples, reuse source digests and batch nearby video and audio windows. | Verify 60 evidence timestamps and JPEG digests across both SDKs and repeat runs. |
| 3. Desktop continuity | Recover local history independently of the active queue. Search file names, scene details and subtitles. | Reopen reports without inference. Skip damaged entries and reject external preview paths. |
| 4. Cross-video retrieval | Combine textual, time and field filters in JSONL, SQLite and question answering. Return source and evidence references. | Find the same scene across indexes and follow its evidence to a timestamp. |
| 5. Human correction | Edit scene fields and speech, preserve review history and undo across sessions. Hide outdated derivatives from new searches. | Save from Studio, reload in the SDK and restore the prior observation. |
| 6. Edit delivery | Prefer approved shots, block rejected sources, protect sampled frames and validate timelines. | Render with the Windows codec fallback, check clip bounds and round-trip OTIO. |
| 7. Offline controls | Bypass cache per profile and generate restricted share copies with an explicit text policy. | Verify no-cache repeats and reject extra metadata in share validation. |
| 8. End-to-end validation | Exercise the Windows UI, browser, SDK, catalog and rendering with real and synthetic fixtures. | See [measurements and limitations](benchmarks/README.md#checkout-compared-with-the-v050-runtime) and the [workflow guide](docs/workflows.md). |

## Scope boundary

The workflow ends with a verified, reviewable edit and a deliberate sharing choice. Keep automatic analysis local by default. No second bundled model, biometric identity registry, hosted account system or full timeline editor is planned for this cycle. Real names, landmarks and actions require evidence. Matching labels across time does not prove identity.

Further changes should address observed failures. Useful evidence includes independent multilingual annotations, longer productions with challenging light or camera motion, and actual imports into target editors. Current automated interchange checks cover file structure and timing, not the behavior of every editing application.
