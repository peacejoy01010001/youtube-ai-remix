from __future__ import annotations

from ytremix.config import Config
from ytremix.llm import generate_json
from ytremix.models import NarrationLine, Segment, VideoProject
from ytremix.paths import get_project_paths
from ytremix.utils import save_json


def run(project: VideoProject, cfg: Config) -> VideoProject:
    """Generate bilingual narration and source-video mappings."""
    if not project.segments:
        raise RuntimeError("Cannot generate script without source segments")
    duration = max(segment.end for segment in project.segments)
    system = _system_prompt()
    prompt = _user_prompt(project, duration)
    current_prompt = prompt
    paths = get_project_paths(cfg.work_dir, project.video_id)
    last_error: Exception | None = None
    last_payload: dict[str, object] | None = None
    for temperature in (0.4, 0.2, 0.0):
        try:
            payload = generate_json(current_prompt, cfg, system=system, temperature=temperature)
            last_payload = payload
            key_points, script = _parse_payload(payload, duration)
            project.script = script
            save_json(
                paths.script,
                {
                    "key_points": key_points,
                    "narration": [line.to_dict() for line in script],
                },
            )
            return project
        except Exception as exc:
            last_error = exc
            current_prompt = (
                f"{prompt}\n\nPrevious attempt failed validation: {exc}\n"
                "Try again and return 10 to 14 narration objects, ideally 12."
            )
    if last_payload is not None:
        save_json(paths.root / "script.debug.json", {"error": str(last_error), "payload": last_payload})
    raise RuntimeError(f"Script generation failed validation after retries: {last_error}") from last_error


def _system_prompt() -> str:
    return (
        "You are a senior English-speaking video essay writer and bilingual Chinese translator. "
        "You must output only valid JSON matching the requested schema. "
        "Do not copy transcript text verbatim; synthesize a fresh short-video commentary."
    )


def _user_prompt(project: VideoProject, duration: float) -> str:
    segments = "\n".join(_format_segment(idx, segment) for idx, segment in enumerate(project.segments, start=1))
    news = "\n".join(f"{idx}. {item}" for idx, item in enumerate(project.news[:8], start=1))
    if not news:
        news = "(No relevant news was available; rely on the transcript only.)"
    return f"""
Create a new 60-90 second commentary short based on this YouTube source.

Source title: {project.title}
Source duration: 0.00 to {duration:.2f} seconds

Clean transcript segments with source timestamps:
{segments}

Related news snippets:
{news}

Requirements:
- Extract exactly 3 key points from the original video.
- Write 10 to 14 narration lines for a new English male voiceover; aim for 12.
- Blend in 1-2 news angles as sharp, timely commentary.
- Do not copy the transcript sentence by sentence.
- Each narration line must have natural spoken English in `en`.
- Each `zh` must be idiomatic Simplified Chinese, not a stiff literal translation.
- Each `src_start` and `src_end` must be within 0..{duration:.2f}, with src_end > src_start.
- Choose the source time window that best matches the idea in that narration line.
- Keep source mappings moving forward through the original video: each `src_start` must be greater than or equal to the previous narration item's `src_start`.
- Put broader news/risk commentary near the later source segments that discuss agents, autonomy, governance, and real-world impact.
- Before responding, count the `narration` array and make sure it has 10 to 14 objects.

Return only this JSON schema:
{{
  "key_points": ["point 1", "point 2", "point 3"],
  "narration": [
    {{"en": "spoken sentence", "zh": "对应中文", "src_start": 12.5, "src_end": 30.0}}
  ]
}}
""".strip()


def _format_segment(idx: int, segment: Segment) -> str:
    return f"{idx}. [{segment.start:.2f}-{segment.end:.2f}] {segment.text}"


def _parse_payload(payload: dict[str, object], duration: float) -> tuple[list[str], list[NarrationLine]]:
    key_points_raw = payload.get("key_points")
    narration_raw = payload.get("narration")
    if not isinstance(key_points_raw, list) or len(key_points_raw) != 3:
        raise ValueError("Expected exactly 3 key_points")
    if not isinstance(narration_raw, list) or not (10 <= len(narration_raw) <= 14):
        count = len(narration_raw) if isinstance(narration_raw, list) else "non-list"
        raise ValueError(f"Expected 10-14 narration items, got {count}")
    key_points = [str(item).strip() for item in key_points_raw]
    if any(not item for item in key_points):
        raise ValueError("key_points cannot be empty")
    script: list[NarrationLine] = []
    previous_start = -1.0
    for idx, item in enumerate(narration_raw, start=1):
        if not isinstance(item, dict):
            raise ValueError("Each narration item must be an object")
        en = str(item.get("en") or "").strip()
        zh = str(item.get("zh") or "").strip()
        src_start = _to_float(item.get("src_start"))
        src_end = _to_float(item.get("src_end"))
        if not en or not zh:
            raise ValueError("Narration en/zh cannot be empty")
        src_start = _clamp(src_start, 0.0, duration)
        src_end = _clamp(src_end, 0.0, duration)
        if src_end <= src_start:
            src_end = _clamp(src_start + 2.0, 0.0, duration)
        if src_end <= src_start:
            raise ValueError("Narration timestamps must satisfy src_start < src_end")
        previous_start = src_start
        script.append(
            NarrationLine(
                idx=idx,
                en=en,
                zh=zh,
                src_start=round(src_start, 2),
                src_end=round(src_end, 2),
            )
        )
    script.sort(key=lambda line: (line.src_start, line.src_end))
    script = [
        NarrationLine(
            idx=idx,
            en=line.en,
            zh=line.zh,
            src_start=line.src_start,
            src_end=line.src_end,
            tts_dur=line.tts_dur,
        )
        for idx, line in enumerate(script, start=1)
    ]
    return key_points, script


def _to_float(value: object) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Expected numeric timestamp, got {value!r}") from exc


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))
