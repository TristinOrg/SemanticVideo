"""Compose technical, temporal, semantic, and deterministic editing analysis."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable, Collection
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import cast

from pydantic import JsonValue, TypeAdapter

from semanticvideo import __version__
from semanticvideo.analysis.cache import ShotCache
from semanticvideo.analysis.engine import Engine
from semanticvideo.analysis.events import visual_changes
from semanticvideo.analysis.movement import active_frame, movement, scan_motion
from semanticvideo.analysis.registry import StageGraph
from semanticvideo.analysis.relations import (
    _duplicate_groups,
    _infer_relations,
    _ShotObservation,
)
from semanticvideo.analysis.shots import (
    adaptive_representative_times,
    build_shot_ranges,
    change_samples,
    detect_shot_boundaries,
    extract_batch,
    extract_frame,
    interval_ranges,
    motion_samples,
    motion_scores,
    representative_times,
)
from semanticvideo.analysis.signals import (
    AudioLevels,
    analyze_representative_frames,
    best_range,
    location_from_metadata,
    measure_audio_levels,
    measure_audio_windows,
    sound_events,
)
from semanticvideo.analysis.summaries import _moments, _speech_annotations, _summaries
from semanticvideo.analysis.transcription import (
    Transcriber,
    TranscriptResult,
    extract_audio,
)
from semanticvideo.analysis.types import ShotDescriber
from semanticvideo.errors import FFmpegExecutionError, VideoAnalysisError
from semanticvideo.media import inspect_media
from semanticvideo.media.ffprobe import run_ffprobe
from semanticvideo.schema import (
    AnalysisRun,
    Annotation,
    AnnotationStatus,
    Artifact,
    AudioAnnotation,
    AudioContentType,
    AudioInfo,
    AudioStream,
    CapabilityReport,
    CapabilityStatus,
    Checksum,
    ClaimNature,
    EditingSignals,
    EditorialAnnotation,
    Evidence,
    GeneratorInfo,
    LocationAnnotation,
    LocationInfo,
    MediaInfo,
    Provenance,
    ProvenanceSource,
    QualityAnnotation,
    QualityMetrics,
    RationalTime,
    SceneAnnotation,
    SceneInfo,
    Segment,
    SegmentKind,
    SemanticVideoDocument,
    Stream,
    TimeRange,
    VideoStream,
)
from semanticvideo.storage import fingerprint as _sha256

INCLUDE_CHOICES = frozenset({"technical", "metadata", "checksum", "raw"})


def analyze_video(
    path: str | Path,
    *,
    describer: ShotDescriber,
    ffprobe_executable: str = "ffprobe",
    ffmpeg_executable: str = "ffmpeg",
    timeout_seconds: float = 300,
    scene_threshold: float = 0.3,
    minimum_shot_duration: float = 0.5,
    frames_per_shot: int = 3,
    language: str = "en",
    include: Collection[str] = (),
    transcriber: Transcriber | None = None,
    transcript: TranscriptResult | None = None,
    subtitles: Path | None = None,
    imported_location: LocationInfo | None = None,
    motion_frames: bool = False,
    sound_model: Path | None = None,
    sound_labels: Path | None = None,
    batch_frames: bool = False,
    dynamic_frames: bool = False,
    adaptive_frames: bool = False,
    maximum_frame_interval_seconds: float = 8.0,
    evidence_directory: Path | None = None,
    workers: int = 1,
    request_cost: float = 0,
    budget: float | None = None,
    rpm: float | None = None,
    max_requests: int | None = None,
    cache_path: Path | None = None,
    interval_seconds: float | None = None,
    refresh_missing: tuple[str, ...] = (),
    rough_cut_seconds: float | None = None,
    sample_limit: int | None = None,
    local_containers_only: bool = False,
    progress: Callable[[int, int], None] | None = None,
    artifact_uri_base: Path | None = None,
) -> SemanticVideoDocument:
    """Generate one reusable, time-aligned SemanticVideo JSON document."""

    if refresh_missing and (
        not cache_path
        or set(refresh_missing)
        - set(SceneInfo.model_fields).difference({"summary", "description"})
    ):
        raise ValueError("refresh requires a cache and supported visual fields")
    if (sound_model is None) != (sound_labels is None):
        raise ValueError("supply both --sound-model and --sound-labels")
    invalid = set(include) - INCLUDE_CHOICES
    if invalid:
        raise ValueError(f"unknown optional information: {', '.join(sorted(invalid))}")
    if not 1 <= frames_per_shot <= 9:
        raise ValueError("frames per shot must be between 1 and 9")
    if transcriber is not None and transcript is not None:
        raise ValueError("transcriber and imported transcript are mutually exclusive")

    started_at = datetime.now(UTC)
    media_path = Path(path)
    inspected = inspect_media(
        media_path,
        executable=ffprobe_executable,
        local_containers_only=local_containers_only,
        timeout_seconds=timeout_seconds,
    )
    checkpoints = ShotCache(cache_path, media_path) if cache_path else None
    media = _select_media_fields(
        inspected, set(include), checkpoints.source if checkpoints else None
    )

    def detect(threshold: float) -> tuple[Fraction, ...]:
        def run() -> tuple[Fraction, ...]:
            return detect_shot_boundaries(
                media_path,
                executable=ffmpeg_executable,
                threshold=threshold,
                timeout_seconds=timeout_seconds,
            )

        return (
            checkpoints.stage(
                "cuts",
                [ffmpeg_executable, threshold],
                TypeAdapter(tuple[Fraction, ...]),
                run,
            )
            if checkpoints
            else run()
        )

    boundaries = detect(scene_threshold)
    ranges = build_shot_ranges(
        media.duration,
        boundaries,
        minimum_duration=minimum_shot_duration,
    )

    cuts = tuple(r.start_fraction for r in ranges[1:])
    if interval_seconds is not None:
        ranges = interval_ranges(media.duration, cuts, interval_seconds, sample_limit)
        frames_per_shot = 1
    layout = {
        f"shot.{i:04d}": (
            time_range,
            (
                (time_range.start,)
                if interval_seconds is not None
                else adaptive_representative_times(
                    time_range,
                    minimum_count=frames_per_shot,
                    maximum_interval_seconds=maximum_frame_interval_seconds,
                )
                if adaptive_frames
                else representative_times(time_range, count=frames_per_shot)
            ),
        )
        for i, time_range in enumerate(ranges, 1)
    }
    if motion_frames:

        def scan() -> list[int]:
            return motion_scores(media_path, ffmpeg_executable, timeout_seconds)

        scores = (
            checkpoints.stage("motion", ffmpeg_executable, TypeAdapter(list[int]), scan)
            if checkpoints
            else scan()
        )
        layout = {
            key: (span, motion_samples(span, times, scores))
            for key, (span, times) in layout.items()
        }
    if dynamic_frames:
        changes = detect(scene_threshold / 3)
        layout = {
            key: (span, change_samples(span, times, changes))
            for key, (span, times) in layout.items()
        }
    from semanticvideo.providers.agent import AgentResponseProvider

    motion_data: list[tuple[int, int, float]] = []
    if interval_seconds is not None:

        def preview() -> list[tuple[int, int, float]]:
            return scan_motion(media_path, ffmpeg_executable, timeout_seconds)

        motion_data = (
            checkpoints.stage(
                "translation",
                ffmpeg_executable,
                TypeAdapter(list[tuple[int, int, float]]),
                preview,
            )
            if checkpoints
            else preview()
        )
        if not motion_frames and not dynamic_frames:
            layout = {
                key: (span, (active_frame(span, motion_data),))
                for key, (span, _) in layout.items()
            }
    prepared = (
        describer.checked_frames(media_path, layout, language)
        if isinstance(describer, AgentResponseProvider)
        else {}
    )
    engine = Engine(
        describer,
        language,
        checkpoints,
        max_requests,
        request_cost,
        budget,
        rpm,
        refresh_missing,
    )
    observations: list[_ShotObservation] = []
    artifacts: list[Artifact] = []
    transcript_result = transcript
    subtitle_failure = False
    if subtitles:
        if transcript or transcriber:
            raise ValueError("choose one transcript source")
        from semanticvideo.analysis.transcription import read_subtitles

        try:
            transcript_result = read_subtitles(subtitles)
        except (ValueError, OSError):
            subtitle_failure = True
    with (
        tempfile.TemporaryDirectory(prefix="semanticvideo-") as temp_directory,
        ThreadPoolExecutor(max_workers=workers) as pool,
    ):
        temporary_directory = Path(temp_directory)
        frame_directory = evidence_directory or temporary_directory
        frame_directory.mkdir(parents=True, exist_ok=True)

        def observe(
            index: int,
            time_range: TimeRange,
            timestamps: tuple[RationalTime, ...],
            frame_tuple: tuple[Path, ...],
        ) -> _ShotObservation:
            return _ShotObservation(
                index,
                time_range,
                timestamps,
                engine.describe(f"shot.{index:04d}", time_range, frame_tuple),
                analyze_representative_frames(frame_tuple),
            )

        # A split decoder pays off only for nearby small CFR frames. Restrict
        # automatic batches to exact source-frame boundaries to keep seek parity.
        videos = [
            stream for stream in inspected.streams if isinstance(stream, VideoStream)
        ]
        rate = None
        if (
            interval_seconds
            and len(videos) == 1
            and not dynamic_frames
            and not batch_frames
            and videos[0].width * videos[0].height <= 640 * 480
            and videos[0].variable_frame_rate is False
            and videos[0].frame_rate
        ):
            rate = videos[0].frame_rate.fraction
        ready: dict[Fraction, bytes] = {}

        def frame_bytes(t: RationalTime, index: int) -> bytes:
            from base64 import b64encode

            nonlocal rate
            if t.fraction in ready:
                return ready.pop(t.fraction)
            if rate and (t.fraction * rate).denominator == 1:
                times = [t]
                for n in range(index + 1, min(len(layout), index + 7) + 1):
                    candidate = layout[f"shot.{n:04d}"][1][0]
                    if (
                        (candidate.fraction * rate).denominator != 1
                        or candidate.fraction - times[-1].fraction > 2
                        or (candidate.fraction - t.fraction) * rate > 120
                    ):
                        break
                    times.append(candidate)
                if len(times) > 1:
                    try:
                        data = batch(tuple(times))
                    except FFmpegExecutionError as error:
                        if error.returncode == -1:
                            raise
                        rate = None
                    else:
                        ready.clear()
                        ready.update(
                            (item.fraction, value)
                            for item, value in zip(times, data, strict=True)
                        )
                        return ready.pop(t.fraction)

            target = temporary_directory / "decoded.jpg"
            target.unlink(missing_ok=True)
            extract_frame(
                media_path,
                t,
                target,
                executable=ffmpeg_executable,
                timeout_seconds=timeout_seconds,
            )
            return b64encode(target.read_bytes())

        def batch(times: tuple[RationalTime, ...]) -> tuple[bytes, ...]:
            from base64 import b64encode

            with tempfile.TemporaryDirectory(dir=temporary_directory) as folder:
                targets = tuple(Path(folder) / f"{i}.jpg" for i in range(len(times)))
                extract_batch(
                    media_path,
                    times,
                    targets,
                    executable=ffmpeg_executable,
                    timeout_seconds=timeout_seconds,
                )
                return tuple(b64encode(p.read_bytes()) for p in targets)

        pending = []
        for index, time_range in enumerate(ranges, start=1):
            shot_id = f"shot.{index:04d}"
            timestamps = layout[shot_id][1]
            frames: list[Path] = []
            batch_data: tuple[bytes, ...] = ()
            if batch_frames and not prepared:
                from functools import partial

                batch_data = (
                    checkpoints.stage(
                        "frame-batch",
                        [ffmpeg_executable, [t.model_dump() for t in timestamps]],
                        TypeAdapter(tuple[bytes, ...]),
                        partial(batch, timestamps),
                    )
                    if checkpoints
                    else batch(timestamps)
                )
            for frame_index, timestamp in enumerate(timestamps, start=1):
                frame = frame_directory / f"{shot_id}.{frame_index:02d}.jpg"
                if prepared:
                    from shutil import copyfile

                    original = prepared[shot_id][frame_index - 1]
                    if evidence_directory is None:
                        frame = original
                    elif original.resolve() != frame.resolve():
                        copyfile(original, frame)
                elif batch_data:
                    from base64 import b64decode

                    frame.write_bytes(
                        b64decode(batch_data[frame_index - 1], validate=True)
                    )
                elif checkpoints:
                    from base64 import b64decode
                    from functools import partial

                    encoded = checkpoints.stage(
                        "frame",
                        [ffmpeg_executable, timestamp.model_dump()],
                        TypeAdapter(bytes),
                        partial(frame_bytes, timestamp, index),
                    )
                    frame.write_bytes(b64decode(encoded, validate=True))
                elif rate:
                    from base64 import b64decode

                    frame.write_bytes(
                        b64decode(frame_bytes(timestamp, index), validate=True)
                    )
                else:
                    extract_frame(
                        media_path,
                        timestamp,
                        frame,
                        executable=ffmpeg_executable,
                        timeout_seconds=timeout_seconds,
                    )
                frames.append(frame)
                if evidence_directory is not None:
                    artifacts.append(
                        Artifact(
                            id=f"artifact.frame.{index:04d}.{frame_index:02d}",
                            type="representative_frame",
                            uri=(
                                os.path.relpath(frame, artifact_uri_base)
                                if artifact_uri_base is not None
                                else str(frame)
                            ),
                            media_type="image/jpeg",
                            checksum=_sha256(frame),
                            time_range=TimeRange(
                                start=timestamp,
                                duration=RationalTime(value=1, rate=1_000_000),
                            ),
                            metadata={"shot_id": shot_id},
                        )
                    )
            pending.append(
                pool.submit(observe, index, time_range, timestamps, tuple(frames))
            )
            if len(pending) >= workers:
                observations.append(pending.pop(0).result())
                if progress:
                    progress(len(observations), len(ranges))
        for job in pending:
            observations.append(job.result())
            if progress:
                progress(len(observations), len(ranges))
        if transcriber is not None and (
            not getattr(transcriber, "skip_missing_audio", False)
            or any(isinstance(s, AudioStream) for s in inspected.streams)
        ):

            def transcribe(provider: Transcriber = transcriber) -> TranscriptResult:
                audio_file = temporary_directory / "transcription.mp3"
                extract_audio(
                    media_path,
                    audio_file,
                    executable=ffmpeg_executable,
                    timeout_seconds=timeout_seconds,
                )
                return provider.transcribe(audio_file)

            transcript_result = (
                checkpoints.stage(
                    "transcript",
                    [
                        ffmpeg_executable,
                        transcriber.name,
                        transcriber.version,
                        transcriber.provider,
                        transcriber.model,
                        getattr(transcriber, "cache_namespace", None),
                    ],
                    TypeAdapter(TranscriptResult),
                    transcribe,
                )
                if checkpoints
                else transcribe()
            )

    graph = StageGraph()
    graph.add("observations", lambda: observations)
    graph.add("relations", _infer_relations, "observations")
    graph.add("duplicates", _duplicate_groups, "relations")
    graph.add("moments", _moments, "observations")
    graph.add(
        "summaries",
        lambda rows: _summaries(
            rows, media.duration, include_chapter=interval_seconds is not None
        ),
        "observations",
    )
    graph.add(
        "changes",
        lambda rows: tuple(
            e
            for o in rows
            for e in visual_changes(
                o.shot_id, o.representative_times, o.frame_signals.hashes
            )
        ),
        "observations",
    )
    results = graph.execute(workers)
    relations = results["relations"]
    duplicate_groups = results["duplicates"]
    annotations: list[Annotation] = []
    segments: list[Segment] = []
    detector_provenance = _automated_provenance(
        "semanticvideo-ffmpeg", started_at, ProvenanceSource.SIGNAL_ANALYSIS
    )
    signal_provenance = _automated_provenance(
        "semanticvideo-signals", started_at, ProvenanceSource.SIGNAL_ANALYSIS
    )
    description_provenance_base = GeneratorInfo(
        name=describer.name,
        version=describer.version,
        provider=describer.provider,
        model=describer.model,
    )

    audio_capability = CapabilityReport(
        name="audio_levels",
        status=CapabilityStatus.OMITTED,
        message="source has no supported audio stream",
    )
    pulse: float | None = None
    audio_levels: dict[str, AudioLevels] = {}
    audio_count = sum(isinstance(stream, AudioStream) for stream in inspected.streams)
    if audio_count:
        audio_levels, audio_capability = _audio_levels(
            media_path,
            observations,
            ffmpeg_executable,
            timeout_seconds,
            checkpoints,
            batch=audio_count == 1 and interval_seconds is not None,
        )
        if interval_seconds and any(
            not level.is_silence for level in audio_levels.values()
        ):
            import subprocess

            from semanticvideo.analysis.rhythm import estimate_bpm

            def tempo() -> float | None:
                try:
                    return estimate_bpm(media_path, ffmpeg_executable)
                except (ValueError, subprocess.TimeoutExpired):
                    return None

            pulse = (
                checkpoints.stage(
                    "pulse", ffmpeg_executable, TypeAdapter(float | None), tempo
                )
                if checkpoints
                else tempo()
            )

    # The extraction loop and observation queue both preserve the layout order.
    artifact_offset = 0
    for item in observations:
        motion, stability, direction = movement(motion_data, item.time_range)
        scene_id = f"annotation.scene.{item.index:04d}"
        editorial_id = f"annotation.editorial.{item.index:04d}"
        timestamp_value = [
            {"value": timestamp.value, "rate": timestamp.rate}
            for timestamp in item.representative_times
        ]
        end = artifact_offset + len(timestamp_value)
        frame_artifacts = artifacts[artifact_offset:end]
        artifact_offset = end
        if getattr(describer, "center_only", False):
            center = len(timestamp_value) // 2
            timestamp_value = timestamp_value[center : center + 1]
            frame_artifacts = frame_artifacts[center : center + 1]
        evidence_items = (
            tuple(
                Evidence(
                    type="representative_frame",
                    value=timestamp,
                    artifact_id=artifact.id,
                )
                for timestamp, artifact in zip(
                    timestamp_value, frame_artifacts, strict=True
                )
            )
            if frame_artifacts
            else ()
        )
        evidence = Evidence(type="representative_frames", value=timestamp_value)
        description_evidence = evidence_items or (evidence,)
        description_provenance = Provenance(
            source=describer.source,
            generated_at=started_at,
            generator=description_provenance_base,
            confidence=item.description.confidence,
            evidence=description_evidence,
        )
        role = item.description.editorial_role
        if interval_seconds and not role:
            role = {"远景": "establishing", "特写": "detail", "近景": "detail"}.get(
                item.description.shot_type or ""
            )
            if not role and motion > 0.2 and item.description.actions:
                role = "action"
        annotations.append(
            SceneAnnotation(
                id=scene_id,
                time_range=item.time_range,
                status=describer.status,
                confidence=item.description.confidence,
                provenance=(description_provenance, signal_provenance)
                if direction or role != item.description.editorial_role
                else (description_provenance,),
                evidence=description_evidence,
                value=SceneInfo(
                    summary=item.description.resolved_summary,
                    environment=item.description.environment,
                    subjects=item.description.subjects,
                    actions=item.description.actions,
                    objects=item.description.objects,
                    visible_text=item.description.visible_text,
                    location_hint=item.description.location_hint,
                    shot_type=item.description.shot_type,
                    camera_movement=item.description.camera_movement or direction,
                    editorial_role=role,
                ),
            )
        )

        richness = min(
            1.0,
            sum(
                len(values)
                for values in (
                    item.description.subjects,
                    item.description.actions,
                    item.description.objects,
                    item.description.environment,
                )
            )
            / 8,
        )
        motion = max(item.frame_signals.motion_score, motion)
        interest = _unit(
            0.55 * item.frame_signals.quality_score + 0.25 * motion + 0.20 * richness
        )
        usable = item.frame_signals.quality_score >= 0.25
        annotations.append(
            EditorialAnnotation(
                id=editorial_id,
                time_range=item.time_range,
                status=AnnotationStatus.MACHINE_GENERATED,
                provenance=(signal_provenance,),
                value=EditingSignals(
                    quality_score=item.frame_signals.quality_score,
                    interest_score=interest,
                    usable=usable,
                    recommended_range=best_range(
                        item.time_range,
                        item.representative_times,
                        item.frame_signals.frame_quality,
                    ),
                    editorial_role=role,
                    duplicate_group=duplicate_groups.get(item.shot_id),
                    reasons=(
                        f"exposure={item.frame_signals.exposure_score:.3f}",
                        f"sharpness={item.frame_signals.sharpness_score:.3f}",
                        f"clipping={item.frame_signals.clipped_fraction:.3f}",
                        f"exposure_drift={item.frame_signals.exposure_drift:.3f}",
                        f"visual_change={motion:.3f}",
                    ),
                    warnings=() if usable else ("low deterministic image quality",),
                ),
            )
        )

        annotation_ids = [scene_id, editorial_id]
        if interval_seconds is not None:
            quality_id = f"annotation.quality.{item.index:04d}"
            annotations.append(
                QualityAnnotation(
                    id=quality_id,
                    time_range=item.time_range,
                    status=AnnotationStatus.MACHINE_GENERATED,
                    claim_nature=ClaimNature.ASSESSMENT,
                    provenance=(signal_provenance,),
                    evidence=description_evidence,
                    value=QualityMetrics(
                        sharpness=item.frame_signals.sharpness_score,
                        exposure_quality=item.frame_signals.exposure_score,
                        stability=stability,
                        usable=usable,
                    ),
                )
            )
            annotation_ids.append(quality_id)
        levels = audio_levels.get(item.shot_id)
        if levels is not None:
            audio_id = f"annotation.audio.{item.index:04d}"
            annotations.append(
                AudioAnnotation(
                    id=audio_id,
                    time_range=item.time_range,
                    status=AnnotationStatus.MACHINE_GENERATED,
                    provenance=(signal_provenance,),
                    value=AudioInfo(
                        type=(
                            AudioContentType.SILENCE
                            if levels.is_silence
                            else AudioContentType.MIXED
                        ),
                        summary=(
                            "Silent or near-silent audio"
                            if levels.is_silence
                            else "Audio present; semantic class requires a provider"
                        ),
                        sound_events=sound_events(
                            levels, audio_levels.get(f"shot.{item.index - 1:04d}")
                        ),
                        mean_volume_dbfs=levels.mean_dbfs,
                        peak_volume_dbfs=levels.peak_dbfs,
                    ),
                )
            )
            annotation_ids.append(audio_id)

        segments.append(
            Segment(
                id=item.shot_id,
                kind=SegmentKind.SHOT,
                time_range=item.time_range,
                representative_times=item.representative_times,
                annotation_ids=tuple(annotation_ids),
                provenance=(detector_provenance,),
            )
        )

    location = location_from_metadata(inspected)
    location_capability = CapabilityReport(
        name="location",
        status=CapabilityStatus.OMITTED,
        message="no embedded or agent-supplied location evidence",
    )
    if location is not None or imported_location is not None:
        location_info = location.info if location is not None else imported_location
        assert location_info is not None
        location_evidence: tuple[Evidence, ...]
        if location is not None:
            location_id = "annotation.location.embedded"
            location_source = ProvenanceSource.EMBEDDED_METADATA
            location_evidence = (
                Evidence(type="metadata_keys", value=list(location.metadata_keys)),
            )
        else:
            location_id = "annotation.location.agent"
            location_source = ProvenanceSource.IMPORT
            location_evidence = ()
        annotations.append(
            LocationAnnotation(
                id=location_id,
                time_range=TimeRange(
                    start=media.duration.model_copy(update={"value": 0}),
                    duration=media.duration,
                ),
                status=AnnotationStatus.MACHINE_GENERATED,
                provenance=(
                    Provenance(
                        source=location_source,
                        generated_at=started_at,
                        evidence=location_evidence,
                    ),
                ),
                value=location_info,
            )
        )
        location_capability = CapabilityReport(
            name="location", status=CapabilityStatus.COMPLETE
        )

    transcription_capability = CapabilityReport(
        name="transcript",
        status=CapabilityStatus.OMITTED,
        message="no transcriber or agent transcript supplied",
    )
    if subtitle_failure:
        transcription_capability = CapabilityReport(
            name="transcript",
            status=CapabilityStatus.FAILED,
            message="Could not parse local subtitles",
        )
    if transcript_result is not None:
        if transcriber is None:
            transcript_generator = GeneratorInfo(
                name="semanticvideo-subtitles"
                if subtitles
                else "semanticvideo-agent-response",
                version="1",
                provider="sidecar" if subtitles else "agent",
            )
            transcript_source = ProvenanceSource.IMPORT
            transcript_status = AnnotationStatus.MACHINE_GENERATED
            transcript_provider = "sidecar" if subtitles else "external-agent"
        else:
            transcript_generator = GeneratorInfo(
                name=transcriber.name,
                version=transcriber.version,
                provider=transcriber.provider,
                model=transcriber.model,
            )
            transcript_source = transcriber.source
            transcript_status = transcriber.status
            transcript_provider = transcriber.provider or transcriber.name
        transcript_annotations = _speech_annotations(
            transcript_result,
            media.duration.fraction,
            started_at,
            transcript_generator,
            transcript_source,
            transcript_status,
        )
        annotations.extend(transcript_annotations)
        transcription_capability = CapabilityReport(
            name="transcript",
            status=(
                CapabilityStatus.COMPLETE
                if transcript_annotations and not subtitles
                else CapabilityStatus.PARTIAL
            ),
            provider=transcript_provider,
            analyzed_fields=("speech.text",),
            covered_ranges=tuple(a.time_range for a in transcript_annotations),
            message=None
            if transcript_result.segments
            else "transcript has no segments",
        )

    extensions: dict[str, JsonValue] = {}
    if "raw" in include:
        raw = run_ffprobe(
            media_path,
            executable=ffprobe_executable,
            local_containers_only=local_containers_only,
            timeout_seconds=timeout_seconds,
        )
        extensions["org.semanticvideo.ffprobe"] = cast(JsonValue, raw)

    full_range = TimeRange(start=RationalTime(value=0, rate=1), duration=media.duration)
    capabilities: tuple[CapabilityReport, ...] = (
        CapabilityReport(
            name="media",
            status=CapabilityStatus.COMPLETE,
            required=True,
            analyzed_fields=("media",),
            covered_ranges=(full_range,),
        ),
        CapabilityReport(
            name="shots",
            status=CapabilityStatus.COMPLETE,
            required=True,
            analyzed_fields=("segments", "representative_times"),
            covered_ranges=(full_range,),
        ),
        CapabilityReport(
            name="scene_descriptions",
            status=CapabilityStatus.PARTIAL,
            required=True,
            provider=describer.provider or describer.name,
            analyzed_fields=("summary",),
            message="Sampled frames only. Unseen events remain unknown.",
            covered_ranges=tuple(
                TimeRange(
                    start=t, duration=RationalTime(value=1, rate=t.rate * 1000000)
                )
                for obs in observations
                for t in (
                    (obs.representative_times[len(obs.representative_times) // 2],)
                    if getattr(describer, "center_only", False)
                    else obs.representative_times
                )
            ),
        ),
        CapabilityReport(
            name="editing_signals", status=CapabilityStatus.COMPLETE, required=True
        ),
        CapabilityReport(name="segment_relations", status=CapabilityStatus.COMPLETE),
        transcription_capability,
        audio_capability,
        location_capability,
    )
    if interval_seconds is not None:
        capabilities = (
            (
                *capabilities,
                CapabilityReport(
                    name="sound_events",
                    status=CapabilityStatus.OMITTED,
                    message="Sound classifier not supplied.",
                ),
            )
            if not sound_model
            else capabilities
        )
    if sound_model and sound_labels:
        from semanticvideo.analysis.sounds import classify

        annotations.extend(
            classify(
                media_path,
                sound_model,
                sound_labels,
                media.duration.fraction,
                ffmpeg_executable,
                timeout_seconds,
            )
        )
        capabilities = (
            *capabilities,
            CapabilityReport(
                name="sound_events",
                provider="YAMNet",
                status=CapabilityStatus.PARTIAL,
                analyzed_fields=("audio.sound_events",),
            ),
        )
    from semanticvideo.analysis.observations import enrich

    entities, highlights, coverage = (
        enrich(annotations, segments, [obs.description for obs in observations])
        if interval_seconds is not None
        else ((), (), ())
    )
    capabilities = (*capabilities, *coverage)
    completed_at = datetime.now(UTC)
    all_annotation_ids = tuple(annotation.id for annotation in annotations)
    run = AnalysisRun(
        id=f"run.{started_at.strftime('%Y%m%dT%H%M%S%fZ')}",
        analyzer="semanticvideo-analyze",
        analyzer_version=__version__,
        started_at=started_at,
        completed_at=completed_at,
        capabilities=tuple(item.name for item in capabilities),
        parameters={
            "interval_seconds": interval_seconds,
            "model": describer.model,
            "samples": len(ranges),
            "pulse_bpm_first_120s": pulse,
            "detected_cuts_seconds": [float(c) for c in cuts],
            "stages": list(results),
            "scene_threshold": scene_threshold,
            "minimum_shot_duration": minimum_shot_duration,
            "frames_per_shot": frames_per_shot,
            "motion_frames": motion_frames,
            "batch_frames": batch_frames,
            "dynamic_frames": dynamic_frames,
            "adaptive_frames": adaptive_frames,
            "maximum_frame_interval_seconds": maximum_frame_interval_seconds,
            "language": language,
            "refresh_missing": list(refresh_missing),
            "cache_hits": engine.hits,
            "description_calls": engine.calls,
            "estimated_visual_cost": str(engine.price * engine.calls),
            "unit_cost": request_cost,
            "visual_budget": budget,
            "requests_per_minute": rpm,
            "include": sorted(include),
        },
        annotation_ids=all_annotation_ids,
    )
    document = SemanticVideoDocument(
        document_id=media.id.replace("asset.", "document.", 1),
        generated_at=completed_at,
        media=media,
        segments=tuple(segments),
        annotations=tuple(annotations),
        artifacts=tuple(artifacts),
        analysis_runs=(run,),
        capabilities=capabilities,
        relations=relations,
        entities=entities,
        moments=results["moments"] + results["changes"] + highlights,
        summaries=results["summaries"],
        extensions=extensions,
    )

    if rough_cut_seconds is not None:
        from semanticvideo.editing.planner import add_edit_plan, create_edit_plan
        from semanticvideo.errors import EditPlanningError

        try:
            plan = create_edit_plan(
                document,
                target_duration_seconds=rough_cut_seconds,
                maximum_clip_seconds=5,
                protect_speech=bool(transcript_result),
            )
            return add_edit_plan(document, plan)
        except EditPlanningError as exc:
            document.extensions["org.semanticvideo.plan_skipped"] = str(exc)
    return document


def _audio_levels(
    media_path: Path,
    observations: list[_ShotObservation],
    ffmpeg_executable: str,
    timeout_seconds: float,
    checkpoints: ShotCache | None,
    *,
    batch: bool,
) -> tuple[dict[str, AudioLevels], CapabilityReport]:
    """Group windows on single-stream media and preserve stream selection."""
    levels: dict[str, AudioLevels] = {}
    message = None

    def measure(spans: tuple[TimeRange, ...]) -> tuple[AudioLevels | None, ...]:
        def run() -> tuple[AudioLevels | None, ...]:
            if len(spans) == 1:
                return (
                    measure_audio_levels(
                        media_path,
                        spans[0],
                        executable=ffmpeg_executable,
                        timeout_seconds=timeout_seconds,
                    ),
                )
            return measure_audio_windows(
                media_path,
                spans,
                executable=ffmpeg_executable,
                timeout_seconds=timeout_seconds,
            )

        results = (
            checkpoints.stage(
                "level-windows",
                [ffmpeg_executable, [s.model_dump() for s in spans]],
                TypeAdapter(tuple[AudioLevels | None, ...]),
                run,
            )
            if checkpoints
            else run()
        )
        if len(results) != len(spans):
            raise FFmpegExecutionError("audio analysis", 0, "missing cached windows")
        return results

    def samples(rows: tuple[_ShotObservation, ...]) -> tuple[AudioLevels | None, ...]:
        nonlocal batch
        if len(rows) > 1:
            try:
                return measure(tuple(row.time_range for row in rows))
            except FFmpegExecutionError as error:
                if error.returncode:
                    raise
                # Older FFmpeg versions may omit per-filter identifiers.
                batch = False
        return tuple(measure((row.time_range,))[0] for row in rows)

    try:
        first = 0
        while first < len(observations):
            end = first + 1
            while (
                batch
                and end < min(len(observations), first + 16)
                and observations[end].time_range.end_fraction
                - observations[first].time_range.start_fraction
                <= 120
            ):
                end += 1
            rows = tuple(observations[first:end])
            first = end
            for row, value in zip(rows, samples(rows), strict=True):
                if value is None:
                    message = "No audio samples in some windows."
                else:
                    levels[row.shot_id] = value
    except VideoAnalysisError as error:
        message = str(error)

    return levels, CapabilityReport(
        name="audio_levels",
        status=CapabilityStatus.COMPLETE
        if len(levels) == len(observations)
        else CapabilityStatus.PARTIAL
        if levels
        else CapabilityStatus.FAILED,
        covered_ranges=tuple(
            row.time_range for row in observations if row.shot_id in levels
        ),
        analyzed_fields=("audio.mean_volume_dbfs", "audio.peak_volume_dbfs")
        if levels
        else (),
        message=message,
    )


def _automated_provenance(
    name: str, generated_at: datetime, source: ProvenanceSource
) -> Provenance:
    return Provenance(
        source=source,
        generated_at=generated_at,
        generator=GeneratorInfo(name=name, version=__version__),
    )


def _select_media_fields(
    media: MediaInfo, include: set[str], source_digest: str | None = None
) -> MediaInfo:
    if "checksum" in include:
        checksum = Checksum(value=source_digest or _sha256(Path(media.uri)))
        media = media.model_copy(update={"id": f"asset.{checksum.value}"})
    else:
        checksum = None

    streams: list[Stream] = []
    for stream in media.streams:
        if "technical" in include:
            streams.append(stream)
        elif isinstance(stream, VideoStream):
            streams.append(
                stream.model_copy(
                    update={
                        "bit_rate": None,
                        "pixel_format": None,
                        "time_base": None,
                        "sample_aspect_ratio": None,
                        "color_primaries": None,
                        "color_transfer": None,
                        "color_space": None,
                        "variable_frame_rate": None,
                    }
                )
            )
        elif isinstance(stream, AudioStream):
            streams.append(
                stream.model_copy(
                    update={
                        "bit_rate": None,
                        "channel_layout": None,
                        "time_base": None,
                    }
                )
            )
        else:
            streams.append(stream)

    keep_metadata = "metadata" in include
    return media.model_copy(
        update={
            "modified_at": media.modified_at if keep_metadata else None,
            "created_at": media.created_at if keep_metadata else None,
            "metadata": media.metadata if keep_metadata else {},
            "bit_rate": media.bit_rate if "technical" in include else None,
            "checksum": checksum,
            "streams": tuple(streams),
        }
    )


def _unit(value: float) -> float:
    return max(0.0, min(1.0, value))
