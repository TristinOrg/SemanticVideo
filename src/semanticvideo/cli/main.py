"""Scriptable SemanticVideo command-line interface."""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from semanticvideo import RationalTime, SemanticVideoDocument, TimeRange, __version__
from semanticvideo.analysis import analyze_video
from semanticvideo.analysis.agent_task import prepare_agent_task
from semanticvideo.analysis.incremental import (
    SemanticSupplement,
    apply_supplement,
    capability_gaps,
)
from semanticvideo.analysis.pipeline import INCLUDE_CHOICES
from semanticvideo.editing import (
    add_edit_plan,
    create_edit_plan,
    find_edit_plan,
    render_edit_plan,
)
from semanticvideo.errors import SemanticVideoError
from semanticvideo.media import inspect_media
from semanticvideo.providers import (
    AgentResponseProvider,
    JsonFileShotDescriber,
    OpenAIShotDescriber,
    OpenAITranscriber,
)
from semanticvideo.providers.local import Offline, Ollama
from semanticvideo.retrieval import load_index, read_documents, search, write_index
from semanticvideo.storage import atomic_text


def build_parser() -> argparse.ArgumentParser:
    """Build the root CLI parser."""

    parser = argparse.ArgumentParser(
        prog="semanticvideo",
        description="Inspect and describe video as reusable semantic metadata.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    inspect_parser = commands.add_parser(
        "inspect", help="Extract deterministic technical media metadata."
    )
    inspect_parser.add_argument("input", type=Path, help="Input media file.")
    inspect_parser.add_argument(
        "--ffprobe",
        default="ffprobe",
        help="ffprobe executable name or path (default: ffprobe).",
    )
    inspect_parser.add_argument(
        "--timeout",
        type=_positive_float,
        default=60.0,
        metavar="SECONDS",
        help="Maximum ffprobe runtime (default: 60).",
    )
    inspect_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Write JSON to this file instead of stdout.",
    )
    inspect_parser.add_argument(
        "--compact",
        action="store_true",
        help="Emit compact JSON instead of indented output.",
    )

    analyze_parser = commands.add_parser(
        "analyze",
        help="Generate reusable time-aligned video understanding as JSON.",
    )
    analyze_parser.add_argument(
        "--cache",
        type=Path,
        help="Resume successful visual requests from this SQLite file.",
    )
    analyze_parser.add_argument(
        "--max-requests", type=_positive_int, help="Cap uncached visual requests."
    )
    analyze_parser.add_argument(
        "--workers",
        type=_positive_int,
        default=1,
        help="Concurrent visual requests for thread-safe providers.",
    )
    analyze_parser.add_argument(
        "--dynamic-frames",
        action="store_true",
        help="Sample within-shot visual changes.",
    )
    analyze_parser.add_argument("--request-cost", type=_positive_float, default=0.0)
    analyze_parser.add_argument("--budget", type=_non_negative_float)
    analyze_parser.add_argument("--rpm", type=_positive_float)
    analyze_parser.add_argument(
        "--batch-frames", action="store_true", help="Decode each shot in one pass."
    )
    analyze_parser.add_argument(
        "--motion-frames",
        action="store_true",
        help="Prioritize motion without increasing the frame count.",
    )
    analyze_parser.add_argument(
        "--sound-model", type=Path, help="Local waveform YAMNet ONNX file."
    )
    analyze_parser.add_argument(
        "--sound-labels", type=Path, help="YAMNet class map CSV."
    )
    analyze_parser.add_argument("input", type=Path, help="Input video file.")
    analyze_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Output path (default: INPUT.semantic.json).",
    )
    analyze_parser.add_argument(
        "--provider",
        choices=("auto", "local-auto", "ollama", "offline", "openai", "json", "agent"),
        default="auto",
        help="Auto imports supplied descriptions or uses offline measurements.",
    )
    analyze_parser.add_argument(
        "--descriptions",
        type=Path,
        help="Reviewed JSON descriptions keyed by shot ID; selects the JSON provider.",
    )
    analyze_parser.add_argument(
        "--agent-response",
        type=Path,
        help="Validated response.json produced from a prepare-agent task bundle.",
    )
    analyze_parser.add_argument(
        "--model",
        default="gpt-5.6",
        help="OpenAI vision model (default: gpt-5.6).",
    )
    analyze_parser.add_argument(
        "--language",
        default="en",
        help="Language requested for scene descriptions (default: en).",
    )
    analyze_parser.add_argument(
        "--transcribe-openai",
        action="store_true",
        help="Add word-timestamp transcription with whisper-1 (requires API key).",
    )
    analyze_parser.add_argument(
        "--scene-threshold",
        type=_unit_float,
        default=0.3,
        metavar="NUMBER",
        help="FFmpeg scene-change sensitivity between 0 and 1 (default: 0.3).",
    )
    analyze_parser.add_argument(
        "--minimum-shot-duration",
        type=_positive_float,
        default=0.5,
        metavar="SECONDS",
        help="Merge shorter detected shots (default: 0.5).",
    )
    analyze_parser.add_argument(
        "--frames-per-shot",
        type=_frame_count,
        default=3,
        metavar="COUNT",
        help="Representative frames sampled inside each shot, 1-9 (default: 3).",
    )
    analyze_parser.add_argument(
        "--refresh-missing",
        action="append",
        default=[],
        help="Retry cached shots missing this visual field.",
    )
    analyze_parser.add_argument(
        "--interval-seconds",
        type=float,
        help="Subdivide detected shots for single-frame interval analysis.",
    )
    analyze_parser.add_argument(
        "--subtitles", type=Path, help="Local UTF-8 SRT or WebVTT sidecar."
    )
    analyze_parser.add_argument(
        "--rough-cut-seconds", type=float, help="Include a ranked cuts-only plan."
    )
    analyze_parser.add_argument(
        "--adaptive-frames",
        action="store_true",
        help="Increase representative frames for long shots (bounded to 9).",
    )
    analyze_parser.add_argument(
        "--maximum-frame-interval",
        type=_positive_float,
        default=8.0,
        metavar="SECONDS",
        help="Maximum desired interval in adaptive mode (default: 8).",
    )
    analyze_parser.add_argument(
        "--evidence-dir",
        type=Path,
        help="Persist representative JPEG evidence in this directory.",
    )
    analyze_parser.add_argument(
        "--include",
        action="append",
        choices=sorted(INCLUDE_CHOICES),
        default=[],
        help=(
            "Add optional information to the same JSON; repeat for technical, "
            "metadata, checksum, or raw."
        ),
    )
    analyze_parser.add_argument(
        "--ffmpeg",
        default="ffmpeg",
        help="ffmpeg executable name or path (default: ffmpeg).",
    )
    analyze_parser.add_argument(
        "--ffprobe",
        default="ffprobe",
        help="ffprobe executable name or path (default: ffprobe).",
    )
    analyze_parser.add_argument(
        "--timeout",
        type=_positive_float,
        default=300.0,
        metavar="SECONDS",
        help="Maximum runtime per external command (default: 300).",
    )
    analyze_parser.add_argument(
        "--compact",
        action="store_true",
        help="Emit compact JSON instead of indented output.",
    )

    prepare_parser = commands.add_parser(
        "prepare-agent",
        help="Extract a portable task bundle for Codex or another AI agent.",
    )
    prepare_parser.add_argument("input", type=Path, help="Input video file.")
    prepare_parser.add_argument(
        "-o", "--output", type=Path, help="Task directory (default: INPUT.task)."
    )
    prepare_parser.add_argument("--language", default="en")
    prepare_parser.add_argument(
        "--scene-threshold", type=_unit_float, default=0.3, metavar="NUMBER"
    )
    prepare_parser.add_argument(
        "--minimum-shot-duration",
        type=_positive_float,
        default=0.5,
        metavar="SECONDS",
    )
    prepare_parser.add_argument(
        "--frames-per-shot", type=_frame_count, default=3, metavar="COUNT"
    )
    prepare_parser.add_argument("--motion-frames", action="store_true")
    prepare_parser.add_argument("--adaptive-frames", action="store_true")
    prepare_parser.add_argument(
        "--maximum-frame-interval", type=_positive_float, default=8.0
    )
    prepare_parser.add_argument("--ffmpeg", default="ffmpeg")
    prepare_parser.add_argument("--ffprobe", default="ffprobe")
    prepare_parser.add_argument("--timeout", type=_positive_float, default=300.0)

    plan_parser = commands.add_parser(
        "plan",
        help="Create an explainable rough-cut plan from editing signals.",
    )
    plan_parser.add_argument("manifest", type=Path, help="SemanticVideo JSON file.")
    plan_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Output manifest (default: update MANIFEST atomically).",
    )
    plan_parser.add_argument(
        "--target-duration",
        type=_positive_float,
        metavar="SECONDS",
        help="Maximum rough-cut duration.",
    )
    plan_parser.add_argument(
        "--minimum-clip-duration",
        type=_positive_float,
        default=0.5,
        metavar="SECONDS",
    )
    plan_parser.add_argument(
        "--maximum-clip-duration",
        type=_positive_float,
        metavar="SECONDS",
        help="Cap each selected source range to improve pacing.",
    )
    plan_parser.add_argument(
        "--ranked-order",
        action="store_true",
        help="Keep interest ranking instead of restoring source order.",
    )
    pacing = plan_parser.add_mutually_exclusive_group()
    pacing.add_argument("--bpm", type=_positive_float)
    pacing.add_argument(
        "--music", type=Path, help="Estimate steady tempo from a local music file."
    )
    plan_parser.add_argument("--protect-speech", action="store_true")
    plan_parser.add_argument("--name", default="Automatic rough cut")

    render_parser = commands.add_parser(
        "render", help="Render an edit plan to MP4 with FFmpeg."
    )
    render_parser.add_argument("manifest", type=Path, help="SemanticVideo JSON file.")
    render_parser.add_argument("-o", "--output", type=Path, required=True)
    render_parser.add_argument("--plan-id", help="Plan ID (default: latest).")
    render_parser.add_argument("--ffmpeg", default="ffmpeg")
    render_parser.add_argument(
        "--timeout", type=_positive_float, default=3600.0, metavar="SECONDS"
    )
    render_parser.add_argument(
        "--encoder",
        choices=[
            "auto",
            "libx264",
            "libopenh264",
            "h264_nvenc",
            "h264_qsv",
            "h264_amf",
        ],
        default="auto",
    )
    render_parser.add_argument("--proxy", action="store_true")
    render_parser.add_argument("--overwrite", action="store_true")

    gaps_parser = commands.add_parser(
        "gaps", help="Report semantic fields that require focused inspection."
    )
    gaps_parser.add_argument("manifest", type=Path)
    gaps_parser.add_argument("--field", action="append", required=True)
    gaps_parser.add_argument("--start", type=_non_negative_float)
    gaps_parser.add_argument("--duration", type=_positive_float)

    enrich_parser = commands.add_parser(
        "enrich", help="Merge a validated focused-analysis supplement."
    )
    enrich_parser.add_argument("manifest", type=Path)
    enrich_parser.add_argument("supplement", type=Path)
    enrich_parser.add_argument("-o", "--output", type=Path)

    index_parser = commands.add_parser(
        "index", help="Build a disposable JSONL search index from manifests."
    )
    index_parser.add_argument("manifest", nargs="+", type=Path)
    index_parser.add_argument("-o", "--output", required=True, type=Path)

    search_parser = commands.add_parser(
        "search", help="Search a JSONL or SQLite index with field and time filters."
    )
    search_parser.add_argument("index", type=Path)
    search_parser.add_argument("query")
    search_parser.add_argument("--limit", type=_positive_int, default=20)
    duplicates_parser = commands.add_parser(
        "duplicates", help="Find identical files by content."
    )
    duplicates_parser.add_argument(
        "--frames",
        action="store_true",
        help="Compare verified keyframes from manifests.",
    )
    duplicates_parser.add_argument("paths", type=Path, nargs="+")
    focus = commands.add_parser("focus", help="Inspect only a source interval.")
    focus.add_argument(
        "--ocr", metavar="LANG", help="Run local Tesseract, e.g. eng+jpn"
    )
    focus.add_argument(
        "--save-ocr", action="store_true", help="Merge sampled text into this manifest."
    )
    focus.add_argument("manifest", type=Path)
    focus.add_argument("--start", type=_non_negative_float, required=True)
    focus.add_argument("--duration", type=_positive_float, required=True)
    focus.add_argument("--count", type=_frame_count, default=3)
    migrate_parser = commands.add_parser(
        "migrate", help="Upgrade a compatible sidecar to 0.3."
    )
    migrate_parser.add_argument("manifest", type=Path)
    migrate_parser.add_argument("--output", "-o", type=Path, required=True)
    review_parser = commands.add_parser(
        "review", help="Record a human annotation decision."
    )
    review_parser.add_argument("manifest", type=Path)
    review_parser.add_argument("annotation")
    review_parser.add_argument("decision", choices=["approve", "reject"])
    review_parser.add_argument("--note", default="")
    correction = commands.add_parser(
        "correct", help="Apply a reviewable JSON patch to a scene or transcript."
    )
    correction.add_argument("manifest", type=Path)
    correction.add_argument("annotation")
    correction.add_argument(
        "patch", type=Path, help="JSON object with replacement field values."
    )
    correction.add_argument("--note", default="")
    qa = commands.add_parser("ask", help="Find time-cited answer passages.")
    qa.add_argument("manifest", type=Path)
    qa.add_argument("question")
    mcp_parser = commands.add_parser(
        "mcp", help="Serve selected manifests over read-only stdio."
    )
    mcp_parser.add_argument("manifest", type=Path, nargs="+")
    story = commands.add_parser("story", help="Match ordered beats across manifests.")
    story.add_argument("manifest", type=Path, nargs="+")
    story.add_argument(
        "--beat",
        action="append",
        default=[],
        help="Ordered cue. Omit to assemble an automatic highlight sequence.",
    )
    story.add_argument("--seconds", type=_positive_float, default=5)
    story.add_argument("--render", type=Path)
    exchange = commands.add_parser("timeline", help="Exchange a cuts-only timeline.")
    exchange.add_argument("manifest", type=Path)
    exchange.add_argument("timeline", type=Path)
    exchange.add_argument("--import-otio", action="store_true")
    evaluation = commands.add_parser(
        "evaluate", help="Score retrieval against timed judgments."
    )
    evaluation.add_argument("manifest", type=Path)
    evaluation.add_argument("labels", type=Path)
    evaluation.add_argument("--limit", type=_positive_int, default=10)
    share = commands.add_parser(
        "share",
        help="Export timings and quality without media or source paths.",
    )
    share.add_argument("manifest", type=Path)
    dest = share.add_mutually_exclusive_group(required=True)
    dest.add_argument(
        "-o", "--output", type=Path, help="Create a new JSON or offline HTML copy."
    )
    dest.add_argument(
        "--check",
        action="store_true",
        help="Validate a share JSON file against the allowlist.",
    )
    share.add_argument(
        "--reviewed-text",
        action="store_true",
        help="Include reviewed summaries. Check the text for private details.",
    )
    studio = commands.add_parser(
        "studio", help="Create a standalone offline review workspace."
    )
    studio.add_argument("manifest", type=Path)
    studio.add_argument("-o", "--output", required=True, type=Path)
    embed_parser = commands.add_parser(
        "embed", help="Encode text and optional evidence locally."
    )
    embed_parser.add_argument("manifest", nargs="+", type=Path)
    embed_parser.add_argument("--model", type=Path, required=True)
    embed_parser.add_argument("--images", action="store_true")
    embed_parser.add_argument("-o", "--output", type=Path, required=True)
    similar = commands.add_parser("similar", help="Search a local hybrid index.")
    similar.add_argument("index", type=Path)
    similar.add_argument("query")
    similar.add_argument("--model", type=Path, required=True)
    similar.add_argument("--limit", type=_positive_int, default=20)
    track = commands.add_parser(
        "tracks", help="Trace linked entities through source intervals."
    )
    track.add_argument("manifest", nargs="+", type=Path)
    undo_parser = commands.add_parser(
        "undo-review", help="Undo the latest annotation review."
    )
    undo_parser.add_argument("manifest", type=Path)
    detector = commands.add_parser(
        "detect", help="Track anonymous VOC objects locally."
    )
    detector.add_argument("manifest", type=Path)
    detector.add_argument("--config", type=Path, required=True)
    detector.add_argument("--weights", type=Path, required=True)
    detector.add_argument("--rate", type=_positive_float, default=2.0)
    detector.add_argument("--threshold", type=_unit_float, default=0.5)
    detector.add_argument("-o", "--output", type=Path, required=True)
    catalog = commands.add_parser(
        "library", help="Update a SQLite catalog from files or folders."
    )
    catalog.add_argument("database", type=Path)
    catalog.add_argument("inputs", type=Path, nargs="+")
    for action in ("verify", "relink"):
        command = commands.add_parser(
            action,
            help="Verify media and artifact checksums."
            if action == "verify"
            else "Reconnect a moved video after checksum validation.",
        )
        command.add_argument("manifest", type=Path)
        if action == "relink":
            command.add_argument("source", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and convert expected failures into concise diagnostics."""

    args = build_parser().parse_args(argv)
    try:
        output = getattr(args, "output", None)
        source = getattr(args, "input", None)
        if output and source and source.resolve() == output.resolve():
            raise ValueError("output cannot replace source media")
        if args.command in {"embed", "index"} and any(
            p.resolve() == args.output.resolve() for p in args.manifest
        ):
            raise ValueError("index cannot replace a manifest")
        if args.command in ("verify", "relink"):
            from semanticvideo.storage import relink, verify

            document = _read_document(args.manifest)
            if args.command == "relink":
                _write_document_atomic(relink(document, args.source), args.manifest)
                return 0
            problems = verify(document, args.manifest.parent)
            print(json.dumps({"problems": problems}))
            return int(bool(problems))
        if args.command == "inspect":
            media = inspect_media(
                args.input,
                executable=args.ffprobe,
                timeout_seconds=args.timeout,
            )
            rendered = media.model_dump_json(indent=None if args.compact else 2)
            if args.output is None:
                sys.stdout.write(f"{rendered}\n")
            else:
                atomic_text(args.output, f"{rendered}\n")
            return 0
        if args.command == "analyze":
            output = args.output or args.input.with_suffix(".semantic.json")
            describer = _description_provider(args)
            agent_response = (
                describer if isinstance(describer, AgentResponseProvider) else None
            )
            transcriber = OpenAITranscriber() if args.transcribe_openai else None
            document = analyze_video(
                args.input,
                describer=describer,
                ffprobe_executable=args.ffprobe,
                ffmpeg_executable=args.ffmpeg,
                timeout_seconds=args.timeout,
                scene_threshold=args.scene_threshold,
                minimum_shot_duration=args.minimum_shot_duration,
                frames_per_shot=args.frames_per_shot,
                interval_seconds=args.interval_seconds,
                refresh_missing=tuple(args.refresh_missing),
                subtitles=args.subtitles,
                rough_cut_seconds=args.rough_cut_seconds,
                language=args.language,
                include=args.include,
                transcriber=transcriber,
                transcript=(
                    agent_response.transcript if agent_response is not None else None
                ),
                imported_location=(
                    agent_response.location if agent_response is not None else None
                ),
                batch_frames=args.batch_frames,
                sound_model=args.sound_model,
                sound_labels=args.sound_labels,
                dynamic_frames=args.dynamic_frames,
                motion_frames=args.motion_frames,
                adaptive_frames=args.adaptive_frames,
                maximum_frame_interval_seconds=args.maximum_frame_interval,
                evidence_directory=args.evidence_dir,
                artifact_uri_base=output.parent,
                cache_path=args.cache,
                workers=args.workers,
                max_requests=args.max_requests,
                request_cost=args.request_cost,
                budget=args.budget,
                rpm=args.rpm,
            )
            rendered = document.model_dump_json(
                indent=None if args.compact else 2,
                exclude_none=True,
            )
            atomic_text(output, f"{rendered}\n")
            sys.stdout.write(f"Wrote {output}\n")
            return 0
        if args.command == "prepare-agent":
            output = args.output or args.input.with_suffix(".task")
            bundle = prepare_agent_task(
                args.input,
                output,
                language=args.language,
                ffprobe_executable=args.ffprobe,
                ffmpeg_executable=args.ffmpeg,
                timeout_seconds=args.timeout,
                scene_threshold=args.scene_threshold,
                minimum_shot_duration=args.minimum_shot_duration,
                frames_per_shot=args.frames_per_shot,
                motion_frames=args.motion_frames,
                adaptive_frames=args.adaptive_frames,
                maximum_frame_interval_seconds=args.maximum_frame_interval,
            )
            sys.stdout.write(
                f"Wrote agent task with {len(bundle.shots)} shots to {output}\n"
            )
            return 0
        if args.command == "plan":
            document = _read_document(args.manifest)
            from semanticvideo.analysis.rhythm import estimate_bpm

            plan = create_edit_plan(
                document,
                target_duration_seconds=args.target_duration,
                minimum_clip_seconds=args.minimum_clip_duration,
                maximum_clip_seconds=args.maximum_clip_duration,
                preserve_source_order=not args.ranked_order,
                bpm=estimate_bpm(args.music) if args.music else args.bpm,
                protect_speech=args.protect_speech,
                name=args.name,
            )
            updated = add_edit_plan(document, plan)
            output = args.output or args.manifest
            _write_document_atomic(updated, output)
            sys.stdout.write(
                f"Wrote {plan.id} with {len(plan.clips)} clips "
                f"({plan.duration_seconds:.3f}s) to {output}\n"
            )
            return 0
        if args.command == "render":
            document = _read_document(args.manifest)
            plan = find_edit_plan(document, args.plan_id)
            rendered_output = render_edit_plan(
                document,
                plan,
                args.output,
                executable=args.ffmpeg,
                timeout_seconds=args.timeout,
                overwrite=args.overwrite,
                encoder=args.encoder,
                proxy=args.proxy,
            )
            sys.stdout.write(f"Rendered {plan.id} to {rendered_output}\n")
            return 0
        if args.command == "gaps":
            document = _read_document(args.manifest)
            requested_range = _optional_range(args.start, args.duration)
            gaps = capability_gaps(
                document, tuple(args.field), time_range=requested_range
            )
            sys.stdout.write(f"{json.dumps({'gaps': gaps}, ensure_ascii=False)}\n")
            return 1 if gaps else 0
        if args.command == "enrich":
            document = _read_document(args.manifest)
            supplement = SemanticSupplement.model_validate_json(
                args.supplement.read_text(encoding="utf-8")
            )
            updated = apply_supplement(document, supplement)
            output = args.output or args.manifest
            _write_document_atomic(updated, output)
            sys.stdout.write(f"Enriched {output}\n")
            return 0
        if args.command == "duplicates":
            from semanticvideo.library import duplicates, similar_frames

            print(
                json.dumps(
                    similar_frames(args.paths)
                    if args.frames
                    else duplicates(args.paths)
                )
            )
            return 0
        if args.command == "focus":
            from semanticvideo.analysis.focus import defaults, inspect_range

            span = _optional_range(args.start, args.duration)
            assert span is not None
            if args.save_ocr and not args.ocr:
                raise ValueError("--save-ocr requires --ocr")
            doc = _read_document(args.manifest)
            sampled = inspect_range(
                doc,
                span,
                targets=("ocr", "quality") if args.ocr else ("quality",),
                registry=defaults(args.ocr or "eng"),
                count=args.count,
            )
            if args.save_ocr:
                from semanticvideo.analysis.focus import ocr_supplement

                _write_document_atomic(
                    ocr_supplement(doc, sampled, args.ocr), args.manifest
                )
            print(json.dumps(sampled))
            return 0
        if args.command == "migrate":
            from semanticvideo.lifecycle import migrate

            _write_document_atomic(migrate(_read_document(args.manifest)), args.output)
            return 0
        if args.command == "correct":
            from semanticvideo.lifecycle import correct

            changes = json.loads(args.patch.read_text(encoding="utf-8-sig"))
            _write_document_atomic(
                correct(
                    _read_document(args.manifest), args.annotation, changes, args.note
                ),
                args.manifest,
            )
            return 0
        if args.command == "review":
            from semanticvideo.lifecycle import review

            updated = review(
                _read_document(args.manifest),
                args.annotation,
                args.decision == "approve",
                args.note,
            )
            _write_document_atomic(updated, args.manifest)
            return 0
        if args.command == "ask":
            from semanticvideo.query import ask

            print(
                json.dumps(
                    ask(_read_document(args.manifest), args.question),
                    ensure_ascii=False,
                )
            )
            return 0
        if args.command == "mcp":
            from semanticvideo.agent import server

            server(read_documents(args.manifest)).run(transport="stdio")
            return 0
        if args.command == "story":
            from semanticvideo.editing.story import plan_story, render_story

            documents = list(read_documents(args.manifest))
            story = plan_story(documents, args.beat, args.seconds)
            if args.render:
                render_story(story, documents, args.render)
            print(story.model_dump_json(indent=2))
            return 0
        if args.command == "timeline":
            from semanticvideo.editing.interchange import export_otio, import_otio

            doc = _read_document(args.manifest)
            if args.import_otio:
                _write_document_atomic(import_otio(doc, args.timeline), args.manifest)
            else:
                if args.timeline.exists():
                    raise ValueError("timeline output exists")
                from semanticvideo.editing.interchange import export_fcpxml

                export = (
                    export_fcpxml if args.timeline.suffix == ".fcpxml" else export_otio
                )
                export(doc, find_edit_plan(doc, None), args.timeline)
            return 0
        if args.command == "evaluate":
            from semanticvideo.evaluation import evaluate

            print(
                json.dumps(
                    evaluate(_read_document(args.manifest), args.labels, args.limit)
                )
            )
            return 0
        if args.command == "share":
            from semanticvideo.sharing import check_share, export_share

            share_doc = _read_document(args.manifest)
            if args.check:
                check_share(share_doc, reviewed_text=args.reviewed_text)
            else:
                export_share(share_doc, args.output, reviewed_text=args.reviewed_text)
            print(
                "Reviewed text allowed. Check for sensitive words."
                if args.reviewed_text
                else "Restricted timing and quality copy."
            )
            return 0
        if args.command == "studio":
            from semanticvideo.studio import export_studio

            export_studio(_read_document(args.manifest), args.output)
            return 0
        if args.command in {"embed", "similar"}:
            from semanticvideo.retrieval import index_document
            from semanticvideo.vectors import (
                LocalEncoder,
                embed,
                embed_frames,
                hybrid,
                load,
                save,
            )

            encoder = LocalEncoder(args.model)
            if args.command == "similar":
                ranked = hybrid(
                    load(args.index),
                    args.query,
                    encoder.encode(args.query),
                    encoder.name,
                    args.limit,
                )
                print(
                    json.dumps(
                        [hit.model_dump(mode="json") for hit in ranked],
                        ensure_ascii=False,
                    )
                )
                return 0
            vectors = []
            for manifest in args.manifest:
                item_doc = _read_document(manifest)
                vectors.extend(
                    embed(index_document(item_doc), encoder.name, encoder.encode)
                )
                if args.images:
                    vectors.extend(
                        embed_frames(
                            item_doc, manifest.parent, encoder.name, encoder.encode
                        )
                    )
            save(args.output, vectors)
            return 0
        if args.command == "tracks":
            from semanticvideo.library import tracks

            grouped = tracks(list(read_documents(args.manifest)))
            print(
                json.dumps(
                    {
                        key: [r.model_dump(mode="json") for r in rows]
                        for key, rows in grouped.items()
                    },
                    ensure_ascii=False,
                )
            )
            return 0
        if args.command == "undo-review":
            from semanticvideo.lifecycle import undo

            _write_document_atomic(undo(_read_document(args.manifest)), args.manifest)
            return 0
        if args.command == "detect":
            from semanticvideo.analysis.tracking import track_video

            if args.output.exists():
                raise ValueError("choose a new output")
            _write_document_atomic(
                track_video(
                    _read_document(args.manifest),
                    args.config,
                    args.weights,
                    args.rate,
                    args.threshold,
                ),
                args.output,
            )
            return 0
        if args.command == "library":
            from semanticvideo.library import Library

            if args.database.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
                raise ValueError("choose a .db, .sqlite or .sqlite3 catalog")
            db = Library(args.database)
            paths = {
                p
                for item in args.inputs
                for p in (item.rglob("*.semantic.json") if item.is_dir() else [item])
            }
            print(json.dumps({"indexed": sum(db.ingest(p) for p in sorted(paths))}))
            return 0
        if args.command == "index":
            count = write_index(read_documents(args.manifest), args.output)
            sys.stdout.write(f"Indexed {count} semantic records to {args.output}\n")
            return 0
        if args.command == "search":
            from semanticvideo.library import Library

            if not args.index.is_file():
                raise ValueError("index not found")
            hits = search(
                Library(args.index).candidates(args.query)
                if args.index.suffix.lower() in {".db", ".sqlite", ".sqlite3"}
                else load_index(args.index),
                args.query,
                limit=args.limit,
            )
            sys.stdout.write(
                json.dumps(
                    [item.model_dump(mode="json", exclude_none=True) for item in hits],
                    ensure_ascii=False,
                )
                + "\n"
            )
            return 0
    except (
        SemanticVideoError,
        OSError,
        ValueError,
        sqlite3.Error,
        subprocess.TimeoutExpired,
    ) as error:
        sys.stderr.write(f"error: {error}\n")
        return 1
    return 2


def _read_document(path: Path) -> SemanticVideoDocument:
    return SemanticVideoDocument.model_validate_json(path.read_text(encoding="utf-8"))


def _write_document_atomic(document: SemanticVideoDocument, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    rendered = document.model_dump_json(indent=2, exclude_none=True)
    atomic_text(output, f"{rendered}\n")


def _positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def _non_negative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must not be negative")
    return parsed


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def _optional_range(start: float | None, duration: float | None) -> TimeRange | None:
    if start is None and duration is None:
        return None
    if start is None or duration is None:
        raise SemanticVideoError("--start and --duration must be supplied together")
    return TimeRange(
        start=RationalTime(value=round(start * 1_000_000), rate=1_000_000),
        duration=RationalTime(value=round(duration * 1_000_000), rate=1_000_000),
    )


def _unit_float(value: str) -> float:
    parsed = float(value)
    if not 0 < parsed < 1:
        raise argparse.ArgumentTypeError("must be between zero and one")
    return parsed


def _frame_count(value: str) -> int:
    parsed = int(value)
    if not 1 <= parsed <= 9:
        raise argparse.ArgumentTypeError("must be between 1 and 9")
    return parsed


def _description_provider(
    args: Any,
) -> JsonFileShotDescriber | OpenAIShotDescriber | AgentResponseProvider | Offline:
    provider = args.provider
    if provider == "auto":
        if args.agent_response is not None:
            provider = "agent"
        else:
            provider = "json" if args.descriptions is not None else "offline"
    if provider == "agent":
        if args.agent_response is None:
            raise SemanticVideoError("--provider agent requires --agent-response")
        if args.descriptions is not None:
            raise SemanticVideoError(
                "--agent-response cannot be combined with --descriptions"
            )
        return AgentResponseProvider(args.agent_response)
    if args.agent_response is not None:
        raise SemanticVideoError(
            "--agent-response cannot be combined with a non-agent provider"
        )
    if provider == "json":
        if args.descriptions is None:
            raise SemanticVideoError("--provider json requires --descriptions")
        return JsonFileShotDescriber(args.descriptions)
    if args.descriptions is not None:
        raise SemanticVideoError(
            "--descriptions cannot be combined with --provider openai or local vision"
        )
    if provider == "local-auto":
        from semanticvideo.providers.local import route_local

        return route_local(args.model if args.model != "gpt-5.6" else "gemma3")
    if provider == "ollama":
        return Ollama(args.model if args.model != "gpt-5.6" else "gemma3")
    if provider == "offline":
        return Offline()
    return OpenAIShotDescriber(model=args.model)


if __name__ == "__main__":
    raise SystemExit(main())
