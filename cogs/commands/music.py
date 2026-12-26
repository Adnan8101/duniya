import asyncio
import os
import random
import re
import time
from dataclasses import dataclass
from typing import Optional

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from core import Context
from music import emojis as E
from music.formatting import (
    clean_author,
    convert_time,
    format_clock,
    format_saved_duration,
    js_number,
    js_parse_float,
    js_parse_int,
    js_str,
    parse_seek,
    parse_sleep,
)
from music.manager import MusicError, MusicManager, song_from_track
from music.player import MusicPlayer
from music.search import clean_query, is_url, requester_id
from music.settings import JOIN_VOLUME, SOURCES
from music.ui import SEP, card, track_block
from music.views import (
    FavouriteRemovalView,
    FilterView,
    LoopView,
    LyricsView,
    MoodView,
    PagedView,
    QueueRemovalView,
    SearchView,
    SimilarView,
    SourceView,
    TrackAddedView,
    TwentyFourSevenView,
    VolumeView,
    added_blocks,
    minutes_left,
    now_playing_card,
    speed_info,
)
from utils.Tools import get_ignore_data
from utils.config import OWNER_IDS
from utils.logger import logger
from core.v2 import V2

SECONDARY = discord.ButtonStyle.secondary
BOT_PERMS = ("EmbedLinks", "Connect", "Speak")
PERMISSION_ATTRS = {"EmbedLinks": "embed_links", "Connect": "connect", "Speak": "speak"}

@dataclass(frozen=True)
class Spec:
    player: bool = False
    voice: bool = False
    same: bool = False
    cooldown: int = 3
    perms: tuple = ()
    usage: str = ""
    slow: bool = False  # slash: tell Discord to wait, the work can take more than 3 seconds

PVS = Spec(player=True, voice=True, same=True)
PVS_SLOW = Spec(player=True, voice=True, same=True, slow=True)
SPECS = {
    "play": Spec(voice=True, same=True, perms=BOT_PERMS),
    "search": Spec(voice=True, same=True, cooldown=5),
    "pause": PVS, "resume": PVS, "skip": PVS, "forceskip": PVS,
    "skipto": Spec(player=True, voice=True, same=True, usage="<position>"),
    "previous": PVS_SLOW, "stop": PVS_SLOW, "replay": PVS, "seek": PVS,
    "forward": PVS,
    "rewind": PVS, "speed": PVS, "volume": PVS, "loop": PVS, "shuffle": PVS, "autoplay": PVS, "filter": PVS,
    "nowplaying": Spec(player=True),
    "lyrics": Spec(player=True, cooldown=5),
    "grab": PVS,
    "queue": Spec(player=True),
    "remove": PVS, "clearqueue": PVS,
    "join": Spec(voice=True, slow=True),
    "leave": Spec(voice=True, same=True, slow=True),
    "move": Spec(voice=True, slow=True),
    "forcefix": Spec(voice=True, cooldown=20, slow=True),
    "history": Spec(player=True),
    "leavecleanup": PVS,
    "sleeptimer": PVS,
    "similar": Spec(player=True, voice=True, same=True, cooldown=15),
    "artistradio": Spec(voice=True, same=True, perms=BOT_PERMS),
    "mood": Spec(voice=True, same=True, perms=BOT_PERMS),
    "like": PVS, "likeall": PVS,
    "playliked": Spec(voice=True, same=True, slow=True),
    "showliked": Spec(), "unlike": Spec(),
    "247": Spec(voice=True, cooldown=5, slow=True),
    "source": Spec(cooldown=5),
}
# /liked subcommands whose name differs from the prefix command.
LIKED_NAMES = {"add": "like", "addall": "likeall", "play": "playliked", "show": "showliked", "remove": "unlike"}

def split_args(rest: Optional[str]) -> list:
    return [part for part in re.split(r" +", (rest or "").strip()) if part]

def prefix_command(name: str, *aliases: str, help: str = ""):
    return commands.command(name=name, aliases=list(aliases), help=help, usage=f"{name} {SPECS[name].usage}".strip())

