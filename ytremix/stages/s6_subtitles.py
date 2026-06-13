from __future__ import annotations

from datetime import timedelta

import srt

from ytremix.config import Config
from ytremix.models import VideoProject
from ytremix.paths import get_project_paths
from ytremix.utils import load_json


def run(project: VideoProject, cfg: Config) -> VideoProject:
    """Generate bilingual subtitles using the narration timing marks."""
    if not project.script:
        raise RuntimeError("Cannot generate subtitles without script narration")
    paths = get_project_paths(cfg.work_dir, project.video_id)
    marks = _load_marks(paths.narration_marks)
    lines_by_idx = {line.idx: line for line in project.script}
    subtitles: list[srt.Subtitle] = []
    for mark in marks:
        idx = int(mark["idx"])
        line = lines_by_idx.get(idx)
        if line is None:
            raise RuntimeError(f"No narration line found for mark idx={idx}")
        start = float(mark["start"])
        end = float(mark["end"])
        if not (end > start):
            raise RuntimeError(f"Invalid subtitle mark timing for idx={idx}: {start}..{end}")
        subtitles.append(
            srt.Subtitle(
                index=len(subtitles) + 1,
                start=timedelta(seconds=start),
                end=timedelta(seconds=end),
                content=f"{line.en}\n{line.zh}",
            )
        )
    if len(subtitles) != len(project.script):
        raise RuntimeError(
            f"Subtitle count {len(subtitles)} does not match narration count {len(project.script)}"
        )
    paths.subtitles.write_text(srt.compose(subtitles), encoding="utf-8")
    return project


def _load_marks(path) -> list[dict[str, float | int]]:
    if not path.exists():
        raise RuntimeError(f"Missing narration marks: {path}")
    marks = load_json(path)
    if not isinstance(marks, list) or not marks:
        raise RuntimeError("narration_marks.json must be a non-empty list")
    return marks
