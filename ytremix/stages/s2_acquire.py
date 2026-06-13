from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import shutil

import srt

from ytremix.config import Config
from ytremix.media import yt_dlp_download
from ytremix.models import Segment, VideoProject
from ytremix.paths import get_project_paths
from ytremix.utils import clean_segments


def run(project: VideoProject, cfg: Config) -> VideoProject:
    """Download source media and populate source subtitle segments."""
    paths = get_project_paths(cfg.work_dir, project.video_id)
    yt_dlp_download(project.url, paths)
    raw_srt_path = _raw_srt_path(paths.source_srt)
    if not raw_srt_path.exists() and paths.source_srt.exists():
        shutil.copy2(paths.source_srt, raw_srt_path)
    source_srt = raw_srt_path if raw_srt_path.exists() else paths.source_srt
    raw_segments = _parse_srt(source_srt) if source_srt.exists() else []
    segments = clean_segments(raw_segments) if raw_segments else []
    if not segments:
        segments = _transcribe_with_whisper(paths.source_audio, paths.source_srt, cfg)
    else:
        _write_srt(paths.source_srt, segments)
    _validate_segments(segments)
    project.segments = segments
    return project


def _parse_srt(path: Path) -> list[Segment]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    parsed = sorted(srt.parse(text), key=lambda item: item.start)
    segments: list[Segment] = []
    for item in parsed:
        content = "\n".join(line.strip() for line in item.content.splitlines() if line.strip())
        start = item.start.total_seconds()
        end = item.end.total_seconds()
        if content and end > start:
            segments.append(Segment(start=start, end=end, text=content))
    return segments


def _transcribe_with_whisper(audio_path: Path, srt_path: Path, cfg: Config) -> list[Segment]:
    if not audio_path.exists():
        raise RuntimeError(f"Cannot run Whisper fallback without audio: {audio_path}")
    try:
        from faster_whisper import WhisperModel
    except ModuleNotFoundError as exc:
        raise RuntimeError("faster-whisper is not installed. Run: python -m pip install faster-whisper") from exc

    model = WhisperModel(cfg.whisper_model, device="cpu", compute_type="int8")
    whisper_segments, _info = model.transcribe(str(audio_path), language="en", vad_filter=True)
    segments = [
        Segment(start=float(item.start), end=float(item.end), text=item.text.strip())
        for item in whisper_segments
        if item.text.strip() and item.end > item.start
    ]
    _write_srt(srt_path, segments)
    return segments


def _write_srt(path: Path, segments: list[Segment]) -> None:
    subtitles = [
        srt.Subtitle(
            index=idx,
            start=timedelta(seconds=segment.start),
            end=timedelta(seconds=segment.end),
            content=segment.text,
        )
        for idx, segment in enumerate(segments, start=1)
    ]
    path.write_text(srt.compose(subtitles), encoding="utf-8")


def _raw_srt_path(clean_srt_path: Path) -> Path:
    return clean_srt_path.with_name("source.en-orig.srt")


def _validate_segments(segments: list[Segment]) -> None:
    if not segments:
        raise RuntimeError("Acquire produced no subtitle segments")
    previous_start = -1.0
    for segment in segments:
        if segment.start < previous_start:
            raise RuntimeError("Subtitle segments are not monotonically increasing")
        if segment.start >= segment.end:
            raise RuntimeError(f"Invalid subtitle segment timestamp: {segment}")
        previous_start = segment.start
