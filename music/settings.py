import os
from dataclasses import dataclass, field

SOURCES = {
    "ytmsearch": "YouTube Music",
    "ytsearch": "YouTube",
    "spsearch": "Spotify",
    "amsearch": "Apple Music",
    "dzsearch": "Deezer",
    "jssearch": "JioSaavn",
    "gnsearch": "Gaana",
    "scsearch": "SoundCloud",
}

FALLBACK_ENGINES = ("ytmsearch", "amsearch", "spsearch", "ytsearch")
AUTOPLAY_ENGINES = ("ytmsearch", "ytsearch", "spsearch", "amsearch", "dzsearch", "jssearch", "gnsearch", "scsearch")
EXCEPTION_FALLBACK_ENGINES = ("ytmsearch", "spsearch", "scsearch")

EMBED_COLOR = 0x00D4FF
DEFAULT_VOLUME = 80
JOIN_VOLUME = 100
HISTORY_LIMIT = 20
EMPTY_DISCONNECT_SECONDS = 60
ALONE_DISCONNECT_SECONDS = 60
HEALTH_INTERVAL_SECONDS = 180
IDLE_REFRESH_SECONDS = 600

@dataclass(frozen=True)
class NodeConfig:
    identifier: str
    uri: str
    password: str

@dataclass(frozen=True)
class MusicSettings:
    nodes: tuple = field(default_factory=tuple)
    default_source: str = "ytmsearch"
    node_source: str = "spsearch"
    lastfm_key: str = ""
    webhook_url: str = ""
    database_path: str = "db/music.db"

    @classmethod
    def from_env(cls) -> "MusicSettings":
        uris = [_http(uri) for uri in _split(os.getenv("LAVALINK_NODES") or os.getenv("LAVALINK_URI", ""))]
        passwords = _split(os.getenv("LAVALINK_PASSWORD", ""))
        nodes = tuple(
            NodeConfig(
                identifier=f"Node-{index + 1}",
                uri=uri,
                password=passwords[index] if index < len(passwords) else (passwords[0] if passwords else ""),
            )
            for index, uri in enumerate(uris)
        )
        source = os.getenv("MUSIC_DEFAULT_SOURCE", "ytmsearch").strip()
        node_source = os.getenv("MUSIC_NODE_SOURCE", "spsearch").strip()
        return cls(
            nodes=nodes,
            default_source=source if source in SOURCES else "ytmsearch",
            node_source=node_source if node_source in SOURCES else "spsearch",
            lastfm_key=os.getenv("LASTFM_API_KEY", "").strip(),
            webhook_url=os.getenv("MUSIC_WEBHOOK_URL", "").strip(),
            database_path=os.getenv("MUSIC_DB_PATH", "db/music.db").strip() or "db/music.db",
        )

def _split(value: str) -> list:
    return [part.strip() for part in value.split(",") if part.strip()]

def _http(uri: str) -> str:
    for old, new in (("wss://", "https://"), ("ws://", "http://")):
        if uri.startswith(old):
            return new + uri[len(old):]
    return uri if uri.startswith(("http://", "https://")) else f"http://{uri}"
