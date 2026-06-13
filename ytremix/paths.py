from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ProjectPaths:
    """Filesystem layout for a single video project."""

    root: Path
    manifest: Path
    source_video: Path
    source_audio: Path
    source_srt: Path
    news: Path
    script: Path
    narration: Path
    narration_marks: Path
    subtitles: Path
    output: Path


def get_project_paths(work_dir: Path, video_id: str) -> ProjectPaths:
    """Return artifact paths for a video_id and ensure its directory exists."""
    root = work_dir / video_id
    root.mkdir(parents=True, exist_ok=True)
    return ProjectPaths(
        root=root,
        manifest=root / "manifest.json",
        source_video=root / "source.mp4",
        source_audio=root / "source.m4a",
        source_srt=root / "source.en.srt",
        news=root / "news.json",
        script=root / "script.json",
        narration=root / "narration.mp3",
        narration_marks=root / "narration_marks.json",
        subtitles=root / "subs.srt",
        output=root / "output.mp4",
    )
