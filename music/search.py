import re
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

import discord
import wavelink

from utils.logger import logger

from .settings import FALLBACK_ENGINES

_YT_ID = re.compile(r"(?:youtube\.com/(?:[^/]+/.+/|(?:v|e(?:mbed)?)/|.*[?&]v=)|youtu\.be/)([^\"&?/\s]{11})")
_URL = re.compile(r"^https?://")
_MARKDOWN_LINK = re.compile(r"\[.*?\]\((https?://.*?)\)")
_URL_HINTS = (
    "youtube.com", "youtu.be", "music.youtube.com", "music.apple.com", "spotify.com",
    "deezer.com", "jiosaavn.com", "gaana.com", "soundcloud.com",
)
_YOUTUBE_HINTS = ("youtube.com", "youtu.be", "music.youtube.com")

Fetcher = Callable[[str], Awaitable[object]]

@dataclass
class SearchResult:
    tracks: list = field(default_factory=list)
    playlist_name: Optional[str] = None

    @property
    def is_playlist(self) -> bool:
        return self.playlist_name is not None

def clean_query(query: str) -> str:
    query = (query or "").strip().replace("<", "").replace(">", "")
    match = _MARKDOWN_LINK.search(query)
    return match.group(1) if match else query

def is_url(query: str) -> bool:
    return bool(_URL.match(query)) or any(hint in query for hint in _URL_HINTS)

def search_plan(query: str, engine: Optional[str], default_engine: str, fallback: bool = False) -> list:
    clean = clean_query(query)
    match = _YT_ID.search(clean)
    video_id = match.group(1) if match else None
    if video_id:
        clean = f"https://www.youtube.com/watch?v={video_id}"
    url = bool(_URL.match(clean))
    plan = []
    if any(hint in clean for hint in _YOUTUBE_HINTS):
        plan += [clean, f"ytsearch:{video_id or clean}", f"ytmsearch:{video_id or clean}"]
    if url:
        plan.append(clean)
    else:
        engines = [engine or default_engine]
        if fallback or not engine:
            engines += [default_engine, *FALLBACK_ENGINES]
        plan += [f"{name}:{clean}" for name in engines if name]
    return list(dict.fromkeys(plan))

def tag_requester(track: wavelink.Playable, user: discord.abc.User) -> wavelink.Playable:
    # wavelink's search cache hands out the same objects again for a repeated query,
    # so tag a copy: otherwise one user's search renames another user's queued track.
    track = wavelink.Playable(track.raw_data, playlist=track.playlist)
    track.extras = {"requester_id": str(user.id), "requester_name": user.name}
    return track

def requester_id(track) -> Optional[int]:
    value = getattr(getattr(track, "extras", None), "requester_id", None)
    return int(value) if value else None

def requester_name(track) -> str:
    return getattr(getattr(track, "extras", None), "requester_name", None) or "Unknown"

async def default_fetcher(query: str):
    return await wavelink.Pool.fetch_tracks(query)

async def resolve(
    query: str,
    *,
    requester: discord.abc.User,
    engine: Optional[str],
    default_engine: str,
    fetcher: Fetcher = default_fetcher,
    fallback: bool = False,
) -> SearchResult:
    problem: Optional[Exception] = None
    for candidate in search_plan(query, engine, default_engine, fallback):
        try:
            loaded = await fetcher(candidate)
        except Exception as error:
            problem = error
            continue
        if isinstance(loaded, wavelink.Playlist):
            tracks = list(loaded.tracks)
            if tracks:
                return SearchResult([tag_requester(t, requester) for t in tracks], loaded.name or "Unknown Playlist")
        elif loaded:
            return SearchResult([tag_requester(t, requester) for t in loaded])
    if problem is not None:
        logger.warn("MUSIC", f"Search failed ({type(problem).__name__}): {problem}")
    return SearchResult()
