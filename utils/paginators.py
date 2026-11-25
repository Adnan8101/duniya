from __future__ import annotations
import discord
from discord.ext import menus
from discord.ext import commands
from .paginator import Paginator as EmbedPaginator
from discord.ext.commands import Context
from typing import Any, List

class FieldPagePaginator(menus.ListPageSource):
    def __init__(self, entries: list[tuple[Any, Any]], *, per_page: int = 10, inline: bool = False, **kwargs) -> None:
        super().__init__(entries, per_page=per_page)
        self.embed: discord.Embed = discord.Embed(
            title=kwargs.get("title"),
            description=kwargs.get("description"),
            color=0x000000,
        )
        self.inline: bool = inline

    async def format_page(self, menu: EmbedPaginator, entries: list[tuple[Any, Any]]) -> discord.Embed:
        self.embed.clear_fields()
        for key, value in entries:
            self.embed.add_field(name=key, value=value, inline=self.inline)
        maximum = self.get_max_pages()
        if maximum > 1:
            text = f"• Page {menu.current_page + 1}/{maximum} | Requested by {menu.ctx.author.display_name}"
            self.embed.set_footer(text=text)
        return self.embed

class TextPaginator(menus.ListPageSource):
    def __init__(self, text, *, prefix="```", suffix="```", max_size=2000):
        pages = commands.Paginator(prefix=prefix, suffix=suffix, max_size=max_size - 200)
        for line in text.split("\n"):
            pages.add_line(line)
        super().__init__(entries=pages.pages, per_page=1)

    async def format_page(self, menu, content):
        maximum = self.get_max_pages()
        if maximum > 1:
            return f"{content} Yuna • Page {menu.current_page + 1}/{maximum}"
        return content

class DescriptionEmbedPaginator(menus.ListPageSource):
    def __init__(self, entries: list[Any], *, per_page: int = 10, **kwargs) -> None:
        super().__init__(entries, per_page=per_page)
        self.embed: discord.Embed = discord.Embed(
            title=kwargs.get("title"),
            color=0x000000,
        )

    async def format_page(self, menu: EmbedPaginator, entries: list[Any]) -> discord.Embed:
        self.embed.clear_fields()
        self.embed.description = "\n".join(entries)
        maximum = self.get_max_pages()
        if maximum > 1:
            text = f"• Page {menu.current_page + 1}/{maximum} | Requested by {menu.ctx.author.display_name}"
            self.embed.set_footer(text=text)
        return self.embed
