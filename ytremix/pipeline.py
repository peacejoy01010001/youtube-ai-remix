from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ytremix.config import Config
from ytremix.models import VideoProject
from ytremix.paths import get_project_paths
from ytremix.stages import (
    s1_discover,
    s2_acquire,
    s3_news,
    s4_script,
    s5_tts,
    s6_subtitles,
    s7_assemble,
)
from ytremix.utils import (
    PER_PROJECT_STAGE_NAMES,
    build_manifest,
    load_json,
    save_json,
    segments_need_cleaning,
    setup_logger,
)

StageFn = Callable[[VideoProject, Config], VideoProject]

PER_PROJECT_STAGES: list[tuple[str, StageFn]] = [
    ("acquire", s2_acquire.run),
    ("news", s3_news.run),
    ("script", s4_script.run),
    ("tts", s5_tts.run),
    ("subtitles", s6_subtitles.run),
    ("assemble", s7_assemble.run),
]


def run_pipeline(cfg: Config, resume: bool = False, logger: object | None = None) -> list[VideoProject]:
    """Discover or resume projects, then run the per-project stages."""
    logger = logger or setup_logger()
    cfg.work_dir.mkdir(parents=True, exist_ok=True)
    if resume:
        projects = _load_existing_projects(cfg)
        if not projects:
            raise RuntimeError(f"No existing manifests found for niche '{cfg.niche}'")
    else:
        logger.print(f"[green]discover[/green] start {cfg.niche}")
        projects = s1_discover.discover(cfg)
        logger.print(f"[green]discover[/green] done {len(projects)} projects")
    completed: list[VideoProject] = []
    for project in projects:
        completed.append(_run_project(project, cfg, logger))
    return completed


def _load_existing_projects(cfg: Config) -> list[VideoProject]:
    projects: list[VideoProject] = []
    work_dir = cfg.work_dir
    if not work_dir.exists():
        return projects
    for manifest_path in sorted(work_dir.glob("*/manifest.json")):
        manifest = load_json(manifest_path)
        if manifest.get("niche") != cfg.niche:
            continue
        projects.append(VideoProject.from_dict(manifest["project"]))
    return sorted(projects, key=lambda item: item.view_count, reverse=True)[: cfg.top_n]


def _run_project(project: VideoProject, cfg: Config, logger: object) -> VideoProject:
    paths = get_project_paths(cfg.work_dir, project.video_id)
    manifest, project = _load_manifest(paths.manifest, project, cfg)
    stages_done = list(manifest.get("stages_done", []))
    for stage_name, stage_fn in PER_PROJECT_STAGES:
        if stage_name in stages_done and _is_stage_complete(stage_name, project, cfg):
            logger.print(f"[cyan]{stage_name}[/cyan] skip {project.video_id}")
            continue
        if stage_name in stages_done:
            logger.print(f"[yellow]{stage_name}[/yellow] rerun incomplete {project.video_id}")
            stages_done = [name for name in stages_done if name != stage_name]
        logger.print(f"[green]{stage_name}[/green] start {project.video_id}")
        try:
            project = stage_fn(project, cfg)
        except Exception as exc:
            manifest["error"] = {"stage": stage_name, "message": str(exc)}
            save_json(paths.manifest, manifest)
            raise
        stages_done = _mark_stage_done(stages_done, stage_name)
        manifest = build_manifest(project, stages_done, PER_PROJECT_STAGE_NAMES, niche=cfg.niche)
        save_json(paths.manifest, manifest)
        logger.print(f"[green]{stage_name}[/green] done {project.video_id}")
    return project


def _load_manifest(path: Path, project: VideoProject, cfg: Config) -> tuple[dict[str, object], VideoProject]:
    if not path.exists():
        manifest = build_manifest(project, [], PER_PROJECT_STAGE_NAMES, niche=cfg.niche)
        save_json(path, manifest)
        return manifest, project
    manifest = load_json(path)
    existing_project = VideoProject.from_dict(manifest.get("project", project.to_dict()))
    return manifest, existing_project


def _mark_stage_done(stages_done: list[str], stage_name: str) -> list[str]:
    done = set(stages_done)
    done.add(stage_name)
    return [name for name in PER_PROJECT_STAGE_NAMES if name in done]


def _is_stage_complete(stage_name: str, project: VideoProject, cfg: Config) -> bool:
    paths = get_project_paths(cfg.work_dir, project.video_id)
    if stage_name == "news":
        return paths.news.exists() and paths.news.stat().st_size > 0
    if stage_name == "script":
        return paths.script.exists() and paths.script.stat().st_size > 0 and _script_is_complete(project)
    if stage_name == "tts":
        return _tts_is_complete(project, paths)
    if stage_name == "subtitles":
        return paths.subtitles.exists() and paths.subtitles.stat().st_size > 0
    if stage_name == "assemble":
        return paths.output.exists() and paths.output.stat().st_size > 0
    if stage_name != "acquire":
        return True
    required_files = (paths.source_video, paths.source_audio, paths.source_srt)
    if not all(path.exists() and path.stat().st_size > 0 for path in required_files):
        return False
    raw_srt = paths.root / "source.en-orig.srt"
    if raw_srt.exists() and raw_srt.read_bytes() == paths.source_srt.read_bytes():
        return False
    return bool(project.segments) and not segments_need_cleaning(project.segments)


def _script_is_complete(project: VideoProject) -> bool:
    if not (10 <= len(project.script) <= 14):
        return False
    duration = max((segment.end for segment in project.segments), default=0.0)
    previous_start = -1.0
    for line in project.script:
        if not line.en or not line.zh:
            return False
        if not (0.0 <= line.src_start < line.src_end <= duration):
            return False
        if line.src_start < previous_start:
            return False
        previous_start = line.src_start
    return True


def _tts_is_complete(project: VideoProject, paths) -> bool:
    if not project.script:
        return False
    if not (paths.narration.exists() and paths.narration.stat().st_size > 0):
        return False
    if not (paths.narration_marks.exists() and paths.narration_marks.stat().st_size > 0):
        return False
    return all(line.tts_dur > 0 for line in project.script)
