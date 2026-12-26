from __future__ import annotations
import asyncio
from typing import TYPE_CHECKING, Any, Dict, Optional
import discord
from discord.ext import commands
from discord.ext import menus
from discord.ext.commands import Context
from discord import Interaction, ButtonStyle
from utils.emojis import E
from core.v2 import V2

if TYPE_CHECKING:
    from core import Bot

class Paginator(discord.ui.View):
    message: Optional[discord.Message] = None

    def __init__(self, source: menus.PageSource, *, ctx: Context | Interaction, check_embeds: bool = True, compact: bool = False):
        super().__init__()
        self.source: menus.PageSource = source
        self.check_embeds: bool = check_embeds
        self.ctx = ctx
        self.current_page: int = 0
        self.compact: bool = compact
        self.input_lock = asyncio.Lock()
        self.clear_items()
        self.fill_items()

    def fill_items(self) -> None:
        if self.source.is_paginating():
            max_pages = self.source.get_max_pages()
            use_last_and_first = max_pages is not None and max_pages >= 2
            if use_last_and_first:
                self.add_item(self.first_page_button)
            self.add_item(self.previous_page_button)
            if not self.compact:
                self.add_item(self.stop_button)
            self.add_item(self.next_page_button)
            if use_last_and_first:
                self.add_item(self.last_page_button)

    async def _get_kwargs_from_page(self, page: int) -> Dict[str, Any]:
        value = await discord.utils.maybe_coroutine(self.source.format_page, self, page)
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            return {"content": value}
        if isinstance(value, discord.Embed):
            # Legacy page source: bridge the embed into a CV2 container.
            return {"view": V2.from_view(value, self)}
        if isinstance(value, discord.ui.LayoutView):
            return {"view": value}
        return {}

    def _finalize(self, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        """Make sure exactly one ``view`` is passed and that pagination
        controls live inside the CV2 container rather than beside it."""
        kwargs = dict(kwargs)
        layout = kwargs.pop("view", None)
        if isinstance(layout, discord.ui.LayoutView):
            # Discord rejects content= next to a Components V2 view.
            V2.with_content(layout, kwargs.pop("content", None))
        if layout is None:
            kwargs["view"] = self
            return kwargs
        if isinstance(layout, discord.ui.LayoutView):
            container = layout.children[0] if layout.children else None
            if isinstance(container, discord.ui.Container):
                has_row = any(isinstance(ch, discord.ui.ActionRow) for ch in container.children)
                if not has_row and self.children:
                    row = discord.ui.ActionRow()
                    for child in list(self.children)[:5]:
                        row.add_item(child)
                    container.add_item(row)
            if getattr(self, "_v2_layout", None) is not layout:
                layout = V2.bridge(layout, self, timeout=self.timeout)
        kwargs["view"] = layout
        return kwargs

    async def show_page(self, interaction: discord.Interaction, page_number: int) -> None:
        page = await self.source.get_page(page_number)
        self.current_page = page_number
        kwargs = await self._get_kwargs_from_page(page)
        self._update_labels(page_number)
        if kwargs:
            if interaction.response.is_done():
                if self.message:
                    await self.message.edit(**self._finalize(kwargs))
            else:
                await interaction.response.edit_message(**self._finalize(kwargs))

    def _update_labels(self, page_number: int) -> None:
        self.first_page_button.disabled = page_number == 0
        if self.compact:
            max_pages = self.source.get_max_pages()
            self.last_page_button.disabled = max_pages is None or (page_number + 1) >= max_pages
            self.next_page_button.disabled = max_pages is not None and (page_number + 1) >= max_pages
            self.previous_page_button.disabled = page_number == 0
            return
        self.previous_page_button.disabled = page_number == 0
        max_pages = self.source.get_max_pages()
        if max_pages is not None:
            self.last_page_button.disabled = (page_number + 1) >= max_pages
            self.next_page_button.disabled = (page_number + 1) >= max_pages

    async def show_checked_page(self, interaction: discord.Interaction, page_number: int) -> None:
        max_pages = self.source.get_max_pages()
        try:
            if max_pages is None or max_pages > page_number >= 0:
                await self.show_page(interaction, page_number)
        except IndexError:
            pass

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        user = self.ctx.user if isinstance(self.ctx, Interaction) else self.ctx.author
        bot = self.ctx.client if isinstance(self.ctx, Interaction) else self.ctx.bot
        owner_ids = getattr(bot, "owner_ids", None) or set()
        owner_id = getattr(bot, "owner_id", None)
        if interaction.user and (interaction.user.id in owner_ids or interaction.user.id == owner_id or interaction.user.id == user.id):
            return True
        await interaction.response.send_message(view=V2.simple("This menu isn't for you."), ephemeral=True)
        return False

    async def on_timeout(self) -> None:
        if self.message:
            for child in self.children:
                if isinstance(child, discord.ui.Button):
                    child.disabled = True
            try:
                await self.message.edit(content=None, view=getattr(self, "_v2_layout", None) or self)
            except Exception:
                pass

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(view=V2.simple("An unknown error occurred, sorry"), ephemeral=True)
        else:
            await interaction.response.send_message(view=V2.simple("An unknown error occurred, sorry"), ephemeral=True)

    def update_styles(self, **kwargs):
        first_button_emoji = kwargs.get("first_button_emoji") or E.FIRST
        previous_button_emoji = kwargs.get("previous_button_emoji") or E.PREV
        next_button_emoji = kwargs.get("next_button_emoji") or E.NEXT
        last_button_emoji = kwargs.get("last_button_emoji") or E.LAST
        stop_button_emoji = kwargs.get("stop_button_emoji") or E.DELETE

        first_button_style = kwargs.get("first_button_style") or ButtonStyle.secondary
        previous_button_style = kwargs.get("previous_button_style") or ButtonStyle.secondary
        stop_button_style = kwargs.get("stop_button_style") or ButtonStyle.red
        next_button_style = kwargs.get("next_button_style") or ButtonStyle.secondary
        last_button_style = kwargs.get("last_button_style") or ButtonStyle.secondary

        self.first_page_button.emoji = first_button_emoji
        self.previous_page_button.emoji = previous_button_emoji
        self.stop_button.emoji = stop_button_emoji
        self.next_page_button.emoji = next_button_emoji
        self.last_page_button.emoji = last_button_emoji

        self.first_page_button.style = first_button_style
        self.previous_page_button.style = previous_button_style
        self.stop_button.style = stop_button_style
        self.next_page_button.style = next_button_style
        self.last_page_button.style = last_button_style

    async def paginate(self, *, content: Optional[str] = None, ephemeral: bool = False, **kwargs) -> None:
        self.update_styles(**kwargs)
        if isinstance(self.ctx, Interaction):
            await self.source._prepare_once()
            page = await self.source.get_page(0)
            kw = await self._get_kwargs_from_page(page)
            if content:
                kw.setdefault("content", content)
            self._update_labels(0)
            await self.ctx.response.send_message(**self._finalize(kw), ephemeral=ephemeral)
            self.message = await self.ctx.original_response()
            return
        await self.source._prepare_once()
        page = await self.source.get_page(0)
        kw = await self._get_kwargs_from_page(page)
        if content:
            kw.setdefault("content", content)
        self._update_labels(0)
        self.message = await self.ctx.send(**self._finalize(kw), ephemeral=ephemeral)

    @discord.ui.button()
    async def first_page_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.show_page(interaction, 0)

    @discord.ui.button()
    async def previous_page_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.show_checked_page(interaction, self.current_page - 1)

    @discord.ui.button()
    async def stop_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        await interaction.delete_original_response()
        self.stop()

    @discord.ui.button()
    async def next_page_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.show_checked_page(interaction, self.current_page + 1)

    @discord.ui.button()
    async def last_page_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.show_page(interaction, self.source.get_max_pages() - 1)
