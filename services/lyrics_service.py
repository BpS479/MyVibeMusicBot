import re
import aiohttp


def _clean_query(raw_title: str) -> str:
    cleaned = re.sub(r"\(.*?\)|\[.*?\]", "", raw_title)
    return re.sub(r"\s+", " ", cleaned).strip()


async def fetch_lyrics(song_query: str) -> str | None:
    cleaned = _clean_query(song_query)
    if not cleaned:
        return None

    url = "https://lrclib.net/api/search"
    params = {"q": cleaned}

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                url, params=params, timeout=aiohttp.ClientTimeout(total=15)
            ) as resp:
                if resp.status != 200:
                    return None
                results = await resp.json()
    except Exception as e:
        print("LYRICS ERROR:", repr(e))
        return None

    if not isinstance(results, list) or not results:
        return None

    for item in results:
        plain = item.get("plainLyrics")
        if plain and plain.strip():
            return plain.strip()

        synced = item.get("syncedLyrics")
        if synced and synced.strip():
            no_ts = re.sub(r"\[\d+:\d+(?:\.\d+)?\]\s*", "", synced)
            return no_ts.strip()

    return None