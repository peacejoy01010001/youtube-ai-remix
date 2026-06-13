from __future__ import annotations

from ytremix.config import Config
from ytremix.media import (
    ffmpeg_concat_video,
    ffmpeg_make_clip,
    ffmpeg_mux_and_burn,
    ffprobe_duration,
)
from ytremix.models import VideoProject
from ytremix.paths import get_project_paths
from ytremix.utils import load_json


def run(project: VideoProject, cfg: Config) -> VideoProject:
    """Assemble final video from source clips, narration, and burned subtitles."""
    if not project.script:
        raise RuntimeError("Cannot assemble video without script narration")
    paths = get_project_paths(cfg.work_dir, project.video_id)
    _require_file(paths.source_video, "source video")
    _require_file(paths.narration, "narration audio")
    _require_file(paths.subtitles, "bilingual subtitles")
    marks = _load_marks(paths.narration_marks)
    lines_by_idx = {line.idx: line for line in project.script}
    clips_dir = paths.root / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    clips = []
    for mark in marks:
        idx = int(mark["idx"])
        target_dur = round(float(mark["end"]) - float(mark["start"]), 3)
        line = lines_by_idx.get(idx)
        if line is None:
            raise RuntimeError(f"No narration line found for mark idx={idx}")
        src_len = line.src_end - line.src_start
        clip_path = clips_dir / f"clip_{idx:02d}.mp4"
        if not _clip_matches(clip_path, target_dur):
            ffmpeg_make_clip(
                paths.source_video,
                line.src_start,
                src_len,
                target_dur,
                clip_path,
                cfg.out_width,
                cfg.out_height,
                cfg.out_fps,
            )
        clips.append(clip_path)
    silent_video = paths.root / "silent.mp4"
    ffmpeg_concat_video(clips, silent_video)
    ffmpeg_mux_and_burn(silent_video, paths.narration, paths.subtitles, paths.output, cfg.subtitle_style)
    _validate_output_duration(paths.output, paths.narration)
    return project


def _load_marks(path) -> list[dict[str, float | int]]:
    _require_file(path, "narration marks")
    marks = load_json(path)
    if not isinstance(marks, list) or not marks:
        raise RuntimeError("narration_marks.json must be a non-empty list")
    return marks


def _clip_matches(path, target_dur: float) -> bool:
    if not (path.exists() and path.stat().st_size > 0):
        return False
    try:
        return abs(ffprobe_duration(path) - target_dur) <= 0.15
    except Exception:
        return False


def _validate_output_duration(output, narration) -> None:
    output_dur = ffprobe_duration(output)
    narration_dur = ffprobe_duration(narration)
    if abs(output_dur - narration_dur) > 0.75:
        raise RuntimeError(
            f"output.mp4 duration {output_dur:.3f}s differs from narration {narration_dur:.3f}s"
        )


def _require_file(path, label: str) -> None:
    if not (path.exists() and path.stat().st_size > 0):
        raise RuntimeError(f"Missing {label}: {path}")
