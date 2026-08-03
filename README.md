# Video Processing Bot — iGaming Creative Optimizer

A Telegram bot that automates video creative processing for iGaming media buying teams: batch compression with an automatic size cap, duration extension with a static photo tail, and format normalization (9:16, 30 fps, stripped metadata) — all through a guided inline-keyboard flow.

## Demo

https://github.com/user-attachments/assets/26e5efb5-d265-46fc-9ef1-6321c359400b

## The Problem

Media buyers process dozens of video creatives daily. Ad platforms and messengers enforce strict file size limits, while campaigns often require specific durations and clean metadata. Doing this manually in video editors takes minutes per file; this bot does a batch in one pass, directly in Telegram, with no editing skills required.

## Features

- **Batch processing** — upload up to 10 videos at once (direct uploads, forwarded messages, albums)
- **Photo tail** — attach one photo and the bot appends it as a static ending to every video, extending it to the target duration
- **Automatic size cap** — output never exceeds 20 MB (`MAX_SIZE_MB` in config); encoding is quality-driven (CRF), so files come out as light as the content allows
- **Duration presets** — 60 / 120 / 140 seconds
- **Format normalization** — 1080×1920 (9:16) with letterboxing instead of cropping, forced 30 fps, all source metadata stripped
- **Guided flow** — step-by-step inline keyboards with confirmations, repeat-with-same-settings mode, and automatic temp file cleanup

## Tech Stack

- **Python 3.11+**, [aiogram 3](https://docs.aiogram.dev/) (async Telegram framework, FSM-based dialog flow)
- **FFmpeg / ffprobe** for encoding, probing, and concatenation
- Quality-driven encoding (CRF 23) with a hard bitrate ceiling derived from the size cap: `maxrate = (max_size − audio_budget) / duration`. Bits go where the picture needs them; the static tail costs almost nothing

## Setup

1. Install [FFmpeg](https://ffmpeg.org/download.html) (must be available in `PATH`):

   **macOS** (via [Homebrew](https://brew.sh)):
```bash
   brew install ffmpeg
```

   **Linux** (Debian / Ubuntu):
```bash
   sudo apt update && sudo apt install ffmpeg
```

   **Windows**: download the build from [ffmpeg.org](https://ffmpeg.org/download.html), unpack it, and add the `bin` folder to your `PATH`. Verify with `ffmpeg -version`.

2. Clone the repository:
```bash
   git clone https://github.com/CamONE1/video_processing_bot.git
   cd video_processing_bot
```

3. Create and activate a virtual environment, then install dependencies:

   **macOS / Linux:**
```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
```

   **Windows:**
```powershell
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
```

4. Create a `.env` file in the project root:
```
   BOT_TOKEN=your_telegram_bot_token
```
   You can get a token from [@BotFather](https://t.me/BotFather) in Telegram.

5. Run the bot:

   **macOS / Linux:** `python3 main.py` — **Windows:** `python main.py`

## How It Works

```
main.py       — bot logic: FSM dialog states, inline keyboards, batch orchestration
processor.py  — FFmpeg wrapper: bitrate ceiling math, CRF encoding, photo-tail concat
config.py     — environment config and presets
```

For each video the bot: probes duration and audio presence → computes the bitrate ceiling from the size cap → in a single FFmpeg pass scales the video, appends the photo tail with generated silent audio (if provided), and encodes with x264 CRF → sends the result back and cleans up all temporary files.

## Status

Working product used in a real media buying workflow. Runs locally (polling mode); deployment to a VPS with webhook mode is the planned next step.
