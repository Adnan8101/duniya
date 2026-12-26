"""
Music emoji registry.

Every emoji that belongs to the music system (player controls, sources, volume,
lyrics, ...) is defined **here and only here**. Everything that is not music
related lives in ``utils/emojis.py``. That split keeps lookups simple:

* need a music icon (play / pause / skip / spotify / volume ...) -> this file
* need any other icon (check / warn / ticket / hammer ...)      -> utils/emojis.py

Usage::

    from music import emojis as E
    E.play, E.pause, E.spotify, E.check ...

The bot can only render a custom emoji it can actually see (a guild emoji of a
server it is a member of, or one of its application emojis). ``resolve()``
rewrites every literal against the emojis the bot can see - matching by id
first, then by name, then by the constant's own name - so a stale id or a
renamed emoji fixes itself at runtime.
"""

import re
import sys

from utils.emojis import E as _E

# ---------------------------------------------------------------------------
# Music emojis - the single source of truth for the music UI.
# ---------------------------------------------------------------------------
MUSIC_EMOJIS = {
    # ---- transport controls ------------------------------------------------
    "play": "<:icons_play:1455841785615093833>",
    "pause": "\u23f8\ufe0f",  # the emoji server has no pause artwork
    "resume": "<:icons_resume:1471046391139668202>",
    "stop": "<:icon_stop:1470720141775077492>",
    "stopped": "<:icon_Stopped:1471029007419183229>",
    "skip": "<:forward_play:1455839022848151813>",
    "previous": "<:ghost_backward:1396840594550161549>",
    "shuffle": "<:icons_shuffle:1584118962902536285>",
    "loop": "<:ghost_shuffle:1471050404090482830>",
    "autoplay": "<:ghost_autoplay:1471040428118900890>",
    # ---- player extras -----------------------------------------------------
    "like": "<:ghost_likes:1403327809908375674>",
    "lyrics": "<:lyrics22:1471049619839516755>",
    "dance": "<a:1gx_naotodance:1584118712771022858>",
    "voldown": "<:ghost_voice:1396840766327750707>",
    "volup": "<:ghost_voice:1396840766327750707>",
    "volume": "<:ghost_voice:1396840766327750707>",
    "mute": "<:ghost_mute:1396840610887106610>",
    "music": "<:ghost_music:1396840701915824273>",
    "mic": "<:ghost_mic:1396840555278897293>",
    "square": "<:lyrics22:1471049619839516755>",
    # ---- sources -----------------------------------------------------------
    "youtube": "<:icons_youtube:1482252375052910702>",
    "ytmusic": "<:icons_youtube:1482252375052910702>",
    "spotify": "<:icon_spotify:1481515202745729036>",
    "applemusic": "<:music:1584117498905886784>",
    "deezer": "<:ghost_music:1396840701915824273>",
    "jiosaavn": "<:ghost_music:1396840701915824273>",
    "gaana": "<:ghost_music:1396840701915824273>",
    "soundcloud": "<:ghost_music:1396840701915824273>",
}

# Generic (non-music) icons the music UI borrows from the central registry in
# utils/emojis.py. They are not defined here - only referenced.
GENERIC = {
    "check": _E.VERIFIED,
    "cross": _E.ERROR,
    "info": _E.INFO,
    "warn": _E.WARN,
    "dot": _E.BULLET,
    "load": _E.LOADING,
    "add": _E.ADD,
    "arrowright": _E.INPUT,
    "wickarrow": "\u21b3",
    "blank": "",
}

# Every name the music code may ask for, with its unresolved literal.
DEFAULT = {**GENERIC, **MUSIC_EMOJIS}
# Backwards-compatible alias for older call sites.
FALLBACK = DEFAULT
# Names whose custom emoji was not visible at the last resolve().
MISSING: list = []

_CUSTOM = re.compile(r"<(a?):(\w+):(\d+)>")
_module = sys.modules[__name__]


def apply(mapping: dict) -> None:
    """Publish ``mapping`` as module attributes (``E.play`` and ``E.PLAY``)."""
    for name, value in mapping.items():
        setattr(_module, name, value)
        setattr(_module, name.upper(), value)


def resolve(available) -> dict:
    """Rewrite every music emoji against the emojis the bot can see.

    ``available`` is an iterable of emoji objects (guild emojis + application
    emojis). Matching is by id first, then by name, then by the registry key.
    Anything that cannot be found keeps its literal (Discord will simply show
    ``:name:`` text for it instead of a broken glyph).
    """
    by_id = {emoji.id: emoji for emoji in available}
    by_name = {emoji.name: emoji for emoji in available}
    resolved = {}
    MISSING.clear()
    for name, value in DEFAULT.items():
        match = _CUSTOM.search(value)
        if match is None:  # plain unicode / text, always usable
            resolved[name] = value
            continue
        found = (
            by_id.get(int(match.group(3)))
            or by_name.get(match.group(2))
            or by_name.get(name)
        )
        if found is None:
            MISSING.append(name)
            resolved[name] = value
        else:
            resolved[name] = (
                f"<{'a' if getattr(found, 'animated', False) else ''}:"
                f"{found.name}:{found.id}>"
            )
    apply(resolved)
    return resolved


apply(DEFAULT)
