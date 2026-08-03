# Video Processing Bot — iGaming Creative Optimizer

A Telegram bot that automates video creative processing for iGaming media buying teams: batch compression to strict size targets, duration extension with a static photo tail, and format normalization (9:16, 30 fps, stripped metadata) — all through a guided inline-keyboard flow.

## The Problem

Media buyers process dozens of video creatives daily. Ad platforms and messengers enforce strict file size limits, while campaigns often require specific durations and clean metadata. Doing this manually in video editors takes minutes per file; this bot does a batch in one pass, directly in Telegram, with no editing skills required.

## Features

- **Batch processing** — upload up to 10 videos at once (direct uploads, forwarded messages, albums)
- **Photo tail** — attach one photo and the bot appends it as a static ending to every video, extending it to the target duration
- **Size presets** — 10 / 20 / 30 MB targets; the 10 MB preset uses two-pass encoding for maximum quality at minimum size
- **Duration presets** — 60 / 120 / 140 seconds
- **Format normalization** — 1080×1920 (9:16) with letterboxing instead of cropping, forced 30 fps, all source metadata stripped
- **Guided flow** — step-by-step inline keyboards with confirmations, repeat-with-same-settings mode, and automatic temp file cleanup

## Tech Stack

- **Python 3.11+**, [aiogram 3](https://docs.aiogram.dev/) (async Telegram framework, FSM-based dialog flow)
- **FFmpeg / ffprobe** for encoding, probing, and concatenation
- Bitrate is computed from the target size: `(target_size − audio_budget) / duration`, locked with `minrate`/`maxrate` for precise output weight

## Setup

1. Install [FFmpeg](https://ffmpeg.org/download.html) (must be available in `PATH`)
2. Clone the repo and install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Create a `.env` file:
   ```
   BOT_TOKEN=your_telegram_bot_token
   ```
4. Run:
   ```bash
   python main.py
   ```

## How It Works

```
main.py       — bot logic: FSM dialog states, inline keyboards, batch orchestration
processor.py  — FFmpeg wrapper: bitrate math, two-pass encoding, photo-tail concat
config.py     — environment config and presets
```

For each video the bot: probes duration and audio presence → computes the video bitrate from the selected size target → renders the photo tail (if any) and concatenates it with generated silent audio → runs two-pass x264 encoding → sends the result back and cleans up all temporary files.

## Status

Working product used in a real media buying workflow. Runs locally (polling mode); deployment to a VPS with webhook mode is the planned next step.
