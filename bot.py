import asyncio
import os
import uuid

from aiogram import Bot, Dispatcher, F
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    ErrorEvent,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from dotenv import load_dotenv

from services.lyrics_service import fetch_lyrics
from services.music_service import download_song_by_url, search_songs

load_dotenv()

cookies_content = (os.getenv("YTDLP_COOKIES") or "").strip()
if cookies_content:
    with open("cookies.txt", "w", encoding="utf-8") as f:
        f.write(cookies_content + "\n")
    print("COOKIES WRITTEN: cookies.txt ready")

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN မတွေ့ပါ။ .env ဖိုင်ထဲမှာ ထည့်ပေးပါ။")

dp = Dispatcher()


@dp.errors()
async def handle_telegram_errors(event: ErrorEvent) -> bool:
    if isinstance(event.exception, TelegramForbiddenError):
        return True
    return False


search_sessions: dict[str, dict] = {}
track_pick_cache: dict[str, dict] = {}
song_cache: dict[str, str] = {}

MAX_TG_MSG_LEN = 4000


def _audio_action_keyboard(song_title: str) -> InlineKeyboardMarkup:
    key = uuid.uuid4().hex[:12]
    song_cache[key] = song_title
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔤 Lyrics", callback_data=f"lyrics:{key}"),
                InlineKeyboardButton(text="🔍", callback_data="search_prompt"),
            ]
        ]
    )


async def _safe_callback_answer(
    callback: CallbackQuery, text: str | None = None, show_alert: bool = False
) -> None:
    try:
        await callback.answer(text=text, show_alert=show_alert)
    except TelegramBadRequest:
        pass


