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
multi-source stories and timeline exchange. These features ship in v0.4.0.
The portable manifest remains at schema 0.3.0.

## Validation after v0.4.0

[Recorded results](benchmarks/README.md) cover five short independent videos,
indexed and visual retrieval smoke tests, a Windows GPU and local model adapters.
The next evaluation needs longer multi-shot productions, varied lighting,
independent reference annotations, platform-specific editing applications
and larger multilingual libraries.

## Future exploration

Consent-aware identity linking, GPS fusion, landmark recognition, richer
audio-event classification, rights policies and embedded metadata remain future ideas,
not current commitments.
