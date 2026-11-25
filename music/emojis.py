import re
import sys

GROOVE = {
    "check": "<:icon_24:1490275246471905382>",
    "cross": "<:icon_1:1490275254940209312>",
    "info": "<:icon_2:1490275264263880734>",
    "warn": "<:icon_3:1490275275030794250>",
    "dot": "<:7135graydot:1490275283368935496>",
    "load": "<a:laoding:1490275292701392996>",
    "pause": "<:icon_4:1490275301132079205>",
    "play": "<:icon_5:1490275309075959899>",
    "stop": "<:icon_6:1490275316596342824>",
    "voldown": "<:icon_8:1490275325022572545>",
    "volup": "<:icon_7:1490275333868486676>",
    "skip": "<:icon_9:1490275342714277939>",
    "previous": "<:icon_10:1490275350612283425>",
    "like": "<:icon_11:1490275358443044924>",
    "shuffle": "<:icon_12:1490275368840462376>",
    "loop": "<:icon_13:1490275377094987857> ",
    "dance": "<:1419280007758479450:1490275386238697566>",
    "youtube": "<:912969youtubelogo:1490275400860045507>",
    "spotify": "<:Spotify_Primary_Logo_RGB_Green:1490275409458237440>",
    "ytmusic": "<:8066youtubemusic:1490275418224332840>",
    "applemusic": "<:3265applemusic:1490275427040890960>",
    "deezer": "<:43884deezer:1490275434406088723>",
    "jiosaavn": "<:R_:1490275443935416372>",
    "wickarrow": "<:1462006066182357111:1490275452655374438>",
    "blank": "<:1462306951990874194:1490275469223002302>",
    "arrowright": "<:1462460806309482588:1490275478832021768>",
    "add": "<:icon_16:1490275506128420987>",
    "gaana": "<:gaana:1490275592875278488>",
    "soundcloud": "<:soundcloudroundcoloricon:1490275601171484732>",
}

FALLBACK = {
    "check": "✅", "cross": "❌", "info": "ℹ️", "warn": "⚠️", "dot": "▫️", "load": "⏳",
    "pause": "⏸️", "play": "▶️", "stop": "⏹️", "voldown": "🔉", "volup": "🔊", "skip": "⏭️",
    "previous": "⏮️", "like": "❤️", "shuffle": "🔀", "loop": "🔁", "dance": "🎶", "youtube": "📺",
    "spotify": "🟢", "ytmusic": "🎵", "applemusic": "🍎", "deezer": "🎧", "jiosaavn": "🎼",
    "wickarrow": "↳", "blank": "", "arrowright": "➡️", "add": "➕", "gaana": "🎤", "soundcloud": "☁️",
}

_CUSTOM = re.compile(r"<(a?):(\w+):(\d+)>")
_module = sys.modules[__name__]

check = cross = info = warn = dot = load = pause = play = stop = voldown = volup = ""
skip = previous = like = shuffle = loop = dance = youtube = spotify = ytmusic = applemusic = ""
deezer = jiosaavn = wickarrow = blank = arrowright = add = gaana = soundcloud = ""

def apply(mapping: dict) -> None:
    for name, value in mapping.items():
        setattr(_module, name, value)

def resolve(available) -> dict:
    by_id = {emoji.id: emoji for emoji in available}
    by_name = {emoji.name: emoji for emoji in available}
    resolved = {}
    for name, value in GROOVE.items():
        match = _CUSTOM.search(value)
        found = by_id.get(int(match.group(3))) or by_name.get(match.group(2))
        if found is None:
            resolved[name] = FALLBACK[name]
        else:
            resolved[name] = _CUSTOM.sub(f"<{'a' if found.animated else ''}:{found.name}:{found.id}>", value)
    apply(resolved)
    return resolved

apply(GROOVE)
