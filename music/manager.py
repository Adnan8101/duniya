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
    MusicSettings,
    translate_engine,
)
from .ui import SEP, card
from core.v2 import V2

class MusicError(Exception):
    pass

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
        kept = sum(1 for name, value in resolved.items() if value != E.DEFAULT[name])
        logger.info("MUSIC", f"Music emojis resolved: {kept}/{len(resolved)} music emojis available")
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
        while not self.bot.is_closed():
            now = time.monotonic()
            for cfg in self.settings.nodes:
                ident = cfg.identifier
                node = wavelink.Pool.nodes.get(ident)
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
                ok, detail, kind = await self._probe_node(cfg)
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
                    wavelink.Pool.connect(nodes=[fresh], client=self.bot, cache_capacity=100)
                )
                next_try[ident] = now + delays[ident]
                delays[ident] = min(delays[ident] * 2, 120.0)
            await asyncio.sleep(5)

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
                        version = info.get("version") or {}
                        semver = version.get("semver") or info.get("version") or "unknown"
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

    def backend(self) -> str:
        """The engine kind of the node currently serving requests ("lavalink"/"nodelink")."""
        for ident, node in wavelink.Pool.nodes.items():
            if node.status is wavelink.NodeStatus.CONNECTED:
                return self.node_kinds.get(ident, "lavalink")
        return "lavalink"

    def backend_label(self) -> str:
        return BACKEND_LABELS.get(self.backend(), self.backend().title())

    def connected_nodes(self) -> list:
        return [
            (ident, node, self.node_kinds.get(ident, "lavalink"))
            for ident, node in wavelink.Pool.nodes.items()
            if node.status is wavelink.NodeStatus.CONNECTED
        ]

    def nodes_available(self) -> bool:
        nodes = wavelink.Pool.nodes
        if any(node.status is wavelink.NodeStatus.CONNECTED for node in nodes.values()):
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

    async def search(self, query: str, requester: discord.abc.User, engine: Optional[str] = None) -> SearchResult:
        backend = self.backend()
        return await resolve(
            query,
            requester=requester,
            engine=translate_engine(engine, backend) if engine else None,
            default_engine=translate_engine(self.settings.node_source, backend),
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
        error: Optional[Exception] = None
        player: Optional[MusicPlayer] = None
        for attempt in range(2):
            stale = guild.voice_client
            if stale is not None:
                try:
                    await stale.disconnect(force=True)
                except Exception:
                    pass
                self.players.pop(guild.id, None)
            try:
                player = await channel.connect(cls=MusicPlayer, self_deaf=True, timeout=30)
                break
            except Exception as exc:
                error = exc
                logger.error("MUSIC", f"Player creation failed in {guild.id} (attempt {attempt + 1}): {exc}")
                await asyncio.sleep(1)
        if player is None:
            raise MusicError(f"Voice connection failed: {error}")
        player.data.text_channel_id = text_channel.id
        try:
            await player.set_volume(volume)
        except Exception:
            pass
        self.players[guild.id] = player
        logger.info("MUSIC", f"Player Create in {guild.name} [ {guild.id} ]")
        self.spawn(self.idle_status(player))
        return player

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
        state.np_message = state.np_view = None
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
                await player.play(track, add_history=False)
                player.data.empty_processed = False
                return True
            except Exception as error:
                logger.error("MUSIC", f"Failed to play {track.title}: {error}")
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

    async def set_speed(self, player: MusicPlayer, speed: float) -> None:
        filters = wavelink.Filters()
        filters.timescale.set(speed=speed, pitch=player.data.pitch, rate=1.0)
        await player.set_filters(filters)
        player.data.speed = speed

    async def play_previous(self, player: MusicPlayer, user: discord.abc.User) -> Optional[wavelink.Playable]:
        history = player.data.history
        if not history:
            return None
        last = history[-1]
        result = await self.search(last["uri"] or last["title"], user)
        if not result.tracks:
            return None
        track = result.tracks[0]
        if history and history[-1] is last:
            history.pop()
        player.tracks.unshift(track)
        await player.skip(force=True)
        return track

    async def like(self, user_id: int, track: wavelink.Playable) -> bool:
        return await self.db.like(user_id, song_from_track(track))

    async def handle_track_start(self, player: Optional[MusicPlayer], track: wavelink.Playable) -> None:
        if player is None or player.data.closed:
            return
        from .views import NowPlayingView
        state = player.data
        if not state.started and player.guild:
            state.started = True
            self.spawn(self.webhook("Player Started", f"**Server:** `{player.guild.name}`\n**ID:** `{player.guild.id}`"))
        state.empty_processed = False
        state.cancel("empty")
        await self.delete_np(player)
        state.touch()
        await self.playing_status(player, track)
        view = NowPlayingView(self, player, track)
        message = await self.send(player, view)
        if message is None:
            view.stop()
            return
        view.message = message
        state.np_message, state.np_view = message, view

    async def handle_track_end(self, player: Optional[MusicPlayer], track: wavelink.Playable, reason: str) -> None:
        if player is None or reason in ("replaced", "cleanup") or player.data.closed:
            return
        state = player.data
        if reason == "loadFailed" and state.recovery is not None:
            try:
                await asyncio.wait_for(asyncio.shield(state.recovery), timeout=20)
            except Exception:
                pass
        state.record_history(track)
        await self.delete_np(player)
        if not player.connected or player.current is not None:
            return
        state.requeue(track, reason)
        if state.tracks and await self.play_next(player):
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
        if player.guild and await self.db.get_247(player.guild.id):
            return
        state.schedule("empty", self._empty_timeout(player))

    async def _empty_timeout(self, player: MusicPlayer) -> None:
        await asyncio.sleep(EMPTY_DISCONNECT_SECONDS)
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
        queries = [f"{item['author']} {item['title']}" for item in recommendations]
        engines = list(AUTOPLAY_ENGINES)
        owner = requester_id(track)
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
                    result = await self.search(query, self.bot.user, engine)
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
                    result = await self.search(f"{track.title} {track.author}", member or self.bot.user, engine)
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

    async def on_bot_disconnected(self, guild: discord.Guild) -> None:
        player = self.players.pop(guild.id, None)
        data = await self.db.get_247(guild.id)
        if data:
            await asyncio.sleep(2)
            channel = guild.get_channel(data["voice_id"])
            if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                if player is not None:
                    await self.cleanup(player)
                await self.rejoin_247(guild, channel, data)
                return
            await self.db.delete_247(guild.id)
        if player is None:
            return
        if player.channel:
            await self.set_status(player.channel.id, "")
        await asyncio.sleep(3)
        await self.cleanup(player)

    async def rejoin_247(self, guild: discord.Guild, channel, data: dict) -> None:
        existing = self.player(guild)
        if existing is not None and existing.connected:
            return
        permissions = channel.permissions_for(guild.me)
        if not (permissions.connect and permissions.speak):
            logger.info("MUSIC", f"[247] Missing permissions in voice channel {channel.id}")
            await self.db.delete_247(guild.id)
            return
        text_channel = self.bot.get_channel(data["text_id"]) or channel
        try:
            await self.connect(channel, text_channel)
        except Exception as error:
            logger.error("MUSIC", f"Failed to create player for 247 reconnection: {error}")
            return
        await asyncio.sleep(1)
        await self.send_to(text_channel, card(f"**{self.bot.user.name} !**\n{E.blank}{E.wickarrow} **R__ejoined__** <#{channel.id}>"), delete_after=5)

    async def on_bot_moved(self, guild: discord.Guild) -> None:
        player = self.player(guild)
        if player is not None:
            # Voice channel status is per channel, so the new channel needs it too.
            await self.refresh_status(player)
            await self.send(player, card(f"**{self.bot.user.name} !**\n{E.blank}{E.wickarrow} **M__oved__** to another channel"), delete_after=5)

    async def on_listener_change(self, guild: discord.Guild, before, after) -> None:
        player = self.player(guild)
        channel = before or after
        if player is None or not isinstance(channel, discord.VoiceChannel) or guild.me not in channel.members:
            return
        humans = [member for member in channel.members if not member.bot]
        state = player.data
        if not humans and player.current is not None and not player.paused:
            await player.pause(True)
            state.paused_by_alone = True
            state.alone_since = time.time()
            await self.set_status(player.channel.id if player.channel else None, f"{E.pause} Song Paused")
            await self.send(player, card(f"**{self.bot.user.name} !**\n{E.blank}{E.wickarrow} **P__aused__** Waiting for listeners"), delete_after=5)
            state.schedule("alone", self._alone_timeout(player, channel))
        elif humans and player.paused and state.paused_by_alone:
            state.cancel("alone")
            await player.pause(False)
            state.paused_by_alone = False
            state.alone_since = None
            if player.current is not None:
                await self.playing_status(player, player.current)
            await self.send(player, card(f"**{self.bot.user.name} !**\n{E.blank}{E.wickarrow} **R__esumed__** Welcome back"), delete_after=5)

    async def _alone_timeout(self, player: MusicPlayer, channel: discord.VoiceChannel) -> None:
        await asyncio.sleep(ALONE_DISCONNECT_SECONDS)
        guild = channel.guild
        if player.data.closed or guild.me not in channel.members or any(not m.bot for m in channel.members):
            return
        if await self.db.get_247(guild.id):
            await self.send(player, card(f"**{self.bot.user.name} !**\n{E.blank}{E.wickarrow} **P__aused__**"), delete_after=5)
            return
        await self.destroy(player)

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        await self.db.delete_247(guild.id)
        player = self.players.pop(guild.id, None) or self.player(guild)
        if player is not None:
            await self.destroy(player)

    async def restore_247(self) -> None:
        await self.bot.wait_until_ready()
        rows = await self.db.all_247()
        logger.info("MUSIC", f"Auto Reconnect found {len(rows)} queue{'s' if len(rows) != 1 else ''}")
        for row in rows:
            guild = self.bot.get_guild(row["guild_id"])
            voice = self.bot.get_channel(row["voice_id"])
            text_channel = self.bot.get_channel(row["text_id"])
            if guild is None or voice is None or text_channel is None or guild.me is None:
                await self.db.delete_247(row["guild_id"])
                continue
            existing = self.player(guild)
            if existing is not None and existing.connected:
                continue
            permissions = voice.permissions_for(guild.me)
            if not (permissions.connect and permissions.speak):
                await self.db.delete_247(row["guild_id"])
                continue
            try:
                await self.connect(voice, text_channel)
                logger.success("MUSIC", f"Auto Reconnect: reconnected to {voice.name} in {guild.name}")
            except Exception as error:
                logger.error("MUSIC", f"Auto Reconnect failed for guild {guild.id}: {error}")
            await asyncio.sleep(random.uniform(0.5, 0.78))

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
            data = await self.db.get_247(guild_id)
            self.players.pop(guild_id, None)
            await self.cleanup(player)
            channel = guild.get_channel(data["voice_id"]) if data else None
            if channel is not None:
                await self.rejoin_247(guild, channel, data)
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
            position = player.position
            if state.last_position is not None and state.last_position == position and position > 0:
                if time.time() - (state.last_position_at or state.monitor_started) > HEALTH_INTERVAL_SECONDS * 0.8:
                    logger.warn("MUSIC", f"[VoiceHealth] Player in guild {guild_id} seems stalled, refreshing connection")
                    await self._refresh(player, channel)
                    await player.pause(True)
                    await asyncio.sleep(1)
                    await player.pause(False)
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
