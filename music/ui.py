import asyncio
from typing import Awaitable, Callable, Optional

import discord
from discord import ui

from . import emojis as E
from .formatting import clean_thumbnail

SEP = object()
TEXT_LIMIT = 4000

Callback = Callable[[discord.Interaction], Awaitable[None]]

def text(content: str) -> ui.TextDisplay:
    content = content or "​"
    return ui.TextDisplay(content if len(content) <= TEXT_LIMIT else content[:TEXT_LIMIT - 3] + "...")

def _flatten(blocks):
    for block in blocks:
        if block is None:
            continue
        if isinstance(block, (list, tuple)):
            yield from _flatten(block)
        else:
            yield block

def container(*blocks) -> ui.Container:
    box = ui.Container()
    for block in _flatten(blocks):
        if block is SEP:
            box.add_item(ui.Separator())
        elif isinstance(block, str):
            box.add_item(text(block))
        else:
            box.add_item(block)
    return box

def card(*blocks, timeout: Optional[float] = None) -> ui.LayoutView:
    view = ui.LayoutView(timeout=timeout)
    view.add_item(container(*blocks))
    return view

def button(
    callback: Optional[Callback] = None,
    *,
    label: Optional[str] = None,
    emoji: Optional[str] = None,
    style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    disabled: bool = False,
    url: Optional[str] = None,
) -> ui.Button:
    item = ui.Button(label=label, emoji=emoji, style=discord.ButtonStyle.link if url else style, disabled=disabled, url=url)
    if callback is not None:
        item.callback = callback
    return item

def select(
    callback: Callback,
    options: list,
    *,
    placeholder: str,
    min_values: int = 1,
    max_values: int = 1,
) -> ui.Select:
    item = ui.Select(placeholder=placeholder, options=options, min_values=min_values, max_values=max_values)
    item.callback = callback
    return item

def track_block(lines: list, thumbnail: Optional[str] = None, accessory: Optional[ui.Item] = None):
    displays = [text(line) for line in lines]
    thumb = clean_thumbnail(thumbnail)
    if accessory is None and thumb and thumb.startswith(("http://", "https://")):
        accessory = ui.Thumbnail(thumb)
    if accessory is None:
        return displays
    return ui.Section(*displays, accessory=accessory)

class MusicView(ui.LayoutView):
    def __init__(
        self,
        owner: Optional[discord.abc.User],
        *,
        time: Optional[float] = None,
        idle: Optional[float] = None,
        deny: Optional[str] = None,
    ) -> None:
        super().__init__(timeout=idle)
        self.owner = owner
        self.deny = deny
        self.message: Optional[discord.Message] = None
        self._timeout_task: Optional[asyncio.Task] = None
        self._deadline = asyncio.get_running_loop().call_later(time, self._expire) if time else None

    def _expire(self) -> None:
        if not self.is_finished():
            self.stop()
            self._timeout_task = asyncio.create_task(self.on_timeout())

    def stop(self) -> None:
        if self._deadline is not None:
            self._deadline.cancel()
        super().stop()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.owner is None or interaction.user.id == self.owner.id:
            return True
        deny = self.deny or f"**{E.cross} Only {self.owner.display_name} can use this menu.**"
        await interaction.response.send_message(view=card(deny), ephemeral=True)
        return False

    def render(self, *items) -> None:
        self.clear_items()
        for item in _flatten(items):
            self.add_item(item)

    async def refresh(self, interaction: discord.Interaction) -> None:
        if interaction.response.is_done():
            await interaction.edit_original_response(view=self)
        else:
            await interaction.response.edit_message(view=self)

    async def edit(self, view: ui.LayoutView) -> None:
        if self.message is not None:
            try:
                await self.message.edit(view=view)
            except discord.HTTPException:
                pass

    async def grey_out(self) -> None:
        """Leave the message in place, but grey out everything that no longer works."""
        for item in self.walk_children():
            if isinstance(item, (ui.Button, ui.Select)) and not getattr(item, "url", None):
                item.disabled = True
        await self.edit(self)

    async def replace(self, view: ui.LayoutView) -> None:
        self.stop()
        await self.edit(view)

    async def delete(self) -> None:
        self.stop()
        if self.message is not None:
            try:
                await self.message.delete()
            except discord.HTTPException:
                pass
