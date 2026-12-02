from __future__ import annotations
import discord
from discord import ui
from discord.ext import menus
from discord.ext import commands
from .paginator import Paginator as EmbedPaginator
from discord.ext.commands import Context
from typing import Any, List

from core.v2 import V2


class FieldPagePaginator(menus.ListPageSource):
    def __init__(self, entries: list[tuple[Any, Any]], *, per_page: int = 10, inline: bool = False, **kwargs) -> None:
        super().__init__(entries, per_page=per_page)
        self.title: str | None = kwargs.get("title")
        self.description: str | None = kwargs.get("description")
        self.color: int = 0x000000
        self.inline: bool = inline

    async def format_page(self, menu: EmbedPaginator, entries: list[tuple[Any, Any]]) -> ui.LayoutView:
        maximum = self.get_max_pages()
        footer = None
        if maximum > 1:
            footer = f"\u2022 Page {menu.current_page + 1}/{maximum} | Requested by {menu.ctx.author.display_name}"
        return V2.card(
            title=self.title,
            description=self.description,
            fields=[(key, value) for key, value in entries],
            footer=footer,
            color=self.color,
        )


class TextPaginator(menus.ListPageSource):
    def __init__(self, text, *, prefix="```", suffix="```", max_size=2000):
        pages = commands.Paginator(prefix=prefix, suffix=suffix, max_size=max_size - 200)
        for line in text.split("\n"):
            pages.add_line(line)
        super().__init__(entries=pages.pages, per_page=1)

    async def format_page(self, menu, content):
        maximum = self.get_max_pages()
        if maximum > 1:
            return f"{content} Page {menu.current_page + 1}/{maximum}"
        return content


class DescriptionEmbedPaginator(menus.ListPageSource):
    def __init__(self, entries: list[Any], *, per_page: int = 10, **kwargs) -> None:
        super().__init__(entries, per_page=per_page)
        self.title: str | None = kwargs.get("title")
        self.color: int = 0x000000

    async def format_page(self, menu: EmbedPaginator, entries: list[Any]) -> ui.LayoutView:
        maximum = self.get_max_pages()
        footer = None
        if maximum > 1:
            footer = f"\u2022 Page {menu.current_page + 1}/{maximum} | Requested by {menu.ctx.author.display_name}"
        return V2.card(
            title=self.title,
            description="\n".join(entries),
            footer=footer,
            color=self.color,
        )
