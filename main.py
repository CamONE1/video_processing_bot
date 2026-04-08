"""
main.py — Telegram-бот для обработки видео (iGaming Media Buyer Tool).

Поддерживает:
  • Прямые загрузки и пересланные сообщения (video / photo / album).
  • 1 фото + N видео → фото становится статичной концовкой для каждого видео.
  • Инлайн-меню: выбор длительности (60 / 120 / 140 с) и размера (10 / 20 / 30 MB).
  • 2-pass encoding для пресета 10 MB.
  • Полная очистка временных файлов после отправки.
"""

import os
import asyncio
import logging
import uuid
from pathlib import Path
from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, FSInputFile, BotCommand

from config import BOT_TOKEN, DEFAULT_DURATION, DEFAULT_TARGET_MB, DURATION_OPTIONS, SIZE_OPTIONS, TEMP_DIR
from processor import cleanup_files, process_video

logging.basicConfig(level=logging.INFO)
router = Router()


class VideoFlow(StatesGroup):
  uploading_videos = State()
  asking_tail = State()
  confirm_no_tail = State() # Новое состояние для предупреждения
  uploading_photo = State()
  choosing_settings = State()

# --- КЛАВИАТУРЫ ---
# В функции kb_settings измени текст кнопки:
def kb_settings(duration: int, size_mb: int) -> InlineKeyboardMarkup:
  d_row = [InlineKeyboardButton(text=f"{'✅ ' if d == duration else ''}{d}сек", callback_data=f"dur:{d}") for d in DURATION_OPTIONS]
  s_row = [InlineKeyboardButton(text=f"{'✅ ' if s == size_mb else ''}{s}MB", callback_data=f"size:{s}") for s in SIZE_OPTIONS]
  return InlineKeyboardMarkup(inline_keyboard=[
    d_row, s_row, 
    [InlineKeyboardButton(text="🚀 Начать рендер", callback_data="next_step")]
  ])

def kb_confirm_no_tail() -> InlineKeyboardMarkup:
  return InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="✅ Окей, сжать в 2 раза", callback_data="no_tail_ok")],
    [InlineKeyboardButton(text="🔙 Назад", callback_data="tail_ask_again")]
  ])

def kb_finish_videos() -> InlineKeyboardMarkup:
  return InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="➡️ Следующий шаг", callback_data="videos_done")]
  ])

def kb_ask_tail() -> InlineKeyboardMarkup:
  return InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="✅ Да, добавить фото-хвост", callback_data="tail_yes")],
    [InlineKeyboardButton(text="❌ Нет, рендерить так", callback_data="tail_no")]
  ])

def kb_post_render() -> InlineKeyboardMarkup:
  return InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="🔄 Повторить (те же настройки)", callback_data="repeat")],
    [InlineKeyboardButton(text="🆕 Новый проект", callback_data="new_project")]
  ])

async def _download(bot: Bot, file_id: str, suffix: str) -> str:
  base = Path(TEMP_DIR)
  base.mkdir(parents=True, exist_ok=True)
  dst = base / f"{uuid.uuid4().hex}{suffix}"
  file = await bot.get_file(file_id)
  await bot.download_file(file.file_path, destination=str(dst))
  return str(dst)

# --- УДАЛЕНИЕ МУСОРНОГО ТЕКСТА, ГОЛОСОВЫХ И КРУЖОЧКОВ ---
@router.message((F.text & ~F.text.startswith('/')) | F.voice | F.video_note)
async def delete_trash_messages(message: Message):
  try: 
    await message.delete()
    if message.voice or message.video_note:
      warning = await message.answer("❌ Бот принимает только видео-файлы и фото. Голосовые сообщения и кружочки отключены.")
      await asyncio.sleep(5)
      await warning.delete()
  except: pass

