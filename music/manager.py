import asyncio
import os
import random
import time
from typing import Optional

import aiohttp
import discord
import wavelink

from utils.logger import logger

from . import emojis as E
from .database import MusicDatabase
from .formatting import clean_author, is_similar_title, strip_brackets
from .lastfm import LastFM
from .lyrics import LyricsClient
from .player import MusicPlayer
from .search import SearchResult, requester_id, resolve
from .settings import (
    BACKEND_LABELS,
    ALONE_DISCONNECT_SECONDS,
    AUTOPLAY_ENGINES,
    DEFAULT_VOLUME,
    EMBED_COLOR,
    EMPTY_DISCONNECT_SECONDS,
    EXCEPTION_FALLBACK_ENGINES,
    HEALTH_INTERVAL_SECONDS,
    IDLE_247_STATUS,
    IDLE_REFRESH_SECONDS,
    JOIN_IDLE_DISCONNECT_SECONDS,
    MusicSettings,
    translate_engine,
)
from .ui import SEP, card
from core.v2 import V2

class MusicError(Exception):
    """A failure whose message can be shown to the user as it is."""

def song_from_track(track: wavelink.Playable) -> dict:
    return {
        "title": track.title,
        "url": track.uri or track.title,
        "duration": track.length,
        "thumbnail": track.artwork,
        "author": track.author,
    }

