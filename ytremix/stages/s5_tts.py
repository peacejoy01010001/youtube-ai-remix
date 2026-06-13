from __future__ import annotations

from ytremix.config import Config
from ytremix.media import ffmpeg_concat_audio, ffprobe_duration
from ytremix.models import VideoProject
from ytremix.paths import get_project_paths
from ytremix.tts import synthesize_lines
from ytremix.utils import save_json


def run(project: VideoProject, cfg: Config) -> VideoProject:
    """Synthesize narration audio and record authoritative timing marks."""
    if not project.script:
        raise RuntimeError("Cannot synthesize TTS without script narration")
    paths = get_project_paths(cfg.work_dir, project.video_id)
    line_dir = paths.root / "tts_lines"
    synthesize_lines(project.script, cfg, line_dir)
    parts = [line_dir / f"line_{line.idx:02d}.mp3" for line in project.script]
    ffmpeg_concat_audio(parts, paths.narration)
    marks = _build_marks(project)
    save_json(paths.narration_marks, marks)
    narration_duration = ffprobe_duration(paths.narration)
    total_mark_duration = marks[-1]["end"] if marks else 0.0
    if abs(narration_duration - total_mark_duration) > 0.75:
        raise RuntimeError(
            f"narration.mp3 duration {narration_duration:.3f}s differs from marks "
            f"{total_mark_duration:.3f}s"
        )
    return project


def _build_marks(project: VideoProject) -> list[dict[str, float | int]]:
    marks: list[dict[str, float | int]] = []
    cursor = 0.0
    for line in project.script:
        if line.tts_dur <= 0:
            raise RuntimeError(f"Invalid TTS duration for line {line.idx}: {line.tts_dur}")
        start = round(cursor, 3)
        end = round(cursor + line.tts_dur, 3)
        marks.append({"idx": line.idx, "start": start, "end": end, "dur": round(line.tts_dur, 3)})
        cursor = end
    return marks
