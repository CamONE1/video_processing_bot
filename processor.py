"""
processor.py — FFmpeg wrapper for video processing.

Logic:
  • Computes the target video bitrate from the formula: (TargetSize - AudioBudget) / Duration.
  • Encodes by quality (CRF) with a hard bitrate ceiling so the output never exceeds MAX_SIZE_MB.
  • Single-pass only: bits go where the picture needs them, static tail costs almost nothing.
  • Concatenates the main video with a static photo ending (if provided).
  • Strips all metadata (-map_metadata -1).
  • Forces 30 fps output.
"""

import asyncio
import logging
import os
import shutil
import uuid
from pathlib import Path

from config import AUDIO_BITRATE, DEFAULT_FPS, TEMP_DIR, VIDEO_CRF

logger = logging.getLogger(__name__)

ENCODER: str = "libx264"

async def _run(cmd: list[str]) -> tuple[int, str, str]:
	proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
	stdout, stderr = await proc.communicate()
	return proc.returncode, stdout.decode(errors="replace"), stderr.decode(errors="replace")

def _short_err(stderr: str) -> str:
	"""Последние содержательные строки stderr без баннера версий ffmpeg."""
	lines = [l for l in stderr.strip().splitlines() if l.strip() and not l.startswith(("  lib", "ffmpeg version", "  built", "  config"))]
	return " | ".join(lines[-3:])[-300:]

async def _run_or_raise(cmd: list[str], step: str) -> None:
	rc, _, stderr = await _run(cmd)
	if rc != 0:
		logger.error("ffmpeg step '%s' failed (rc=%s): %s", step, rc, stderr[-1000:])
		raise RuntimeError(f"{step}: {_short_err(stderr)}")

async def _get_video_duration(video_path: str) -> float:
	cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", video_path]
	rc, stdout, stderr = await _run(cmd)
	try:
		dur = float(stdout.strip())
		if dur <= 0: raise ValueError
		return dur
	except (ValueError, TypeError):
		logger.error("ffprobe failed for %s: %s", video_path, stderr[-500:])
		raise ValueError("Не удалось прочитать видео — файл повреждён или это не видеоформат.")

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

async def process_video(video_path: str, output_path: str, target_duration: int | None, target_mb: int, tail_photo: str | None = None) -> float:
	"""target_duration=None — сохранить оригинальную длительность видео (режим без хвоста)."""
	base = Path(TEMP_DIR)
	base.mkdir(parents=True, exist_ok=True)
	tmp_dir = base / uuid.uuid4().hex
	tmp_dir.mkdir()
	
	try:
		source_dur = await _get_video_duration(video_path)
		has_audio = await _has_audio(video_path)
		
		if tail_photo and target_duration is not None and target_duration > source_dur:
			tail_sec = target_duration - source_dur
			final_dur = target_duration
		elif target_duration is None:
			tail_sec = 0
			final_dur = source_dur
		else:
			tail_sec = 0
			final_dur = min(source_dur, target_duration)
			
		video_kbps = calculate_video_bitrate(target_mb, final_dur)
		
		vf_9_16 = "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
		
		flags = [
			"-r", str(DEFAULT_FPS), "-c:v", ENCODER,
			"-crf", str(VIDEO_CRF),
			"-maxrate", f"{video_kbps}k",
			"-bufsize", f"{video_kbps * 2}k",
			"-preset", "veryfast",
			"-c:a", "aac", "-b:a", AUDIO_BITRATE, 
			"-pix_fmt", "yuv420p", "-map_metadata", "-1"
		]

		if tail_photo and tail_sec > 0:
			# Всё одной командой: видео + фото-хвост + тишина склеиваются в filter_complex,
			# кодирование происходит один раз (раньше было три: main.mp4, tail.mp4, склейка)
			vf_norm = vf_9_16 + f",fps={DEFAULT_FPS}"
			if has_audio:
				a_main = "[0:a]aformat=sample_rates=44100:channel_layouts=stereo[a0]"
			else:
				a_main = f"anullsrc=channel_layout=stereo:sample_rate=44100:d={source_dur}[a0]"
			fc = (
				f"[0:v]{vf_norm}[v0];"
				f"[1:v]{vf_norm}[v1];"
				f"{a_main};"
				f"anullsrc=channel_layout=stereo:sample_rate=44100:d={tail_sec}[a1];"
				f"[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]"
			)
			concat_cmd = [
				"ffmpeg", "-y",
				"-i", video_path,
				"-loop", "1", "-t", str(tail_sec), "-i", tail_photo,
				"-filter_complex", fc,
				"-map", "[v]", "-map", "[a]"
			] + flags + [output_path]
			
			await _run_or_raise(concat_cmd, "Склейка с хвостом")
		else:
			trim = ["-t", str(final_dur)] if final_dur < source_dur else []
			cmd = ["ffmpeg", "-y", "-i", video_path] + trim + ["-vf", vf_9_16] + flags
			await _run_or_raise(cmd + [output_path], "Рендер")
			
		return final_dur

	finally:
		shutil.rmtree(tmp_dir, ignore_errors=True)