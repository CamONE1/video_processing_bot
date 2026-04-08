"""
processor.py — FFmpeg-обёртка для обработки видео.

Логика:
  • Определяет доступный видеокодек (h264_videotoolbox / libx264).
  • Вычисляет целевой видеобитрейт из формулы: (TargetSize - AudioBudget) / Duration.
  • Для пресета 10 МБ запускает 2-pass encoding для максимальной чёткости.
  • Склеивает основное видео со статичной фото-концовкой (если передана).
  • Стрипает все метаданные (-map_metadata -1).
  • Принудительно устанавливает 30 fps.
"""

import asyncio
import logging
import os
import shutil
import uuid
from pathlib import Path

from config import AUDIO_BITRATE, DEFAULT_FPS, TEMP_DIR

logger = logging.getLogger(__name__)

# Полностью переходим на libx264. Apple VideoToolbox не умеет держать 
# строгий битрейт и игнорирует minrate, убивая качество.
ENCODER: str = "libx264"

async def _run(cmd: list[str]) -> tuple[int, str, str]:
	proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
	stdout, stderr = await proc.communicate()
	return proc.returncode, stdout.decode(errors="replace"), stderr.decode(errors="replace")

async def _get_video_duration(video_path: str) -> float:
	cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", video_path]
	rc, stdout, _ = await _run(cmd)
	try: return float(stdout.strip())
	except: return 15.0

async def _has_audio(video_path: str) -> bool:
	cmd = ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", video_path]
	rc, stdout, _ = await _run(cmd)
	return bool(stdout.strip())

def calculate_video_bitrate(target_mb: int, actual_duration_sec: float) -> int:
	if actual_duration_sec <= 0: actual_duration_sec = 1.0
	total_kbits = target_mb * 8 * 1024 * 0.95 
	audio_kbits = int(AUDIO_BITRATE.rstrip("kK")) * actual_duration_sec
	return max(500, int((total_kbits - audio_kbits) / actual_duration_sec))

def cleanup_files(*paths: str) -> None:
	for p in paths:
		try:
			if p and os.path.exists(p): os.remove(p)
		except OSError: pass

async def process_video(video_path: str, output_path: str, target_duration: int, target_mb: int, tail_photo: str | None = None) -> float:
	base = Path(TEMP_DIR)
	base.mkdir(parents=True, exist_ok=True)
	tmp_dir = base / uuid.uuid4().hex
	tmp_dir.mkdir()
	
	try:
		source_dur = await _get_video_duration(video_path)
		has_audio = await _has_audio(video_path)
		
		if tail_photo and target_duration > source_dur:
			tail_sec = target_duration - source_dur
			final_dur = target_duration
		else:
			tail_sec = 0
			final_dur = min(source_dur, target_duration)
			
		video_kbps = calculate_video_bitrate(target_mb, final_dur)
		
		# CONTAIN AND CENTER: Уменьшаем, чтобы влезло, и заливаем черным фоном (без обрезки)
		vf_9_16 = "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
		
		# ЖЕСТКИЙ КОНТРОЛЬ ВЕСА И КАЧЕСТВА: minrate и maxrate залочены на 100% целевого битрейта
		flags = [
			"-r", str(DEFAULT_FPS), "-c:v", ENCODER,
			"-b:v", f"{video_kbps}k", 
			"-minrate", f"{video_kbps}k", 
			"-maxrate", f"{video_kbps}k", 
			"-bufsize", f"{video_kbps * 2}k",
			"-preset", "fast",
			"-c:a", "aac", "-b:a", AUDIO_BITRATE, 
			"-pix_fmt", "yuv420p", "-map_metadata", "-1"
		]

		if tail_photo and tail_sec > 0:
			tail_path = str(tmp_dir / "tail.mp4")
			await _run(["ffmpeg", "-y", "-loop", "1", "-i", tail_photo, "-t", str(tail_sec), "-vf", vf_9_16, "-c:v", ENCODER, "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an", tail_path])
			
			main_path = str(tmp_dir / "main.mp4")
			if has_audio:
				await _run(["ffmpeg", "-y", "-i", video_path, "-t", str(source_dur), "-vf", vf_9_16, "-c:v", ENCODER, "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", main_path])
			else:
				await _run(["ffmpeg", "-y", "-i", video_path, "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100", "-t", str(source_dur), "-vf", vf_9_16, "-c:v", ENCODER, "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-map", "0:v", "-map", "1:a", "-shortest", main_path])
			
			concat_cmd = [
				"ffmpeg", "-y", 
				"-i", main_path, 
				"-i", tail_path, 
				"-filter_complex",
				f"anullsrc=channel_layout=stereo:sample_rate=44100:d={tail_sec}[a1];[0:v][0:a][1:v][a1]concat=n=2:v=1:a=1[v][a]",
				"-map", "[v]", "-map", "[a]"
			] + flags + [output_path]
			
			# Принудительный двойной проход (2-pass) для идеального распределения битрейта
			passlogfile = str(tmp_dir / "pass")
			await _run(concat_cmd[:-1] + ["-pass", "1", "-passlogfile", passlogfile, "-f", "mp4", "/dev/null"])
			rc, _, err = await _run(concat_cmd[:-1] + ["-pass", "2", "-passlogfile", passlogfile, output_path])
			if rc != 0: raise RuntimeError(f"Склейка упала: {err[-300:]}")
		else:
			cmd = ["ffmpeg", "-y", "-i", video_path, "-t", str(final_dur), "-vf", vf_9_16] + flags
			passlogfile = str(tmp_dir / "pass")
			# ИСПРАВЛЕНИЕ: Убрали [:-1], так как output_path тут еще не добавлен в список
			await _run(cmd + ["-pass", "1", "-passlogfile", passlogfile, "-f", "mp4", "/dev/null"])
			rc, _, err = await _run(cmd + ["-pass", "2", "-passlogfile", passlogfile, output_path])
			if rc != 0: raise RuntimeError(f"Рендер упал: {err[-300:]}")
			
		return final_dur

	finally:
		shutil.rmtree(tmp_dir, ignore_errors=True)
