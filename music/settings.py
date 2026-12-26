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

# NodeLink speaks the same v4 protocol as Lavalink but uses different search
# prefixes for a couple of sources. Anything not listed here is identical.
ENGINE_ALIASES = {
    "nodelink": {"gnsearch": "gaanasearch"},
}

FALLBACK_ENGINES = ("ytmsearch", "amsearch", "spsearch", "ytsearch")
AUTOPLAY_ENGINES = ("ytmsearch", "ytsearch", "spsearch", "amsearch", "dzsearch", "jssearch", "gnsearch", "scsearch")
EXCEPTION_FALLBACK_ENGINES = ("ytmsearch", "spsearch", "scsearch")

EMBED_COLOR = 0x00D4FF
DEFAULT_VOLUME = 80
JOIN_VOLUME = 100
HISTORY_LIMIT = 20
EMPTY_DISCONNECT_SECONDS = 60
JOIN_IDLE_DISCONNECT_SECONDS = 300  # joined, but nothing was ever played
ALONE_DISCONNECT_SECONDS = 60
HEALTH_INTERVAL_SECONDS = 180
IDLE_REFRESH_SECONDS = 600

# Voice channel status shown while the bot sits in a channel in 24/7 mode with
# nothing playing. Playing status is built per track: "**Song -** By Author".
IDLE_247_STATUS = "**silent. add a track**"

BACKEND_LABELS = {"lavalink": "Lavalink", "nodelink": "NodeLink"}


def translate_engine(engine: str, backend: str) -> str:
    """Map a search prefix onto the one the active backend understands."""
    return ENGINE_ALIASES.get(backend, {}).get(engine, engine)


@dataclass(frozen=True)
class NodeConfig:
    identifier: str
    uri: str
    password: str
    kind: str = "lavalink"  # "lavalink" | "nodelink"

    @property
    def label(self) -> str:
        return BACKEND_LABELS.get(self.kind, self.kind.title())


@dataclass(frozen=True)
class MusicSettings:
    nodes: tuple = field(default_factory=tuple)
    default_source: str = "ytmsearch"
    node_source: str = "spsearch"
    lastfm_key: str = ""
    webhook_url: str = ""
    database_path: str = "db/music.db"
    backend: str = "auto"  # "auto" | "lavalink" | "nodelink"

    @property
    def lavalink_nodes(self) -> tuple:
        return tuple(node for node in self.nodes if node.kind == "lavalink")

    @property
    def nodelink_nodes(self) -> tuple:
        return tuple(node for node in self.nodes if node.kind == "nodelink")

    @classmethod
    def from_env(cls) -> "MusicSettings":
        backend = (os.getenv("MUSIC_BACKEND", "auto").strip().lower() or "auto")
        if backend not in ("auto", "lavalink", "nodelink"):
            backend = "auto"

        lavalink = _nodes(
            uris=os.getenv("LAVALINK_NODES") or os.getenv("LAVALINK_URI", ""),
            passwords=os.getenv("LAVALINK_PASSWORD", ""),
            kind="lavalink",
            prefix="Lavalink",
        )
        nodelink = _nodes(
            uris=os.getenv("NODELINK_NODES") or os.getenv("NODELINK_URI", ""),
            # NodeLink usually runs with the same password; fall back to the
            # Lavalink one so a single password in .env is enough.
            passwords=os.getenv("NODELINK_PASSWORD") or os.getenv("LAVALINK_PASSWORD", ""),
            kind="nodelink",
            prefix="NodeLink",
        )

        if backend == "lavalink":
            nodes = lavalink or nodelink
        elif backend == "nodelink":
            nodes = nodelink or lavalink
        else:
            # Lavalink first (preferred), NodeLink as an equal fallback.
            nodes = lavalink + nodelink

        source = os.getenv("MUSIC_DEFAULT_SOURCE", "ytmsearch").strip()
        node_source = os.getenv("MUSIC_NODE_SOURCE", "spsearch").strip()
        return cls(
            nodes=nodes,
            default_source=source if source in SOURCES else "ytmsearch",
            node_source=node_source if node_source in SOURCES else "spsearch",
            lastfm_key=os.getenv("LASTFM_API_KEY", "").strip(),
            webhook_url=os.getenv("MUSIC_WEBHOOK_URL", "").strip(),
            database_path=os.getenv("MUSIC_DB_PATH", "db/music.db").strip() or "db/music.db",
            backend=backend,
        )


def _nodes(*, uris: str, passwords: str, kind: str, prefix: str) -> tuple:
    uri_list = [_http(uri) for uri in _split(uris)]
    password_list = _split(passwords)
    return tuple(
        NodeConfig(
            identifier=f"{prefix}-{index + 1}",
            uri=uri,
            password=password_list[index] if index < len(password_list) else (password_list[0] if password_list else ""),
            kind=kind,
        )
        for index, uri in enumerate(uri_list)
    )


def _split(value: str) -> list:
    return [part.strip() for part in value.split(",") if part.strip()]


def _http(uri: str) -> str:
    for old, new in (("wss://", "https://"), ("ws://", "http://")):
        if uri.startswith(old):
            return new + uri[len(old):]
    return uri if uri.startswith(("http://", "https://")) else f"http://{uri}"
