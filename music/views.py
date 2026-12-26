import asyncio
import math
import time
from typing import Awaitable, Callable, Optional

import discord
import wavelink
from discord import ui

from . import emojis as E
from .filters import FILTERS
from .formatting import (
    clean_author,
    convert_time,
    format_duration,
    format_saved_duration,
    pages,
    percent,
    progress_bar,
    truncate,
)
from .lyrics import current_index, paginate, parse_synced
from .player import LOOP_LABELS, MusicPlayer
from .search import requester_id, requester_name
from .settings import SOURCES
from .ui import SEP, MusicView, button, card, container, select, text, track_block
from core.v2 import V2

SECONDARY = discord.ButtonStyle.secondary
DANGER = discord.ButtonStyle.danger
SUCCESS = discord.ButtonStyle.success
PRIMARY = discord.ButtonStyle.primary
SOURCE_EMOJI_NAMES = {
    "ytmsearch": "ytmusic", "ytsearch": "youtube", "spsearch": "spotify", "amsearch": "applemusic",
    "dzsearch": "deezer", "jssearch": "jiosaavn", "gnsearch": "gaana", "scsearch": "soundcloud",
}

def requester_link(track) -> str:
    return f"[{requester_name(track)}](https://discord.com/users/{requester_id(track)})"

def same_voice(member, player: MusicPlayer) -> bool:
    voice = getattr(member, "voice", None)
    return bool(voice and voice.channel and player.channel and voice.channel.id == player.channel.id)

async def ephemeral(interaction: discord.Interaction, *blocks, plain: bool = False) -> None:
    payload = {"content": blocks[0]} if plain else {"view": card(*blocks)}
    if interaction.response.is_done():
        await interaction.followup.send(ephemeral=True, **payload)
    else:
        await interaction.response.send_message(ephemeral=True, **payload)

async def defer(interaction: discord.Interaction) -> None:
    if not interaction.response.is_done():
        await interaction.response.defer()

class PlayerMenu:
    """Mixin for menus that control the player. Same rule as their commands: you have to be
    in the bot's voice channel. Works on the server's current player, because the one the
    menu was opened for may be gone by the time a button is pressed."""

    player: MusicPlayer

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        live = interaction.guild.voice_client if interaction.guild else None
        if isinstance(live, MusicPlayer):
            self.player = live
        if self.player.data.closed:
            await ephemeral(interaction, f"**{E.cross} This player is no longer active.**")
            return False
        if not same_voice(interaction.user, self.player):
            await ephemeral(interaction, f"**{E.warn} You must be in the same voice channel as the bot.**")
            return False
        return True

