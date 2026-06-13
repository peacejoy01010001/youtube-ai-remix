from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover - used only before requirements are installed.
    yaml = None


@dataclass(slots=True)
class Config:
    """Typed runtime configuration loaded from config.yaml."""

    niche: str
    niche_keywords: dict[str, list[str]]
    top_n: int
    model: str
    voice: str
    work_dir: Path
    whisper_model: str
    out_width: int
    out_height: int
    out_fps: int
    subtitle_style: str

    @property
    def keywords(self) -> list[str]:
        """Return the configured keyword list for the selected niche."""
        if self.niche not in self.niche_keywords:
            known = ", ".join(sorted(self.niche_keywords))
            raise ValueError(f"Unknown niche '{self.niche}'. Known niches: {known}")
        return self.niche_keywords[self.niche]


def load_config(path: Path, niche: str | None = None, top_n: int | None = None) -> Config:
    """Load YAML configuration and apply CLI overrides."""
    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text) if yaml is not None else _load_basic_yaml(text)
    data = data or {}
    selected_niche = niche or next(iter(data.get("niche", {"ai": []})))
    return Config(
        niche=selected_niche,
        niche_keywords={key: list(value) for key, value in data.get("niche", {}).items()},
        top_n=top_n or int(data.get("top_n", 10)),
        model=str(data.get("model", "qwen2.5:7b")),
        voice=str(data.get("voice", "en-US-GuyNeural")),
        work_dir=Path(str(data.get("work_dir", "work"))),
        whisper_model=str(data.get("whisper_model", "small")),
        out_width=int(data.get("out_width", 1280)),
        out_height=int(data.get("out_height", 720)),
        out_fps=int(data.get("out_fps", 30)),
        subtitle_style=str(
            data.get(
                "subtitle_style",
                "FontName=Microsoft YaHei,FontSize=18,PrimaryColour=&H00FFFFFF,"
                "OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=0,"
                "MarginV=24,Alignment=2",
            )
        ),
    )


def _load_basic_yaml(text: str) -> dict[str, Any]:
    """Parse this project's simple config.yaml when PyYAML is not installed yet."""
    data: dict[str, Any] = {}
    current_map: str | None = None
    current_list: str | None = None
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        line = raw_line.strip()
        if indent == 0 and line.endswith(":"):
            key = line[:-1]
            data[key] = {}
            current_map = key
            current_list = None
        elif indent == 0 and ":" in line:
            key, value = line.split(":", 1)
            data[key] = _coerce_scalar(value.strip())
            current_map = None
            current_list = None
        elif indent == 2 and current_map and line.endswith(":"):
            key = line[:-1]
            data[current_map][key] = []
            current_list = key
        elif indent == 4 and current_map and current_list and line.startswith("- "):
            data[current_map][current_list].append(line[2:].strip())
    return data


def _coerce_scalar(value: str) -> Any:
    if value.isdigit():
        return int(value)
    return value