# --- МЕНЮ И КОМАНДЫ ---
@router.message(Command("start", "new"))
async def cmd_new(message: Message, state: FSMContext):
  await state.clear()
  await state.set_state(VideoFlow.uploading_videos)
  await message.answer("👋 <b>Привет! Я бот iGaming Video Processor, помогу тебе оптимизировать креотивы</b>\n\n🎬 <b>Шаг 1: Загрузка видео</b>\nПришли мне одно или несколько видео (max 10шт). ⚠️ Один файл должен весить не более 20 MB.\nКогда закончишь, дождись от меня ответа.", parse_mode=ParseMode.HTML)

@router.message(Command("reset"))
async def cmd_reset(message: Message, state: FSMContext):
  await state.clear()
  await message.answer("🔄 Настройки сброшены. Нажми /new")

@router.message(Command("clear"))
async def cmd_clear(message: Message):
  await message.answer("🧹 Очистка истории:\nНажми <b>Три точки</b> (справа сверху) ➡️ <b>Очистить историю</b>.", parse_mode=ParseMode.HTML)


# --- ШАГ 1: ИЗОЛИРОВАННАЯ ЗАГРУЗКА ВИДЕО ---
@router.message(F.video | F.document, VideoFlow.uploading_videos)
async def handle_video(message: Message, state: FSMContext, bot: Bot):
  if not message.video and not (message.document and "video" in message.document.mime_type): return
  
  file_obj = message.video or message.document
  
  # Проверка лимита веса (20 MB = 20 * 1024 * 1024 байт)
  if getattr(file_obj, "file_size", 0) > 20 * 1024 * 1024:
    return await message.answer("❌ <b>Ошибка:</b> Файл весит больше 20 MB. Telegram не дает ботам скачивать такие тяжелые файлы. Сожми его немного и пришли снова.", parse_mode=ParseMode.HTML)

  data = await state.get_data()
  videos = data.get("videos", [])
  
  # Запоминаем оригинальное имя файла
  orig_name = getattr(file_obj, "file_name", f"video_{len(videos)+1}.mp4")
  
  path = await _download(bot, file_obj.file_id, ".mp4")
  videos.append({"path": path, "name": orig_name}) # Теперь храним словарь
  await state.update_data(videos=videos)

  if message.media_group_id:
    await asyncio.sleep(2.0)
    data = await state.get_data()
    if data.get("_last_group") == message.media_group_id: return
    await state.update_data(_last_group=message.media_group_id)

  data = await state.get_data()
  count = len(data.get("videos", []))
    
  await message.answer(
    f"✅ Видео добавлено. Всего в очереди: <b>{count} шт.</b>\nПрисылай еще или переходи на следующий шаг.",
    reply_markup=kb_finish_videos(), parse_mode=ParseMode.HTML
  )

@router.callback_query(F.data == "videos_done", VideoFlow.uploading_videos)
async def cb_videos_done(call: CallbackQuery, state: FSMContext):
  data = await state.get_data()
  if not data.get("videos"):
    return await call.answer("❌ Сначала загрузи хотя бы одно видео!", show_alert=True)
  
  # ЛОГИКА ПОВТОРА
  if data.get("is_repeat"):
    if data.get("had_tail"):
      await state.set_state(VideoFlow.uploading_photo)
      return await call.message.edit_text("🖼 <b>Повтор:</b> Пришли 1 фото для хвоста.", parse_mode=ParseMode.HTML)
    else:
      await call.message.edit_text("🚀 <b>Повтор:</b> Запускаю рендер (сжатие в 2 раза)...", parse_mode=ParseMode.HTML)
      return await run_render(call.message, state, call.bot, call.from_user.id)

  # ОБЫЧНАЯ ЛОГИКА
  await state.set_state(VideoFlow.asking_tail)
  await call.message.edit_text(f"✅ <b>Шаг 1 завершен.</b> Видео: {len(data['videos'])} шт.\n\n🖼 <b>Шаг 2: Фото-хвост</b>\nБудем добавлять статичное фото в конец креативов?", reply_markup=kb_ask_tail(), parse_mode=ParseMode.HTML)


