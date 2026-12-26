import discord
import wavelink
from discord.ext import commands, tasks

from music.manager import MusicManager
from music.player import MusicPlayer
from music.settings import HEALTH_INTERVAL_SECONDS
from utils.logger import logger

def _player(payload) -> MusicPlayer | None:
    player = getattr(payload, "player", None)
    return player if isinstance(player, MusicPlayer) else None

class MusicEvents(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.manager = MusicManager.of(bot)

    async def cog_load(self) -> None:
        self.health.start()

    async def cog_unload(self) -> None:
        self.health.cancel()

    @tasks.loop(seconds=HEALTH_INTERVAL_SECONDS)
    async def health(self) -> None:
        await self.manager.health_check()

    @health.before_loop
    async def before_health(self) -> None:
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_wavelink_node_ready(self, payload: wavelink.NodeReadyEventPayload) -> None:
        logger.success(
            "MUSIC",
            f'{self.manager.label(payload.node)} "{payload.node.identifier}" connected (resumed: {payload.resumed})',
        )
        if payload.resumed:
            await self.manager.continue_players(payload.node)
        else:
            await self.manager.rebuild_players(payload.node)
        self.manager.spawn(self.manager.restore_247())

    @commands.Cog.listener()
    async def on_wavelink_node_disconnected(self, payload: wavelink.NodeDisconnectedEventPayload) -> None:
        logger.warn(
            "MUSIC",
            f'{self.manager.label(payload.node)} "{payload.node.identifier}" disconnected; reconnecting automatically',
        )

    @commands.Cog.listener()
    async def on_wavelink_node_closed(self, node: wavelink.Node, disconnected: list) -> None:
        logger.warn(
            "MUSIC",
            f'{self.manager.label(node)} "{node.identifier}" closed, {len(disconnected)} player(s) disconnected',
        )

    @commands.Cog.listener()
    async def on_wavelink_websocket_closed(self, payload: wavelink.WebsocketClosedEventPayload) -> None:
        logger.warn("MUSIC", f"Voice websocket closed (code {payload.code}, by remote: {payload.by_remote}): {payload.reason}")

    @commands.Cog.listener()
    async def on_wavelink_track_start(self, payload: wavelink.TrackStartEventPayload) -> None:
        await self.manager.handle_track_start(_player(payload), payload.track)

    @commands.Cog.listener()
    async def on_wavelink_track_end(self, payload: wavelink.TrackEndEventPayload) -> None:
        await self.manager.handle_track_end(_player(payload), payload.track, payload.reason)

    @commands.Cog.listener()
    async def on_wavelink_track_exception(self, payload: wavelink.TrackExceptionEventPayload) -> None:
        player = _player(payload)
        self.manager.begin_exception(player)
        await self.manager.handle_exception(player, payload.track, payload.exception)

    @commands.Cog.listener()
    async def on_wavelink_track_stuck(self, payload: wavelink.TrackStuckEventPayload) -> None:
        await self.manager.handle_stuck(_player(payload), payload.track)

    @commands.Cog.listener()
    async def on_wavelink_player_update(self, payload: wavelink.PlayerUpdateEventPayload) -> None:
        player = _player(payload)
        if player is not None and player.current is not None:
            player.data.server_position = payload.position
            if not player.paused:
                player.data.touch()

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState) -> None:
        if self.bot.user is not None and member.id == self.bot.user.id:
            if before.channel is not None and after.channel is None:
                await self.manager.on_bot_disconnected(member.guild)
                return
            if before.channel is not None and after.channel is not None and before.channel.id != after.channel.id:
                await self.manager.on_bot_moved(member.guild)
        await self.manager.on_listener_change(member.guild, before.channel, after.channel)

    @commands.Cog.listener()
    async def on_guild_available(self, guild: discord.Guild) -> None:
        if guild.id in self.manager.pending_247:
            self.manager.spawn(self.manager.restore_247(guild.id))

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        await self.manager.on_guild_remove(guild)
