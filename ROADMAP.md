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

## Available on main

See the [workflow guide](docs/workflows.md) for local analysis, SQLite
checkpoints, optional OCR and multimodal search, read-only MCP, browser review,
multi-source stories and timeline exchange. These features are pre-release.
The portable manifest remains at schema 0.3.0.

## Next validation priorities

1. Measure event recall on manually labeled long takes, low-light footage and
   fast motion. Compare against fixed sampling under the same frame budget.
2. Benchmark retrieval latency and memory on large libraries. Compare hybrid
   search with keyword-only search using multilingual judgments.
3. Test optional model setups, Tesseract language packs, hardware encoders
   and exported timelines on supported platforms and actual editing stations.
4. Add semantic scene grouping beyond fixed-size chapters and improve
   story selection with continuity, pacing and explicit review constraints.
5. Expand the focused analyzer graph to cover more stages of full analysis.

## Future exploration

Consent-aware identity linking, GPS fusion, landmark recognition, richer
audio-event classification, rights policies and embedded metadata remain future ideas,
not current commitments.