# --- ШАГ 2: ФОТО-ХВОСТ ---
@router.callback_query(F.data == "tail_yes", VideoFlow.asking_tail)
async def cb_yes_tail(call: CallbackQuery, state: FSMContext):
  await state.update_data(had_tail=True)
  await state.set_state(VideoFlow.uploading_photo)
  await call.message.edit_text("✅ <b>Фото-хвост: Да</b>\n\n🖼 Пришли 1 фото для хвоста.", parse_mode=ParseMode.HTML)

@router.callback_query(F.data == "tail_no", VideoFlow.asking_tail)
async def cb_no_tail(call: CallbackQuery, state: FSMContext):
  await state.set_state(VideoFlow.confirm_no_tail)
  await call.message.edit_text(
    "⚠️ <b>Обрати внимание:</b>\n"
    "Без фото-хвоста искусственно удлинить видео невозможно. "
    "Оно останется оригинальной длины и будет <b>просто сжато в 2 раза.</b>\n\nПродолжаем?", 
    reply_markup=kb_confirm_no_tail(), parse_mode=ParseMode.HTML
  )

@router.callback_query(F.data == "tail_ask_again", VideoFlow.confirm_no_tail)
async def cb_tail_ask_again(call: CallbackQuery, state: FSMContext):
    await state.set_state(VideoFlow.asking_tail)
    await call.message.edit_text("🖼 <b>Шаг 2: Фото-хвост</b>\nБудем добавлять статичное фото в конец креативов?", reply_markup=kb_ask_tail(), parse_mode=ParseMode.HTML)

@router.callback_query(F.data == "no_tail_ok", VideoFlow.confirm_no_tail)
async def cb_no_tail_ok(call: CallbackQuery, state: FSMContext):
    await state.update_data(had_tail=False, photo=None)
    await call.message.edit_text("✅ <b>Шаг 2 завершен.</b> Фото-хвост: Нет\n\n🚀 Запускаю рендер (сжатие в 2 раза)...", parse_mode=ParseMode.HTML)
    await run_render(call.message, state, call.bot, call.from_user.id)

@router.message(F.photo | F.document, VideoFlow.uploading_photo)
async def handle_photo(message: Message, state: FSMContext, bot: Bot):
  if not message.photo and not (message.document and "image" in message.document.mime_type): return
  file_id = message.photo[-1].file_id if message.photo else message.document.file_id
  photo_path = await _download(bot, file_id, ".jpg")
  await state.update_data(photo=photo_path)
  
  data = await state.get_data()
  if data.get("is_repeat"):
    await message.answer("✅ Фото получено. Применяю прошлые настройки и запускаю рендер...")
    await run_render(message, state, bot, message.from_user.id)
  else:
    await state.set_state(VideoFlow.choosing_settings)
    await message.answer("✅ <b>Шаг 2 завершен.</b> Фото получено.\n\n⚙️ <b>Шаг 3: Настройки</b>\nВыбери длину видео и сжатие файла:", reply_markup=kb_settings(data.get("duration", DEFAULT_DURATION), data.get("size_mb", DEFAULT_TARGET_MB)), parse_mode=ParseMode.HTML)


# --- ШАГ 3: НАСТРОЙКИ ---
@router.callback_query(F.data.startswith(("dur:", "size:")), VideoFlow.choosing_settings)
async def cb_preset(call: CallbackQuery, state: FSMContext):
  key, val = call.data.split(":")
  if key == "dur": await state.update_data(duration=int(val))
  else: await state.update_data(size_mb=int(val))
  data = await state.get_data()
  await call.message.edit_reply_markup(reply_markup=kb_settings(data.get("duration", DEFAULT_DURATION), data.get("size_mb", DEFAULT_TARGET_MB)))

