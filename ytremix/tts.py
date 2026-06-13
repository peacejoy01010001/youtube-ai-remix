from __future__ import annotations

import asyncio
import time
from pathlib import Path

from ytremix.config import Config
from ytremix.media import ffprobe_duration
from ytremix.models import NarrationLine


def synthesize_lines(lines: list[NarrationLine], cfg: Config, out_dir: Path) -> list[float]:
    """Synthesize each narration line and return measured MP3 durations."""
    if not lines:
        raise ValueError("Cannot synthesize an empty narration script")
    out_dir.mkdir(parents=True, exist_ok=True)
    durations: list[float] = []
    for line in lines:
        mp3_path = out_dir / f"line_{line.idx:02d}.mp3"
        text_path = out_dir / f"line_{line.idx:02d}.txt"
        if not _can_reuse(mp3_path, text_path, line.en):
            _synthesize_with_retries(line.en, cfg.voice, mp3_path)
            text_path.write_text(line.en, encoding="utf-8")
        duration = ffprobe_duration(mp3_path)
        line.tts_dur = round(duration, 3)
        durations.append(line.tts_dur)
    return durations


def _can_reuse(mp3_path: Path, text_path: Path, text: str) -> bool:
    if not (mp3_path.exists() and text_path.exists()):
        return False
    if text_path.read_text(encoding="utf-8") != text:
        return False
    try:
        return ffprobe_duration(mp3_path) > 0
    except Exception:
        return False


def _synthesize_with_retries(text: str, voice: str, out_path: Path) -> None:
    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            asyncio.run(_synthesize_one(text, voice, out_path))
            if out_path.exists() and out_path.stat().st_size > 0:
                return
            raise RuntimeError(f"edge-tts created an empty file: {out_path}")
        except Exception as exc:
            last_error = exc
            if attempt < 3:
                time.sleep(float(attempt * 2))
    raise RuntimeError(f"edge-tts failed after 3 attempts: {last_error}") from last_error


async def _synthesize_one(text: str, voice: str, out_path: Path) -> None:
    try:
        import edge_tts
    except ModuleNotFoundError as exc:
        raise RuntimeError("edge-tts is not installed. Run: python -m pip install edge-tts") from exc

    out_path.parent.mkdir(parents=True, exist_ok=True)
    communicate = edge_tts.Communicate(text=text, voice=voice)
    await communicate.save(str(out_path))