class MusicManager:
    def __init__(self, bot: discord.Client) -> None:
        self.bot = bot
        self.settings = MusicSettings.from_env()
        self.db = MusicDatabase(self.settings.database_path)
        self.lastfm = LastFM(self.settings.lastfm_key, self.session)
        self.lyrics = LyricsClient(self.session)
        self.players: dict = {}
        self.node_kinds: dict = {}
        self._session: Optional[aiohttp.ClientSession] = None
        self._tasks: set = set()
        self._started = False
        self._connect_locks: dict = {}
        self._restore_lock = asyncio.Lock()
        self.pending_247: set = set()  # guilds that were unavailable when 24/7 was restored

    @classmethod
    def of(cls, bot: discord.Client) -> "MusicManager":
        manager = getattr(bot, "music", None)
        if not isinstance(manager, cls):
            manager = cls(bot)
            bot.music = manager
        return manager

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    def spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        await self.db.setup()
        if self.settings.nodes:
            summary = ", ".join(f"{node.label} @ {node.uri}" for node in self.settings.nodes)
            logger.info("MUSIC", f"Audio backends configured: {summary}")
        self.spawn(self.resolve_emojis())
        self.spawn(self._connect_nodes())

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        for player in list(self.players.values()):
            player.data.cancel_all()
        self.players.clear()
        if self._session and not self._session.closed:
            await self._session.close()
        try:
            await wavelink.Pool.close()
        except Exception:
            pass
        self._started = False

    async def resolve_emojis(self) -> dict:
        """Resolve music/emojis.py against the emojis the bot can see."""
        await self.bot.wait_until_ready()
        available = list(self.bot.emojis)
        try:
            available += await self.bot.fetch_application_emojis()
        except Exception:
            pass
        resolved = E.resolve(available)
        missing = f" (missing: {', '.join(E.MISSING)})" if E.MISSING else ""
        logger.info("MUSIC", f"Music emojis resolved: {len(resolved) - len(E.MISSING)}/{len(resolved)} available{missing}")
        return resolved

    async def _connect_nodes(self) -> None:
        """
        Keep every configured node (Lavalink and/or NodeLink) connected for the bot's lifetime.

        Both speak the same v4 protocol, so wavelink drives either one. wavelink's own retry
        loop covers drops of an established connection, but it gives up for good on a wrong
        password (401) or wrong port (404), and a node that never connected is not retried at
        all. This supervisor probes each node over HTTP first so the log says exactly what is
        wrong (and which engine answered), then (re)connects with backoff once it is reachable.
        """
        if not self.settings.nodes:
            logger.info(
                "MUSIC",
                "No Lavalink or NodeLink node configured (set LAVALINK_NODES or NODELINK_URI), "
                "music playback is disabled",
            )
            return
        await self.bot.wait_until_ready()
        delays = {n.identifier: 5.0 for n in self.settings.nodes}
        next_try = {n.identifier: 0.0 for n in self.settings.nodes}
        last_problem: dict = {}
        connecting: dict = {}
        # A track loaded by one engine may not play on the other, so results are only cached
        # when every node runs the same one.
        cache = 100 if len({n.kind for n in self.settings.nodes}) == 1 else None
        while not self.bot.is_closed():
            now = time.monotonic()
            for cfg in self.settings.nodes:
                ident = cfg.identifier
                node = wavelink.Pool.nodes.get(ident)
                if node is not None and node.status is wavelink.NodeStatus.CONNECTED and not node._websocket.is_connected():
                    # wavelink stops reading when a server closes the connection properly (a normal
                    # shutdown) and still calls the node connected, so nobody would reconnect it.
                    self.spawn(self._reconnect(node))
                    continue
                if node is not None and node.status in (wavelink.NodeStatus.CONNECTED, wavelink.NodeStatus.CONNECTING):
                    delays[ident] = 5.0
                    last_problem.pop(ident, None)
                    continue
                task = connecting.get(ident)
                if task is not None and not task.done():
                    continue
                if now < next_try[ident]:
                    continue
                if node is not None:  # registered but given up on by wavelink: drop it so we can reconnect
                    try:
                        await node.close(eject=True)
                    except Exception:
                        pass
                try:
                    ok, detail, kind = await self._probe_node(cfg)
                except Exception as error:  # an odd reply must not end this supervisor
                    ok, detail, kind = False, f"could not be checked ({type(error).__name__}: {error})", cfg.kind
                if not ok:
                    if last_problem.get(ident) != detail:
                        logger.error("MUSIC", f'{cfg.label} "{ident}" ({cfg.uri}) {detail}. Retrying automatically.')
                        last_problem[ident] = detail
                    next_try[ident] = now + delays[ident]
                    delays[ident] = min(delays[ident] * 2, 120.0)
                    continue
                self.node_kinds[ident] = kind
                logger.info(
                    "MUSIC",
                    f'{cfg.label} "{ident}" ({cfg.uri}) is reachable: {detail}. Connecting...',
                )
                fresh = wavelink.Node(
                    identifier=ident, uri=cfg.uri, password=cfg.password,
                    resume_timeout=60, inactive_player_timeout=None,
                )
                connecting[ident] = asyncio.create_task(
                    wavelink.Pool.connect(nodes=[fresh], client=self.bot, cache_capacity=cache)
                )
                next_try[ident] = now + delays[ident]
                delays[ident] = min(delays[ident] * 2, 120.0)
            await asyncio.sleep(5)

    @staticmethod
    async def _reconnect(node: wavelink.Node) -> None:
        try:
            await node._websocket.connect()  # retries until the server is back, keeps the players
        except Exception as error:
            logger.error("MUSIC", f'Reconnecting "{node.identifier}" failed: {type(error).__name__}: {error}')

    async def _probe_node(self, cfg) -> tuple:
        """HTTP check of a node. Returns (ok, human-readable detail, detected kind).

        ``/v4/info`` is the one endpoint that identifies the engine: NodeLink reports
        ``isNodelink: true`` and its own semver (e.g. 3.10.0), while Lavalink reports a
        ``version.major`` of 4. NodeLink's ``/version`` returns its own version number,
        so probing that endpoint alone would wrongly reject a perfectly good NodeLink.
        """
        base = cfg.uri.rstrip("/")
        headers = {"Authorization": cfg.password}
        timeout = aiohttp.ClientTimeout(total=8)
        try:
            async with self.session().get(f"{base}/v4/info", headers=headers, timeout=timeout) as response:
                if response.status == 200:
                    try:
                        info = await response.json(content_type=None)
                    except Exception:
                        info = None
                    if isinstance(info, dict):
                        version = info.get("version") or "unknown"
                        semver = (version.get("semver") or "unknown") if isinstance(version, dict) else version
                        if info.get("isNodelink"):
                            return True, f"NodeLink {semver}", "nodelink"
                        major = version.get("major") if isinstance(version, dict) else None
                        if major is None:
                            major = str(semver).split(".", 1)[0]
                        if str(major) != "4":
                            return (
                                False,
                                f"is running Lavalink {semver}, but this bot needs Lavalink v4 "
                                f"(or NodeLink)",
                                cfg.kind,
                            )
                        return True, f"Lavalink {semver}", "lavalink"
                    return False, "answered /v4/info with something that is not a v4 info payload", cfg.kind
                if response.status == 401:
                    return (
                        False,
                        "rejected the password (401). The password in .env must match the server's password",
                        cfg.kind,
                    )
                if response.status == 404:
                    return (
                        False,
                        "answered HTTP 404 on /v4/info - this is not a v4 Lavalink/NodeLink server "
                        "(v3 servers are not supported)",
                        cfg.kind,
                    )
                return (
                    False,
                    f"answered HTTP {response.status} on /v4/info. Check the host and port point at "
                    f"Lavalink or NodeLink",
                    cfg.kind,
                )
        except asyncio.TimeoutError:
            return (
                False,
                "did not respond within 8s. The audio server is down, or a firewall / AWS security "
                "group is blocking this server's IP on that port",
                cfg.kind,
            )
        except aiohttp.ClientError as error:
            return (
                False,
                f"is unreachable ({type(error).__name__}: {error}). Check the server is running and "
                f"the address/port are correct",
                cfg.kind,
            )

    def best_node(self) -> Optional[wavelink.Node]:
        """Least busy connected node, Lavalink before NodeLink."""
        nodes = self.connected_nodes()
        if not nodes:
            return None
        return min(nodes, key=lambda item: (item[2] != "lavalink", len(item[1].players)))[1]

    def label(self, node: wavelink.Node) -> str:
        kind = self.node_kinds.get(node.identifier, "lavalink")
        return BACKEND_LABELS.get(kind, kind.title())

    def connected_nodes(self) -> list:
        return [
            (ident, node, self.node_kinds.get(ident, "lavalink"))
            for ident, node in wavelink.Pool.nodes.items()
            if node.status is wavelink.NodeStatus.CONNECTED
        ]

    def nodes_available(self) -> bool:
        nodes = wavelink.Pool.nodes
        if self.connected_nodes():
            return True
        # Explain the refusal in the logs (play/search callers then show "music server unavailable").
        states = ", ".join(f"{ident}={node.status.name}" for ident, node in nodes.items()) or "no node registered yet"
        logger.warn("MUSIC", f"Music request refused: no connected Lavalink/NodeLink node ({states})")
        return False

    @staticmethod
    def player(guild: Optional[discord.Guild]) -> Optional[MusicPlayer]:
        client = guild.voice_client if guild else None
        return client if isinstance(client, MusicPlayer) else None

    def text_channel(self, player: MusicPlayer):
        return self.bot.get_channel(player.data.text_channel_id) if player.data.text_channel_id else None

    async def prefix(self, guild_id: int) -> str:
        try:
            from utils.Tools import getConfig
            return (await getConfig(guild_id))["prefix"]
        except Exception:
            return os.getenv("BOT_PREFIX", "&")

    async def user_engine(self, user_id: int) -> str:
        return await self.db.get_source(user_id) or self.settings.default_source

    async def search(
        self,
        query: str,
        requester: discord.abc.User,
        engine: Optional[str] = None,
        *,
        player: Optional[MusicPlayer] = None,
        fallback: bool = False,
    ) -> SearchResult:
        # Load on the node that will play the track.
        player = player or self.player(getattr(requester, "guild", None))
        node = player.node if player and player.node.status is wavelink.NodeStatus.CONNECTED else self.best_node()
        backend = self.node_kinds.get(node.identifier, "lavalink") if node else "lavalink"
        return await resolve(
            query,
            requester=requester,
            engine=translate_engine(engine, backend) if engine else None,
            default_engine=translate_engine(self.settings.node_source, backend),
            fetcher=lambda candidate: wavelink.Pool.fetch_tracks(candidate, node=node),
            fallback=fallback,
        )

    async def set_status(self, channel_id: Optional[int], status: str) -> None:
        if not channel_id:
            return
        route = discord.http.Route("PUT", "/channels/{channel_id}/voice-status", channel_id=channel_id)
        try:
            await self.bot.http.request(route, json={"status": status[:500]})
        except (discord.HTTPException, aiohttp.ClientError):
            pass

    async def idle_status(self, player: MusicPlayer) -> None:
        """Voice channel status while the bot sits in a channel with nothing playing.

        24/7 mode keeps the bot in the channel forever, so the status tells
        people the player is silent and waiting for a track. Without 24/7 the
        bot is only there temporarily, so the status keeps the "how to play"
        hint instead.
        """
        if not player.channel or not player.guild:
            return
        if await self.db.get_247(player.guild.id):
            await self.set_status(player.channel.id, IDLE_247_STATUS)
        else:
            await self.set_status(
                player.channel.id,
                f"use **{await self.prefix(player.guild.id)}play** to add songs",
            )

    async def playing_status(self, player: MusicPlayer, track: wavelink.Playable) -> None:
        """Voice channel status while a track is playing: ``**Song -** By Author``."""
        if not player.channel:
            return
        title = (track.title or "Unknown").strip() or "Unknown"
        if len(title) > 300:
            title = title[:299] + "\u2026"
        author = clean_author(track.author, default="Unknown")
        await self.set_status(player.channel.id, f"**{title} -** By {author}")

    async def refresh_status(self, player: MusicPlayer) -> None:
        """Re-apply the voice channel status for the player's current state.

        Used when something that affects the status changes without a track
        starting or ending - e.g. toggling 24/7 mode while the bot is idle.
        """
        if player.current is not None:
            await self.playing_status(player, player.current)
        else:
            await self.idle_status(player)

    async def send(self, player: MusicPlayer, view: discord.ui.LayoutView, delete_after: Optional[float] = None):
        channel = self.text_channel(player)
        if channel is None:
            return None
        return await self.send_to(channel, view, delete_after)

    @staticmethod
    async def send_to(channel, view: discord.ui.LayoutView, delete_after: Optional[float] = None):
        try:
            return await channel.send(view=view, delete_after=delete_after)
        except (discord.HTTPException, AttributeError):
            return None

    async def webhook(self, title: str, description: str) -> None:
        if not self.settings.webhook_url:
            return
        try:
            hook = discord.Webhook.from_url(self.settings.webhook_url, session=self.session())
            embed = discord.Embed(color=EMBED_COLOR, description=description)
            embed.set_author(name=title, icon_url=self.bot.user.display_avatar.url)
            await hook.send(view=V2.embed_to_v2(embed))
        except Exception:
            pass

    async def connect(self, channel, text_channel, volume: int = DEFAULT_VOLUME) -> MusicPlayer:
        guild = channel.guild
        # One connection attempt per server at a time: a second one would kick out the first.
        async with self._connect_locks.setdefault(guild.id, asyncio.Lock()):
            existing = self.player(guild)
            if existing is not None and existing.connected and not existing.data.closed:
                return existing
            self._check_can_join(channel)
            error: Optional[Exception] = None
            player: Optional[MusicPlayer] = None
            for attempt in range(2):
                await self._drop_voice(guild)
                try:
                    node = self.best_node()
                    voice = MusicPlayer(nodes=[node]) if node is not None else MusicPlayer
                    player = await channel.connect(cls=voice, self_deaf=True, timeout=30)
                    break
                except Exception as exc:
                    error = exc
                    logger.error("MUSIC", f"Player creation failed in {guild.id} (attempt {attempt + 1}): {exc}")
                    await asyncio.sleep(1)
            if player is None:
                # wavelink's timeout error is not the one discord.py cleans up after, so the
                # half-connected player would stay behind and swallow every later play command.
                await self._drop_voice(guild)
                raise MusicError(f"Voice connection failed: {error}")
            player.data.text_channel_id = text_channel.id
            self.players[guild.id] = player
        try:
            await player.set_volume(volume)
        except Exception:
            pass
        logger.info("MUSIC", f"Player Create in {guild.name} [ {guild.id} ]")
        self.spawn(self.idle_status(player))
        self.arm_idle(player, JOIN_IDLE_DISCONNECT_SECONDS)
        return player

    @staticmethod
    def _check_can_join(channel) -> None:
        permissions = channel.permissions_for(channel.guild.me)
        if not (permissions.connect and permissions.speak):
            raise MusicError(f"I need the `CONNECT` and `SPEAK` permissions in {channel.mention}.")
        if channel.user_limit and len(channel.members) >= channel.user_limit and not permissions.move_members:
            raise MusicError(f"{channel.mention} is full.")

    async def _drop_voice(self, guild: discord.Guild) -> None:
        stale = guild.voice_client
        if stale is None:
            return
        try:
            await stale.disconnect(force=True)
        except Exception:
            pass
        if self.players.get(guild.id) is stale:
            self.players.pop(guild.id, None)
        if isinstance(stale, MusicPlayer):
            await self.cleanup(stale)
        # Wait until Discord confirms that the bot left. Otherwise that confirmation arrives
        # during the next connection and tears it down.
        for _ in range(30):
            if guild.me is None or guild.me.voice is None or guild.me.voice.channel is None:
                break
            await asyncio.sleep(0.1)

    async def ensure_player(self, member: discord.Member, text_channel, volume: int = DEFAULT_VOLUME) -> MusicPlayer:
        return self.player(member.guild) or await self.connect(member.voice.channel, text_channel, volume)

    async def cleanup(self, player: MusicPlayer) -> None:
        state = player.data
        if state.closed:
            return
        state.closed = True
        state.cancel_all()
        guild = player.guild
        if guild and self.players.get(guild.id) is player:
            self.players.pop(guild.id, None)
        if player.channel:
            await self.set_status(player.channel.id, "")
        await self.delete_np(player)
        state.history.clear()
        if guild:
            logger.info("MUSIC", f"Player Destroy in {guild.name} [ {guild.id} ]")
            self.spawn(self.webhook("Player Destroyed", f"**Id:** `{guild.id}`\n**Name:** `{guild.name or 'Unknown'}`"))

    async def destroy(self, player: MusicPlayer) -> None:
        await self.cleanup(player)
        try:
            await player.disconnect()
        except Exception:
            pass

    async def delete_np(self, player: MusicPlayer) -> None:
        state = player.data
        message, view = state.np_message, state.np_view
        state.np_message = state.np_view = state.np_token = None
        if view is not None:
            view.stop()
        if message is not None:
            try:
                await message.delete()
            except discord.HTTPException:
                pass

    async def update_np(self, player: MusicPlayer) -> None:
        view, message = player.data.np_view, player.data.np_message
        if view is None or message is None:
            return
        view.render(player.paused)
        try:
            await message.edit(view=view)
        except discord.HTTPException:
            pass

    async def play_next(self, player: MusicPlayer) -> bool:
        while player.tracks:
            track = player.tracks.pop_next()
            try:
                # wavelink keeps the pause state of the previous track unless told otherwise.
                await player.play(track, add_history=False, paused=False)
                player.data.empty_processed = False
                player.data.paused_by_alone = False
                return True
            except Exception as error:
                logger.error("MUSIC", f"Failed to play {track.title}: {error}")
                # 404 = the session is gone. Like a refused connection that is the server's
                # problem, not the track's: keep the queue, it continues once the node is back.
                if not isinstance(error, wavelink.LavalinkException) or error.status == 404:
                    player.tracks.unshift(track)
                    player._current = None
                    return False
        return False

    async def enqueue(self, player: MusicPlayer, tracks) -> None:
        player.tracks.add(tracks)
        if player.current is None:
            await self.play_next(player)

    async def skip(self, player: MusicPlayer) -> None:
        if player.current is not None:
            await player.skip(force=True)
        else:
            await self.play_next(player)

    async def stop(self, player: MusicPlayer) -> None:
        player.tracks.clear()
        player.data.loop = "none"
        await self.destroy(player)

    async def set_paused(self, player: MusicPlayer, paused: bool) -> None:
        await player.pause(paused)
        await self.update_np(player)

    async def play_previous(self, player: MusicPlayer, user: discord.abc.User) -> Optional[wavelink.Playable]:
        state = player.data
        if not state.history:
            return None
        last = state.history[-1]
        result = await self.search(last["uri"] or last["title"], user, player=player)
        if not result.tracks:
            return None
        track = result.tracks[0]
        if state.history and state.history[-1] is last:
            state.history.pop()
        current = player.current
        if current is not None:
            # The interrupted track goes back in line behind the previous one, not into the
            # history: otherwise "previous" could only ever switch between two songs.
            player.tracks.unshift(current)
            state.going_back = True
        player.tracks.unshift(track)
        try:
            await self.skip(player)
        except Exception:
            state.going_back = False
            player.tracks.remove_items([track] if current is None else [track, current])
            raise
        return track

    async def like(self, user_id: int, track: wavelink.Playable) -> bool:
        return await self.db.like(user_id, song_from_track(track))

    async def handle_track_start(self, player: Optional[MusicPlayer], track: wavelink.Playable) -> None:
        if player is None or player.data.closed:
            return
        from .views import NowPlayingView
        state = player.data
        if state.now_playing is None or state.now_playing.identifier != track.identifier:
            state.server_position = 0
            state.stalled_track = None
        state.now_playing = track
        state.last_position = state.last_position_at = None
        if not state.started and player.guild:
            state.started = True
            self.spawn(self.webhook("Player Started", f"**Server:** `{player.guild.name}`\n**ID:** `{player.guild.id}`"))
        state.empty_processed = False
        state.cancel("empty")
        await self.delete_np(player)
        state.touch()
        token = state.np_token = object()
        await self.playing_status(player, track)
        if state.np_token is not token:
            return
        view = NowPlayingView(self, player, track)
        message = await self.send(player, view)
        if message is None:
            view.stop()
            return
        if state.np_token is not token:  # the track ended while the message was being sent
            view.stop()
            try:
                await message.delete()
            except discord.HTTPException:
                pass
            return
        view.message = message
        state.np_message, state.np_view = message, view

    async def handle_track_end(self, player: Optional[MusicPlayer], track: wavelink.Playable, reason: str) -> None:
        if player is None or reason in ("replaced", "cleanup") or player.data.closed:
            return
        state = player.data
        state.now_playing = None
        going_back, state.going_back = state.going_back, False
        if reason == "loadFailed" and state.recovery is not None:
            try:
                await asyncio.wait_for(asyncio.shield(state.recovery), timeout=20)
            except Exception:
                pass
        if not going_back:
            state.record_history(track)
        await self.delete_np(player)
        if not player.connected or player.current is not None:
            return
        if not going_back:
            state.requeue(track, reason)
        if state.tracks:
            # False with tracks left means the node is down; rebuild_players() continues.
            if await self.play_next(player) or state.tracks:
                return
        if reason == "loadFailed" and state.destroy_on_failure:
            state.destroy_on_failure = False
            await self.destroy(player)
            return
        if state.autoplay and await self.autoplay(player, track):
            return
        await self.handle_empty(player)

    async def handle_empty(self, player: MusicPlayer) -> None:
        state = player.data
        await self.idle_status(player)
        if state.empty_processed:
            return
        state.empty_processed = True
        await self.delete_np(player)
        self.arm_idle(player)

    def arm_idle(self, player: MusicPlayer, delay: float = EMPTY_DISCONNECT_SECONDS) -> None:
        """Leave after ``delay`` seconds unless something plays by then or 24/7 is on."""
        if not player.data.closed and player.current is None:
            player.data.schedule("empty", self._empty_timeout(player, delay))

    async def _empty_timeout(self, player: MusicPlayer, delay: float) -> None:
        await asyncio.sleep(delay)
        if player.data.closed or (player.guild and await self.db.get_247(player.guild.id)):
            return
        if not player.tracks and player.current is None:
            await self.send(player, card(f"**{E.info} Queue Ended**", SEP, "Disconnecting due to inactivity."))
            await self.destroy(player)

    async def autoplay(self, player: MusicPlayer, track: wavelink.Playable) -> bool:
        history = list(player.data.history)
        author = clean_author(track.author, default="")
        title = strip_brackets(track.title)
        recommendations = await self.lastfm.similar_tracks(author, title, 10)
        if not recommendations:
            for artist in await self.lastfm.similar_artists(author, 3):
                recommendations += await self.lastfm.top_tracks(artist, 3)
        random.shuffle(recommendations)
        # Without a Last.fm key (or a match there) continue with other songs by the artist.
        queries = [f"{item['author']} {item['title']}" for item in recommendations] or [author or title]
        engines = list(AUTOPLAY_ENGINES)
        owner = requester_id(track)
        state = player.data
        if owner == self.bot.user.id:  # autoplayed itself: keep the source of whoever started it
            owner = state.autoplay_owner
        state.autoplay_owner = owner
        preferred = await self.db.get_source(owner) if owner else None
        if preferred in engines:
            engines.remove(preferred)
            engines.insert(0, preferred)

        def fresh(candidate) -> bool:
            seen = any(
                h["uri"] == candidate.uri or h["identifier"] == candidate.identifier or is_similar_title(h["title"], candidate.title)
                for h in history
            )
            same = candidate.uri == track.uri or candidate.identifier == track.identifier or is_similar_title(candidate.title, track.title)
            return not seen and not same

        async def find(query: str):
            for engine in engines[:2]:
                try:
                    result = await self.search(query, self.bot.user, engine, player=player)
                except Exception:
                    continue
                for candidate in result.tracks:
                    if fresh(candidate):
                        return candidate
            return None

        found = next((t for t in await asyncio.gather(*(find(q) for q in queries[:3])) if t), None)
        for query in queries[3:]:
            if found:
                break
            found = await find(query)
        if found is None or player.data.closed:
            logger.info("MUSIC", f"Autoplay found no tracks for: {', '.join(queries)}")
            return False
        await self.enqueue(player, found)
        return True

    def begin_exception(self, player: Optional[MusicPlayer]) -> None:
        if player is not None and not player.data.closed:
            player.data.recovery = asyncio.get_running_loop().create_future()

    async def handle_exception(self, player: Optional[MusicPlayer], track: wavelink.Playable, exception: dict) -> None:
        logger.error("MUSIC", f"Player Exception: {exception}")
        if player is None or player.data.closed:
            return
        state = player.data
        try:
            cause = f"{exception.get('cause', '')} {exception.get('message', '')}"
            if "ScriptExtractionException" in cause:
                member = player.guild.get_member(requester_id(track) or 0) if player.guild else None
                for engine in EXCEPTION_FALLBACK_ENGINES:
                    result = await self.search(f"{track.title} {track.author}", member or self.bot.user, engine, player=player)
                    if result.tracks:
                        await self.send(player, card(f"**{E.warn} YouTube restricted → using alternative source!**"))
                        player.tracks.unshift(result.tracks[0])
                        return
                await self.send(player, card(f"**{E.cross} Couldn't play this track [YouTube blocked].**\n**{E.info} Skipping...**"))
                return
            await self.send(player, card(f"**{E.warn} Playback error occurred.**\n**{E.info} Skipping track...**"))
            if not player.tracks:
                state.destroy_on_failure = True
        finally:
            if state.recovery is not None and not state.recovery.done():
                state.recovery.set_result(True)
            state.recovery = None

    async def handle_stuck(self, player: Optional[MusicPlayer], track: wavelink.Playable) -> None:
        """The audio server gave up on a track but does not move on by itself."""
        logger.warn("MUSIC", f"Track stuck: {track.title}")
        if player is None or player.data.closed or player.current is None:
            return
        await self.send(player, card(f"**{E.warn} Playback got stuck.**\n**{E.info} Skipping track...**"))
        await self.skip(player)

    async def rebuild_players(self, node: wavelink.Node) -> None:
        """Continue playback after a node came back without its old session.

        The restarted server knows nothing about our players, and wavelink does not tell it.
        """
        for player in list(self.players.values()):
            if player.node is not node and player.node.identifier == node.identifier and player.guild:
                player._node = node  # the node object was replaced meanwhile
                node._players[player.guild.id] = player
        for player in list(node.players.values()):
            if not isinstance(player, MusicPlayer) or player.data.closed:
                continue
            try:
                await self.rebuild_player(player)
            except Exception as error:
                logger.error("MUSIC", f"Could not rebuild the player in {player.guild}: {error}")

    async def rebuild_player(self, player: MusicPlayer) -> None:
        state = player.data
        # A server that shuts down cleanly ends the track first, which clears player.current.
        track = player.current or state.now_playing
        paused = player.paused
        # Same step as wavelink's Player.switch_node(): send the voice session, then the track.
        await player._dispatch_voice_update()
        if not player.connected:
            logger.warn("MUSIC", f"Voice session in {player.guild} is gone, the player was closed")
            return
        if track is not None:
            position = 0 if track.is_stream else state.server_position
            try:
                await player.play(track, start=position, paused=paused, add_history=False)
                logger.info("MUSIC", f"Resumed {track.title} at {position // 1000}s in {player.guild}")
                return
            except wavelink.LavalinkException as error:
                logger.error("MUSIC", f"Could not resume {track.title}: {error}")
        else:
            await player.set_volume(player.volume)
            await player.set_filters(player.filters)
        if not await self.play_next(player) and not player.tracks:
            await self.handle_empty(player)

    async def continue_players(self, node: wavelink.Node) -> None:
        """The node resumed our session: only idle players need attention."""
        for player in list(node.players.values()):
            if not isinstance(player, MusicPlayer) or player.data.closed:
                continue
            player.data.touch()
            if player.current is None and not await self.play_next(player):
                await self.idle_status(player)

    async def on_bot_disconnected(self, guild: discord.Guild) -> None:
        player = self.players.get(guild.id)
        if player is not None and player.connected:
            return  # already connected again
        self.players.pop(guild.id, None)
        if player is not None:
            await self.cleanup(player)
        if await self.db.get_247(guild.id):
            await asyncio.sleep(2)
            await self.restore_247(guild.id, announce=True)

    async def on_bot_moved(self, guild: discord.Guild) -> None:
        player = self.player(guild)
        if player is not None:
            # Voice channel status is per channel, so the new channel needs it too.
            await self.refresh_status(player)
            await self.send(player, card(f"**{self.bot.user.name} !**\n{E.blank}{E.wickarrow} **M__oved__** to another channel"), delete_after=5)

    async def on_listener_change(self, guild: discord.Guild, before, after) -> None:
        player = self.player(guild)
        # Someone switching channels leaves one and enters another: both can be the bot's.
        if player is not None and player.channel and player.channel.id in (getattr(before, "id", None), getattr(after, "id", None)):
            await self.check_alone(player)

    async def check_alone(self, player: MusicPlayer) -> None:
        channel, state = player.channel, player.data
        if channel is None or state.closed or player.guild.me not in channel.members:
            return
        if any(not member.bot for member in channel.members):
            state.cancel("alone")
            if player.paused and state.paused_by_alone:
                await player.pause(False)
                state.paused_by_alone = False
                if player.current is not None:
                    await self.playing_status(player, player.current)
                await self.send(player, card(f"**{self.bot.user.name} !**\n{E.blank}{E.wickarrow} **R__esumed__** Welcome back"), delete_after=5)
            return
        if player.current is not None and not player.paused:
            await player.pause(True)
            state.paused_by_alone = True
            await self.set_status(channel.id, f"{E.pause} Song Paused")
            await self.send(player, card(f"**{self.bot.user.name} !**\n{E.blank}{E.wickarrow} **P__aused__** Waiting for listeners"), delete_after=5)
        if not state.has_task("alone"):
            state.schedule("alone", self._alone_timeout(player))

    async def _alone_timeout(self, player: MusicPlayer) -> None:
        await asyncio.sleep(ALONE_DISCONNECT_SECONDS)
        channel, guild = player.channel, player.guild
        if player.data.closed or channel is None or guild.me not in channel.members or any(not m.bot for m in channel.members):
            return
        if await self.db.get_247(guild.id):
            if player.data.paused_by_alone:
                await self.send(player, card(f"**{self.bot.user.name} !**\n{E.blank}{E.wickarrow} **P__aused__**"), delete_after=5)
            return
        await self.destroy(player)

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        self.pending_247.discard(guild.id)
        await self.db.delete_247(guild.id)
        player = self.players.pop(guild.id, None) or self.player(guild)
        if player is not None:
            await self.destroy(player)

    async def enable_247(self, voice, text_channel) -> None:
        player = self.player(voice.guild) or await self.connect(voice, text_channel)
        await self.db.set_247(voice.guild.id, text_channel.id, voice.id)
        self.spawn(self.refresh_status(player))

    async def disable_247(self, guild: discord.Guild) -> None:
        await self.db.delete_247(guild.id)
        player = self.player(guild)
        if player is not None:
            self.spawn(self.refresh_status(player))
            self.arm_idle(player)
            await self.check_alone(player)

    async def restore_247(self, guild_id: Optional[int] = None, *, announce: bool = False) -> int:
        """Rejoin the 24/7 channel of one server, or of all of them. Returns how many were joined."""
        await self.bot.wait_until_ready()
        joined = 0
        async with self._restore_lock:
            if guild_id is None:
                rows = await self.db.all_247()
                logger.info("MUSIC", f"Auto Reconnect found {len(rows)} queue{'s' if len(rows) != 1 else ''}")
            else:
                row = await self.db.get_247(guild_id)
                rows = [row] if row else []
            for row in rows:
                try:
                    if await self._join_247(row, announce):
                        joined += 1
                        await asyncio.sleep(random.uniform(0.5, 0.78))
                except Exception as error:
                    logger.error("MUSIC", f"Auto Reconnect failed for guild {row['guild_id']}: {error}")
        return joined

    async def _join_247(self, row: dict, announce: bool) -> bool:
        guild = self.bot.get_guild(row["guild_id"])
        if guild is None:
            try:
                await self.bot.fetch_guild(row["guild_id"])
            except (discord.NotFound, discord.Forbidden):  # the bot was removed while it was offline
                await self.db.delete_247(row["guild_id"])
            return False
        if guild.unavailable or guild.me is None:
            self.pending_247.add(guild.id)  # on_guild_available tries again
            return False
        self.pending_247.discard(guild.id)
        existing = self.player(guild)
        if existing is not None and existing.connected:
            return False
        voice = guild.get_channel(row["voice_id"])
        if voice is None:
            try:
                voice = await self.bot.fetch_channel(row["voice_id"])
            except discord.NotFound:
                logger.info("MUSIC", f"[247] Voice channel {row['voice_id']} was deleted, 24/7 is off in {guild.name}")
                await self.db.delete_247(guild.id)
                return False
        permissions = voice.permissions_for(guild.me)
        if not (permissions.connect and permissions.speak):
            logger.warn("MUSIC", f"[247] Missing permissions in voice channel {voice.id}, not joining")
            return False
        text_channel = guild.get_channel_or_thread(row["text_id"]) or voice
        await self.connect(voice, text_channel)
        logger.success("MUSIC", f"Auto Reconnect: reconnected to {voice.name} in {guild.name}")
        if announce:
            await asyncio.sleep(1)
            await self.send_to(text_channel, card(f"**{self.bot.user.name} !**\n{E.blank}{E.wickarrow} **R__ejoined__** <#{voice.id}>"), delete_after=5)
        return True

    async def health_check(self) -> None:
        for guild_id, player in list(self.players.items()):
            try:
                await self._check_player(guild_id, player)
            except Exception as error:
                logger.error("MUSIC", f"[VoiceHealth] Error during health check for guild {guild_id}: {error}")

    async def _check_player(self, guild_id: int, player: MusicPlayer) -> None:
        guild = self.bot.get_guild(guild_id)
        if guild is None or player.data.closed:
            self.players.pop(guild_id, None)
            return
        if guild.me is None or guild.me.voice is None or guild.me.voice.channel is None:
            self.players.pop(guild_id, None)
            await self.cleanup(player)
            await self.restore_247(guild_id, announce=True)
            return
        channel = player.channel
        if channel is None or guild.me.voice.channel.id != channel.id:
            return
        state = player.data
        idle = player.current is None
        if idle and state.idle_for() > IDLE_REFRESH_SECONDS:
            state.touch()
            await self._refresh(player, channel)
        if idle:
            await self.idle_status(player)
            return
        if not player.paused:
            # player.position is estimated from the clock and keeps rising even when nothing
            # plays, so compare what the server itself reported.
            position = state.server_position
            if state.last_position == position and position > 0 and player.node.status is wavelink.NodeStatus.CONNECTED:
                if time.time() - (state.last_position_at or state.monitor_started) > HEALTH_INTERVAL_SECONDS * 0.8:
                    logger.warn("MUSIC", f"[VoiceHealth] Player in guild {guild_id} seems stalled")
                    state.last_position = state.last_position_at = None
                    if state.stalled_track == player.current.identifier:  # resuming did not help
                        await self.skip(player)
                    else:
                        state.stalled_track = player.current.identifier
                        await self.rebuild_player(player)
                    return
            else:
                state.last_position = position
                state.last_position_at = time.time()
        await self.playing_status(player, player.current)

    @staticmethod
    async def _refresh(player: MusicPlayer, channel) -> None:
        try:
            await player.move_to(channel, self_deaf=True)
        except Exception:
            pass
        player.data.last_position = player.data.last_position_at = None
