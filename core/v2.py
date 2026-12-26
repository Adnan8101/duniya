import discord
from discord import ui
from discord.ui.select import BaseSelect
from typing import Optional, List


class _Container(ui.Container):
    """Container with **no** accent colour bar.

    The bot's design language is a plain, borderless container: the coloured
    strip Discord draws down the left edge of a container is intentionally
    suppressed everywhere.  ``color=`` arguments are still accepted by the
    :class:`V2` helpers so existing call sites keep working, but they are
    ignored on serialisation.
    """

    def to_component_dict(self):
        data = super().to_component_dict()
        # Drop the left-hand accent bar entirely (also works around discord.py's
        # truthiness bug where accent_color=0 was silently lost).
        data["accent_color"] = None
        return data


class _BridgedLayout(ui.LayoutView):
    """Live CV2 layout that stays wired to the legacy ``ui.View`` it was built from.

    Discord dispatches a click through the layout that was sent, not through the
    original view, so without this link the view's author check, timeout, error
    handler and ``stop()``/``wait()`` would silently stop working.
    """

    def __init__(self, source: ui.View, *, timeout: Optional[float]):
        super().__init__(timeout=timeout)
        self._source = source
        previous = getattr(source, "_v2_layout", None)
        source._v2_layout = self
        if previous is None:
            original_stop = source.stop

            def stop():
                original_stop()
                live = source._v2_layout
                if not live.is_finished():
                    ui.LayoutView.stop(live)

            source.stop = stop

    def __getattr__(self, name):
        # Button/Select subclasses read custom attributes through ``self.view``.
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.__dict__["_source"], name)

    def __setattr__(self, name, value):
        if name.startswith("_") or hasattr(type(self), name) or "_source" not in self.__dict__:
            super().__setattr__(name, value)
        else:
            setattr(self._source, name, value)

    def stop(self) -> None:
        super().stop()
        if not self._source.is_finished():
            self._source.stop()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await self._source.interaction_check(interaction)

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        await self._source.on_error(interaction, error, item)

    async def on_timeout(self) -> None:
        source = self._source
        live = source._v2_layout
        # A re-render replaced this layout: only the one on screen may time out.
        if source.is_finished() or (live is not self and live.is_dispatching()):
            return
        await source.on_timeout()
        source.stop()


