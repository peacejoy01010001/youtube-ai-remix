from __future__ import annotations

from ytremix.config import Config
from ytremix.media import yt_dlp_search
from ytremix.models import VideoProject
from ytremix.paths import get_project_paths
from ytremix.utils import build_manifest, save_json


def discover(cfg: Config) -> list[VideoProject]:
    """Discover top YouTube videos for the configured niche."""
    search_limit = max(cfg.top_n * 5, 15)
    entries = _search_with_retries(" ".join(cfg.keywords), search_limit)
    projects = _select_projects(entries, cfg.top_n)
    if len(projects) < cfg.top_n:
        raise RuntimeError(f"Only found {len(projects)} valid videos for niche '{cfg.niche}'")
    for project in projects:
        paths = get_project_paths(cfg.work_dir, project.video_id)
        save_json(paths.manifest, build_manifest(project, [], niche=cfg.niche))
    return projects


def _search_with_retries(query: str, limit: int) -> list[dict[str, object]]:
    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            return yt_dlp_search(query, limit=limit, timeout=30)
        except Exception as exc:
            last_error = exc
            if attempt == 3:
                break
    raise RuntimeError(f"yt-dlp search failed after 3 attempts: {last_error}") from last_error


def _select_projects(entries: list[dict[str, object]], top_n: int) -> list[VideoProject]:
    projects_by_id: dict[str, VideoProject] = {}
    for entry in entries:
        project = _project_from_entry(entry)
        if project is None:
            continue
        existing = projects_by_id.get(project.video_id)
        if existing is None or project.view_count > existing.view_count:
            projects_by_id[project.video_id] = project
    return sorted(projects_by_id.values(), key=lambda item: item.view_count, reverse=True)[:top_n]


def _project_from_entry(entry: dict[str, object]) -> VideoProject | None:
    video_id = str(entry.get("id") or "")
    title = str(entry.get("title") or "").strip()
    url = str(entry.get("webpage_url") or entry.get("url") or "")
    view_count = _as_int(entry.get("view_count"))
    duration = _as_int(entry.get("duration"))
    live_status = str(entry.get("live_status") or "")
    if not video_id or not title or not url or view_count <= 0:
        return None
    if bool(entry.get("is_live")) or live_status in {"is_live", "is_upcoming", "was_live"}:
        return None
    if "/shorts/" in url or (duration is not None and duration <= 60):
        return None
    if not url.startswith("http"):
        url = f"https://www.youtube.com/watch?v={video_id}"
    return VideoProject(video_id=video_id, title=title, url=url, view_count=view_count)


def _as_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
