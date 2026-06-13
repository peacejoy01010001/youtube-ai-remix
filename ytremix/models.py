from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class Segment:
    """A source subtitle segment with timestamps in seconds."""

    start: float
    end: float
    text: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Segment":
        return cls(start=float(data["start"]), end=float(data["end"]), text=str(data["text"]))


@dataclass(slots=True)
class NarrationLine:
    """Narration, bilingual subtitle text, and source-video mapping."""

    idx: int
    en: str
    zh: str
    src_start: float
    src_end: float
    tts_dur: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NarrationLine":
        return cls(
            idx=int(data["idx"]),
            en=str(data["en"]),
            zh=str(data["zh"]),
            src_start=float(data["src_start"]),
            src_end=float(data["src_end"]),
            tts_dur=float(data.get("tts_dur", 0.0)),
        )


@dataclass(slots=True)
class VideoProject:
    """A single video moving through the remix pipeline."""

    video_id: str
    title: str
    url: str
    view_count: int = 0
    segments: list[Segment] = field(default_factory=list)
    news: list[str] = field(default_factory=list)
    script: list[NarrationLine] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "video_id": self.video_id,
            "title": self.title,
            "url": self.url,
            "view_count": self.view_count,
            "segments": [segment.to_dict() for segment in self.segments],
            "news": list(self.news),
            "script": [line.to_dict() for line in self.script],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VideoProject":
        return cls(
            video_id=str(data["video_id"]),
            title=str(data.get("title", "")),
            url=str(data.get("url", "")),
            view_count=int(data.get("view_count", 0)),
            segments=[Segment.from_dict(item) for item in data.get("segments", [])],
            news=[str(item) for item in data.get("news", [])],
            script=[NarrationLine.from_dict(item) for item in data.get("script", [])],
        )
