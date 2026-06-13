# ytremix — Automated YouTube Commentary Video Pipeline

> An end-to-end, **zero-API-cost** pipeline that turns trending YouTube videos into a fresh
> commentary short — with an **AI English male voiceover** and **burned-in bilingual (English/Chinese) subtitles** — fully automated from a single command.

Give it a niche (`ai`, `finance`, or `health`); it discovers the top videos by view count,
extracts the key ideas, blends in same-day news as timely commentary, writes a bilingual script,
synthesizes narration, and assembles a finished `.mp4` with synchronized subtitles.

All language understanding runs **locally** (Ollama + Qwen2.5), and text-to-speech uses the free
Edge TTS endpoint — so the pipeline costs **nothing per run** and needs no paid LLM API.

---

## What it does

```
python main.py --niche ai --top 3
```

→ produces `work/<video_id>/output.mp4`: a ~90-second 1280×720 commentary short with AI narration
and bilingual subtitles, for each of the top 3 AI videos.

## Pipeline

The system is a 7-stage pipeline. Each stage persists its output to disk, so a run is **fully resumable** —
ideal for unattended batch processing on modest (even CPU-only) hardware.

```
S1  discover    yt-dlp searches the niche, ranks by view count, filters live/shorts  (fan-out stage)
S2  acquire     downloads video/audio + English captions
                (falls back to faster-whisper transcription when no captions exist)
    └ clean     de-rolls YouTube's rolling-window auto-captions into clean transcript
S3  news        fetches related, recent news snippets (DuckDuckGo) as commentary material
S4  script  ★   local LLM (Qwen2.5) → 3 key points + bilingual narration + footage mapping
S5  tts         Edge TTS (en-US-GuyNeural) per-line synthesis; records the authoritative timeline
S6  subtitles   builds bilingual SRT timed to the narration
S7  assemble    ffmpeg: cut source by mapping → fit to narration length → mux audio → burn subs → output.mp4
```

Data flows through a per-video working directory; a `manifest.json` acts as the state machine that
records completed stages and enables resume. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full design.

## Design highlights

A few problems in this project were more interesting than they first appear:

- **Narration-driven timeline alignment.** The new voiceover has a *different* length than the original
  audio, so source clips can't be cut on the original timestamps. The pipeline makes **TTS duration the
  authoritative timeline**: each source clip is trimmed (or slowed) to match its narration line, so video,
  audio, and subtitles stay perfectly in sync by construction.
- **Cleaning rolling auto-captions.** YouTube auto-captions arrive as an overlapping "rolling window"
  (`AI. AI. AI. ...` plus 0.01s micro-segments). A dedicated cleaner reconstructs a readable transcript
  via word-level overlap removal and sentence de-duplication (495 raw → ~35 clean segments on a real video),
  which is what makes the downstream LLM mapping reliable.
- **Resumable, file-based stages.** Every stage reads/writes JSON in a per-video workspace and is idempotent,
  so a crash mid-run (common on slow CPU inference) costs only the current stage, not the whole job.
- **Zero-cost local orchestration.** Summarization, commentary, and translation run on a local 7B model;
  TTS is free. The pipeline produces a finished video with no paid API calls.

## Tech stack

| Concern | Tool |
|---|---|
| Discovery & download | [yt-dlp](https://github.com/yt-dlp/yt-dlp) |
| Speech-to-text fallback | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) |
| News retrieval | [ddgs](https://pypi.org/project/ddgs/) (DuckDuckGo) |
| Local LLM | [Ollama](https://ollama.com) + `qwen2.5:7b` |
| Text-to-speech | [edge-tts](https://github.com/rany2/edge-tts) (`en-US-GuyNeural`) |
| Media processing | [ffmpeg](https://ffmpeg.org) |

## Setup

```bash
# 1. Python dependencies
pip install -r requirements.txt

# 2. ffmpeg must be on PATH (https://ffmpeg.org)

# 3. Local LLM
ollama pull qwen2.5:7b      # ~4.7 GB; runs on CPU. Ensure `ollama serve` is running.
```

> Network is required at runtime (yt-dlp, news retrieval, and Edge TTS). Edge TTS is free but calls a Microsoft cloud endpoint.

## Usage

```bash
# Generate finished videos for the top 3 AI videos
python main.py --niche ai --top 3

# Resume: skip completed stages, reuse already-discovered videos
python main.py --niche ai --top 3 --resume
```

- `--niche` — one of `ai`, `finance`, `health` (keywords configured in `config.yaml`)
- Output: `work/<video_id>/output.mp4`
- Voice, model, resolution, and subtitle style are all configurable in `config.yaml` — no code changes needed.

## Project structure

```
ytremix/
├── config.py        # typed config loaded from config.yaml
├── models.py        # core dataclasses (Segment, NarrationLine, VideoProject)
├── paths.py         # per-video workspace layout
├── pipeline.py      # orchestrator + resume logic
├── llm.py           # Ollama JSON-mode client
├── tts.py           # Edge TTS wrapper
├── media.py         # yt-dlp / ffmpeg / ffprobe wrappers
├── utils.py         # JSON IO, logging, caption cleaning, SRT helpers
└── stages/          # s1_discover … s7_assemble
```

## Per-video output

```
work/<video_id>/
├── manifest.json        # state machine + data snapshot
├── source.mp4 / .m4a    # original video / audio
├── source.en.srt        # cleaned captions (source.en-orig.srt = raw backup)
├── news.json            # fetched news snippets
├── script.json          # bilingual narration + footage mapping
├── narration.mp3        # AI English voiceover
├── narration_marks.json # per-line authoritative timeline
├── subs.srt             # bilingual subtitles
└── output.mp4           # ✅ finished video
```

## Roadmap

- [ ] Batch mode: produce all top-N videos for a niche in one unattended run
- [ ] Swap footage source to royalty-free stock (Pexels/Pixabay) — the assembly stage is already pluggable
- [ ] Polish: intro/outro, background music, thumbnails, TTS pacing
- [ ] Discovery scaling: flat extraction to support larger top-N without rate limiting

## ⚠️ Legal & responsible use

This project is for **personal learning and technical research only**.

- Downloading and reusing YouTube content is subject to YouTube's Terms of Service and applicable copyright law.
- The default "reuse original footage" mode will be flagged by YouTube's Content ID — **do not upload or
  monetize such output directly.**
- For any public/commercial use, switch the footage source to **royalty-free stock** and substantially
  transform the content into original work.
- You are solely responsible for how you use this tool.

## License

[MIT](LICENSE)
