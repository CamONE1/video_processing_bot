"""
config.py — Configuration for the video processing Telegram bot.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN: str = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
	raise ValueError("Токен бота не найден! Проверь файл .env")

TEMP_DIR: str = os.getenv("TEMP_DIR", "temp_processing")

DEFAULT_FPS: int = 30
DEFAULT_DURATION: int = 140

MAX_SIZE_MB: int = 20
VIDEO_CRF: int = 23

DURATION_OPTIONS: list[int] = [60, 120, 140]
AUDIO_BITRATE: str = "128k"