@router.callback_query(F.data == "next_step", VideoFlow.choosing_settings)
async def cb_start_render_with_settings(call: CallbackQuery, state: FSMContext):
  data = await state.get_data()
  await call.message.edit_text(f"✅ <b>Шаг 3 завершен.</b> Настройки: {data.get('duration', 140)}сек, {data.get('size_mb', 20)}MB\n\n🚀 Перехожу к обработке...", parse_mode=ParseMode.HTML)
  await run_render(call.message, state, call.bot, call.from_user.id)

# --- РЕНДЕР ---
async def run_render(message: Message, state: FSMContext, bot: Bot, user_id: int):
  data = await state.get_data()
  videos = data.get("videos", []) 
  photo, duration, size_mb = data.get("photo"), data.get("duration", 60), data.get("size_mb", 20)

  total = len(videos)
  output_paths = []
  total_real_size = 0 

  # === НАЧАЛО ЦИКЛА ===
  for idx, v_item in enumerate(videos, 1):
    v_path = v_item["path"]
    orig_name = v_item["name"]
    
    status_msg = await bot.send_message(user_id, f"⏳ <b>{idx}/{total}</b>: Подготовка к кодированию...", parse_mode=ParseMode.HTML)
    out_path = v_path.replace(".mp4", f"_out_{idx}.mp4")
    output_paths.append(out_path)

    try:
      await status_msg.edit_text(f"⚙️ <b>{idx}/{total}</b>: Обработка (это самая долгая часть)...", parse_mode=ParseMode.HTML)
      
      if photo:
        current_target_mb = size_mb
        current_duration = duration
      else:
        orig_size_mb = os.path.getsize(v_path) / (1024 * 1024)
        current_target_mb = max(1, int(orig_size_mb / 2)) 
        current_duration = 60 
          
      actual_dur = await process_video(v_path, out_path, current_duration, current_target_mb, photo)
      
      await status_msg.edit_text(f"📤 <b>{idx}/{total}</b>: Отправка готовых файлов...", parse_mode=ParseMode.HTML)
      
      real_size_mb = round(os.path.getsize(out_path) / (1024 * 1024), 1)
      total_real_size += real_size_mb
      
      caption = f"🎬 Готово: {idx}/{total}\n⏱ {int(actual_dur)}сек | 📦 Факт. вес: {real_size_mb} МБ"
      
      await bot.send_video(user_id, FSInputFile(out_path, filename=f"PRO_{orig_name}"), caption=caption)
      await status_msg.delete()
    except Exception as exc:
      logging.error(exc)
      await status_msg.edit_text(f"❌ Ошибка на видео {idx}: {str(exc)[:300]}")
  # === КОНЕЦ ЦИКЛА ===

  # === ФИНАЛИЗАЦИЯ (ВЫПОЛНЯЕТСЯ СТРОГО 1 РАЗ В КОНЦЕ) ===
  cleanup_files(*[v["path"] for v in videos], *output_paths)
  if photo:
    cleanup_files(photo)
  
  avg_size = round(total_real_size / total, 1) if total > 0 else 0
  final_text = f"✅ <b>Все файлы готовы!</b>\n"
  if total > 1:
    final_text += f"📊 Средний факт. вес: <b>~{avg_size} МБ</b>\n\n"
  final_text += "Что делаем дальше?"
  
  await bot.send_message(user_id, final_text, reply_markup=kb_post_render(), parse_mode=ParseMode.HTML)


# async def run_render(message: Message, state: FSMContext, bot: Bot, user_id: int):
#   data = await state.get_data()
#   videos = data.get("videos", []) # Теперь это список словарей
#   photo, duration, size_mb = data.get("photo"), data.get("duration", DEFAULT_DURATION), data.get("size_mb", DEFAULT_TARGET_MB)

#   total = len(videos)
#   output_paths = []
#   total_real_size = 0 # Для подсчета среднего веса пачки

#   for idx, v_item in enumerate(videos, 1):
#     v_path = v_item["path"]
#     orig_name = v_item["name"]
    
