import re
import sys

from utils.emojis import E as _E

# Music UI emojis. Custom ones come from the central registry (utils/emojis.py);
# entries without a matching custom emoji use their Unicode fallback directly.
GROOVE = {
    "check": _E.VERIFIED,
    "cross": _E.ERROR,
    "info": _E.INFO,
    "warn": _E.WARN,
    "dot": _E.BULLET,
    "load": _E.LOADING,
    "play": _E.PLAY,
    "resume": _E.RESUME,
    "stop": _E.STOP,
    "stopped": _E.STOPPED,
    "skip": _E.FORWARD,
    "like": _E.LIKES,
    "autoplay": _E.AUTOPLAY,
    "lyrics": _E.LYRICS,
    "youtube": _E.YOUTUBE,
    "add": _E.ADD,
}

FALLBACK = {
    "check": "✅", "cross": "❌", "info": "ℹ️", "warn": "⚠️", "dot": "▫️", "load": "⏳",
    "pause": "⏸️", "play": "▶️", "stop": "⏹️", "voldown": "🔉", "volup": "🔊", "skip": "⏭️",
    "previous": "⏮️", "like": "❤️", "shuffle": "🔀", "loop": "🔁", "dance": "🎶", "youtube": "📺",
    "spotify": "🟢", "ytmusic": "🎵", "applemusic": "🍎", "deezer": "🎧", "jiosaavn": "🎼",
    "wickarrow": "↳", "blank": "", "arrowright": "➡️", "add": "➕", "gaana": "🎤", "soundcloud": "☁️",
    "resume": "⏯️", "stopped": "⏹️", "autoplay": "♾️", "lyrics": "📝",
}

_CUSTOM = re.compile(r"<(a?):(\w+):(\d+)>")
_module = sys.modules[__name__]

check = cross = info = warn = dot = load = pause = play = stop = voldown = volup = ""
skip = previous = like = shuffle = loop = dance = youtube = spotify = ytmusic = applemusic = ""
deezer = jiosaavn = wickarrow = blank = arrowright = add = gaana = soundcloud = ""
resume = stopped = autoplay = lyrics = ""

def apply(mapping: dict) -> None:
    for name, value in mapping.items():
        setattr(_module, name, value)

def resolve(available) -> dict:
    by_id = {emoji.id: emoji for emoji in available}
    by_name = {emoji.name: emoji for emoji in available}
    resolved = dict(FALLBACK)
    for name, value in GROOVE.items():
        match = _CUSTOM.search(value)
        if match is None:  # plain Unicode / text, always usable
            resolved[name] = value
            continue
        found = by_id.get(int(match.group(3))) or by_name.get(match.group(2))
        if found is None:
            resolved[name] = FALLBACK[name]
        else:
            resolved[name] = _CUSTOM.sub(f"<{'a' if found.animated else ''}:{found.name}:{found.id}>", value)
    apply(resolved)
    return resolved

apply({**FALLBACK, **GROOVE})
