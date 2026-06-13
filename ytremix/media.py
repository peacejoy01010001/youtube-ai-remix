from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from ytremix.paths import ProjectPaths


class _QuietYtdlpLogger:
    """Suppress noisy per-candidate yt-dlp messages while ignoreerrors is enabled."""

    def debug(self, _message: str) -> None:
        pass

    def warning(self, _message: str) -> None:
        pass

    def error(self, _message: str) -> None:
        pass


def run_cmd(cmd: list[str], timeout: int = 600, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run an external command with timeout and clear error reporting."""
    try:
        return subprocess.run(
            cmd,
            cwd=cwd,
            timeout=timeout,
            check=True,
            text=True,
            capture_output=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Command timed out after {timeout}s: {' '.join(cmd)}") from exc
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.strip() if exc.stderr else ""
        stdout = exc.stdout.strip() if exc.stdout else ""
        detail = stderr or stdout or f"exit code {exc.returncode}"
        raise RuntimeError(f"Command failed: {' '.join(cmd)}\n{detail}") from exc


def run_streaming_cmd(cmd: list[str], timeout: int = 7200, cwd: Path | None = None) -> None:
    """Run a long external command and stream combined output."""
    process = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    tail: list[str] = []
    try:
        assert process.stdout is not None
        for line in process.stdout:
            line = line.rstrip()
            if line:
                print(line)
                tail.append(line)
                tail = tail[-20:]
        return_code = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        process.kill()
        raise RuntimeError(f"Command timed out after {timeout}s: {' '.join(cmd)}") from exc
    if return_code != 0:
        detail = "\n".join(tail) or f"exit code {return_code}"
        raise RuntimeError(f"Command failed: {' '.join(cmd)}\n{detail}")


def ffprobe_duration(path: Path) -> float:
    """Return media duration in seconds using ffprobe."""
    result = run_cmd(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        timeout=60,
    )
    try:
        duration = float(result.stdout.strip())
    except ValueError as exc:
        raise RuntimeError(f"Could not parse ffprobe duration for {path}: {result.stdout!r}") from exc
    if duration <= 0:
        raise RuntimeError(f"Invalid non-positive duration for {path}: {duration}")
    return duration


def ffmpeg_concat_audio(parts: list[Path], out: Path) -> None:
    """Concatenate audio parts into one MP3 file."""
    if not parts:
        raise ValueError("Cannot concatenate an empty audio part list")
    out.parent.mkdir(parents=True, exist_ok=True)
    list_path = out.parent / "narration_concat.txt"
    list_text = "\n".join(f"file '{_ffmpeg_concat_path(part)}'" for part in parts) + "\n"
    list_path.write_text(list_text, encoding="utf-8")
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
            "-c",
            "copy",
            str(out),
        ],
        timeout=300,
    )
    _ensure_expected_file(out, "concatenated narration")


def ffmpeg_make_clip(
    src_video: Path,
    src_start: float,
    src_len: float,
    target_dur: float,
    out: Path,
    width: int,
    height: int,
    fps: int,
) -> None:
    """Cut source video and normalize it into a silent clip of target duration."""
    if src_len <= 0:
        raise ValueError(f"src_len must be positive, got {src_len}")
    if target_dur <= 0:
        raise ValueError(f"target_dur must be positive, got {target_dur}")
    out.parent.mkdir(parents=True, exist_ok=True)
    input_dur = min(src_len, target_dur) if src_len >= target_dur else src_len
    setpts = "PTS-STARTPTS" if src_len >= target_dur else f"{target_dur / src_len:.8f}*(PTS-STARTPTS)"
    if src_len < target_dur and (target_dur / src_len) > 2.0:
        print(f"ffmpeg warn slow clip {out.name}: {target_dur / src_len:.2f}x")
    vf = (
        f"setpts={setpts},"
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
        f"setsar=1,fps={fps},format=yuv420p"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{src_start:.3f}",
        "-t",
        f"{input_dur:.3f}",
        "-i",
        str(src_video),
        "-an",
        "-vf",
        vf,
        "-t",
        f"{target_dur:.3f}",
        "-r",
        str(fps),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-movflags",
        "+faststart",
        str(out),
    ]
    run_streaming_cmd(cmd, timeout=1800)
    _ensure_expected_file(out, "normalized clip")


def ffmpeg_concat_video(parts: list[Path], out: Path) -> None:
    """Concatenate normalized silent clips into a silent video track."""
    if not parts:
        raise ValueError("Cannot concatenate an empty video part list")
    out.parent.mkdir(parents=True, exist_ok=True)
    list_path = out.parent / "video_concat.txt"
    list_text = "\n".join(f"file '{_ffmpeg_concat_path(part)}'" for part in parts) + "\n"
    list_path.write_text(list_text, encoding="utf-8")
    run_streaming_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
            "-c",
            "copy",
            str(out),
        ],
        timeout=1800,
    )
    _ensure_expected_file(out, "concatenated silent video")


def ffmpeg_mux_and_burn(video: Path, audio: Path, srt: Path, out: Path, style: str) -> None:
    """Mux silent video with narration and burn subtitles into an MP4."""
    out.parent.mkdir(parents=True, exist_ok=True)
    subtitles_filter = f"subtitles='{_ffmpeg_filter_path(srt)}':force_style='{_escape_filter_text(style)}'"
    run_streaming_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video),
            "-i",
            str(audio),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-vf",
            subtitles_filter,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out),
        ],
        timeout=3600,
    )
    _ensure_expected_file(out, "final burned video")


def yt_dlp_search(query: str, limit: int = 50, timeout: int = 30) -> list[dict[str, Any]]:
    """Search YouTube with yt-dlp and return raw metadata entries."""
    try:
        from yt_dlp import YoutubeDL
    except ModuleNotFoundError as exc:
        raise RuntimeError("yt-dlp is not installed. Run: python -m pip install yt-dlp") from exc

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": False,
        "ignoreerrors": True,
        "socket_timeout": timeout,
        "noplaylist": True,
        "logger": _QuietYtdlpLogger(),
    }
    with YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    entries = info.get("entries", []) if isinstance(info, dict) else []
    return [entry for entry in entries if entry]


def yt_dlp_download(url: str, paths: ProjectPaths, timeout: int = 7200) -> None:
    """Download source video, source audio, and English subtitles with yt-dlp."""
    paths.root.mkdir(parents=True, exist_ok=True)
    if not _has_file(paths.source_srt):
        _download_subtitles(url, paths, timeout)
    if not _has_file(paths.source_video):
        _download_video(url, paths, timeout)
    if not _has_file(paths.source_audio):
        _download_audio(url, paths, timeout)


def _ffmpeg_concat_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace("'", "'\\''")


def _ffmpeg_filter_path(path: Path) -> str:
    value = str(path.resolve()).replace("\\", "/")
    value = value.replace(":", r"\:")
    return value.replace("'", r"\'")


def _escape_filter_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("'", r"\'")


def _download_subtitles(url: str, paths: ProjectPaths, timeout: int) -> None:
    cmd = _base_ytdlp_cmd(timeout) + [
        "--skip-download",
        "--write-sub",
        "--write-auto-sub",
        "--sub-langs",
        "en,en-US,en-GB,en.*",
        "--convert-subs",
        "srt",
        "-o",
        _source_template(paths),
        url,
    ]
    run_streaming_cmd(cmd, timeout=timeout)
    _normalize_english_subtitle(paths)


def _download_video(url: str, paths: ProjectPaths, timeout: int) -> None:
    cmd = _base_ytdlp_cmd(timeout) + [
        "-f",
        "bv*[height<=720][ext=mp4]+ba[ext=m4a]/bv*[height<=720]+ba/b[height<=720]/b",
        "--merge-output-format",
        "mp4",
        "--remux-video",
        "mp4",
        "-o",
        _source_template(paths),
        url,
    ]
    run_streaming_cmd(cmd, timeout=timeout)
    _ensure_expected_file(paths.source_video, "source video")


def _download_audio(url: str, paths: ProjectPaths, timeout: int) -> None:
    cmd = _base_ytdlp_cmd(timeout) + [
        "-f",
        "ba[ext=m4a]/ba",
        "--extract-audio",
        "--audio-format",
        "m4a",
        "-o",
        _source_template(paths),
        url,
    ]
    run_streaming_cmd(cmd, timeout=timeout)
    _ensure_expected_file(paths.source_audio, "source audio")


def _base_ytdlp_cmd(timeout: int) -> list[str]:
    return [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--newline",
        "--retries",
        "3",
        "--fragment-retries",
        "3",
        "--socket-timeout",
        str(min(timeout, 60)),
        "--no-warnings",
    ]


def _source_template(paths: ProjectPaths) -> str:
    return str(paths.root.resolve() / "source.%(ext)s")


def _normalize_english_subtitle(paths: ProjectPaths) -> None:
    if _has_file(paths.source_srt):
        return
    candidates = sorted(paths.root.glob("source*.srt"))
    english = [
        candidate
        for candidate in candidates
        if ".en" in candidate.name.lower() or candidate.name.lower() == "source.srt"
    ]
    if not english:
        return
    preferred = sorted(english, key=lambda item: (item.name.lower() != "source.en.srt", len(item.name)))[0]
    preferred.replace(paths.source_srt)


def _ensure_expected_file(path: Path, label: str) -> None:
    if not _has_file(path):
        raise RuntimeError(f"yt-dlp did not create {label}: {path}")


def _has_file(path: Path) -> bool:
    return path.exists() and path.is_file() and path.stat().st_size > 0
