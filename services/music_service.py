import asyncio
import os
import uuid
import yt_dlp
import shutil  # Cookie ကို backup လုပ်ဖို့ လိုအပ်ပါတယ်

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)


def _find_cookie_file() -> str | None:
    # ၁။ Railway Variable ကနေ Cookie ကို အရင်ဖတ်မယ်
    env_cookie = os.environ.get("YOUTUBE_COOKIES")
    if env_cookie:
        with open("cookies.txt", "w", encoding="utf-8") as f:
            f.write(env_cookie)
        return "cookies.txt"

    # ၂။ Variable မရှိရင် ရှိပြီးသား ဖိုင်ကို ရှာမယ်
    candidates = [
        "cookies.txt",
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "cookies.txt"),
    ]
    for path in candidates:
        if path and os.path.exists(path) and os.path.getsize(path) > 0:
            return path
    return None


def _search_songs_sync(query: str, limit: int = 10, offset: int = 0) -> list[dict]:
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "noplaylist": True,
    }
    cookie_path = _find_cookie_file()
    if cookie_path:
        ydl_opts["cookiefile"] = cookie_path

    fetch_count = offset + limit
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch{fetch_count}:{query}", download=False)
            if not info or not info.get("entries"):
                return []

            raw_entries = [e for e in info["entries"] if e]
            sliced = raw_entries[offset : offset + limit]
            results: list[dict] = []

            for item in sliced:
                vid = item.get("id")
                url = item.get("webpage_url") or item.get("url")
                if not url and vid:
                    url = f"https://www.youtube.com/watch?v={vid}"
                if not url:
                    continue

                title = str(item.get("title") or "Unknown Title").strip()
                uploader = str(
                    item.get("uploader") or item.get("channel") or "Unknown Artist"
                ).strip()

                duration = item.get("duration")
                dur_str = ""
                if isinstance(duration, (int, float)) and duration > 0:
                    mins, secs = divmod(int(duration), 60)
                    dur_str = f"{mins}:{secs:02d}"

                results.append(
                    {
                        "id": vid or url,
                        "url": url,
                        "title": title,
                        "performer": uploader,
                        "duration": dur_str,
                    }
                )
            return results
    except Exception as e:
        print("SEARCH ERROR:", repr(e))
        return []


def _download_by_url_sync(url: str, fallback_title: str, fallback_performer: str) -> dict | None:
    file_id = str(uuid.uuid4())
    out_template = os.path.join(DOWNLOAD_DIR, f"{file_id}.%(ext)s")
    expected_mp3 = os.path.join(DOWNLOAD_DIR, f"{file_id}.mp3")

    cookie_path = _find_cookie_file()
    
    # 💡 Cookie ကို ယာယီ backup လုပ်ထားမယ်
    temp_cookie_path = "temp_cookies.txt"
    if cookie_path and os.path.exists(cookie_path):
        shutil.copy(cookie_path, temp_cookie_path)

    ydl_opts = {
        "format": "bestaudio/best", # ရိုးရှင်းအောင် ပြင်ထားပါတယ်
        "js_runtimes": {"deno": {"path": "/root/.deno/bin/deno"}},
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "outtmpl": out_template,
        "extractor_args": {
            "youtube": {
                "player_client": ["android", "web_safari", "tv_embedded"],
            }
        },
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "96",
            }
        ],
    }

    if cookie_path:
        # ယာယီဖိုင်ကို yt-dlp ကို ပေးလိုက်မယ်
        ydl_opts["cookiefile"] = temp_cookie_path

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                return None

            # 💡 ဒေါင်းလုပ်ပြီးတာနဲ့ Cookie အသစ်တွေကို မူရင်းဖိုင်ထဲ ပြန်ရေးမယ်
            if cookie_path and os.path.exists(temp_cookie_path):
                if os.path.getsize(temp_cookie_path) > 0:
                    shutil.copy(temp_cookie_path, cookie_path)
                os.remove(temp_cookie_path) # ယာယီဖိုင်ကို ရှင်းမယ်

            mp3_path = expected_mp3
            if not os.path.exists(mp3_path):
                for fname in os.listdir(DOWNLOAD_DIR):
                    if fname.startswith(file_id) and fname.lower().endswith(".mp3"):
                        mp3_path = os.path.join(DOWNLOAD_DIR, fname)
                        break

            if not os.path.exists(mp3_path):
                return None

            return {
                "file_path": mp3_path,
                "title": str(info.get("title") or fallback_title).strip(),
                "performer": str(
                    info.get("artist") or info.get("uploader") or fallback_performer
                ).strip(),
            }
    except Exception as e:
        print("MUSIC DOWNLOAD ERROR:", repr(e))
        
        # Error တက်ရင်လည်း ယာယီဖိုင်ကို ရှင်းမယ်
        if os.path.exists(temp_cookie_path):
            try:
                os.remove(temp_cookie_path)
            except OSError:
                pass

        for fname in os.listdir(DOWNLOAD_DIR):
            if fname.startswith(file_id):
                try:
                    os.remove(os.path.join(DOWNLOAD_DIR, fname))
                except OSError:
                    pass
        return None


async def search_songs(query: str, limit: int = 10, offset: int = 0) -> list[dict]:
    return await asyncio.to_thread(_search_songs_sync, query, limit, offset)


async def download_song_by_url(
    url: str, fallback_title: str, fallback_performer: str
) -> dict | None:
    return await asyncio.to_thread(
        _download_by_url_sync, url, fallback_title, fallback_performer
    )