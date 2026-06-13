# Architecture

This document describes the design of the `ytremix` pipeline: its goals, the data model, how data
flows between stages, and the rationale behind the key decisions.

## Goals & constraints

- **End-to-end**: one command goes from "search trending videos" to "finished video," no manual steps.
- **Zero per-run cost**: all language work runs on a local LLM (Ollama + Qwen2.5); TTS uses the free Edge endpoint. No paid API calls.
- **Runs on modest hardware**: targets a CPU-only machine (no discrete GPU). Local inference is slow, so the system is built for **unattended batch processing with full resumability**.

The "runs on slow hardware" constraint is the single most important design driver: it is why every stage
persists to disk and is independently resumable, rather than holding everything in one long-lived process.

## Data flow: file-based stages

Each video gets its own working directory under `work/<video_id>/`. Stages communicate through files,
not in-memory state:

- **In-process**, stages pass typed dataclasses (`models.py`) for type safety.
- **After each stage**, the result is serialized to JSON in the working directory.
- `manifest.json` is the **state machine**: it records which stages have completed. On startup the
  pipeline reads it and skips finished stages — this is what makes a run resumable.

```jsonc
// manifest.json (abridged)
{
  "video_id": "abc123",
  "title": "...",
  "stages_done": ["acquire", "news", "script"],
  "next": "tts",
  "project": { /* full VideoProject snapshot — the authoritative resume state */ }
}
```

Separate artifact files (`news.json`, `script.json`, …) are human-readable exports for debugging;
`manifest.project` is the single source of truth on resume.

**Why files instead of one process?** On CPU-only inference a single video can take minutes per stage.
If the process dies (or a model call times out), a file-based design loses only the current stage's work.
It also makes every intermediate artifact inspectable, which was invaluable during development.

## Core data model (`models.py`)

```python
@dataclass
class Segment:        # a cleaned caption line with timestamps (seconds)
    start: float; end: float; text: str

@dataclass
class NarrationLine:  # the central unit: voiceover + subtitle + footage mapping
    idx: int
    en: str           # English narration → TTS
    zh: str           # Chinese translation → subtitle
    src_start: float  # which original-video time window this line maps to
    src_end: float
    tts_dur: float    # measured narration duration (filled by S5)

@dataclass
class VideoProject:
    video_id: str; title: str; url: str; view_count: int
    segments: list[Segment]
    news: list[str]
    script: list[NarrationLine]
```

`NarrationLine` is the keystone: it binds the English audio, the Chinese subtitle, and the source footage
window together, so the three stay aligned through the rest of the pipeline.

## The stages

| Stage | Responsibility | Notes |
|---|---|---|
| **S1 discover** | search the niche, rank by view count, filter live/shorts | *Fan-out* stage: one niche → N projects. Runs before the per-project loop. |
| **S2 acquire** | download video/audio + English captions; clean captions | Falls back to faster-whisper when no captions exist. Keeps a raw caption backup. |
| **S3 news** | fetch recent related news as commentary material | Degrades gracefully to empty on failure; never blocks the pipeline. |
| **S4 script** | local LLM → key points + bilingual narration + footage mapping | Single JSON-mode call per video. Validates and repairs the output. |
| **S5 tts** | per-line Edge TTS; record the authoritative timeline | Establishes total runtime = Σ narration durations. |
| **S6 subtitles** | bilingual SRT timed to the narration | Timestamps come from S5's marks, not the original video. |
| **S7 assemble** | cut, fit, concat, mux, burn subtitles → `output.mp4` | Footage source is pluggable. |

S1 is intentionally **not** a per-project stage. Discovery is a fan-out (one niche → many videos), so it
has a different signature (`discover(cfg) -> list[VideoProject]`) and runs once, before the per-project
stages (S2–S7) execute for each discovered video.

## Key design decisions

### 1. Narration-driven timeline alignment

The naive approach — "cut original clips on the original timestamps and lay new audio on top" — fails,
because the new AI narration has a *different* duration than the original speech. The clips and the audio
would drift apart.

Instead, the **narration defines the timeline**:

1. S5 synthesizes each narration line and measures its real duration (`tts_dur`).
2. The finished video's length is `Σ tts_dur`, not the original video's length.
3. S7 takes each line's mapped source window `[src_start, src_end]` and **trims it (or slows it) to exactly
   `tts_dur`** before concatenation.
4. Subtitles (S6) are timed from the same narration marks.

Because every clip is built to match its narration line's duration, audio, video, and subtitles are
synchronized *by construction* — there is no drift to correct.

### 2. Cleaning rolling-window auto-captions

YouTube auto-captions are delivered as an overlapping "rolling window": each cue repeats the tail of the
previous one and adds a few new words, interspersed with ~0.01s micro-segments. Fed directly to an LLM,
this wastes context and corrupts the time→topic mapping.

`clean_segments()` reconstructs a real transcript by:
- dropping sub-0.05s micro-segments,
- removing word-level overlap between consecutive cues (keeping only newly-added words),
- de-duplicating repeated sentences, and
- merging fragments into readable, bounded-length segments (≤ ~20s, for fine mapping granularity).

On a real 10-minute video this reduces 495 raw cues to ~35 clean segments, which is what makes the
downstream LLM footage-mapping reliable.

### 3. Robust LLM output

S4 asks the local model for strict JSON (3 key points + 10–14 bilingual narration lines with timestamps).
Because small local models occasionally violate the schema, the stage:
- uses Ollama's JSON mode with a retry-and-cool-down schedule,
- re-prompts with the specific validation error on failure,
- clamps timestamps into valid ranges, and
- sorts/re-indexes lines locally as a final safety net.

This makes a 7B model reliable enough to drive an automated pipeline.

## Configuration

All tunables live in `config.yaml` (niche keywords, model, voice, output resolution, subtitle style),
loaded into a typed `Config`. No keywords, model names, or styles are hard-coded in the stages.