class NowPlayingView(MusicView):
    def __init__(self, manager, player: MusicPlayer, track: wavelink.Playable) -> None:
        super().__init__(None)  # no timer: the manager stops the view when the track ends
        self.manager = manager
        self.player = player
        self.track = track
        self.render(player.paused)

    def render(self, paused: bool) -> None:
        track = self.track
        super().render(container(
            track_block([
                f"### [{truncate(track.title, 30)}]({track.uri})",
                f"> - **Author:** [{clean_author(track.author)}]({track.uri})\n"
                f"> - **Duration:** `{format_duration(track.length)}`\n"
                f"> - **Requester:** {requester_link(track)}",
            ], track.artwork),
            ui.ActionRow(
                button(self.previous, emoji=E.previous),
                button(self.resume if paused else self.pause, emoji=E.resume if paused else E.pause),
                button(self.skip, emoji=E.skip),
                button(self.like, emoji=E.like),
                button(self.stop_player, emoji=E.stop),
            ),
        ))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if same_voice(interaction.user, self.player):
            return True
        await ephemeral(interaction, f"**{E.warn} You must be in the same voice channel as the bot.**")
        return False

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        if not interaction.response.is_done():
            await ephemeral(interaction, f"**{E.cross} An error occurred while processing your request.**")

    async def pause(self, interaction: discord.Interaction) -> None:
        if self.player.paused:
            return await defer(interaction)
        await self.player.pause(True)
        self.render(True)
        await interaction.response.edit_message(view=self)

    async def resume(self, interaction: discord.Interaction) -> None:
        if not self.player.paused:
            return await defer(interaction)
        await self.player.pause(False)
        self.render(False)
        await interaction.response.edit_message(view=self)

    async def skip(self, interaction: discord.Interaction) -> None:
        if self.player.current is None:
            return await defer(interaction)
        await self.player.skip(force=True)
        await defer(interaction)

    async def stop_player(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        await self.manager.stop(self.player)

    async def previous(self, interaction: discord.Interaction) -> None:
        if not self.player.data.history:
            return await ephemeral(interaction, f"**{E.info} No previous track found in history.**")
        await defer(interaction)
        try:
            track = await self.manager.play_previous(self.player, interaction.user)
        except Exception:
            track = None
        if track is None:
            await ephemeral(interaction, f"**{E.cross} Could not play the previous track.**")

    async def like(self, interaction: discord.Interaction) -> None:
        track = self.player.current
        if track is None:
            return await defer(interaction)
        try:
            added = await self.manager.like(interaction.user.id, track)
        except Exception:
            return await ephemeral(interaction, f"**{E.cross} Failed to save song to favorites. Please try again.**")
        if added:
            await ephemeral(interaction, f"**{E.check} Added `{track.title}` to your favourite list.**")
        else:
            await ephemeral(interaction, f"**{E.info} `{track.title}` is already in your favourite list.**")

def added_blocks(track: wavelink.Playable, position: int, user, slash: bool = False) -> list:
    if slash:
        body = (
            f"[**{truncate(track.title, 25)}**]({track.uri}) by ` {clean_author(track.author, 25)} `\n"
            f"-# Position ` #{position} ` • Duration ` {convert_time(track.length)} ` • By ` {user.name} `"
        )
    else:
        body = (
            f"> [**{truncate(track.title, 25)}**]({track.uri}) by ` {clean_author(track.author, 25)} `\n"
            f"> Position ` #{position} ` • Duration ` {convert_time(track.length)} ` • By ` {user.name} `"
        )
    return [track_block([f"### {E.check} Track Added", body], track.artwork)]

class TrackAddedView(PlayerMenu, MusicView):
    def __init__(self, player: MusicPlayer, owner, track: wavelink.Playable, position: int, slash: bool = False) -> None:
        super().__init__(owner, time=300)
        self.player = player
        self.track = track
        self.position = position
        self.slash = slash
        self.action_taken = False
        self.render(container(added_blocks(track, position, owner, slash), SEP, ui.ActionRow(
            button(self.remove, label="Remove", style=DANGER),
            button(self.play_next, label="Play Next", style=SUCCESS, disabled=position == 1),
        )))

    async def _locate(self, interaction: discord.Interaction) -> int:
        index = self.player.tracks.find(self.track.identifier)
        if index == -1:
            await ephemeral(interaction, f"**{E.cross} This track is no longer in the queue.**", plain=True)
        return index

    async def remove(self, interaction: discord.Interaction) -> None:
        index = await self._locate(interaction)
        if index < 0:
            return
        removed = self.player.tracks.pop(index)
        self.action_taken = True
        await interaction.response.edit_message(view=card(f"**{E.check} Removed [{truncate(removed.title, 25)}]({removed.uri}) from queue.**"))

    async def play_next(self, interaction: discord.Interaction) -> None:
        index = await self._locate(interaction)
        if index < 0:
            return
        moved = self.player.tracks.move_to_front(index)
        self.action_taken = True
        await interaction.response.edit_message(view=card(f"**{E.check} Moved [{truncate(moved.title, 25)}]({moved.uri}) to next in queue.**"))

    async def on_timeout(self) -> None:
        if not self.action_taken:
            await self.edit(card(*added_blocks(self.track, self.position, self.owner, self.slash)))

class PagedView(MusicView):
    def __init__(self, owner, page_builder: Callable[[int], list], total_pages: int, *, time=None, idle=None, close_style=DANGER, deny=None) -> None:
        super().__init__(owner, time=time, idle=idle, deny=deny)
        self.page_builder = page_builder
        self.total = total_pages
        self.page = 0
        self.close_style = close_style
        self.draw()

    def draw(self) -> None:
        self.render(container(*self.page_builder(self.page)), ui.ActionRow(
            button(self.home, label="Home"),
            button(self.previous, label="Previous"),
            button(self.next, label="Next"),
            button(self.close, label="Close", style=self.close_style),
        ))

    async def _show(self, interaction: discord.Interaction, page: int) -> None:
        self.page = page
        self.draw()
        await self.refresh(interaction)

    async def home(self, interaction: discord.Interaction) -> None:
        await self._show(interaction, 0)

    async def previous(self, interaction: discord.Interaction) -> None:
        await self._show(interaction, (self.page - 1) % self.total)

    async def next(self, interaction: discord.Interaction) -> None:
        await self._show(interaction, (self.page + 1) % self.total)

    async def close(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        await self.delete()

    async def on_timeout(self) -> None:
        await self.edit(card(*self.page_builder(self.page)))

class LoopView(PlayerMenu, MusicView):
    def __init__(self, player: MusicPlayer, owner, step: int = 1) -> None:
        super().__init__(owner, time=60, deny=f"**{E.cross} Only {owner.name} can use these buttons.**")
        self.player = player
        self.initial = player.data.loop
        self.step_one() if step == 1 else self.step_two()

    @staticmethod
    def final(mode: str) -> ui.LayoutView:
        return card(f"**{E.check} Loop Updated**", SEP, f"**Loop mode has been set to** `:` `{LOOP_LABELS[mode]}`")

    def step_one(self) -> None:
        self.render(container(
            f"**{E.info} Loop Settings**", SEP, f"**Current Mode** `:` `{LOOP_LABELS[self.initial]}`", SEP,
            ui.ActionRow(
                button(self.prompt, label="Enable", style=SUCCESS, disabled=self.initial != "none"),
                button(self.disable, label="Disable", style=DANGER, disabled=self.initial == "none"),
            ),
        ))

    def step_two(self) -> None:
        self.render(container(
            f"**{E.info} Select Loop Mode**", SEP,
            "**Please choose whether you want to loop the current track or the entire queue.**", SEP,
            ui.ActionRow(
                button(self.loop_track, label="Track"),
                button(self.loop_queue, label="Queue"),
                button(self.back, label="Back"),
            ),
        ))

    async def prompt(self, interaction: discord.Interaction) -> None:
        self.step_two()
        await self.refresh(interaction)

    async def back(self, interaction: discord.Interaction) -> None:
        self.step_one()
        await self.refresh(interaction)

    async def _set(self, interaction: discord.Interaction, mode: str) -> None:
        self.player.data.loop = mode
        self.stop()
        await interaction.response.edit_message(view=self.final(mode))

    async def disable(self, interaction: discord.Interaction) -> None:
        await self._set(interaction, "none")

    async def loop_track(self, interaction: discord.Interaction) -> None:
        await self._set(interaction, "track")

    async def loop_queue(self, interaction: discord.Interaction) -> None:
        await self._set(interaction, "queue")

def volume_text(volume, bold_value: bool = False) -> str:
    if bold_value:
        return f"**Volume !**\n{E.blank}{E.wickarrow} **Current Volume : `{volume}%`**"
    return f"**Volume !**\n{E.blank}{E.wickarrow} **Current Volume :** `{volume}%`"

class VolumeView(PlayerMenu, MusicView):
    def __init__(self, manager, guild: discord.Guild, owner) -> None:
        super().__init__(owner, time=120)
        self.manager = manager
        self.guild = guild
        self.player = manager.player(guild)
        self.draw(self.volume())

    def volume(self) -> int:
        player = self.manager.player(self.guild)
        return player.volume if player else 0

    def draw(self, volume: int) -> None:
        self.render(container(volume_text(volume), ui.ActionRow(
            button(self.down, emoji=E.voldown, disabled=volume <= 0),
            button(self.up, emoji=E.volup, disabled=volume >= 100),
        )))

    async def _change(self, interaction: discord.Interaction, delta: int) -> None:
        player = self.manager.player(self.guild)
        try:
            if player is None:
                await interaction.response.edit_message(view=card(f"**{E.cross} Player not found.**"))
                return self.stop()
            value = min(100, player.volume + delta) if delta > 0 else max(0, player.volume + delta)
            await player.set_volume(value)
            await asyncio.sleep(0.3)
            self.draw(value)
            await interaction.response.edit_message(view=self)
        except Exception:
            await ephemeral(interaction, f"**{E.cross} An error occurred while adjusting volume.**")

    async def down(self, interaction: discord.Interaction) -> None:
        await self._change(interaction, -10)

    async def up(self, interaction: discord.Interaction) -> None:
        await self._change(interaction, 10)

    async def on_timeout(self) -> None:
        await self.edit(card(volume_text(self.volume(), True)))

class FilterView(PlayerMenu, MusicView):
    def __init__(self, player: MusicPlayer, owner, prefix: str) -> None:
        super().__init__(owner, time=100, idle=30, deny=f"**{E.warn} That's not your session run. Use `{prefix}filter` to create your own.**")
        self.player = player
        self.draw(f"**{E.info} Current Filter** `:` `{player.data.filter_name}`")

    def draw(self, status: str) -> None:
        options = [
            discord.SelectOption(label=label, value=value, emoji=E.warn if value == "clear" else E.check)
            for value, (label, _) in FILTERS.items()
        ]
        self.render(container(status), ui.ActionRow(select(self.choose, options, placeholder="Select a filter to apply")))

    async def choose(self, interaction: discord.Interaction) -> None:
        value = interaction.data["values"][0]
        await self.player.apply_filter(value)
        self.draw(f"**{E.info} Current Filter `:`** `{self.player.data.filter_name}`")
        await interaction.response.edit_message(view=self)

    async def on_timeout(self) -> None:
        await self.delete()

class LyricsView(MusicView):
    def __init__(self, manager, player: MusicPlayer, owner, track: wavelink.Playable, result) -> None:
        super().__init__(owner, time=120, deny=f"**{E.cross} Only {owner.name} can use these buttons.**")
        self.manager = manager
        self.player = player
        self.track = track
        self.result = result
        self.mode = "choice"
        self.page = 0
        self.pages = paginate(result.lyrics)
        self.synced = parse_synced(result.synced)
        self.sync_task: Optional[asyncio.Task] = None
        self.draw_choice()

    def _restart(self, seconds: float) -> None:
        if self._deadline is not None:
            self._deadline.cancel()
        self._deadline = asyncio.get_running_loop().call_later(seconds, self._expire)
        self.deny = f"**{E.cross} Only the command user can use these buttons.**"

    def header(self) -> str:
        return f"**{E.check} {self.track.title}**"

    def info(self) -> str:
        line = f"**Artist:** `{self.track.author}`\n**Source:** `{self.result.source}`"
        return line + ("\n**Sync:** `Available`" if self.synced else "")

    def draw_choice(self) -> None:
        self.render(container(self.header(), SEP, self.info(), SEP, ui.ActionRow(
            button(self.show_static, label="Static"),
            button(self.show_sync, label="Live Sync", disabled=not self.synced),
            button(self.close, label="Close"),
        )))

    def draw_static(self) -> None:
        self.render(container(
            self.header(), SEP, self.pages[self.page], SEP, f"**Page** `:` `{self.page + 1}/{len(self.pages)}`", SEP,
            ui.ActionRow(
                button(self.prev_page, label="Previous", disabled=self.page == 0),
                button(self.next_page, label="Next", disabled=self.page == len(self.pages) - 1),
                button(self.close, label="Close"),
            ),
        ))

    def sync_blocks(self) -> list:
        position = self.player.position or 0
        duration = self.track.length or 0
        index = current_index(self.synced, position)
        start, end = max(0, index - 5), min(len(self.synced), index + 6)
        body = "".join(
            f"**► {line.text}**\n" if i == index else f"{line.text}\n"
            for i, line in enumerate(self.synced[start:end], start)
        )
        return [
            self.header(), SEP,
            f"**{convert_time(position)}** `/` **{convert_time(duration)}**\n{progress_bar(position, duration)} **{percent(position, duration)}%**",
            SEP, body,
        ]

    def draw_sync(self) -> None:
        self.render(container(*self.sync_blocks(), SEP, ui.ActionRow(
            button(self.back_to_static, label="Static"),
            button(self.close, label="Close"),
        )))

    def stop_sync(self) -> None:
        if self.sync_task and not self.sync_task.done() and self.sync_task is not asyncio.current_task():
            self.sync_task.cancel()
        self.sync_task = None

    async def show_static(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        self.mode = "static"
        self._restart(300)
        self.draw_static()
        await self.edit(self)

    async def show_sync(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        self.mode = "sync"
        self._restart(600)
        self.stop_sync()
        self.sync_task = asyncio.create_task(self._sync_loop())

    async def back_to_static(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        self.stop_sync()
        result = await self.manager.lyrics.fetch(self.track.title, self.track.author)
        if result and result.lyrics:
            self.result = result
            self.pages = paginate(result.lyrics)
            self.page = 0
            self.mode = "static"
            self._restart(300)
            self.draw_static()
            await self.edit(self)

    async def _sync_loop(self) -> None:
        last = -1
        while self.mode == "sync" and not self.is_finished():
            current = self.player.current
            if self.player.data.closed or current is None or current.identifier != self.track.identifier:
                return
            index = current_index(self.synced, self.player.position or 0)
            if index != last:
                last = index
                self.draw_sync()
                try:
                    await self.message.edit(view=self)
                except (discord.HTTPException, AttributeError):
                    return
            await asyncio.sleep(0.25)

    async def prev_page(self, interaction: discord.Interaction) -> None:
        self.page = max(0, self.page - 1)
        self.draw_static()
        await self.refresh(interaction)

    async def next_page(self, interaction: discord.Interaction) -> None:
        self.page = min(len(self.pages) - 1, self.page + 1)
        self.draw_static()
        await self.refresh(interaction)

    async def close(self, interaction: discord.Interaction) -> None:
        self.stop_sync()
        await defer(interaction)
        await self.delete()

    async def on_timeout(self) -> None:
        self.stop_sync()
        if self.mode == "choice":
            await self.edit(card(self.header(), SEP, self.info()))
        elif self.mode == "static":
            await self.edit(card(self.header(), SEP, self.pages[self.page]))

class RemovalView(MusicView):
    per_page = 10
    title = ""
    noun = ""
    clear_label = ""
    placeholder = ""
    value_prefix = ""
    first_number = 0

    def __init__(self, owner) -> None:
        super().__init__(owner, idle=60, deny=f"**{E.cross} Only {owner.name} can use this!**")
        self.page = 0
        self.timed_out = True
        self.shown: list = []

    async def items(self) -> list:
        raise NotImplementedError

    async def remove_items(self, items: list) -> int:
        raise NotImplementedError

    async def clear_all(self) -> int:
        raise NotImplementedError

    def line(self, item) -> tuple:
        raise NotImplementedError

    def removed_text(self, count: int, empty: bool) -> str:
        raise NotImplementedError

    def cleared_text(self, count: int) -> str:
        raise NotImplementedError

    def empty_text(self) -> str:
        raise NotImplementedError

    def draw(self, items: list, notice: Optional[str] = None) -> None:
        # Selected positions refer to this list, even if the live one changes meanwhile.
        self.shown = items
        total = pages(len(items), self.per_page)
        self.page = min(self.page, total - 1)
        start = self.page * self.per_page
        lines, options = [], []
        for offset, item in enumerate(items[start:start + self.per_page]):
            position = start + offset
            title, duration = self.line(item)
            number = position + self.first_number
            lines.append(f"**`{number}` | {title} - `{duration}`**")
            options.append(discord.SelectOption(label=f"{number}. {title[:90]}", description=f"Duration: {duration}", value=f"{self.value_prefix}_{position}"))
        self.render(
            container(notice) if notice else None,
            container(
                f"**{E.info} {self.title}**", SEP,
                f"**{self.noun}:** `{len(items)} tracks`\n**Page:** `{self.page + 1} of {total}`", SEP,
                "\n".join(lines),
            ),
            ui.ActionRow(select(self.choose, options, placeholder=self.placeholder, max_values=min(len(options), 10))),
            ui.ActionRow(
                button(self.clear, label=self.clear_label, style=DANGER),
                button(self.previous, label="Previous", disabled=total <= 1),
                button(self.next, label="Next", disabled=total <= 1),
                button(self.close, label="Close"),
            ),
        )

    async def _guard(self, interaction: discord.Interaction) -> Optional[list]:
        items = await self.items()
        if not items:
            await ephemeral(interaction, self.empty_text())
            self.timed_out = False
            self.stop()
            return None
        return items

    async def choose(self, interaction: discord.Interaction) -> None:
        if await self._guard(interaction) is None:
            return
        await defer(interaction)
        positions = [int(value.split("_")[1]) for value in interaction.data["values"]]
        count = await self.remove_items([self.shown[p] for p in positions if p < len(self.shown)])
        items = await self.items()
        if not items:
            self.timed_out = False
            return await self.replace(card(self.removed_text(count, True)))
        self.draw(items, self.removed_text(count, False))
        await self.edit(self)

    async def _turn(self, interaction: discord.Interaction, delta: int) -> None:
        items = await self._guard(interaction)
        if items is None:
            return
        await defer(interaction)
        total = math.ceil(len(items) / self.per_page)
        if delta < 0:
            self.page = self.page - 1 if self.page > 0 else total - 1
        else:
            self.page = self.page + 1 if self.page < total - 1 else 0
        self.draw(items)
        await self.edit(self)

    async def previous(self, interaction: discord.Interaction) -> None:
        await self._turn(interaction, -1)

    async def next(self, interaction: discord.Interaction) -> None:
        await self._turn(interaction, 1)

    async def clear(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        self.timed_out = False
        await self.replace(card(self.cleared_text(await self.clear_all())))

    async def close(self, interaction: discord.Interaction) -> None:
        if await self._guard(interaction) is None:
            return
        self.timed_out = False
        await defer(interaction)
        await self.delete()

    async def on_timeout(self) -> None:
        if self.timed_out:
            await self.edit(card(f"**{E.info} Session timed out. Use the command again if needed.**"))

class QueueRemovalView(PlayerMenu, RemovalView):
    title = "Remove Tracks"
    noun = "Queue"
    clear_label = "Clear Queue"
    placeholder = "Select tracks to remove"
    value_prefix = "remove"
    first_number = 1  # as in the queue command, where 0 is the current track

    def __init__(self, player: MusicPlayer, owner) -> None:
        self.player = player
        super().__init__(owner)
        self.draw(list(player.tracks))

    async def items(self) -> list:
        return list(self.player.tracks)

    def line(self, item) -> tuple:
        return item.title, convert_time(item.length)

    async def remove_items(self, items: list) -> int:
        return len(self.player.tracks.remove_items(items))

    async def clear_all(self) -> int:
        return self.player.tracks.clear()

    def removed_text(self, count: int, empty: bool) -> str:
        if empty:
            return f"**{E.check} Removed {count} track(s). The queue is now empty!**"
        return f"**{E.check} Removed {count} track(s)**"

    def cleared_text(self, count: int) -> str:
        return f"**{E.check} Cleared {count} tracks from the queue**"

    def empty_text(self) -> str:
        return f"**{E.info} The queue is now empty.**"

class FavouriteRemovalView(RemovalView):
    title = "Remove Favorites"
    noun = "Favorites"
    clear_label = "Clear All"
    placeholder = "Select favorites to remove"
    value_prefix = "unlike"

    def __init__(self, db, owner, songs: list) -> None:
        self.db = db
        super().__init__(owner)
        self.draw(songs)

    async def items(self) -> list:
        return await self.db.liked(self.owner.id)

    def line(self, item) -> tuple:
        return item["title"], format_saved_duration(item["duration"])

    async def remove_items(self, items: list) -> int:
        return await self.db.unlike(self.owner.id, items)

    async def clear_all(self) -> int:
        return await self.db.clear_liked(self.owner.id)

    def removed_text(self, count: int, empty: bool) -> str:
        if empty:
            return f"**{E.check} Removed {count} favorite(s). Your favorites list is now empty!**"
        return f"**{E.check} Removed {count} favorite(s)**"

    def cleared_text(self, count: int) -> str:
        return f"**{E.check} Cleared all {count} favorites**"

    def empty_text(self) -> str:
        return f"**{E.info} You don't have any favorite songs left!**"

class TrackPickerView(PlayerMenu, MusicView):
    per_page = 5

    def __init__(self, manager, player: MusicPlayer, owner, tracks: list, *, time: float, slash: bool = False) -> None:
        super().__init__(owner, time=time)
        self.manager = manager
        self.player = player
        self.tracks = tracks
        self.slash = slash
        self.page = 0

    def total(self) -> int:
        return math.ceil(len(self.tracks) / self.per_page)

    def adder(self, index: int):
        async def callback(interaction: discord.Interaction) -> None:
            await defer(interaction)
            track = self.tracks[index] if index < len(self.tracks) else None
            if track is None:
                return
            await self.manager.enqueue(self.player, track)
            await self.manager.send_to(interaction.channel, card(f"**{E.check} Added [{track.title}]({track.uri}) to queue.**"))
        return callback

    async def queue_all(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        await self.manager.enqueue(self.player, list(self.tracks))
        await self.manager.send_to(interaction.channel, card(self.all_text()))

    def all_text(self) -> str:
        return f"**{E.check} Added all {len(self.tracks)} tracks to queue.**"

    async def _page(self, interaction: discord.Interaction, page: int) -> None:
        await defer(interaction)
        self.page = page
        self.draw()
        await self.edit(self)

    async def previous(self, interaction: discord.Interaction) -> None:
        await self._page(interaction, self.page - 1 if self.page > 0 else self.total() - 1)

    async def next(self, interaction: discord.Interaction) -> None:
        await self._page(interaction, self.page + 1 if self.page + 1 < self.total() else 0)

    async def last(self, interaction: discord.Interaction) -> None:
        await self._page(interaction, self.total() - 1)

    async def close(self, interaction: discord.Interaction) -> None:
        self.stop()
        try:
            await interaction.message.delete()
        except discord.HTTPException:
            pass

    def body(self) -> ui.Container:
        raise NotImplementedError

    def draw(self) -> None:
        raise NotImplementedError

    async def on_timeout(self) -> None:
        await self.grey_out()

class SearchView(TrackPickerView):
    def __init__(self, manager, player: MusicPlayer, owner, songs: list, query: str, engine: str, slash: bool = False) -> None:
        super().__init__(manager, player, owner, songs, time=60, slash=slash)
        self.songs = songs
        self.query = query
        self.engine = engine
        self.artists: list = []
        self.mode = "songs"
        self.draw()

    def body(self) -> ui.Container:
        self.tracks = self.songs if self.mode == "songs" else self.artists
        start = self.page * self.per_page
        header = ui.ActionRow(
            button(self.show_songs, label="Songs", style=PRIMARY if self.mode == "songs" else SECONDARY),
            button(self.show_artists, label="Artists", style=PRIMARY if self.mode == "artists" else SECONDARY),
            button(self.close, label="Close"),
        )
        rows = []
        for offset, track in enumerate(self.tracks[start:start + self.per_page]):
            index = start + offset + 1
            if self.mode == "songs":
                rows.append(ui.Section(
                    text(f"**{index}.** {track.title}"),
                    text(f"-# {clean_author(track.author)} • {convert_time(track.length)}"),
                    accessory=button(self.adder(index - 1), emoji=E.add),
                ))
            else:
                rows.append(ui.Section(
                    text(f"**{index}.** {track.author or track.title}"),
                    accessory=button(self.viewer(index - 1), emoji=E.arrowright),
                ))
        footer = f"-# Page {self.page + 1}/{self.total()} • {len(self.tracks)} results • Initiated By {self.owner.display_name}"
        return container(header, SEP, rows, SEP, footer)

    def draw(self) -> None:
        box = self.body()
        total = self.total()
        nav = [
            button(self.previous, label="Previous", disabled=self.page == 0),
            button(self.next, label="Next", disabled=self.page == total - 1 or total == 0),
            button(self.last, label="Last", disabled=self.page == total - 1 or total == 0),
        ]
        if self.mode == "songs":
            nav.append(button(self.queue_all, label="Queue All", disabled=not self.songs))
        self.render(box, ui.ActionRow(*nav))

    async def _fetch(self, query: str) -> list:
        result = await self.manager.search(query, self.owner, self.engine)
        if not result.tracks and self.engine != "ytsearch":
            result = await self.manager.search(query, self.owner, "ytsearch")
        return result.tracks

    async def show_songs(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        if self.mode == "songs":
            return
        self.mode, self.page = "songs", 0
        self.draw()
        await self.edit(self)

    async def show_artists(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        if self.mode == "artists":
            return
        self.mode, self.page = "artists", 0
        if not self.artists:
            self.artists = await self._fetch(self.query)
        self.draw()
        await self.edit(self)

    def viewer(self, index: int):
        async def callback(interaction: discord.Interaction) -> None:
            try:
                await interaction.response.defer(ephemeral=True, thinking=True)
                artist = self.artists[index] if index < len(self.artists) else None
                if artist is None:
                    return await interaction.followup.send(view=V2.simple(f"**{E.cross} Artist data not found. Please try searching again.**"), ephemeral=True)
                tracks = await self._fetch(artist.author or artist.title)
                if not tracks:
                    return await interaction.followup.send(view=V2.simple(f"**{E.cross} No tracks found for this artist.**"), ephemeral=True)
                view = ArtistView(self.manager, self.player, tracks, artist.author or artist.title)
                view.message = await interaction.followup.send(view=view, ephemeral=True, wait=True)
            except Exception:
                try:
                    await interaction.followup.send(view=V2.simple(f"**{E.cross} Something went wrong while loading artist tracks.**"), ephemeral=True)
                except discord.HTTPException:
                    pass
        return callback

class ArtistView(TrackPickerView):
    def __init__(self, manager, player: MusicPlayer, tracks: list, name: str) -> None:
        super().__init__(manager, player, None, tracks, time=120)
        self.name = name
        self.draw()

    async def _flip(self, interaction: discord.Interaction, page: int) -> None:
        self.page = page
        self.draw()
        await interaction.response.edit_message(view=self)

    async def previous(self, interaction: discord.Interaction) -> None:
        await self._flip(interaction, self.page - 1 if self.page > 0 else self.total() - 1)

    async def next(self, interaction: discord.Interaction) -> None:
        await self._flip(interaction, (self.page + 1) % self.total())

    async def last(self, interaction: discord.Interaction) -> None:
        await self._flip(interaction, self.total() - 1)

    def body(self) -> ui.Container:
        start = self.page * self.per_page
        rows = [
            ui.Section(
                text(f"**{start + offset + 1}.** {track.title}"),
                text(f"-# {convert_time(track.length)}"),
                accessory=button(self.adder(start + offset), emoji=E.add),
            )
            for offset, track in enumerate(self.tracks[start:start + self.per_page])
        ]
        return container(f"### {self.name}", SEP, rows, SEP)

    def draw(self) -> None:
        total = self.total()
        self.render(self.body(), ui.ActionRow(
            button(self.previous, label="Previous", disabled=self.page == 0),
            button(self.next, label="Next", disabled=self.page == total - 1),
            button(self.last, label="Last", disabled=self.page == total - 1),
            button(self.queue_all, label="Queue All"),
        ))

class SimilarView(TrackPickerView):
    def __init__(self, manager, player: MusicPlayer, owner, tracks: list, source_title: str, slash: bool = False) -> None:
        super().__init__(manager, player, owner, tracks, time=300, slash=slash)
        self.source_title = source_title
        self.draw()

    def all_text(self) -> str:
        return f"**{E.check} Added all {len(self.tracks)} similar tracks to queue.**"

    def body(self) -> ui.Container:
        start = self.page * self.per_page
        rows = [
            ui.Section(
                text(f"**{start + offset + 1}.** {track.title[:100]}"),
                text(f"-# {clean_author(track.author)} • {convert_time(track.length)}"),
                accessory=button(self.adder(start + offset), emoji=E.add),
            )
            for offset, track in enumerate(self.tracks[start:start + self.per_page])
        ]
        footer = f"-# Page {self.page + 1}/{self.total()} • Searching similar for: {self.source_title[:30]}..."
        return container(ui.ActionRow(button(self.close, label="Close")), SEP, rows, SEP, footer)

    def draw(self) -> None:
        total = self.total()
        self.render(self.body(), ui.ActionRow(
            button(self.previous, label="Previous", disabled=self.page == 0),
            button(self.next, label="Next", disabled=self.page == total - 1 or total == 0),
            button(self.queue_all, label="Queue All", disabled=not self.tracks),
        ))

REGIONS = (
    ("Global", "global", "International chart-toppers"),
    ("English", "english", "Popular English vibes"),
    ("Hindi", "hindi", "Pure Hindi music"),
    ("Bollywood", "bollywood", "Iconic Indian cinema tracks"),
    ("Punjabi", "punjabi", "Bhangra and Punjabi beats"),
    ("Haryanvi", "haryanvi", "Top Haryanvi music"),
    ("K-Pop", "k-pop", "Best of Korean pop"),
    ("Spanish", "spanish", "Top Spanish language hits"),
    ("Latin", "latin", "Rhythms from Latin America"),
)
MOODS = (
    ("Chill / Lofi", "chill", "Relaxing vibes"),
    ("Party / Dance", "party", "Energy boost"),
    ("Sad / Emotional", "sad", "Deep feels"),
    ("Romance", "romance", "Love songs"),
)
MOOD_TAGS = {
    "global": {"chill": "lofi", "party": "party", "sad": "sad", "romance": "romance", "keyword": ""},
    "english": {"chill": "chill house", "party": "pop", "sad": "sad pop", "romance": "lovesong", "keyword": "English"},
    "hindi": {"chill": "hindi", "party": "hindi", "sad": "hindi sad", "romance": "hindi", "keyword": "Hindi"},
    "bollywood": {"chill": "bollywood chill", "party": "bollywood dance", "sad": "hindi sad", "romance": "bollywood romance", "keyword": "Bollywood"},
    "punjabi": {"chill": "punjabi", "party": "bhangra", "sad": "punjabi sad", "romance": "punjabi", "keyword": "Punjabi"},
    "haryanvi": {"chill": "haryanvi", "party": "haryanvi", "sad": "haryanvi", "romance": "haryanvi", "keyword": "Haryanvi"},
    "k-pop": {"chill": "k-pop chill", "party": "k-pop", "sad": "k-pop ballad", "romance": "k-pop", "keyword": "K-Pop"},
    "spanish": {"chill": "spanish chill", "party": "spanish party", "sad": "spanish sad", "romance": "spanish romance", "keyword": "Spanish"},
    "latin": {"chill": "latin chill", "party": "reggaeton", "sad": "latin ballad", "romance": "latin romance", "keyword": "Latin"},
}

RadioStarter = Callable[[str, str, str, object], Awaitable[None]]

class MoodView(MusicView):
    def __init__(self, owner, starter: RadioStarter) -> None:
        super().__init__(owner, time=60)
        self.starter = starter
        self.region: Optional[tuple] = None
        options = [discord.SelectOption(label=l, value=v, description=d) for l, v, d in REGIONS]
        self.render(
            container(f"### {E.dance} **Music for Everyone**\nSelect a region to get started with custom vibe stations!"),
            ui.ActionRow(select(self.pick_region, options, placeholder="First, select your specific region/language...")),
        )

    async def pick_region(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        value = interaction.data["values"][0]
        self.region = next(r for r in REGIONS if r[1] == value)
        options = [discord.SelectOption(label=l, value=v, description=d) for l, v, d in MOODS]
        self.render(
            container(f"**{self.region[0]} Center**\nWhat's your vibe today?"),
            ui.ActionRow(select(self.pick_mood, options, placeholder=f"Now, choose a {self.region[0]} mood...")),
        )
        await self.edit(self)

    async def pick_mood(self, interaction: discord.Interaction) -> None:
        await defer(interaction)
        mood = interaction.data["values"][0]
        tags = MOOD_TAGS[self.region[1]]
        label = next(l for l, v, _ in MOODS if v == mood)
        await self.starter(tags[mood], f"{self.region[0]} {label}", tags["keyword"], self.message)
        self.stop()

class SourceView(MusicView):
    def __init__(self, db, owner) -> None:
        super().__init__(owner, time=60)
        self.db = db
        self.picked = False
        options = [
            discord.SelectOption(label=name, value=value, emoji=getattr(E, SOURCE_EMOJI_NAMES[value]))
            for value, name in SOURCES.items()
        ]
        self.render(ui.ActionRow(select(self.choose, options, placeholder="Choose your preferred music source")))

    async def choose(self, interaction: discord.Interaction) -> None:
        value = interaction.data["values"][0]
        self.picked = True
        try:
            await self.db.set_source(self.owner.id, value)
            message = f"**{E.check} Your preferred music source has been set to `{SOURCES[value]}`**"
        except Exception:
            message = f"**{E.cross} An error occurred while saving your preference. Please try again.**"
        await interaction.response.edit_message(view=card(message))

    async def on_timeout(self) -> None:
        if not self.picked:
            await self.delete()

def status_247(enabled: bool, footer: str) -> list:
    return [f"247 Current Status: `{'Enabled' if enabled else 'Disabled'}`", SEP, footer]

class TwentyFourSevenView(MusicView):
    def __init__(self, manager, owner, text_channel, enabled: bool) -> None:
        super().__init__(owner, time=60)
        self.manager = manager
        self.text_channel = text_channel
        self.enabled = enabled
        self.collected = False
        self.render(container(*status_247(enabled, f"-# Action Performed by {owner.display_name}"), ui.ActionRow(
            button(self.enable, label="Enable", style=SUCCESS, disabled=enabled),
            button(self.disable, label="Disable", style=DANGER, disabled=not enabled),
        )))

    async def _handle(self, interaction: discord.Interaction, enable: bool) -> None:
        voice = getattr(interaction.user, "voice", None)
        if voice is None or voice.channel is None:
            return await ephemeral(interaction, f"### {E.warn} **Not in Voice Channel**", SEP, "You need to be in a voice channel to use this.")
        player = self.manager.player(interaction.guild)
        if player is not None and not same_voice(interaction.user, player):
            return await ephemeral(interaction, f"### {E.warn} **Different Voice Channel**", SEP, "You need to be in the same voice channel as me to use this.")
        self.collected = True
        self.stop()
        try:
            await defer(interaction)  # joining the channel can take longer than Discord waits
            if enable:
                await self.manager.enable_247(voice.channel, self.text_channel)
            else:
                await self.manager.disable_247(interaction.guild)
            await interaction.edit_original_response(view=card(*status_247(enable, f"-# Action Performed by {interaction.user.display_name}")))
        except Exception:
            try:
                await ephemeral(interaction, f"### {E.cross} **Error Occurred**", SEP, "An error occurred while updating 24/7 mode. Please try again.")
            except discord.HTTPException:
                pass

    async def enable(self, interaction: discord.Interaction) -> None:
        await self._handle(interaction, True)

    async def disable(self, interaction: discord.Interaction) -> None:
        await self._handle(interaction, False)

    async def on_timeout(self) -> None:
        if not self.collected:
            await self.edit(card(*status_247(self.enabled, "-# 247 settings menu timed out!")))

def speed_info(current) -> list:
    return [f"**{E.info} Speed Control**", SEP, f"**Current speed** `:` `{current}x`\n**Range** `:` `0.25x - 3.0x`"]

def now_playing_card(player: MusicPlayer, track: wavelink.Playable) -> ui.LayoutView:
    position = player.position or 0
    duration = convert_time(track.length)
    return card(
        f"**{E.check} Now playing - {track.title}**", SEP,
        f"> - **Author:** [{clean_author(track.author, default='Unknown')}]({track.uri})\n"
        f"> - **Duration:** `{duration}`\n"
        f"> - **Requester:** {requester_link(track)}\n"
        f"> - `{convert_time(position)} {progress_bar(position, track.length or 0)} {duration}`",
    )

def minutes_left(end: float) -> int:
    return math.ceil((end - time.time()) / 60)
