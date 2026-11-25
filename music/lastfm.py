from typing import Any, Callable, Optional

import aiohttp

BASE_URL = "http://ws.audioscrobbler.com/2.0/"

def _as_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    return [value] if value else []

def parse_tracks(items: Any) -> list:
    return [{"title": item["name"], "author": item["artist"]["name"]} for item in _as_list(items)]

class LastFM:
    def __init__(self, api_key: str, session_factory: Callable[[], aiohttp.ClientSession]) -> None:
        self.api_key = api_key
        self._session = session_factory

    async def _get(self, method: str, **params: Any) -> Optional[dict]:
        if not self.api_key:
            return None
        query = {"method": method, "api_key": self.api_key, "format": "json", **{k: str(v) for k, v in params.items()}}
        try:
            async with self._session().get(BASE_URL, params=query, timeout=aiohttp.ClientTimeout(total=10)) as response:
                if response.status != 200:
                    return None
                return await response.json(content_type=None)
        except Exception:
            return None

    async def similar_tracks(self, artist: str, track: str, limit: int = 5) -> list:
        data = await self._get("track.getsimilar", artist=artist, track=track, limit=limit)
        try:
            return parse_tracks(data["similartracks"]["track"])
        except (KeyError, TypeError):
            return []

    async def search_artist(self, artist: str) -> Optional[dict]:
        data = await self._get("artist.search", artist=artist, limit=1)
        try:
            matches = _as_list(data["results"]["artistmatches"]["artist"])
            return matches[0] if matches else None
        except (KeyError, TypeError):
            return None

    async def similar_artists(self, artist: str, limit: int = 5) -> list:
        if not self.api_key:
            return []
        match = await self.search_artist(artist)
        target = match["name"] if match else artist
        data = await self._get("artist.getsimilar", artist=target, limit=limit, autocorrect=1)
        try:
            return [item["name"] for item in _as_list(data["similarartists"]["artist"])]
        except (KeyError, TypeError):
            return []

    async def top_tracks(self, artist: str, limit: int = 5) -> list:
        data = await self._get("artist.gettoptracks", artist=artist, limit=limit, autocorrect=1)
        try:
            return parse_tracks(data["toptracks"]["track"])
        except (KeyError, TypeError):
            return []

    async def top_tracks_by_tag(self, tag: str, limit: int = 10) -> list:
        data = await self._get("tag.gettoptracks", tag=tag, limit=limit)
        try:
            return parse_tracks(data["tracks"]["track"])
        except (KeyError, TypeError):
            return []