class Music(commands.Cog, name="Music"):
    music = app_commands.Group(name="music", description="Music playback commands", guild_only=True)
    player_group = app_commands.Group(name="player", description="Music player and voice commands", guild_only=True)
    liked = app_commands.Group(name="liked", description="Your liked songs", guild_only=True)

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.manager = MusicManager.of(bot)
        self.cooldowns: dict = {}

    async def cog_load(self) -> None:
        await self.manager.start()

    async def cog_unload(self) -> None:
        await self.manager.close()

    async def restriction(self, user_id: int, guild_id: int, channel_id: int, command: str) -> Optional[str]:
        if user_id in OWNER_IDS:
            return None
        try:
            async with aiosqlite.connect("db/block.db") as db:
                for table, column, value in (("user_blacklist", "user_id", user_id), ("guild_blacklist", "guild_id", guild_id)):
                    cursor = await db.execute(f"SELECT 1 FROM {table} WHERE {column} = ?", (str(value),))
                    if await cursor.fetchone():
                        return "blacklist"
        except aiosqlite.Error:
            pass
        try:
            data = await get_ignore_data(guild_id)
        except Exception:
            return None
        if str(user_id) in data["bypassuser"]:
            return None
        if str(channel_id) in data["channel"] or str(user_id) in data["user"]:
            return "ignore"
        if data["command"]:
            # Same rule as ignore_check: a stored alias counts for its command.
            target = self.bot.get_command(command)
            if target is not None and any(self.bot.get_command(name) is target for name in data["command"]):
                return "ignore"
        return None

    def cooldown_left(self, user_id: int, name: str) -> float:
        """Seconds until the user may run the command again; 0 starts a new cooldown."""
        now, length = time.monotonic(), SPECS[name].cooldown
        bucket = self.cooldowns.setdefault(name, {})
        left = bucket.get(user_id, now - length) + length - now
        if left > 0:
            return left
        if len(bucket) > 1000:
            for user in [user for user, used in bucket.items() if now - used >= length]:
                del bucket[user]
        bucket[user_id] = now
        return 0

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            return False
        command = interaction.command
        name = command.name if command else ""
        if command is not None and command.parent is not None and command.parent.name == "liked":
            name = LIKED_NAMES[name]
        state = await self.restriction(interaction.user.id, interaction.guild.id, interaction.channel_id, name)
        if state == "blacklist":
            await interaction.response.send_message(view=card(f"**{E.warn} You have been blacklisted from using the bot!**"), ephemeral=True)
        elif state == "ignore":
            await interaction.response.send_message(view=card(f"**{E.warn} You can't use this command here.**"), ephemeral=True)
        return state is None

    @staticmethod
    async def reply(ctx: commands.Context, *blocks):
        return await ctx.reply(view=card(*blocks))

    @staticmethod
    async def send(ctx: commands.Context, *blocks):
        if ctx.interaction is not None:
            return await ctx.reply(view=card(*blocks))
        try:
            return await ctx.channel.send(view=card(*blocks))
        except discord.HTTPException:
            return None

    async def prefix(self, ctx: commands.Context) -> str:
        if ctx.interaction is not None:
            return os.getenv("BOT_PREFIX", "&")
        return await self.manager.prefix(ctx.guild.id)

    @staticmethod
    def voice_channel(member):
        voice = getattr(member, "voice", None)
        return voice.channel if voice else None

    @staticmethod
    def missing_guild_perms(guild: discord.Guild, perms: tuple) -> bool:
        granted = guild.me.guild_permissions
        return not all(getattr(granted, PERMISSION_ATTRS[p]) for p in perms)

    async def run(self, ctx: commands.Context, name: str, handler, rest: Optional[str]) -> None:
        if ctx.guild is None:
            return
        state = await self.restriction(ctx.author.id, ctx.guild.id, ctx.channel.id, name)
        if state == "ignore":
            return
        if state == "blacklist":
            await ctx.channel.send(view=card(f"**{E.warn} You have been blacklisted from using the bot!**"), delete_after=5)
            return
        spec = SPECS[name]
        args = split_args(rest)
        wait = self.cooldown_left(ctx.author.id, name)
        if wait:
            await ctx.reply(view=card(f"**{E.warn} Please wait {wait:.1f}s before using `{name}` command again.**"), delete_after=wait)
            return
        permissions = ctx.channel.permissions_for(ctx.guild.me)
        if not permissions.send_messages:
            try:
                await ctx.author.send(view=card(f"**{E.cross} I don't have `SEND_MESSAGES` permission in this channel to execute the `{name}` command.**"))
            except discord.HTTPException:
                pass
            return
        if not permissions.embed_links:
            return await self.send(ctx, f"**{E.cross} I don't have `EMBED_LINKS` permission in this channel to execute the `{name}` command.**")
        if spec.usage and not args:
            return await self.send(ctx, f"You didn't provide any arguments, {ctx.author.mention}!\nUsage: `{await self.prefix(ctx)}{name} {spec.usage}`")
        if spec.perms and self.missing_guild_perms(ctx.guild, spec.perms):
            return await self.send(ctx, f"I need the **`{', '.join(spec.perms)}`** permission(s) to execute this command.")
        player = self.manager.player(ctx.guild)
        if spec.player and player is None:
            return await self.send(ctx, f"**{E.warn} There is no music player active in this server.**")
        channel = self.voice_channel(ctx.author)
        if spec.voice and channel is None:
            return await self.send(ctx, f"**{E.warn} You must be in a voice channel to use this command.**")
        if spec.same and player is not None and (channel is None or player.channel is None or channel.id != player.channel.id):
            return await self.send(ctx, f"**{E.warn} You must be in the same voice channel as me.**")
        try:
            await handler(ctx, args)
        except MusicError as error:
            await self.send(ctx, f"**{E.cross} {error}**")
        except Exception as error:
            logger.error("MUSIC", f"Error executing command {name}: {error}")
            await self.send(ctx, f"**{E.warn} An error occurred while executing this command!**")

    async def run_slash(self, interaction: discord.Interaction, name: str, handler, *values) -> None:
        spec = SPECS[name]
        guild = interaction.guild
        wait = self.cooldown_left(interaction.user.id, name)
        if wait:
            return await interaction.response.send_message(view=card(f"**{E.warn} Please wait {wait:.1f}s before using this command again.**"), ephemeral=True)
        if spec.perms and self.missing_guild_perms(guild, spec.perms):
            return await interaction.response.send_message(view=card(
                f"**{E.warn} I don't have `{','.join(spec.perms)}` permission in {interaction.channel.mention} to execute this `{name}` command.**"
            ))
        player = self.manager.player(guild)
        if spec.player and player is None:
            return await interaction.response.send_message(view=card(f"**{E.warn} There is no player for this guild.**"), ephemeral=True)
        user_channel = self.voice_channel(interaction.user)
        if spec.voice and user_channel is None:
            return await interaction.response.send_message(view=card(f"**{E.warn} You must be in a voice channel.**"), ephemeral=True)
        bot_channel = self.voice_channel(guild.me)
        if spec.same and bot_channel is not None and user_channel != bot_channel:
            return await interaction.response.send_message(view=card(f"**{E.warn} You must be in the same {bot_channel.mention} to use this command.**"), ephemeral=True)
        ctx = await Context.from_interaction(interaction)
        try:
            if spec.slow:
                await ctx.defer()
            await handler(ctx, *values)
        except Exception as error:
            text = f"**{E.cross} {error}**" if isinstance(error, MusicError) else f"**{E.warn} An unexpected error occurred.**"
            logger.error("MUSIC", f"Error executing slash command {name}: {error}")
            try:
                if interaction.response.is_done():
                    await interaction.edit_original_response(view=card(text))
                else:
                    await interaction.response.send_message(view=card(text), ephemeral=True)
            except discord.HTTPException:
                pass

    async def play_prefix(self, ctx: commands.Context, args: list) -> None:
        query = clean_query(" ".join(args))
        prefix = await self.prefix(ctx)
        if not query:
            return await self.send(ctx, f"**{E.dot} Usage** `:` `{prefix}play [Song Name/URL]`\n**{E.dot} Example** `:` `{prefix}play imagine dragons believer`")
        channel = self.voice_channel(ctx.author)
        if channel is None:
            return await self.reply(ctx, f"**{E.warn} You need to be in a voice channel first.**")
        if self.missing_guild_perms(ctx.guild, ("Connect", "Speak")):
            return await self.reply(ctx, f"**{E.warn} I don't have enough permissions! Please give me `CONNECT` and `SPEAK`.**")
        created = None
        try:
            if not self.manager.nodes_available():
                return await self.reply(ctx, f"**{E.cross} The music server is currently unavailable. Please try again later.**")
            player = self.manager.player(ctx.guild)
            if player is None:
                player = created = await self.manager.connect(channel, ctx.channel)
            elif player.channel and player.channel.id != channel.id:
                return await self.reply(ctx, f"**{E.warn} I'm already connected to a different voice channel.**")
            else:
                player.data.text_channel_id = ctx.channel.id
            position = len(player.tracks) + (1 if player.current is not None else 0)
            engine = None if query.startswith(("http://", "https://")) else await self.manager.user_engine(ctx.author.id)
            try:
                result = await self.manager.search(query, ctx.author, engine, player=player, fallback=True)
            except Exception:
                result = None
            if result is None or not result.tracks:
                return await self.reply(ctx, f'**{E.cross} No result was found for "{query}"**')
            if result.is_playlist:
                await self.manager.enqueue(player, result.tracks)
                return await self.reply(ctx, f"**{E.check} Queued `{len(result.tracks)}` tracks from `{result.playlist_name}`**")
            track = result.tracks[0]
            await self.manager.enqueue(player, track)
            if position == 0:
                return await ctx.reply(view=card(*added_blocks(track, position, ctx.author)))
            view = TrackAddedView(player, ctx.author, track, position)
            view.message = await ctx.reply(view=view)
        except Exception as error:
            logger.error("MUSIC", f"Error in play command: {error}")
            unreachable = "fetch failed" in str(error) or isinstance(error, asyncio.TimeoutError)
            reason = "The music server is currently unreachable. Please try again or contact support." if unreachable else f"An error occurred while playing: {error}"
            await self.reply(ctx, f"**{E.cross} {reason}**")
            if created is not None and created.current is None:  # never end a session others are using
                await self.manager.destroy(created)

    async def play_slash_flow(self, ctx: commands.Context, song: str) -> None:
        await ctx.defer()
        channel = self.voice_channel(ctx.author)
        if channel is None:
            return await self.reply(ctx, f"**{E.warn} You need to be in a voice channel first.**")
        if self.missing_guild_perms(ctx.guild, ("Connect", "Speak")):
            return await self.reply(ctx, f"**{E.warn} I don't have enough permissions! Please give me `CONNECT` and `SPEAK`.**")
        try:
            if not self.manager.nodes_available():
                return await self.reply(ctx, f"**{E.cross} The music server is currently unavailable. Please try again later.**")
            player = self.manager.player(ctx.guild)
            if player is None:
                player = await self.manager.connect(channel, ctx.channel)
            else:
                if player.channel and player.channel.id != channel.id:
                    return await self.reply(ctx, f"**{E.warn} I'm already connected to a different voice channel.**")
                player.data.text_channel_id = ctx.channel.id
            query = clean_query(song)
            engine = None if query.startswith(("http://", "https://")) else await self.manager.user_engine(ctx.author.id)
            try:
                result = await self.manager.search(query, ctx.author, engine, player=player, fallback=True)
            except Exception:
                result = None
            if result is None or not result.tracks:
                return await self.reply(ctx, f'**{E.cross} No results found for "{query}"**')
            position = len(player.tracks) + (1 if player.current is not None else 0)
            if result.is_playlist:
                await self.manager.enqueue(player, result.tracks)
                return await self.reply(ctx, f"**{E.check} Queued `{len(result.tracks)}` tracks from `{result.playlist_name}`**")
            track = result.tracks[0]
            await self.manager.enqueue(player, track)
            if position == 0:
                return await ctx.reply(view=card(*added_blocks(track, position, ctx.author, slash=True)))
            view = TrackAddedView(player, ctx.author, track, position, slash=True)
            view.message = await ctx.reply(view=view)
        except Exception as error:
            logger.error("MUSIC", f"Error in slash play command: {error}")
            unreachable = "fetch failed" in str(error) or isinstance(error, asyncio.TimeoutError)
            reason = "The music server is currently unreachable. Please try again or contact support." if unreachable else f"An error occurred: {error}"
            await self.reply(ctx, f"**{E.cross} {reason}**")

    async def search_prefix(self, ctx: commands.Context, args: list) -> None:
        if not args:
            prefix = await self.prefix(ctx)
            return await self.reply(ctx, f"**{E.dot} Usage** `:` `{prefix}search <song name>`\n**{E.dot} Example** `:` `{prefix}search imagine dragons believer`")
        await self.run_search(ctx, " ".join(args))

    async def run_search(self, ctx: commands.Context, query: str) -> None:
        await ctx.defer()
        if not self.manager.nodes_available():
            return await self.reply(ctx, f"**{E.cross} No music node available**")
        engine = await self.manager.user_engine(ctx.author.id)
        player = self.manager.player(ctx.guild) or await self.manager.connect(self.voice_channel(ctx.author), ctx.channel)
        songs = (await self.manager.search(query, ctx.author, engine)).tracks
        if not songs and engine != "ytsearch":
            songs = (await self.manager.search(query, ctx.author, "ytsearch")).tracks
        if not songs:
            return await self.reply(ctx, f"**{E.cross} No results found for `{query}`**")
        view = SearchView(self.manager, player, ctx.author, songs, query, engine, slash=ctx.interaction is not None)
        view.message = await ctx.reply(view=view)

    async def pause_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.cross} Play a song first!**")
        if player.paused:
            return await self.reply(ctx, f"**{E.info} The player is already paused.**")
        await self.manager.set_paused(player, True)
        song = player.current
        await self.reply(ctx, f"**{E.check} Paused [{song.title}]({song.uri})**")

    async def resume_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        song = player.current
        if song is None:
            return await self.send(ctx, f"**{E.cross} Play a song first.**")
        if not player.paused:
            return await self.reply(ctx, f"**{E.warn} The player is already resumed.**")
        await self.manager.set_paused(player, False)
        await self.reply(ctx, f"**{E.resume} Resumed [{song.title}]({song.uri})**")

    async def skip_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.warn} Play a song first.**")
        track = player.current
        await player.skip(force=True)
        await self.reply(ctx, f"**{E.check} Skipped [{track.title}]({track.uri})**")

    async def forceskip_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.cross} Play a song first.**")
        song = player.current
        await player.skip(force=True)
        await self.reply(ctx, f"**{E.check} Skipped [{song.title}]({song.uri})**")

    async def skipto_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.cross} Play a song first!**")
        position = js_number(args[0]) if args else None
        if position is None or position < 1 or position > len(player.tracks):
            return await self.reply(ctx, f"**{E.warn} Please provide a valid position**\n**Valid range** `:` `1-{len(player.tracks)}`")
        if not position.is_integer():
            return await self.reply(ctx, f"**{E.cross} Could not find song at position `{js_str(position)}`**")
        index = int(position) - 1
        target = player.tracks[index]
        player.tracks.drop_first(index)
        await player.skip(force=True)
        await self.reply(ctx, f"**{E.check} Skipped to `{target.title}`**")

    async def previous_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if not player.data.history:
            return await self.reply(ctx, f"**{E.info} No previous songs in history.**")
        try:
            track = await self.manager.play_previous(player, ctx.author)
        except Exception as error:
            logger.error("MUSIC", f"Error playing previous track: {error}")
            return await self.reply(ctx, f"**{E.cross} Failed to play previous track.**")
        if track is None:
            return await self.reply(ctx, f"**{E.cross} Could not find the previous track.**")
        await self.reply(ctx, f"**{E.check} Playing previous song: [{track.title}]({track.uri})**")

    async def stop_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.cross} Play a song first!**")
        await self.manager.stop(player)
        await asyncio.sleep(0.5)
        await self.reply(ctx, f"**{E.stopped} Stopped the music**")

    async def replay_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.warn} Play a song first.**")
        track = player.current
        try:
            await player.seek(0)
        except Exception as error:
            logger.error("MUSIC", f"Error replaying track: {error}")
            return await self.reply(ctx, f"**{E.cross} Failed to replay the track.**")
        await self.reply(ctx, f"**{E.check} Replaying [{track.title}]({track.uri})**")

    async def seek_prefix(self, ctx: commands.Context, args: list) -> None:
        if not args:
            return await self.reply(ctx, f"{E.info} **Seek Command !**", SEP, f"{E.blank}{E.wickarrow} **Usage:** `seek <time>`\n{E.blank}{E.wickarrow} **Example:** `seek 1:30`")
        await self.seek_flow(ctx, args[0])

    async def seek_flow(self, ctx: commands.Context, value: str) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.warn} Play a song first.**")
        target = parse_seek(value)
        if target is None or target < 0:
            return await self.send(ctx, f"**{E.warn} Invalid time format. Examples: `40`, `1:30`, `10s`, `1m`**")
        target = int(target)
        song = player.current
        duration = song.length or 0
        if target > duration:
            return await self.reply(ctx, f"**{E.warn} Out of Bounds**\n{E.blank}{E.wickarrow} Song Duration: ` {convert_time(duration)} `")
        action = "Forwarded" if target > player.position else "Rewound"
        await player.seek(target)
        await self.reply(
            ctx,
            f"**Successfully {action}!**\n"
            f"{E.blank}{E.wickarrow} Track: [**{song.title[:45]}**]({song.uri})\n"
            f"{E.blank}{E.wickarrow} Position: ` {convert_time(target)} / {convert_time(duration)} `",
        )

    async def forward_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.warn} Play a song first.**")
        duration = player.current.length or 0
        seconds = 10
        if args:
            seconds = js_parse_int(args[0])
            if seconds is None or seconds <= 0:
                prefix = await self.prefix(ctx)
                return await self.reply(ctx, f"**{E.cross} Usage:** `{prefix}forward [seconds]`\n**Example:** `{prefix}forward 30` - Fastforward 30 seconds")
        target = player.position + seconds * 1000
        if target >= duration:
            await self.reply(ctx, f"**{E.warn} Cannot fast forward beyond the song duration.**\n**{E.info} Skipping to next song instead...**")
            return await player.skip(force=True)
        try:
            await player.seek(target)
        except Exception as error:
            logger.error("MUSIC", f"Error fast forwarding: {error}")
            return await self.reply(ctx, f"**{E.cross} Failed to fast forward the track.**")
        await self.reply(ctx, f"**{E.check} Fast forwarded `{seconds}s` to `{format_clock(target)}`**")

    async def rewind_prefix(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.warn} Play a song first.**")
        seconds = 10
        if args:
            seconds = js_parse_int(args[0])
            if seconds is None or seconds <= 0:
                prefix = await self.prefix(ctx)
                return await self.reply(ctx, f"**{E.cross} Usage** `:` `{prefix}rewind [seconds]`\n**{E.dot} Example** `:` `{prefix}rewind 30` - Rewind 30 seconds")
        await self.rewind_apply(ctx, player, seconds)

    async def rewind_slash_flow(self, ctx: commands.Context, seconds: Optional[int]) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.warn} Play a song first.**")
        await self.rewind_apply(ctx, player, seconds or 10)

    async def rewind_apply(self, ctx: commands.Context, player: MusicPlayer, seconds: int) -> None:
        target = max(0, player.position - seconds * 1000)
        try:
            await player.seek(target)
        except Exception as error:
            logger.error("MUSIC", f"Error rewinding: {error}")
            return await self.reply(ctx, f"**{E.cross} Failed to rewind the track.**")
        await self.reply(ctx, f"**{E.check} Rewound `{seconds}s` to `{format_clock(target)}`**")

    async def speed_prefix(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.warn} Play a song first.**")
        current = js_str(player.data.speed)
        if not args:
            prompt = await self.reply(ctx, *speed_info(current), SEP, f"**{E.dot} Send a message with your desired speed** `:` `0.5x`, `1.5x`, `2.0x`, etc.")
            try:
                reply = await self.bot.wait_for("message", timeout=30, check=lambda m: m.author.id == ctx.author.id and m.channel.id == ctx.channel.id)
            except asyncio.TimeoutError:
                if prompt is not None:
                    try:
                        await prompt.edit(view=card(f"**{E.info} Speed change timed out.**"))
                    except discord.HTTPException:
                        pass
                return
            speed = js_parse_float(reply.content.lower().replace("x", "", 1).strip())
            if speed is None or speed < 0.25 or speed > 3:
                await reply.reply(view=card(f"**{E.cross} Invalid speed value**\n**Valid range** `:` `0.25x - 3.0x`\n**Examples** `:` `0.5`, `1.5`, `2.0`"))
                return
            try:
                await player.apply_speed(speed)
                await reply.reply(view=card(f"**{E.check} Playback speed set to `{js_str(speed)}x`**"))
                if prompt is not None:
                    try:
                        await prompt.delete()
                    except discord.HTTPException:
                        pass
            except Exception as error:
                logger.error("MUSIC", f"Error setting speed: {error}")
                await reply.reply(view=card(f"**{E.cross} Failed to change playback speed.**"))
            return
        speed = js_parse_float(args[0])
        if speed is None or speed < 0.25 or speed > 3:
            prefix = await self.prefix(ctx)
            return await self.reply(
                ctx,
                f"**{E.cross} Invalid speed value**\n**Usage** `:` `{prefix}speed [0.25-3.0]`\n"
                f"**Examples** `:` `{prefix}speed 0.5` (slow) | `{prefix}speed 1.5` (fast)\n**Current speed** `:` `{current}x`",
            )
        await self.speed_apply(ctx, player, speed)

    async def speed_slash_flow(self, ctx: commands.Context, speed: Optional[float]) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.warn} Play a song first.**")
        if speed is None:
            return await self.reply(ctx, *speed_info(js_str(player.data.speed)))
        if speed < 0.25 or speed > 3:
            return await self.reply(ctx, f"**{E.cross} Invalid speed value**\n**Valid range** `:` `0.25x - 3.0x`")
        await self.speed_apply(ctx, player, speed)

    async def speed_apply(self, ctx: commands.Context, player: MusicPlayer, speed: float) -> None:
        try:
            await player.apply_speed(speed)
        except Exception as error:
            logger.error("MUSIC", f"Error setting speed: {error}")
            return await self.reply(ctx, f"**{E.cross} Failed to change playback speed.**")
        await self.reply(ctx, f"**{E.check} Playback speed set to `{js_str(speed)}x`**")

    async def volume_prefix(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.warn} Play a song first.**")
        if args:
            volume = js_number(args[0])
            if volume is None or volume < 0 or volume > 100:
                prefix = await self.prefix(ctx)
                return await self.reply(ctx, f"**{E.cross} Usage** `:` `{prefix}volume [0-100]`\n{E.wickarrow} **__Current Volume__ :** `{player.volume}%`")
            await player.set_volume(int(volume))
            await asyncio.sleep(0.5)
            return await self.reply(ctx, f"**Volume !**\n{E.blank}{E.wickarrow} **Volume Updated :** `{js_str(volume)}%`")
        view = VolumeView(self.manager, ctx.guild, ctx.author)
        view.message = await ctx.reply(view=view)

    async def volume_slash_flow(self, ctx: commands.Context, amount: Optional[int]) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.warn} Play a song first.**")
        if amount is None:
            return await self.reply(ctx, f"**Volume !**\n{E.blank}{E.wickarrow} **Current Volume : `{player.volume}%`**")
        if amount < 0 or amount > 100:
            return await self.reply(ctx, f"**{E.cross} Volume must be between 0 and 100.**")
        await player.set_volume(amount)
        await self.reply(ctx, f"**Volume !**\n{E.blank}{E.wickarrow} **Volume Updated : `{amount}%`**")

    async def loop_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.cross} Play a song first.**")
        action = args[0].lower() if args else ""
        if action in ("disable", "off"):
            player.data.loop = "none"
            return await ctx.reply(view=LoopView.final("none"))
        if action == "enable":
            mode = args[1].lower() if len(args) > 1 else ""
            if mode in ("track", "queue"):
                player.data.loop = mode
                return await ctx.reply(view=LoopView.final(mode))
            view = LoopView(player, ctx.author, step=2)
            view.message = await ctx.reply(view=view)
            return
        view = LoopView(player, ctx.author)
        view.message = await ctx.reply(view=view)

    async def shuffle_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.cross} Play a song first.**")
        player.tracks.shuffle()
        await self.reply(ctx, f"**{E.check} Shuffled the queue.**")

    async def autoplay_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        player.data.autoplay = not player.data.autoplay
        await self.reply(ctx, f"**{E.autoplay} Autoplay has been `{'Enabled' if player.data.autoplay else 'Disabled'}`.**")

    async def filter_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.warn} There is no song currently playing.**")
        view = FilterView(player, ctx.author, await self.prefix(ctx))
        if ctx.interaction is not None:
            view.message = await ctx.reply(view=view)
        else:
            view.message = await ctx.channel.send(view=view)

    async def nowplaying_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.cross} Nothing is playing right now.**")
        track = player.current
        message = await ctx.reply(view=now_playing_card(player, track))
        if message is not None:
            # One live message per player; a newer one takes over.
            player.data.schedule("nowplaying", self._live_now_playing(player, track, message))

    @staticmethod
    async def _live_now_playing(player: MusicPlayer, track, message) -> None:
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            await asyncio.sleep(5)
            current = player.current
            if player.data.closed or current is None or current.identifier != track.identifier or player.paused:
                return
            try:
                await message.edit(view=now_playing_card(player, track))
            except discord.HTTPException:
                return

    async def lyrics_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player is None or player.current is None:
            return await self.reply(ctx, f"**{E.cross} No song is currently playing.**")
        track = player.current
        message = await self.reply(ctx, f"**{E.lyrics} Searching for lyrics...**")
        result = await self.manager.lyrics.fetch(track.title, track.author)
        if message is None:
            return
        if result is None:
            return await message.edit(view=card(f"**{E.cross} No lyrics found for `{track.title}` by `{track.author}`**"))
        view = LyricsView(self.manager, player, ctx.author, track, result)
        view.message = message
        await message.edit(view=view)

    async def grab_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.cross} Play a song first.**")
        song = player.current
        await self.reply(ctx, f"**{E.check} Sent current song info to your DM.**")
        try:
            await ctx.author.send(view=card(
                f"**{E.check} [{song.title}]({song.uri})**", SEP,
                track_block([
                    f"**{E.info} Duration:** `{convert_time(song.length)}`",
                    f"**{E.info} Author:** `{clean_author(song.author, default='Unknown')}`",
                ], song.artwork),
                SEP,
                discord.ui.ActionRow(discord.ui.Button(label="Song URL", url=song.uri)),
            ))
        except (discord.HTTPException, TypeError, ValueError):
            pass

    async def history_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        history = list(player.data.history)
        if not history:
            return await self.reply(ctx, f"**{E.info} No songs in history yet.**\n**{E.info} Songs will appear here after they finish playing.**")

        def page(number: int) -> list:
            start = number * 10
            lines = "\n".join(
                f"**`{start + i}` | [{item['title'][:40] + '...' if len(item['title']) > 40 else item['title']}]({item['uri']})**"
                for i, item in enumerate(history[start:start + 10])
            )
            return [f"**{E.info} Recently Played Songs**", SEP, lines]

        total = -(-len(history) // 10)
        if total == 1:
            return await self.reply(ctx, *page(0))
        view = PagedView(ctx.author, page, total, time=120, deny=f"**{E.cross} Only {ctx.author.name} can use this button.**")
        view.message = await ctx.reply(view=view)

    async def queue_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.cross} Nothing is playing right now.**")
        current = player.current
        tracks = list(player.tracks)

        def page(number: int) -> list:
            start = number * 10
            lines = "\n".join(
                f"**`{start + i + 1}` | [{t.title}]({t.uri}) - `{convert_time(t.length)}`**"
                for i, t in enumerate(tracks[start:start + 10])
            )
            return [
                f"### {E.info} Music Queue", SEP,
                f"**`0` | [{current.title}]({current.uri}) - `{convert_time(current.length or 0)}`**",
                (SEP, lines) if lines else None,
            ]

        if len(tracks) <= 10:
            return await self.send(ctx, *page(0))
        view = PagedView(ctx.author, page, -(-len(tracks) // 10), idle=20, close_style=SECONDARY, deny=f"**{E.cross} Only {ctx.author.name} can use these buttons!**")
        if ctx.interaction is not None:
            view.message = await ctx.reply(view=view)
        else:
            view.message = await ctx.channel.send(view=view)

    async def remove_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.cross} Play a song first!**")
        if args:
            position = js_number(args[0])
            # Numbered as the queue command shows them; 0 is the current track.
            if position is None or not position.is_integer() or not 1 <= position <= len(player.tracks):
                return await self.reply(ctx, f"**{E.info} Invalid position** `:` `{args[0]}`\n**{E.info} Total songs in queue** `:` `{len(player.tracks)}`")
            song = player.tracks.pop(int(position) - 1)
            return await self.reply(ctx, f"**{E.check} Removed [{song.title}]({song.uri})**")
        if not player.tracks:
            return await self.reply(ctx, f"**{E.info} The queue is empty.**")
        view = QueueRemovalView(player, ctx.author)
        view.message = await ctx.reply(view=view)

    async def clearqueue_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.cross} Play a song first.**")
        player.tracks.clear()
        await self.reply(ctx, f"**{E.check} Removed all songs from the queue.**")

    async def join_flow(self, ctx: commands.Context, args: list) -> None:
        slash = ctx.interaction is not None
        if not slash and not ctx.channel.permissions_for(ctx.guild.me).send_messages:
            try:
                await ctx.author.send(view=V2.simple(f"I don't have permission to send messages in <#{ctx.channel.id}> in **{ctx.guild.name}**"))
            except discord.HTTPException:
                pass
            return
        output = self.reply if slash else self.send
        channel = self.voice_channel(ctx.author)
        player = self.manager.player(ctx.guild)
        if player is not None:
            return await output(ctx, f"**{E.warn} I'm already connected to <#{player.channel.id if player.channel else ''}>**")
        if self.missing_guild_perms(ctx.guild, ("Speak", "Connect")):
            return await output(ctx, f"**{E.warn} I don't have enough permissions to execute this command! Please give me permission `CONNECT` or `SPEAK`.**")
        await self.manager.connect(channel, ctx.channel, JOIN_VOLUME)
        await self.reply(ctx, f"**{E.check} Joined <#{channel.id}> and bound to <#{ctx.channel.id}>**")

    async def leave_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player is None:
            return await self.send(ctx, f"**{E.cross} I'm not in any voice channel!**")
        always_on = await self.manager.db.get_247(ctx.guild.id)
        await self.manager.destroy(player)
        if always_on:
            return await self.reply(ctx, f"**{E.check} Left the voice channel.**\n**{E.info} 247 mode is active - I'll rejoin automatically.**")
        await self.reply(ctx, f"**{E.check} Left the voice channel.**")

    async def move_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        channel = self.voice_channel(ctx.author)
        if player is None:
            if self.missing_guild_perms(ctx.guild, ("Speak", "Connect")):
                return await self.reply(ctx, f"**{E.warn} I don't have enough permissions to execute this command! Please give me permission `CONNECT` or `SPEAK`.**")
            try:
                await self.manager.connect(channel, ctx.channel, JOIN_VOLUME)
            except MusicError:
                raise  # run() shows its message
            except Exception as error:
                logger.error("MUSIC", f"Move join error: {error}")
                return await self.reply(ctx, f"**{E.warn} An error occurred while joining the channel.**")
            return await self.reply(ctx, f"**{E.check} Joined <#{channel.id}> and bound to <#{ctx.channel.id}>**")
        if player.channel and player.channel.id == channel.id:
            return await self.reply(ctx, f"**{E.warn} I am already in your voice channel.**")
        try:
            await player.move_to(channel, self_deaf=True)
            updated = False
            if await self.manager.db.get_247(ctx.guild.id):
                await self.manager.db.set_247(ctx.guild.id, ctx.channel.id, channel.id)
                updated = True
        except Exception as error:
            logger.error("MUSIC", f"Move error: {error}")
            return await self.reply(ctx, f"**{E.warn} An error occurred while moving.**")
        self.manager.spawn(self.manager.refresh_status(player))
        if updated:
            return await self.reply(ctx, f"**{E.check} Moved to <#{channel.id}>**\n**{E.info} Updated 247 mode to this channel**")
        await self.reply(ctx, f"**{E.check} Moved to <#{channel.id}>**")

    async def forcefix_flow(self, ctx: commands.Context, args: list) -> None:
        channel = self.voice_channel(ctx.author)
        message = await self.reply(ctx, f"**{E.load} Force Fixing Music Bot**", SEP, "Please wait while the music bot is being fixed...")
        guild = ctx.guild
        existing = self.manager.player(guild)
        if existing is not None:
            try:
                await self.manager.destroy(existing)
            except Exception:
                pass
        try:
            if guild.me.voice and guild.me.voice.channel:
                await guild.change_voice_state(channel=None)
        except Exception:
            pass
        await asyncio.sleep(3)
        try:
            await self.manager.connect(channel, ctx.channel)
        except Exception as error:
            logger.error("MUSIC", f"Could not rejoin voice channel: {error}")
            if message is not None:
                await message.edit(view=card(f"**{E.cross} Could not rejoin your voice channel**", SEP, str(error)))
            return
        try:
            route = discord.http.Route("PATCH", "/guilds/{guild_id}/voice-states/{user_id}", guild_id=guild.id, user_id=self.bot.user.id)
            await self.bot.http.request(route, json={"channel_id": str(channel.id), "suppress": False, "request_to_speak_timestamp": None})
        except Exception:
            pass
        if message is not None:
            await message.edit(view=card(
                f"**{E.check} Music Bot Fixed**", SEP,
                "Music bot has been force fixed using `full` action!",
                f"-# Action: full | Fixed by {ctx.author.name}",
            ))

    async def leavecleanup_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.cross} Nothing is playing right now.**")
        if not player.tracks:
            return await self.reply(ctx, f"**{E.info} The queue is empty.**")
        channel = self.voice_channel(ctx.author)
        if channel is None:
            return await self.reply(ctx, f"**{E.cross} You need to be in a voice channel!**")
        present = {member.id for member in channel.members}
        positions = [i for i, track in enumerate(player.tracks) if requester_id(track) and requester_id(track) not in present]
        removed = player.tracks.remove_many(positions)
        if not removed:
            return await self.reply(ctx, f"**{E.info} No songs found from users who left the voice channel.**")
        users = {requester_id(track) for track in removed}
        await self.reply(
            ctx, f"**{E.check} Leave Cleanup Complete**", SEP,
            f"Removed `{len(removed)}` track{'s' if len(removed) != 1 else ''} of `{len(users)}` user{'s' if len(users) != 1 else ''}.",
        )

    async def sleep_prefix(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.send(ctx, f"**{E.cross} No music playing.**")
        prefix = await self.prefix(ctx)
        state = player.data
        value = args[0] if args else None
        timer = state.tasks.get("sleep")
        active = timer is not None and not timer.done()
        if active and value != "cancel":
            return await self.reply(ctx, f"**{E.info} Timer already active**\n\n**{E.dot} Time left** `:` `{minutes_left(state.sleep_end)}m`\n**{E.dot} Cancel** `:` `{prefix}sleeptimer cancel`")
        if value == "cancel":
            if not active:
                return await self.reply(ctx, f"**{E.cross} No active timer.**")
            timer.cancel()
            state.tasks.pop("sleep", None)
            return await self.reply(ctx, f"**{E.check} Timer cancelled.**")
        if not value:
            return await self.reply(
                ctx,
                f"**{E.info} Sleep Timer**\n\n**{E.dot} Usage** `:` `{prefix}sleeptimer [time]`\n**{E.dot} Examples** `:`\n"
                f"  `{prefix}sleeptimer 30m` `{prefix}sleeptimer 1h`\n**{E.dot} Cancel** `:` `{prefix}sleeptimer cancel`",
            )
        minutes = parse_sleep(value)
        if not minutes or minutes < 1 or minutes > 180:
            return await self.reply(ctx, f"**{E.cross} Invalid duration**\n\nUse: `30m`, `1h`, `45m` (1-180 min)")
        if not self.can_disconnect(ctx.author):
            return await self.reply(ctx, f"**{E.cross} I need the `Move Members` permission to disconnect you.**")
        end = time.time() + minutes * 60
        self.arm_sleep(player, ctx.author, minutes, end)
        await self.reply(
            ctx, f"**{E.check} Timer Set**", SEP,
            f"**{E.dot} Duration** `:` `{minutes}m`\n**{E.dot} Ends** `:` <t:{int(end)}:t>\n"
            f"**{E.dot} Action** `:` Disconnect from VC\n\nCancel: `{prefix}sleeptimer cancel`",
        )

    async def sleep_slash_flow(self, ctx: commands.Context, value: str) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.cross} No music playing.**")
        state = player.data
        timer = state.tasks.get("sleep")
        if value == "cancel":
            if timer is None:
                return await self.reply(ctx, f"**{E.cross} No active timer.**")
            timer.cancel()
            state.tasks.pop("sleep", None)
            return await self.reply(ctx, f"**{E.check} Timer cancelled.**")
        minutes = parse_sleep(value)
        if not minutes or minutes < 1 or minutes > 180:
            return await self.reply(ctx, f"**{E.cross} Invalid duration**\n\nUse: `30m`, `1h`, `45m` (1-180 min)")
        if not self.can_disconnect(ctx.author):
            return await self.reply(ctx, f"**{E.cross} I need the `Move Members` permission to disconnect you.**")
        end = time.time() + minutes * 60
        self.arm_sleep(player, ctx.author, minutes, end)
        await self.reply(
            ctx, f"**{E.check} Timer Set**", SEP,
            f"**{E.dot} Duration** `:` `{minutes}m`\n**{E.dot} Ends** `:` <t:{int(end)}:t>\n**{E.dot} Action** `:` Disconnect from VC",
        )

    def can_disconnect(self, member: discord.Member) -> bool:
        channel = self.voice_channel(member)
        return channel is not None and channel.permissions_for(member.guild.me).move_members

    def arm_sleep(self, player: MusicPlayer, user: discord.Member, minutes: int, end: float) -> None:
        player.data.sleep_end = end
        player.data.schedule("sleep", self._sleep_fire(player, user, minutes * 60))  # replaces a running timer

    async def _sleep_fire(self, player: MusicPlayer, user: discord.Member, delay: int) -> None:
        await asyncio.sleep(delay)
        try:
            member = user.guild.get_member(user.id)
            if member is not None and member.voice is not None and member.voice.channel is not None:
                await member.move_to(None, reason="Sleep timer ended")
                await self.manager.send(player, card(f"**{E.info} Timer ended - {member.mention} disconnected.**"))
        except Exception as error:
            logger.error("MUSIC", f"Sleep timer error: {error}")

    async def similar_flow(self, ctx: commands.Context, args: list) -> None:
        await ctx.defer()
        player = self.manager.player(ctx.guild)
        if player is None or player.current is None:
            return await self.reply(ctx, f"**{E.cross} No music currently playing**")
        engine = await self.manager.user_engine(ctx.author.id)
        current = player.current
        tracks = (await self.manager.search(f"{current.title} {current.author}", ctx.author, engine)).tracks
        if not tracks:
            return await self.reply(ctx, f"**{E.cross} No similar songs found using `{engine}`**")
        view = SimilarView(self.manager, player, ctx.author, tracks, current.title, slash=ctx.interaction is not None)
        view.message = await ctx.reply(view=view)

    async def artistradio_prefix(self, ctx: commands.Context, args: list) -> None:
        artist = " ".join(args)
        if not artist:
            prefix = await self.prefix(ctx)
            return await self.reply(ctx, f"**{E.warn} Please provide an artist name.**\nExample: `{prefix}artistradio Imagine Dragons`")
        await self.artist_radio(ctx, artist)

    async def artist_radio(self, ctx: commands.Context, artist: str) -> None:
        slash = ctx.interaction is not None
        if slash:
            await ctx.defer()
        holder: dict = {}

        async def status(content: str, error: bool = False):
            view = card(f"**{E.cross if error else E.info} {content}**")
            if slash:
                return await ctx.interaction.edit_original_response(view=view)
            if holder.get("message") is not None:
                return await holder["message"].edit(view=view)
            holder["message"] = await ctx.reply(view=view)
            return holder["message"]

        lastfm = self.manager.lastfm
        try:
            await status(f"Searching for **{artist}**...")
            found = await lastfm.search_artist(artist)
            if not found:
                return await status(f"Could not find any artist named **{artist}**.", True)
            name = found["name"]
            if name.lower() != artist.lower():
                await status(f"Found artist **{name}**. Searching for similar artists...")
            else:
                await status(f"Searching for artists similar to **{name}**...")
            similar = await lastfm.similar_artists(name, 10)
            if not similar:
                return await status(f"Could not find any artists similar to **{name}**.", True)
            originals = await lastfm.top_tracks(name, 5)
            pool = []
            for other in similar[:5]:
                pool += await lastfm.top_tracks(other, 2)
            random.shuffle(pool)
            if not originals[:2] + pool[:3]:
                return await status("Could not find any tracks for the radio.", True)
            player = self.manager.player(ctx.guild) or await self.manager.connect(self.voice_channel(ctx.author), ctx.channel)
            engine = await self.manager.user_engine(ctx.author.id)
            own = from_similar = 0
            await status(f"Resolving tracks for **{name} Radio**...")
            for item in originals[:3]:
                result = await self.manager.search(f"{item['author']} {item['title']}", ctx.author, engine, fallback=True)
                if result.tracks:
                    player.tracks.add(result.tracks[0])
                    own += 1
            for item in pool:
                if own + from_similar >= 5:
                    break
                result = await self.manager.search(f"{item['author']} {item['title']}", ctx.author, engine, fallback=True)
                if result.tracks:
                    player.tracks.add(result.tracks[0])
                    from_similar += 1
            player.data.autoplay = True
            if own + from_similar == 0:
                return await status("Found recommendations but could not resolve them to playable tracks.", True)
            if player.current is None:
                await self.manager.play_next(player)
            final = card(
                f"### {E.check} **{name} Radio** Started!\n> Queued **{own}** tracks from **{name}** and **{from_similar}** "
                f"from similar artists like {', '.join(similar[:2])}."
            )
            if slash:
                await ctx.interaction.edit_original_response(view=final)
            else:
                await ctx.reply(view=final)
        except Exception as error:
            logger.error("MUSIC", f"Artist radio error: {error}")
            await status(f"An error occurred: {error}", True)

    async def mood_flow(self, ctx: commands.Context, args: list) -> None:
        async def start(tag: str, label: str, keyword: str, message) -> None:
            await self.start_mood(ctx, tag, label, keyword, message)

        view = MoodView(ctx.author, start)
        view.message = await ctx.reply(view=view)

    async def start_mood(self, ctx: commands.Context, tag: str, label: str, keyword: str, message) -> None:
        async def status(content: str, error: bool = False) -> None:
            await message.edit(view=card(f"**{E.cross if error else E.info} {content}**"))

        try:
            await status(f"Fetching **{label}** tracks...")
            tracks = await self.manager.lastfm.top_tracks_by_tag(tag, 20)
            if not tracks:
                return await status(f"Could not find any tracks for: **{label}**.", True)
            random.shuffle(tracks)
            player = self.manager.player(ctx.guild) or await self.manager.connect(self.voice_channel(ctx.author), ctx.channel)
            engine = await self.manager.user_engine(ctx.author.id)
            queued = 0
            await status(f"Resolving tracks for **{label}** radio...")
            for item in tracks[:5]:
                result = await self.manager.search(f"{item['author']} {item['title']} {keyword}".strip(), ctx.author, engine, fallback=True)
                if result.tracks:
                    player.tracks.add(result.tracks[0])
                    queued += 1
            player.data.autoplay = True
            if queued == 0:
                return await status("Found mood tracks but could not resolve them to playable versions.", True)
            if player.current is None:
                await self.manager.play_next(player)
            await message.edit(view=card(f"### {E.check} **{label} Radio** Started!\n> Queued **{queued}** tracks matching your vibe."))
        except Exception as error:
            logger.error("MUSIC", f"Mood radio error: {error}")
            await status(f"An error occurred: {error}", True)

    async def like_flow(self, ctx: commands.Context, args: list) -> None:
        player = self.manager.player(ctx.guild)
        if player.current is None:
            return await self.reply(ctx, f"**{E.cross} Nothing is playing right now.**")
        song = player.current
        try:
            added = await self.manager.like(ctx.author.id, song)
        except Exception as error:
            logger.error("MUSIC", f"Like error: {error}")
            return await self.reply(ctx, f"**{E.cross} An error occurred while saving to favorites.**")
        if not added:
            return await self.reply(ctx, f"**{E.info} This song is already in your favorites!**")
        await self.reply(ctx, f"**{E.check} Added [{song.title}]({song.uri}) to your favorites!** ")

    async def likeall_flow(self, ctx: commands.Context, args: list) -> None:
        try:
            player = self.manager.player(ctx.guild)
            if player is None:
                return await self.reply(ctx, f"**{E.cross} There is no queue to add to favorites!**")
            tracks = [t for t in [player.current, *player.tracks] if t is not None]
            if not tracks:
                return await self.reply(ctx, f"**{E.cross} There are no songs in the queue!**")
            added, already = await self.manager.db.like_many(ctx.author.id, [song_from_track(t) for t in tracks if t.uri])
            description = ""
            if added:
                description += f"**{E.check} Added `{added}` songs to your favorites.**\n"
            if already:
                description += f"**{E.info} `{already}` songs were already in your favorites.**\n"
            await self.reply(ctx, description)
        except Exception as error:
            logger.error("MUSIC", f"Like all error: {error}")
            await self.reply(ctx, f"**{E.cross} An error occurred while adding songs to favorites!**")

    async def playliked_flow(self, ctx: commands.Context, args: list) -> None:
        try:
            if self.voice_channel(ctx.author) is None:
                return await self.reply(ctx, f"**{E.cross} You must be in a voice channel!**")
            songs = await self.manager.db.liked(ctx.author.id)
            if not songs:
                return await self.reply(ctx, f"**{E.info} You don't have any favorite songs to play!**")
            if not self.manager.nodes_available():
                return await self.reply(ctx, f"**{E.cross} The music server is currently unavailable. Please try again later.**")
            player = self.manager.player(ctx.guild)
            if player is None:
                try:
                    player = await self.manager.connect(self.voice_channel(ctx.author), ctx.channel)
                except MusicError as error:
                    return await self.reply(ctx, f"**{E.cross} {error}**")
                except Exception as error:
                    logger.error("MUSIC", f"Failed to create player: {error}")
                    return await self.reply(ctx, f"**{E.cross} Failed to connect to the music server. Please try again later.**")
            else:
                if player.channel is None or player.channel.id != self.voice_channel(ctx.author).id:
                    return await self.reply(ctx, f"**{E.cross} You must be in the same voice channel as the bot!**")
                player.data.text_channel_id = ctx.channel.id
            message = await self.reply(ctx, f"**{E.load} Loading {len(songs)} songs from your favorites...**")
            loaded = failed = 0
            for start in range(0, len(songs), 5):
                batch = songs[start:start + 5]
                results = await asyncio.gather(*(self.manager.search(song["url"] or song["title"], ctx.author) for song in batch), return_exceptions=True)
                for result in results:
                    if isinstance(result, Exception) or not result.tracks:
                        failed += 1
                    else:
                        player.tracks.add(result.tracks[0])
                        loaded += 1
                if start + 5 < len(songs) and message is not None:
                    await message.edit(view=card(f"**{E.load} Loaded `{min(start + 5, len(songs))}` songs out of `{len(songs)}`.**"))
            playing = player.current is not None
            if loaded and not playing:
                await self.manager.play_next(player)
            text_value = f"**{E.info} Loaded {loaded} songs from your favorites!**\n"
            if failed:
                text_value += f"**{E.warn} Failed to load {failed} songs**\n"
            if playing:
                text_value += f"**{E.info} Added to queue - will play after current tracks**"
            else:
                text_value += f"**{E.check} Now playing your favorites!**"
            if message is not None:
                await message.edit(view=card(text_value))
        except Exception as error:
            logger.error("MUSIC", f"Play liked error: {error}")
            await self.reply(ctx, f"**{E.cross} An error occurred while playing your favorites.**")

    async def showliked_flow(self, ctx: commands.Context, args: list) -> None:
        try:
            songs = await self.manager.db.liked(ctx.author.id)
            if not songs:
                return await self.reply(ctx, f"**{E.info} You don't have any favorite songs yet!**")

            def page(number: int) -> list:
                start = number * 10
                lines = "\n".join(
                    f"** `{start + i}` | {song['title']} - `{format_saved_duration(song['duration'])}`**"
                    for i, song in enumerate(songs[start:start + 10])
                )
                return [f"**{E.check} Tracks you added to liked songs :**", SEP, lines]

            total = -(-len(songs) // 10)
            if total == 1:
                return await self.reply(ctx, *page(0))
            view = PagedView(ctx.author, page, total, time=60)
            view.message = await ctx.reply(view=view)
        except Exception as error:
            logger.error("MUSIC", f"Show liked error: {error}")
            await self.reply(ctx, f"**{E.cross} An error occurred while fetching your favorites.**")

    async def unlike_flow(self, ctx: commands.Context, args: list) -> None:
        try:
            songs = await self.manager.db.liked(ctx.author.id)
            if not songs:
                return await self.reply(ctx, f"**{E.info} You don't have any favorite songs!**")
            view = FavouriteRemovalView(self.manager.db, ctx.author, songs)
            view.message = await ctx.reply(view=view)
        except Exception as error:
            logger.error("MUSIC", f"Unlike error: {error}")
            await self.reply(ctx, f"**{E.cross} An error occurred while removing from favorites.**")

    async def always_on_flow(self, ctx: commands.Context, args: list) -> None:
        try:
            voice = self.voice_channel(ctx.author)
            if voice is None:
                return await self.reply(ctx, f"### {E.warn} **Not in Voice Channel**", SEP, "You need to be in a voice channel to use this command.")
            player = self.manager.player(ctx.guild)
            if player is not None and player.channel and voice.id != player.channel.id:
                return await self.reply(ctx, f"### {E.warn} **Different Voice Channel**", SEP, "You need to be in the same voice channel as me to use this command.")
            action = args[0].lower() if args else ""
            if action == "enable":
                await self.manager.enable_247(voice, ctx.channel)
                return await self.reply(ctx, "247 Current Status: `Enabled`", SEP, f"-# Action Performed by {ctx.author.display_name}")
            if action == "disable":
                await self.manager.disable_247(ctx.guild)
                return await self.reply(ctx, "247 Current Status: `Disabled`", SEP, f"-# Action Performed by {ctx.author.display_name}")
            enabled = bool(await self.manager.db.get_247(ctx.guild.id))
            view = TwentyFourSevenView(self.manager, ctx.author, ctx.channel, enabled)
            view.message = await ctx.reply(view=view)
        except MusicError:
            raise  # run() shows its message
        except Exception as error:
            logger.error("MUSIC", f"Error in 247 command: {error}")
            await self.reply(ctx, f"### {E.cross} **Error Occurred**", SEP, "An error occurred while loading 247 settings. Please try again later.")

    async def source_flow(self, ctx: commands.Context, args: list) -> None:
        try:
            source = args[0] if args else None
            if source in SOURCES:
                await self.manager.db.set_source(ctx.author.id, source)
                return await self.reply(ctx, f"**{E.check} Your preferred music source has been set to `{SOURCES[source]}`**")
            view = SourceView(self.manager.db, ctx.author)
            view.message = await ctx.reply(view=view)
        except Exception as error:
            logger.error("MUSIC", f"Error in source command: {error}")
            await self.reply(ctx, f"**{E.cross} An error occurred while loading the source menu. Please try again.**")

    async def source_slash_flow(self, ctx: commands.Context, source: str) -> None:
        try:
            await self.manager.db.set_source(ctx.author.id, source)
            await self.reply(ctx, f"**{E.check} Your preferred music source has been set to `{SOURCES[source]}`**")
        except Exception as error:
            logger.error("MUSIC", f"Error in source slash command: {error}")
            await self.reply(ctx, f"**{E.cross} An error occurred while saving your preference. Please try again.**")

    @prefix_command("play", "p", help="Plays a song or playlist.")
    async def play_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "play", self.play_prefix, rest)

    @prefix_command("search", "find", help="Search for songs and artists and add them to queue")
    async def search_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "search", self.search_prefix, rest)

    @prefix_command("pause", help="Pause the currently playing music")
    async def pause_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "pause", self.pause_flow, rest)

    @prefix_command("resume", "r", help="Resume currently playing music")
    async def resume_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "resume", self.resume_flow, rest)

    @prefix_command("skip", "s", help="Skip the current song instantly.")
    async def skip_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "skip", self.skip_flow, rest)

    @prefix_command("forceskip", "fs", help="To force skip the current playing song.")
    async def forceskip_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "forceskip", self.forceskip_flow, rest)

    @prefix_command("skipto", "jump", help="Skip to a specific song in the queue")
    async def skipto_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "skipto", self.skipto_flow, rest)

    @prefix_command("previous", "back", "prev", help="Play the previous song from history")
    async def previous_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "previous", self.previous_flow, rest)

    @prefix_command("stop", help="Stops the music")
    async def stop_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "stop", self.stop_flow, rest)

    @prefix_command("replay", "restart", "rp", help="Replay the current song from the beginning")
    async def replay_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "replay", self.replay_flow, rest)

    @prefix_command("seek", help="Seek the currently playing song")
    async def seek_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "seek", self.seek_prefix, rest)

    @prefix_command("forward", "ff", "fastforward", help="Fast forward the current song by specified seconds")
    async def forward_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "forward", self.forward_flow, rest)

    @prefix_command("rewind", "rw", "backward", help="Rewind the current song by specified seconds")
    async def rewind_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "rewind", self.rewind_prefix, rest)

    @prefix_command("speed", "playback", "tempo", help="Change the playback speed of the current song")
    async def speed_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "speed", self.speed_prefix, rest)

    @prefix_command("volume", "v", "vol", help="Change volume of currently playing music")
    async def volume_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "volume", self.volume_prefix, rest)

    @prefix_command("loop", help="Toggle music loop")
    async def loop_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "loop", self.loop_flow, rest)

    @prefix_command("shuffle", help="Shuffle queue")
    async def shuffle_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "shuffle", self.shuffle_flow, rest)

    @prefix_command("autoplay", "ap", "auto", help="Toggle autoplay mode")
    async def autoplay_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "autoplay", self.autoplay_flow, rest)

    @prefix_command("filter", "eq", "filters", help="Sets the bot's sound filter.")
    async def filter_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "filter", self.filter_flow, rest)

    @prefix_command("nowplaying", help="Show the current playing song")
    async def nowplaying_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "nowplaying", self.nowplaying_flow, rest)

    @prefix_command("lyrics", "ly", "lyric", help="Display lyrics for the currently playing song")
    async def lyrics_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "lyrics", self.lyrics_flow, rest)

    @prefix_command("grab", "save", help="Grabs and sends you the song that is currently playing.")
    async def grab_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "grab", self.grab_flow, rest)

    @prefix_command("queue", "q", help="Show the server queue")
    async def queue_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "queue", self.queue_flow, rest)

    @prefix_command("remove", "rm", help="Remove tracks from the queue")
    async def remove_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "remove", self.remove_flow, rest)

    @prefix_command("clearqueue", "cq", "clearq", help="Removes all songs in the music queue.")
    async def clearqueue_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "clearqueue", self.clearqueue_flow, rest)

    @prefix_command("join", "j", help="Join voice channel")
    async def join_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "join", self.join_flow, rest)

    @prefix_command("leave", "dc", "disconnect", help="Leave voice channel")
    async def leave_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "leave", self.leave_flow, rest)

    @prefix_command("move", "mv", help="Move the bot to your current voice channel")
    async def move_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "move", self.move_flow, rest)

    @prefix_command("forcefix", "fix", help="Force fix music bot issues (not playing/not joining VC)")
    async def forcefix_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "forcefix", self.forcefix_flow, rest)

    @prefix_command("history", "played", "recent", help="Show the history of recently played songs")
    async def history_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "history", self.history_flow, rest)

    @prefix_command("leavecleanup", "lc", help="Removes absent user's songs from the queue")
    async def leavecleanup_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "leavecleanup", self.leavecleanup_flow, rest)

    @prefix_command("sleeptimer", help="Set a sleep timer to stop music after a duration")
    async def sleeptimer_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "sleeptimer", self.sleep_prefix, rest)

    @prefix_command("similar", "sim", "related", help="Get songs similar to currently playing track")
    async def similar_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "similar", self.similar_flow, rest)

    @prefix_command("artistradio", "radio", help="Starts a radio based on similar artists from Last.fm")
    async def artistradio_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "artistradio", self.artistradio_prefix, rest)

    @prefix_command("mood", "genre", "vibe", help="Play music based on your mood or genre")
    async def mood_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "mood", self.mood_flow, rest)

    @prefix_command("like", "fav", "favourite", "favorite", help="Add current song to your favorites")
    async def like_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "like", self.like_flow, rest)

    @prefix_command("likeall", "lall", "likequeue", help="Add all songs from the current queue to your favorites")
    async def likeall_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "likeall", self.likeall_flow, rest)

    @prefix_command("playliked", "pfav", "playfav", "playfavorites", help="Play your favorite songs")
    async def playliked_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "playliked", self.playliked_flow, rest)

    @prefix_command("showliked", "liked", "favorites", "favourites", help="Show your favorite songs")
    async def showliked_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "showliked", self.showliked_flow, rest)

    @prefix_command("unlike", "delfav", "removefav", "unliked", "deleteliked", help="Remove songs from your favorites")
    async def unlike_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "unlike", self.unlike_flow, rest)

    @prefix_command("247", "24/7", "alwayson", help="Enable or disable 24/7 mode to keep the bot in voice channel")
    async def always_on_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "247", self.always_on_flow, rest)

    @prefix_command("source", help="Set your preferred music source for searches")
    async def source_cmd(self, ctx, *, rest: str = ""):
        await self.run(ctx, "source", self.source_flow, rest)

    @music.command(name="play", description="Plays a song or playlist.")
    @app_commands.describe(song="Song name or URL to play")
    async def play_slash(self, interaction: discord.Interaction, song: str):
        await self.run_slash(interaction, "play", self.play_slash_flow, song)

    @play_slash.autocomplete("song")
    async def play_autocomplete(self, interaction: discord.Interaction, current: str) -> list:
        if not current or len(current) < 2 or is_url(current) or not self.manager.connected_nodes():
            return []
        try:
            engine = await self.manager.user_engine(interaction.user.id)
            result = await asyncio.wait_for(self.manager.search(current, interaction.user, engine), timeout=2.5)
        except Exception:
            return []
        choices = []
        for track in result.tracks[:25]:
            value = track.uri or track.identifier or f"{engine}:{track.title}"
            if len(value) > 100:  # Discord's limit; half a link finds nothing
                value = f"{track.title} {track.author}"
            choices.append(app_commands.Choice(name=f"{(track.title or 'Unknown')[:80]} - {(track.author or 'Unknown')[:15]}", value=value[:100]))
        return choices

    @music.command(name="search", description="Search for songs and artists and add them to queue")
    @app_commands.describe(song="The song you want to search for")
    async def search_slash(self, interaction: discord.Interaction, song: str):
        await self.run_slash(interaction, "search", self.run_search, song)

    @music.command(name="pause", description="Pause the currently playing music")
    async def pause_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "pause", self.pause_flow, [])

    @music.command(name="resume", description="Resume currently playing music")
    async def resume_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "resume", self.resume_flow, [])

    @music.command(name="skip", description="Skip the current song instantly.")
    async def skip_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "skip", self.skip_flow, [])

    @music.command(name="forceskip", description="To force skip the current playing song.")
    async def forceskip_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "forceskip", self.forceskip_flow, [])

    @music.command(name="skipto", description="Skip to a specific song in the queue")
    @app_commands.describe(position="Position in queue to skip to")
    async def skipto_slash(self, interaction: discord.Interaction, position: int):
        await self.run_slash(interaction, "skipto", self.skipto_flow, [str(position)])

    @music.command(name="previous", description="Play the previous song from history")
    async def previous_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "previous", self.previous_flow, [])

    @music.command(name="stop", description="Stops the music")
    async def stop_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "stop", self.stop_flow, [])

    @music.command(name="replay", description="Replay the current song from the beginning")
    async def replay_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "replay", self.replay_flow, [])

    @music.command(name="seek", description="Seek the currently playing song")
    @app_commands.describe(time="Time to seek to (e.g. 40, 1:30, 10s, 1m)")
    async def seek_slash(self, interaction: discord.Interaction, time: str):
        await self.run_slash(interaction, "seek", self.seek_flow, time)

    @music.command(name="forward", description="Fast forward the current song by specified seconds")
    @app_commands.describe(seconds="Seconds to fast-forward")
    async def forward_slash(self, interaction: discord.Interaction, seconds: Optional[int] = None):
        await self.run_slash(interaction, "forward", self.forward_flow, [str(seconds)] if seconds else [])

    @music.command(name="rewind", description="Rewind the current song by specified seconds")
    @app_commands.describe(seconds="Number of seconds to rewind (default: 10)")
    async def rewind_slash(self, interaction: discord.Interaction, seconds: Optional[int] = None):
        await self.run_slash(interaction, "rewind", self.rewind_slash_flow, seconds)

    @music.command(name="speed", description="Change the playback speed of the current song")
    @app_commands.describe(speed="Playback speed (0.25 - 3.0)")
    async def speed_slash(self, interaction: discord.Interaction, speed: Optional[float] = None):
        await self.run_slash(interaction, "speed", self.speed_slash_flow, speed)

    @music.command(name="volume", description="Change volume of currently playing music")
    @app_commands.describe(amount="Volume amount (0-100)")
    async def volume_slash(self, interaction: discord.Interaction, amount: Optional[int] = None):
        await self.run_slash(interaction, "volume", self.volume_slash_flow, amount)

    @music.command(name="loop", description="Toggle music loop")
    @app_commands.describe(mode="Select loop mode")
    @app_commands.choices(mode=[
        app_commands.Choice(name="Track", value="track"),
        app_commands.Choice(name="Queue", value="queue"),
        app_commands.Choice(name="Disable", value="disable"),
    ])
    async def loop_slash(self, interaction: discord.Interaction, mode: app_commands.Choice[str]):
        args = ["disable"] if mode.value == "disable" else ["enable", mode.value]
        await self.run_slash(interaction, "loop", self.loop_flow, args)

    @music.command(name="shuffle", description="Shuffle queue")
    async def shuffle_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "shuffle", self.shuffle_flow, [])

    @music.command(name="autoplay", description="Toggle autoplay mode")
    async def autoplay_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "autoplay", self.autoplay_flow, [])

    @music.command(name="filter", description="Sets the bot's sound filter.")
    async def filter_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "filter", self.filter_flow, [])

    @music.command(name="nowplaying", description="Show the current playing song")
    async def nowplaying_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "nowplaying", self.nowplaying_flow, [])

    @music.command(name="lyrics", description="Display lyrics for the currently playing song")
    async def lyrics_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "lyrics", self.lyrics_flow, [])

    @music.command(name="grab", description="Grabs and sends you the song that is currently playing.")
    async def grab_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "grab", self.grab_flow, [])

    @music.command(name="queue", description="Show the server queue")
    async def queue_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "queue", self.queue_flow, [])

    @music.command(name="remove", description="Remove tracks from the queue")
    async def remove_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "remove", self.remove_flow, [])

    @music.command(name="clearqueue", description="Removes all songs in the music queue.")
    async def clearqueue_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "clearqueue", self.clearqueue_flow, [])

    @player_group.command(name="join", description="Join voice channel")
    async def join_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "join", self.join_flow, [])

    @player_group.command(name="leave", description="Leave voice channel")
    async def leave_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "leave", self.leave_flow, [])

    @player_group.command(name="move", description="Move the bot to your current voice channel")
    async def move_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "move", self.move_flow, [])

    @player_group.command(name="forcefix", description="Force fix music bot issues (not playing/not joining VC)")
    async def forcefix_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "forcefix", self.forcefix_flow, [])

    @player_group.command(name="history", description="Show the history of recently played songs")
    async def history_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "history", self.history_flow, [])

    @player_group.command(name="leavecleanup", description="Removes absent user's songs from the queue")
    async def leavecleanup_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "leavecleanup", self.leavecleanup_flow, [])

    @player_group.command(name="sleeptimer", description="Set a sleep timer to stop music after a duration")
    @app_commands.describe(duration="Duration for the sleep timer (e.g. 30m, 1h) or 'cancel' to stop it")
    async def sleeptimer_slash(self, interaction: discord.Interaction, duration: str):
        await self.run_slash(interaction, "sleeptimer", self.sleep_slash_flow, duration)

    @player_group.command(name="similar", description="Get songs similar to currently playing track")
    async def similar_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "similar", self.similar_flow, [])

    @player_group.command(name="artistradio", description="Starts a radio based on similar artists from Last.fm")
    @app_commands.describe(artist="The artist to base the radio on")
    async def artistradio_slash(self, interaction: discord.Interaction, artist: str):
        await self.run_slash(interaction, "artistradio", self.artist_radio, artist)

    @player_group.command(name="247", description="Enable or disable 24/7 mode to keep the bot in voice channel")
    @app_commands.describe(action="Enable or disable 24/7 mode")
    @app_commands.choices(action=[
        app_commands.Choice(name="Enable", value="enable"),
        app_commands.Choice(name="Disable", value="disable"),
    ])
    async def always_on_slash(self, interaction: discord.Interaction, action: app_commands.Choice[str]):
        await self.run_slash(interaction, "247", self.always_on_flow, [action.value])

    @player_group.command(name="source", description="Set your preferred music source for searches")
    @app_commands.describe(source="Choose your preferred music source")
    @app_commands.choices(source=[app_commands.Choice(name=name, value=value) for value, name in SOURCES.items()])
    async def source_slash(self, interaction: discord.Interaction, source: app_commands.Choice[str]):
        await self.run_slash(interaction, "source", self.source_slash_flow, source.value)

    @liked.command(name="add", description="Add current song to your favorites")
    async def like_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "like", self.like_flow, [])

    @liked.command(name="addall", description="Add all songs from the current queue to your favorites")
    async def likeall_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "likeall", self.likeall_flow, [])

    @liked.command(name="play", description="Play your favorite songs")
    async def playliked_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "playliked", self.playliked_flow, [])

    @liked.command(name="show", description="Show your favorite songs")
    async def showliked_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "showliked", self.showliked_flow, [])

    @liked.command(name="remove", description="Remove songs from your favorites")
    async def unlike_slash(self, interaction: discord.Interaction):
        await self.run_slash(interaction, "unlike", self.unlike_flow, [])