class V2:
    MAX_TEXT = 4000  # Discord's limit for all text in one Components V2 message
    COLOR_SUCCESS = 0x57F287
    COLOR_ERROR = 0xED4245
    COLOR_WARNING = 0xFEE75C
    COLOR_INFO = 0x5865F2
    COLOR_DEFAULT = None
    COLOR_ACCENT = None

    @staticmethod
    def container(*items, color: Optional[int] = None, spoiler: bool = False) -> ui.Container:
        return _Container(*items, accent_color=color, spoiler=spoiler)

    @staticmethod
    def view(*items, timeout: Optional[float] = 180.0) -> ui.LayoutView:
        layout = ui.LayoutView(timeout=timeout)
        for item in items:
            layout.add_item(item)
        return layout

    @staticmethod
    def simple(text: str, *, title: Optional[str] = None, footer: Optional[str] = None, color: Optional[int] = None, thumbnail: Optional[str] = None, image: Optional[str] = None, buttons: Optional[List[ui.Button]] = None, timeout: Optional[float] = 180.0) -> ui.LayoutView:
        c = _Container(accent_color=color)
        if title and thumbnail:
            c.add_item(ui.Section(ui.TextDisplay(V2._clamp(f"## {title}\n{text}")), accessory=ui.Thumbnail(thumbnail)))
        elif thumbnail:
            c.add_item(ui.Section(ui.TextDisplay(V2._clamp(text)), accessory=ui.Thumbnail(thumbnail)))
        else:
            if title:
                c.add_item(ui.TextDisplay(f"## {title}"))
            if text:
                c.add_item(ui.TextDisplay(V2._clamp(text)))
        if image:
            gallery = ui.MediaGallery()
            gallery.add_item(media=image)
            c.add_item(gallery)
        if footer:
            c.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
            c.add_item(ui.TextDisplay(f"-# {footer}"))
        if buttons:
            row = ui.ActionRow()
            for btn in buttons[:5]:
                row.add_item(btn)
            c.add_item(row)
        v = ui.LayoutView(timeout=timeout)
        v.add_item(c)
        return V2._fit(v)

    @staticmethod
    def card(*, title: Optional[str] = None, description: Optional[str] = None, fields: Optional[List[tuple]] = None, footer: Optional[str] = None, color: Optional[int] = None, thumbnail: Optional[str] = None, image: Optional[str] = None, author: Optional[str] = None, buttons: Optional[List[ui.Button]] = None, select: Optional[ui.Select] = None, timeout: Optional[float] = 180.0) -> ui.LayoutView:
        c = _Container(accent_color=color)
        header_parts = []
        if author:
            header_parts.append(f"-# {author}")
        if title:
            header_parts.append(f"## {title}")
        if description:
            header_parts.append(description)
        header_text = V2._clamp("\n".join(header_parts))
        if header_text and thumbnail:
            c.add_item(ui.Section(ui.TextDisplay(header_text), accessory=ui.Thumbnail(thumbnail)))
        elif header_text:
            c.add_item(ui.TextDisplay(header_text))
        if fields:
            if header_text:
                c.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
            field_lines = [f"**{fname}**\n{fval}" for fname, fval in fields]
            c.add_item(ui.TextDisplay(V2._clamp("\n\n".join(field_lines))))
        if image:
            c.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
            gallery = ui.MediaGallery()
            gallery.add_item(media=image)
            c.add_item(gallery)
        if footer:
            c.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
            c.add_item(ui.TextDisplay(f"-# {footer}"))
        if select:
            selects = select if isinstance(select, (list, tuple)) else [select]
            for sel in selects:
                if sel is None:
                    continue
                row = ui.ActionRow()
                row.add_item(sel)
                c.add_item(row)
        if buttons:
            for i in range(0, len(buttons), 5):
                row = ui.ActionRow()
                for btn in buttons[i:i + 5]:
                    row.add_item(btn)
                c.add_item(row)
        v = ui.LayoutView(timeout=timeout)
        v.add_item(c)
        return V2._fit(v)

    @staticmethod
    def section_card(sections: List[dict], *, title: Optional[str] = None, footer: Optional[str] = None, color: Optional[int] = None, timeout: Optional[float] = 180.0) -> ui.LayoutView:
        c = _Container(accent_color=color)
        if title:
            c.add_item(ui.TextDisplay(f"## {title}"))
            c.add_item(ui.Separator())
        for i, sec in enumerate(sections):
            text = sec.get("text", "")
            thumb = sec.get("thumbnail")
            btn = sec.get("button")
            if thumb:
                c.add_item(ui.Section(ui.TextDisplay(text), accessory=ui.Thumbnail(thumb)))
            elif btn:
                c.add_item(ui.Section(ui.TextDisplay(text), accessory=btn))
            else:
                c.add_item(ui.TextDisplay(text))
            if i < len(sections) - 1:
                c.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
        if footer:
            c.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
            c.add_item(ui.TextDisplay(f"-# {footer}"))
        v = ui.LayoutView(timeout=timeout)
        v.add_item(c)
        return V2._fit(v)

    @staticmethod
    def _clamp(text: Optional[str], limit: int = 3900) -> Optional[str]:
        if text is None:
            return None
        text = str(text)
        return text if len(text) <= limit else text[: limit - 1] + "\u2026"

    @staticmethod
    def _fit(layout: ui.LayoutView) -> ui.LayoutView:
        """Trim the longest text blocks until the whole message fits Discord's limit."""
        blocks = [item for item in layout.walk_children() if isinstance(item, ui.TextDisplay)]
        excess = sum(len(block.content) for block in blocks) - V2.MAX_TEXT
        while excess > 0:
            longest = max(blocks, key=lambda block: len(block.content))
            size = len(longest.content)
            longest.content = V2._clamp(longest.content, max(1, size - excess))
            excess -= size - len(longest.content)
        return layout

    @staticmethod
    def bridge(layout: ui.LayoutView, view: ui.View, *, timeout: Optional[float] = None) -> ui.LayoutView:
        """Return ``layout`` rebuilt so clicks still go through ``view``'s checks and timeout."""
        live = _BridgedLayout(view, timeout=timeout)
        for child in list(layout.children):
            layout.remove_item(child)
            live.add_item(child)
        return live

    @staticmethod
    def with_content(layout: ui.LayoutView, content: Optional[str]) -> ui.LayoutView:
        """Fold a plain ``content=`` string into an existing CV2 layout.

        Discord rejects any message that carries ``content`` while the
        ``IS_COMPONENTS_V2`` flag is set (400 BAD REQUEST), so a call like
        ``send(content=ping, view=V2.embed_to_v2(embed))`` has to become a
        single container instead.  The text is prepended as a TextDisplay at
        the top of the layout's first container, which preserves reading order
        and keeps the mention/ping semantics of the original content.
        """
        if layout is None or content is None:
            return layout
        text = str(content).strip()
        if not text:
            return layout
        display = ui.TextDisplay(V2._clamp(text))
        for child in layout.children:
            if isinstance(child, ui.Container):
                child._children.insert(0, display)
                display._parent = child
                break
        else:
            layout.add_item(V2.container(display))
        return V2._fit(layout)

    @staticmethod
    def embed_to_v2(embed: discord.Embed, *, buttons: Optional[List[ui.Button]] = None, select: Optional[ui.Select] = None, timeout: Optional[float] = 180.0) -> ui.LayoutView:
        fields = [(f.name, f.value) for f in embed.fields] if embed.fields else None
        color = embed.color.value if embed.color is not None else None
        footer = embed.footer.text if embed.footer else None
        if embed.timestamp and footer:
            footer = f"{footer} \u2022 {embed.timestamp:%Y-%m-%d %H:%M} UTC"
        elif embed.timestamp:
            footer = f"{embed.timestamp:%Y-%m-%d %H:%M} UTC"
        layout = V2.card(
            title=V2._clamp(embed.title),
            description=V2._clamp(embed.description),
            fields=[(V2._clamp(n, 250), V2._clamp(v)) for n, v in fields] if fields else None,
            footer=V2._clamp(footer),
            color=color,
            thumbnail=embed.thumbnail.url if embed.thumbnail else None,
            image=embed.image.url if embed.image else None,
            author=V2._clamp(embed.author.name) if embed.author else None,
            buttons=buttons,
            select=select,
            timeout=timeout,
        )
        # A container must never be empty; fall back to a zero-width space.
        container = layout.children[0]
        if not container.children:
            container.add_item(ui.TextDisplay("\u200b"))
        return layout

    @staticmethod
    def from_view(embed: discord.Embed, view, *, timeout: Optional[float] = None) -> ui.LayoutView:
        """Bridge a legacy embed + legacy ui.View into a single CV2 layout.

        The button/select instances are reused so their callbacks keep working,
        and the returned layout delegates its checks, timeout and stop() to ``view``.
        """
        if isinstance(view, _BridgedLayout):
            view = view._source
        buttons: List[ui.Button] = []
        selects: List[ui.Select] = []
        for child in list(getattr(view, "children", []) or []):
            if isinstance(child, ui.Button):
                buttons.append(child)
            elif isinstance(child, BaseSelect):
                selects.append(child)
        if timeout is None:
            timeout = getattr(view, "timeout", 180.0)
        # Remember the source embed so a later re-render (e.g. on_timeout)
        # can rebuild the container instead of dropping back to a bare view.
        try:
            view._v2_embed = embed
        except Exception:
            pass
        layout = V2.embed_to_v2(
            embed,
            buttons=buttons or None,
            select=selects or None,
            timeout=timeout,
        )
        return V2.bridge(layout, view, timeout=timeout) if isinstance(view, ui.View) else layout

    @staticmethod
    def refresh(view, embed=None):
        """Rebuild the CV2 layout for a legacy view that was previously sent
        through :meth:`from_view`.  Falls back to the view itself."""
        embed = embed if embed is not None else getattr(view, "_v2_embed", None)
        if embed is None:
            return getattr(view, "_v2_layout", None) or view
        return V2.from_view(embed, view)

    @staticmethod
    def merge(embeds, *, buttons: Optional[List[ui.Button]] = None, select: Optional[ui.Select] = None, timeout: Optional[float] = 180.0) -> ui.LayoutView:
        """Merge several legacy embeds into one CV2 container.

        Used by the few multi-embed messages (e.g. battleship) where Discord's
        old ``embeds=[...]`` API was in play.  Text is concatenated, images are
        collected into a single MediaGallery, and the first accent colour wins.
        """
        embeds = [e for e in embeds if e is not None]
        color = None
        texts: List[str] = []
        images: List[str] = []
        footer = None
        for embed in embeds:
            if color is None and embed.color is not None:
                color = embed.color.value
            if embed.author:
                texts.append(f"-# {embed.author.name}")
            if embed.title:
                texts.append(f"## {embed.title}")
            if embed.description:
                texts.append(embed.description)
            for field in embed.fields:
                texts.append(f"**{field.name}**\n{field.value}")
            if embed.thumbnail and embed.thumbnail.url:
                images.append(embed.thumbnail.url)
            if embed.image and embed.image.url:
                images.append(embed.image.url)
            if embed.footer and embed.footer.text:
                footer = embed.footer.text

        c = _Container(accent_color=color)
        body = V2._clamp("\n\n".join(texts))
        if body:
            c.add_item(ui.TextDisplay(body))
        if images:
            gallery = ui.MediaGallery()
            for url in images[:10]:
                gallery.add_item(media=url)
            c.add_item(gallery)
        if footer:
            c.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
            c.add_item(ui.TextDisplay(f"-# {V2._clamp(footer)}"))
        if select:
            for sel in (select if isinstance(select, (list, tuple)) else [select]):
                if sel is None:
                    continue
                row = ui.ActionRow()
                row.add_item(sel)
                c.add_item(row)
        if buttons:
            for i in range(0, len(buttons), 5):
                row = ui.ActionRow()
                for btn in buttons[i:i + 5]:
                    row.add_item(btn)
                c.add_item(row)
        if not c.children:
            c.add_item(ui.TextDisplay("\u200b"))
        layout = ui.LayoutView(timeout=timeout)
        layout.add_item(c)
        return V2._fit(layout)

    @staticmethod
    def confirm_view(text: str, *, title: Optional[str] = None, color: Optional[int] = None, confirm_label: str = "Confirm", cancel_label: str = "Cancel", confirm_style: discord.ButtonStyle = discord.ButtonStyle.green, cancel_style: discord.ButtonStyle = discord.ButtonStyle.red, timeout: float = 60.0):
        confirm_btn = ui.Button(label=confirm_label, style=confirm_style)
        cancel_btn = ui.Button(label=cancel_label, style=cancel_style)
        return V2.simple(text, title=title, color=color, buttons=[confirm_btn, cancel_btn], timeout=timeout), confirm_btn, cancel_btn