#     # Показываем статус инициализации
#     status_msg = await bot.send_message(user_id, f"⏳ <b>{idx}/{total}</b>: Подготовка к кодированию...", parse_mode=ParseMode.HTML)
    
#     out_path = v_path.replace(".mp4", "_out.mp4")
#     output_paths.append(out_path)
    
#     try:
#       await status_msg.edit_text(f"⏳ <b>{idx}/{total}</b>: Обработка (это самая долгая часть)...", parse_mode=ParseMode.HTML)
      
#       # ДИНАМИЧЕСКИЙ РАСЧЕТ ВЕСА И ДЛИНЫ
#       if photo:
#         current_target_mb = size_mb
#         current_duration = duration
#       else:
#         orig_size_mb = os.path.getsize(v_path) / (1024 * 1024)
#         current_target_mb = max(1, int(orig_size_mb / 2)) # Сжатие ровно в 2 раза
#         current_duration = 60 # Если фото нет, processor берет длину оригинала, это число игнорируется
          
#       actual_dur = await process_video(v_path, out_path, current_duration, current_target_mb, photo)
      
#       await status_msg.edit_text(f"📤 <b>{idx}/{total}</b>: Отправка готовых файлов...", parse_mode=ParseMode.HTML)
      
#       real_size_mb = round(os.path.getsize(out_path) / (1024 * 1024), 1)
#       total_real_size += real_size_mb
      
#       caption = f"🎬 Готово: {idx}/{total}\n⏱ {int(actual_dur)}сек | 📦 Факт. вес: {real_size_mb} MB"
      
#       await bot.send_video(user_id, FSInputFile(out_path, filename=f"PRO_{orig_name}"), caption=caption)
#       await status_msg.delete()
#     except Exception as exc:
#       logging.error(exc)
#       await status_msg.edit_text(f"❌ Ошибка на видео {idx}: {str(exc)[:300]}")

#     cleanup_files(*[v["path"] for v in videos], *output_paths)
    
#     # ПУНКТ 3: Среднее значение для пачки
#     avg_size = round(total_real_size / total, 1) if total > 0 else 0
#     final_text = f"✅ <b>Все файлы готовы!</b>\n"
#     if total > 1:
#       final_text += f"📊 Средний факт. вес: <b>~{avg_size} MB</b>\n\n"
#     final_text += "Что делаем дальше?"
    
#     await bot.send_message(user_id, final_text, reply_markup=kb_post_render(), parse_mode=ParseMode.HTML)

# --- ПОСТ-ДЕЙСТВИЯ ---
@router.callback_query(F.data == "repeat")
async def cb_repeat(call: CallbackQuery, state: FSMContext):
  await call.message.edit_reply_markup(reply_markup=None) # Удаляем кнопки
  await state.update_data(videos=[], is_repeat=True) # Сохраняем флаг повтора
  await state.set_state(VideoFlow.uploading_videos)
  await call.message.answer("🎬 <b>Повтор настроек:</b> Шаг 1: Присылай видео или несколько. Дождись ответа от бота.", reply_markup=kb_finish_videos(), parse_mode=ParseMode.HTML)

@router.callback_query(F.data == "new_project")
async def cb_new_proj(call: CallbackQuery, state: FSMContext):
  await call.message.edit_reply_markup(reply_markup=None) # Удаляем кнопки
  await cmd_new(call.message, state)

async def setup_bot_commands(bot: Bot):
  commands = [
    BotCommand(command="new", description="Создать новый проект"),
    BotCommand(command="reset", description="Сбросить все настройки"),
    BotCommand(command="clear", description="Удалить переписку")
  ]
  await bot.set_my_commands(commands)

async def main():
  bot = Bot(token=BOT_TOKEN)
  await setup_bot_commands(bot)
  dp = Dispatcher(storage=MemoryStorage())
  dp.include_router(router)
  await dp.start_polling(bot, skip_updates=True)

if __name__ == "__main__":
  asyncio.run(main())