def _build_tracks_keyboard(
    session_id: str, tracks: list[dict], has_more: bool = True
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []

    for idx, track in enumerate(tracks):
        pick_key = f"{session_id}_{idx}"
        track_pick_cache[pick_key] = track

        dur_prefix = f"{track['duration']} • " if track.get("duration") else ""
        label = f"{dur_prefix}{track['title']}"
        if len(label) > 58:
            label = label[:55] + "..."

        rows.append(
            [InlineKeyboardButton(text=label, callback_data=f"pick:{pick_key}")]
        )

    if has_more:
        rows.append(
            [InlineKeyboardButton(text="+ More tracks", callback_data=f"more:{session_id}")]
        )

    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _send_long_text(message: Message, header: str, text: str) -> None:
    full = f"{header}\n\n{text}"
    if len(full) <= MAX_TG_MSG_LEN:
        await message.answer(full)
        return

    chunks = [text[i : i + 3500] for i in range(0, len(text), 3500)]
    await message.answer(header)
    for part in chunks:
        await message.answer(part)


async def _remove_file_safely(file_path: str | None) -> None:
    if not file_path or not os.path.exists(file_path):
        return
    for _ in range(4):
        try:
            os.remove(file_path)
            return
        except OSError:
            await asyncio.sleep(0.4)


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer(
        "မင်္ဂလာပါ။\n\n"
        "• သီချင်းနာမည် ရိုက်ပို့ပါ (ဥပမာ: `The 1975 - Robbers`)\n"
        "• ပေါ်လာတဲ့ စာရင်းထဲက သီချင်းကို နှိပ်ပြီး Audio တောင်းနိုင်ပါတယ်\n"
        "• Audio ပို့ပြီးရင် **🔤 Lyrics** ခလုတ်ကို နှိပ်ပြီး Lyric တောင်းနိုင်ပါတယ်\n"
        "• `/lyrics <သီချင်းနာမည်>` နဲ့လည်း Lyric တိုက်ရိုက် ရှာနိုင်ပါတယ်",
        parse_mode="Markdown",
    )


@dp.message(Command("lyrics"))
async def cmd_lyrics(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("သုံးပုံ: `/lyrics <သီချင်းနာမည်>`", parse_mode="Markdown")
        return

    query = parts[1].strip()
    status_msg = await message.answer("Lyrics ရှာဖွေနေပါတယ်...")
    lyrics = await fetch_lyrics(query)
    await status_msg.delete()

    if not lyrics:
        await message.answer(f"“{query}” အတွက် Lyrics မတွေ့ပါ။")
        return

    await _send_long_text(message, f"🎵 {query} — Lyrics", lyrics)


@dp.message(F.text & ~F.text.startswith("/"))
async def handle_text_song(message: Message) -> None:
    query = (message.text or "").strip()
    if not query:
        return

    status_msg = await message.answer(f"“{query}” ကို ရှာဖွေနေပါတယ်...")
    tracks = await search_songs(query, limit=10, offset=0)

    if not tracks:
        await status_msg.edit_text(
            "သီချင်း ရှာမတွေ့ပါ။ နာမည်ကို နည်းနည်းပြောင်းပြီး ထပ်ရှာကြည့်ပါ။"
        )
        return

    session_id = uuid.uuid4().hex[:10]
    search_sessions[session_id] = {"query": query, "offset": len(tracks)}

    await status_msg.edit_text(
        f"🔍 “{query}” အတွက် တွေ့ရှိသော သီချင်းများ — ရွေးချယ်ပါ:",
        reply_markup=_build_tracks_keyboard(session_id, tracks, has_more=True),
    )


@dp.callback_query(F.data.startswith("more:"))
async def on_more_tracks(callback: CallbackQuery) -> None:
    session_id = (callback.data or "").split(":", maxsplit=1)[-1]
    sess = search_sessions.get(session_id)
    if not sess or not callback.message:
        await callback.answer(
            "Search session ပြီးဆုံးသွားပါပြီ။ ထပ်ရှာကြည့်ပါ။", show_alert=True
        )
        return

    await callback.answer("နောက်ထပ် သီချင်းများ ရှာနေပါတယ်...")
    more_tracks = await search_songs(sess["query"], limit=10, offset=sess["offset"])

    if not more_tracks:
        await callback.answer("နောက်ထပ် သီချင်း မရှိတော့ပါ။", show_alert=True)
        return

    sess["offset"] += len(more_tracks)
    await callback.message.edit_reply_markup(
        reply_markup=_build_tracks_keyboard(session_id, more_tracks, has_more=True)
    )


@dp.callback_query(F.data.startswith("pick:"))
async def on_pick_track(callback: CallbackQuery) -> None:
    pick_key = (callback.data or "").split(":", maxsplit=1)[-1]
    track = track_pick_cache.get(pick_key)
    if not track or not callback.message:
        await _safe_callback_answer(
            callback,
            "ရွေးချယ်မှု သက်တမ်းကုန်သွားပါပြီ။ သီချင်းနာမည်ကို ထပ်ရိုက်ပို့ပြီး ပြန်ရှာပါ။",
            show_alert=True,
        )
        return

    await callback.answer("သီချင်း ပို့ပေးနေပါတယ်...")
    wait_msg = await callback.message.answer(
        f"⏳ “{track['title']}” ကို ပြင်ဆင်နေပါတယ်..."
    )
    result = None

    try:
        result = await download_song_by_url(
            url=track["url"],
            fallback_title=track["title"],
            fallback_performer=track["performer"],
        )
        if not result:
            await wait_msg.edit_text(
                "ဒီသီချင်းကို ပို့လို့မရပါ။ တခြားတစ်ပုဒ် ရွေးကြည့်ပါ။"
            )
            return

        with open(result["file_path"], "rb") as f:
            audio_bytes = f.read()

        display_title = result["title"]
        bot_info = await callback.bot.get_me()
        bot_tag = f"@{bot_info.username}" if bot_info.username else "🎵 Music Bot"

        for attempt in range(3):
            try:
                fresh_audio = BufferedInputFile(
                    audio_bytes,
                    filename=os.path.basename(result["file_path"]),
                )
                await callback.message.answer_audio(
                    audio=fresh_audio,
                    title=result["title"],
                    performer=result["performer"],
                    caption=bot_tag,
                    reply_markup=_audio_action_keyboard(display_title),
                )
                break
            except Exception as e:
                print(f"UPLOAD ERROR (attempt {attempt + 1}):", repr(e))
                if attempt == 2:
                    raise
                await asyncio.sleep(3)

        await wait_msg.delete()

    except Exception as e:
        print("PICK FLOW ERROR:", repr(e))
        await wait_msg.edit_text("သီချင်း ပို့ရာမှာ အမှားတစ်ခု ဖြစ်သွားပါတယ်။")
    finally:
        file_path = result.get("file_path") if isinstance(result, dict) else None
        await _remove_file_safely(file_path)


@dp.callback_query(F.data == "search_prompt")
async def on_search_prompt(callback: CallbackQuery) -> None:
    await callback.answer()
    if callback.message:
        await callback.message.answer("🔍 ရှာချင်တဲ့ သီချင်းနာမည်ကို ရိုက်ပို့ပါ:")


@dp.callback_query(F.data.startswith("lyrics:"))
async def on_lyrics_button(callback: CallbackQuery) -> None:
    key = (callback.data or "").split(":", maxsplit=1)[-1]
    song_title = song_cache.get(key)

    if not song_title or not callback.message:
        await callback.answer(
            "သီချင်းအချက်အလက် သက်တမ်းကုန်သွားပါပြီ။ နာမည်ကို ထပ်ရှာကြည့်ပါ။",
            show_alert=True,
        )
        return

    await callback.answer("Lyrics ရှာနေပါတယ်...")
    lyrics = await fetch_lyrics(song_title)

    if not lyrics:
        await callback.message.answer(f"“{song_title}” အတွက် Lyrics မတွေ့ပါ။")
        return

    await _send_long_text(callback.message, f"🎵 {song_title} — Lyrics", lyrics)


async def main() -> None:
    session = AiohttpSession(timeout=300)
    bot = Bot(token=BOT_TOKEN, session=session)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())