from __future__ import annotations

import time

from ytremix.config import Config
from ytremix.models import VideoProject
from ytremix.paths import get_project_paths
from ytremix.utils import save_json


def run(project: VideoProject, cfg: Config) -> VideoProject:
    """Fetch recent news snippets related to the source video."""
    paths = get_project_paths(cfg.work_dir, project.video_id)
    query = _build_query(project, cfg)
    try:
        news_items = _fetch_news_with_retries(query, max_results=8)
    except Exception as exc:
        print(f"news warning {project.video_id}: {exc}")
        news_items = []
    project.news = news_items
    save_json(paths.news, project.news)
    return project


def _build_query(project: VideoProject, cfg: Config) -> str:
    keywords = " ".join(cfg.keywords[:2])
    return f"{project.title} {keywords}".strip()


def _fetch_news_with_retries(query: str, max_results: int) -> list[str]:
    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            return _fetch_news(query, max_results)
        except Exception as exc:
            last_error = exc
            if attempt < 3:
                time.sleep(float(attempt * 2))
    raise RuntimeError(f"ddgs news failed after 3 attempts: {last_error}") from last_error


def _fetch_news(query: str, max_results: int) -> list[str]:
    try:
        from ddgs import DDGS
    except ModuleNotFoundError as exc:
        raise RuntimeError("ddgs is not installed. Run: python -m pip install ddgs") from exc

    results = DDGS(timeout=20).news(query, max_results=max_results)
    news: list[str] = []
    for item in results or []:
        title = str(item.get("title") or "").strip()
        body = str(item.get("body") or item.get("snippet") or item.get("description") or "").strip()
        source = str(item.get("source") or "").strip()
        date = str(item.get("date") or "").strip()
        text_parts = [part for part in (title, body) if part]
        if not text_parts:
            continue
        meta = " / ".join(part for part in (source, date) if part)
        text = " — ".join(text_parts)
        if meta:
            text = f"{text} ({meta})"
        news.append(text)
    return news
