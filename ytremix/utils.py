from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ytremix.models import Segment

try:
    from rich.console import Console
except ModuleNotFoundError:  # pragma: no cover - used only before requirements are installed.
    Console = None


PER_PROJECT_STAGE_NAMES = ("acquire", "news", "script", "tts", "subtitles", "assemble")

ARTIFACT_FILES = {
    "source": "source.mp4",
    "audio": "source.m4a",
    "srt": "source.en.srt",
    "news": "news.json",
    "script": "script.json",
    "narration": "narration.mp3",
    "narration_marks": "narration_marks.json",
    "subtitles": "subs.srt",
    "output": "output.mp4",
}


def load_json(path: Path) -> Any:
    """Load JSON from disk."""
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    """Write pretty JSON to disk, creating parent directories as needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class BasicConsole:
    """Small print-compatible fallback when rich is not installed yet."""

    def print(self, message: str) -> None:
        print(re.sub(r"\[/?[A-Za-z][A-Za-z0-9_ -]*\]", "", message))


def setup_logger() -> Any:
    """Create the rich console used for stage logging."""
    return Console() if Console is not None else BasicConsole()


def sec_to_srt_ts(seconds: float) -> str:
    """Convert seconds to an SRT timestamp."""
    if seconds < 0:
        raise ValueError("SRT timestamp seconds cannot be negative")
    millis_total = round(seconds * 1000)
    millis = millis_total % 1000
    total_seconds = millis_total // 1000
    secs = total_seconds % 60
    total_minutes = total_seconds // 60
    minutes = total_minutes % 60
    hours = total_minutes // 60
    return f"{hours:02}:{minutes:02}:{secs:02},{millis:03}"


def build_manifest(
    project: Any,
    stages_done: list[str],
    stage_names: tuple[str, ...] = PER_PROJECT_STAGE_NAMES,
    niche: str | None = None,
) -> dict[str, Any]:
    """Build the manifest snapshot used for resume."""
    next_stage = next((name for name in stage_names if name not in stages_done), None)
    manifest = {
        "video_id": project.video_id,
        "title": project.title,
        "url": project.url,
        "view_count": project.view_count,
        "stages_done": list(stages_done),
        "next": next_stage,
        "files": ARTIFACT_FILES,
        "project": project.to_dict(),
    }
    if niche is not None:
        manifest["niche"] = niche
    return manifest


def clean_segments(segments: list[Segment]) -> list[Segment]:
    """Clean YouTube rolling-window captions into readable transcript chunks."""
    rolling_lines = _extract_rolling_lines(segments)
    chunks: list[Segment] = []
    buffer_text = ""
    buffer_start = 0.0
    buffer_end = 0.0
    for segment in rolling_lines:
        text = _normalize_caption_text(segment.text)
        if not text:
            continue
        text = _remove_prefix_overlap(buffer_text, text)
        text = _collapse_repeated_sentences(text)
        if not text:
            continue
        if not buffer_text:
            buffer_start = segment.start
            buffer_text = text
        else:
            buffer_text = _join_text(buffer_text, text)
        buffer_end = segment.end
        if _should_flush_caption(buffer_text, buffer_start, buffer_end):
            chunks.append(Segment(start=buffer_start, end=buffer_end, text=buffer_text))
            buffer_text = ""
    if buffer_text:
        chunks.append(Segment(start=buffer_start, end=buffer_end, text=buffer_text))
    return _merge_short_segments(chunks)


def segments_need_cleaning(segments: list[Segment]) -> bool:
    """Return True when segments still look like raw rolling YouTube captions."""
    if not segments:
        return True
    if any((segment.end - segment.start) > 25.0 for segment in segments):
        return True
    if any((segment.end - segment.start) < 0.05 for segment in segments):
        return True
    duplicate_pattern = re.compile(r"\b([A-Za-z][A-Za-z']*)[.!?]?(?:\s+\1[.!?]?){2,}", re.IGNORECASE)
    if any(duplicate_pattern.search(segment.text) for segment in segments[:25]):
        return True
    return False


def _extract_rolling_lines(segments: list[Segment]) -> list[Segment]:
    extracted: list[Segment] = []
    previous_words: list[str] = []
    for segment in segments:
        if (segment.end - segment.start) < 0.05:
            continue
        lines = [_normalize_caption_text(line) for line in segment.text.splitlines()]
        lines = [line for line in lines if line]
        if not lines:
            continue
        candidate = lines[-1] if len(lines) > 1 else lines[0]
        words = _word_keys(candidate)
        overlap = _overlap_len(previous_words, words)
        if overlap and overlap < len(words):
            candidate = _text_from_word_offset(candidate, overlap)
            words = _word_keys(candidate)
        if not words:
            continue
        extracted.append(Segment(start=segment.start, end=segment.end, text=candidate))
        previous_words = words
    return extracted


def _normalize_caption_text(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("\u200b", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _remove_prefix_overlap(prefix_text: str, text: str) -> str:
    prefix_words = _word_keys(prefix_text)[-24:]
    words = _word_keys(text)
    overlap = _overlap_len(prefix_words, words)
    if overlap and overlap < len(words):
        return _text_from_word_offset(text, overlap)
    if overlap == len(words):
        return ""
    return text


def _collapse_repeated_sentences(text: str) -> str:
    parts = re.findall(r"[^.!?]+[.!?]?", text)
    collapsed: list[str] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        key = re.sub(r"[^a-z0-9']+", " ", part.lower()).strip()
        if collapsed:
            previous_key = re.sub(r"[^a-z0-9']+", " ", collapsed[-1].lower()).strip()
            if key == previous_key:
                continue
        collapsed.append(part)
    return " ".join(collapsed)


def _merge_short_segments(segments: list[Segment]) -> list[Segment]:
    merged: list[Segment] = []
    carry: Segment | None = None
    for segment in segments:
        if carry is None:
            carry = segment
        else:
            carry = Segment(
                start=carry.start,
                end=segment.end,
                text=_join_text(carry.text, segment.text),
            )
        if _word_count(carry.text) >= 8 or (carry.end - carry.start) >= 8.0:
            merged.append(carry)
            carry = None
    if carry is not None:
        if merged and _word_count(carry.text) < 8:
            previous = merged.pop()
            merged.append(
                Segment(
                    start=previous.start,
                    end=carry.end,
                    text=_join_text(previous.text, carry.text),
                )
            )
        else:
            merged.append(carry)
    return merged


def _should_flush_caption(text: str, start: float, end: float) -> bool:
    if (end - start) >= 20.0:
        return True
    if _word_count(text) >= 400:
        return True
    return _word_count(text) >= 8 and bool(re.search(r"[.!?][\"')\]]?$", text))


def _join_text(left: str, right: str) -> str:
    if not left:
        return right
    if not right:
        return left
    return f"{left.rstrip()} {right.lstrip()}"


def _word_count(text: str) -> int:
    return len(_word_keys(text))


def _word_keys(text: str) -> list[str]:
    return [match.group(0).lower() for match in re.finditer(r"[A-Za-z0-9]+(?:'[A-Za-z0-9]+)?", text)]


def _overlap_len(left: list[str], right: list[str]) -> int:
    max_len = min(len(left), len(right))
    for size in range(max_len, 0, -1):
        if left[-size:] == right[:size]:
            return size
    return 0


def _text_from_word_offset(text: str, word_offset: int) -> str:
    matches = list(re.finditer(r"[A-Za-z0-9]+(?:'[A-Za-z0-9]+)?", text))
    if word_offset >= len(matches):
        return ""
    return text[matches[word_offset].start() :].strip(" ,;:-")
