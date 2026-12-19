# Changelog

## Unreleased

- Stream motion analysis and batch eligible audio and video intervals.
- Distinguish missing, empty and malformed observations in cached results.
- Restore local desktop history, search fields across videos and edit reviewed JSON.
- Respect manual decisions in rough cuts and support Windows OpenH264 fallback.
- Add per-profile cache bypass and restricted JSON and HTML sharing.

## 0.5.0 - 2026-12-20

- Run Windows Desktop and the SDK through one analysis pipeline.
- Ship Qwen3.5-0.8B with Vulkan, CPU fallback, FFmpeg and ffprobe.
- Add shot-aware intervals, structured scenes, evidence, motion and field coverage.
- Import local subtitles and offer opt-in remote transcription.
- Review highlights, search by field and export editable rough cuts.
- Keep the sidecar schema at 0.3.0 and make Windows packaging manual.

## 0.4.0 - 2026-12-20

- Default to local signals and require explicit selection for cloud vision.
- Provide a standalone HTML reviewer and Windows x64 portable build.
- Add fixed-budget motion sampling, local object tracks and sound classification.
- Publish reproducible real-footage timings and visual retrieval checks.

- Check source identity, merge coverage and resume per-stage analysis.
- Search local libraries, inspect timed evidence and review in offline Studio.
- Add local providers, optional vector retrieval, MCP and timeline exchange.
- Support multi-source stories, paced cuts, proxy output and typed migration.
- New agent tasks bind response templates to media and frame checksums.
  Regenerate older unbound bundles before using the CLI import path.
- Keep document schema 0.3.0 compatible with existing manifests.

## 0.3.0 - 2026-08-12

### Added

- Time-aligned semantic moments and video/shot summary hierarchy.
- Claim nature for observations, inferences, assessments, and user assertions.
- Capability field and source-range coverage declarations.
- Adaptive representative frames and optional persistent evidence artifacts.
- Focused supplement merging with protection for human-confirmed claims.
- Rebuildable JSONL semantic indexes plus `gaps`, `enrich`, `index`, and `search`.

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [0.2.0] - 2026-08-09

### Added

- Repository foundation, documentation, tests, and continuous integration.
- Initial provider-neutral SemanticVideo schema and JSON Schema export.
- Example Japan trip semantic manifest.
- Deterministic `ffprobe` media inspection and `semanticvideo inspect` CLI.
- Fixture-driven parser coverage and a synthetic video integration test.
- Single-file `semanticvideo analyze` pipeline with FFmpeg shot detection,
  representative frames, structured shot content, and traceable provenance.
- Optional OpenAI vision and reviewed JSON description providers.
- Opt-in technical, embedded metadata, SHA-256, and raw FFprobe information.
- Schema 0.2 compatibility foundation for scene summaries, audio observations,
  actionable editing signals, explicit capability states, and segment relations.
- Multi-frame sampling with deterministic exposure, sharpness, visual-change,
  audio-level, embedded-location, duplicate, and same-scene analysis.
- API-key-free agent task bundles and validated multimodal response import.
- Optional OpenAI `whisper-1` word/segment timestamp transcription with speech
  annotations merged into the single semantic manifest.
- Validated `EditPlan` and `EditClip` contracts with exact source ranges and document
  reference checks.
- Automatic rough-cut planning using usability, quality, interest, recommended
  ranges, and duplicate groups.
- Safe, atomic FFmpeg H.264/AAC rendering through the `plan` and `render` CLI
  commands.
- Optional per-clip pacing caps for multi-shot target-duration rough cuts.
