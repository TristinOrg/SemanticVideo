"""Project observations into timed summaries and speech."""

from __future__ import annotations

from datetime import datetime
from fractions import Fraction

from semanticvideo.analysis.relations import _semantic_values, _ShotObservation
from semanticvideo.analysis.transcription import (
    TranscriptResult,
)
from semanticvideo.schema import (
    AnnotationStatus,
    GeneratorInfo,
    Provenance,
    ProvenanceSource,
    RationalTime,
    SemanticMoment,
    SemanticSummary,
    SpeechAnnotation,
    SpeechInfo,
    SpeechWord,
    SummaryLevel,
    TimeRange,
)


def _summaries(
    observations: list[_ShotObservation],
    duration: RationalTime,
    *,
    include_chapter: bool = False,
) -> tuple[SemanticSummary, ...]:
    shot_summaries = tuple(
        SemanticSummary(
            id=f"summary.shot.{item.index:04d}",
            level=SummaryLevel.SHOT,
            text=item.description.resolved_summary,
            time_range=item.time_range,
            confidence=item.description.confidence,
        )
        for item in observations
    )
    chapters: list[SemanticSummary] = []
    starts = [0]
    for i in range(1, len(observations)):
        previous, current = observations[i - 1 : i + 1]
        left = _semantic_values(previous.description)
        right = _semantic_values(current.description)
        change = bool(left and right and not left.intersection(right))
        visual = (
            previous.frame_signals.average_hash ^ current.frame_signals.average_hash
        ).bit_count()
        if (
            change
            or (visual >= 28 and not left.intersection(right))
            or i - starts[-1] >= 8
        ):
            starts.append(i)
    from itertools import pairwise

    for offset, end in pairwise([*starts, len(observations)]):
        group = shot_summaries[offset:end]
        first = group[0].time_range
        captions = list(dict.fromkeys(s.text for s in group))
        chapters.append(
            SemanticSummary(
                id=f"summary.chapter.{len(chapters) + 1:04d}",
                level=SummaryLevel.CHAPTER,
                text=" ".join(
                    captions
                    if len(captions) <= 3
                    else [captions[0], captions[len(captions) // 2], captions[-1]]
                ),
                time_range=TimeRange(
                    start=first.start,
                    duration=_fraction_time(
                        group[-1].time_range.end_fraction - first.start_fraction
                    ),
                ),
                child_ids=tuple(s.id for s in group),
            )
        )
    parents = chapters if include_chapter or len(chapters) > 1 else list(shot_summaries)
    video_text = " ".join(
        dict.fromkeys(parents[round(i * (len(parents) - 1) / 4)].text for i in range(5))
    )
    video = SemanticSummary(
        id="summary.video",
        level=SummaryLevel.VIDEO,
        text=video_text,
        time_range=TimeRange(start=RationalTime(value=0, rate=1), duration=duration),
        child_ids=tuple(item.id for item in parents),
    )
    return (
        (video, *chapters, *shot_summaries)
        if include_chapter or len(chapters) > 1
        else (video, *shot_summaries)
    )


def _moments(observations: list[_ShotObservation]) -> tuple[SemanticMoment, ...]:
    moments: list[SemanticMoment] = []
    for observation in observations:
        for index, moment in enumerate(observation.description.moments, 1):
            moments.append(
                SemanticMoment(
                    id=f"moment.{observation.index:04d}.{index:02d}",
                    time_range=moment.time_range,
                    summary=moment.summary,
                    subjects=moment.subjects,
                    actions=moment.actions,
                    objects=moment.objects,
                    visible_text=moment.visible_text,
                    parent_segment_id=observation.shot_id,
                    confidence=moment.confidence,
                )
            )
    return tuple(moments)


def _speech_annotations(
    transcript: TranscriptResult,
    media_end: Fraction,
    generated_at: datetime,
    generator: GeneratorInfo,
    source: ProvenanceSource,
    status: AnnotationStatus,
) -> tuple[SpeechAnnotation, ...]:
    annotations: list[SpeechAnnotation] = []
    provenance = Provenance(
        source=source,
        generated_at=generated_at,
        generator=generator,
    )
    for index, segment in enumerate(transcript.segments, start=1):
        start = max(Fraction(0), Fraction(str(segment.start_seconds)))
        end = min(media_end, Fraction(str(segment.end_seconds)))
        if end <= start:
            continue
        segment_range = TimeRange(
            start=_fraction_time(start), duration=_fraction_time(end - start)
        )
        words: list[SpeechWord] = []
        for word in segment.words:
            word_start = Fraction(str(word.start_seconds))
            word_end = Fraction(str(word.end_seconds))
            if not (start <= word_start < word_end <= end):
                continue
            words.append(
                SpeechWord(
                    text=word.text,
                    time_range=TimeRange(
                        start=_fraction_time(word_start),
                        duration=_fraction_time(word_end - word_start),
                    ),
                    confidence=word.confidence,
                )
            )
        annotations.append(
            SpeechAnnotation(
                id=f"annotation.speech.{index:04d}",
                time_range=segment_range,
                confidence=segment.confidence,
                status=status,
                provenance=(provenance,),
                tags=(f"speaker:{segment.speaker}",) if segment.speaker else (),
                value=SpeechInfo(
                    text=segment.text,
                    language=transcript.language,
                    words=tuple(words),
                ),
            )
        )
    return tuple(annotations)


def _fraction_time(value: Fraction) -> RationalTime:
    return RationalTime(value=value.numerator, rate=value.denominator)
