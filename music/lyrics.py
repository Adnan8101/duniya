import re
from dataclasses import dataclass
from typing import Callable, Optional

import aiohttp

_SYNCED_LINE = re.compile(r"\[(\d{2}):(\d{2})\.(\d{2,3})\](.*)")

@dataclass
class LyricsResult:
    lyrics: str
    source: str
    synced: Optional[str] = None

@dataclass(frozen=True)
class SyncedLine:
    time: int
    text: str

def parse_synced(synced: Optional[str]) -> list:
    if not synced:
        return []
    lines = []
    for raw in synced.split("\n"):
        match = _SYNCED_LINE.match(raw)
        if not match:
            continue
        text = match.group(4).strip()
        if text:
            millis = int(match.group(1)) * 60000 + int(match.group(2)) * 1000 + int(match.group(3).ljust(3, "0"))
            lines.append(SyncedLine(millis, text))
    return sorted(lines, key=lambda line: line.time)

def paginate(lyrics: str, per_page: int = 15) -> list:
    lines = [line for line in lyrics.split("\n") if line.strip()]
    chunks = ["\n".join(lines[i:i + per_page]) for i in range(0, len(lines), per_page)]
    return chunks or [lyrics]

def current_index(lines: list, position: int) -> int:
    for index in range(len(lines) - 1, -1, -1):
        if position >= lines[index].time:
            return index
    return 0

class LyricsClient:
    def __init__(self, session_factory: Callable[[], aiohttp.ClientSession]) -> None:
        self._session = session_factory
        self._sources = (self._lrclib, self._some_random_api)

    async def _json(self, url: str, params: dict):
        async with self._session().get(url, params=params, timeout=aiohttp.ClientTimeout(total=5)) as response:
            if response.status != 200:
                return None
            return await response.json(content_type=None)

    async def _lrclib(self, title: str, artist: str) -> Optional[LyricsResult]:
        data = await self._json("https://lrclib.net/api/search", {"track_name": title, "artist_name": artist})
        if isinstance(data, list) and data:
            first = data[0]
            lyrics = first.get("plainLyrics") or first.get("syncedLyrics")
            if lyrics:
                return LyricsResult(lyrics, "LRClib", first.get("syncedLyrics"))
        return None

    async def _some_random_api(self, title: str, artist: str) -> Optional[LyricsResult]:
        data = await self._json("https://some-random-api.com/lyrics", {"title": f"{artist} {title}".strip()})
        if isinstance(data, dict) and data.get("lyrics"):
            return LyricsResult(data["lyrics"], "Some Random API")
        return None

    async def fetch(self, title: str, artist: str) -> Optional[LyricsResult]:
        for source in self._sources:
            try:
                result = await source(title, artist)
            except Exception:
                continue
            if result and result.lyrics:
                return result
        return None
