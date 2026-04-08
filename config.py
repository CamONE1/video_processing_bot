"""
config.py — Конфигурация Telegram-бота для обработки видео.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Загружаем секреты из .env файла
load_dotenv()

BOT_TOKEN: str = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
  raise ValueError("Токен бота не найден! Проверь файл .env")

TEMP_DIR: str = os.getenv("TEMP_DIR", "temp_processing")

DEFAULT_FPS: int = 30
DEFAULT_DURATION: int = 140
DEFAULT_TARGET_MB: int = 20

DURATION_OPTIONS: list[int] = [60, 120, 140]
SIZE_OPTIONS: list[int] = [10, 20, 30]
TWO_PASS_SIZE_MB: int = 10
AUDIO_BITRATE: str = "128k"