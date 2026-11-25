import discord
from discord import ui
from typing import Optional, List

class V2:
    COLOR_SUCCESS = 0x57F287
    COLOR_ERROR = 0xED4245
    COLOR_WARNING = 0xFEE75C
    COLOR_INFO = 0x5865F2
    COLOR_DEFAULT = None
    COLOR_ACCENT = None

    @staticmethod
    def container(*items, color: Optional[int] = None, spoiler: bool = False) -> ui.Container:
        return ui.Container(*items, accent_color=color, spoiler=spoiler)

    @staticmethod
    def view(*items, timeout: Optional[float] = 180.0) -> ui.LayoutView:
        layout = ui.LayoutView(timeout=timeout)
        for item in items:
            layout.add_item(item)
        return layout

    @staticmethod
    def simple(text: str, *, title: Optional[str] = None, footer: Optional[str] = None, color: Optional[int] = None, thumbnail: Optional[str] = None, image: Optional[str] = None, buttons: Optional[List[ui.Button]] = None, timeout: Optional[float] = 180.0) -> ui.LayoutView:
        c = ui.Container(accent_color=color)
        if title and thumbnail:
            c.add_item(ui.Section(ui.TextDisplay(f"## {title}\n{text}"), accessory=ui.Thumbnail(thumbnail)))
        elif thumbnail:
            c.add_item(ui.Section(ui.TextDisplay(text), accessory=ui.Thumbnail(thumbnail)))
        else:
            if title:
                c.add_item(ui.TextDisplay(f"## {title}"))
            if text:
                c.add_item(ui.TextDisplay(text))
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
        return v

    @staticmethod
    def card(*, title: Optional[str] = None, description: Optional[str] = None, fields: Optional[List[tuple]] = None, footer: Optional[str] = None, color: Optional[int] = None, thumbnail: Optional[str] = None, image: Optional[str] = None, author: Optional[str] = None, buttons: Optional[List[ui.Button]] = None, select: Optional[ui.Select] = None, timeout: Optional[float] = 180.0) -> ui.LayoutView:
        c = ui.Container(accent_color=color)
        header_parts = []
        if author:
            header_parts.append(f"-# {author}")
        if title:
            header_parts.append(f"## {title}")
        if description:
            header_parts.append(description)
        header_text = "\n".join(header_parts)
        if header_text and thumbnail:
            c.add_item(ui.Section(ui.TextDisplay(header_text), accessory=ui.Thumbnail(thumbnail)))
        elif header_text:
            c.add_item(ui.TextDisplay(header_text))
        if fields:
            if header_text:
                c.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
            field_lines = [f"**{fname}**\n{fval}" for fname, fval in fields]
            c.add_item(ui.TextDisplay("\n\n".join(field_lines)))
        if image:
            c.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
            gallery = ui.MediaGallery()
            gallery.add_item(media=image)
            c.add_item(gallery)
        if footer:
            c.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
            c.add_item(ui.TextDisplay(f"-# {footer}"))
        if select:
            row = ui.ActionRow()
            row.add_item(select)
            c.add_item(row)
        if buttons:
            for i in range(0, len(buttons), 5):
                row = ui.ActionRow()
                for btn in buttons[i:i + 5]:
                    row.add_item(btn)
                c.add_item(row)
        v = ui.LayoutView(timeout=timeout)
        v.add_item(c)
        return v

    @staticmethod
    def section_card(sections: List[dict], *, title: Optional[str] = None, footer: Optional[str] = None, color: Optional[int] = None, timeout: Optional[float] = 180.0) -> ui.LayoutView:
        c = ui.Container(accent_color=color)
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
        return v

    @staticmethod
    def embed_to_v2(embed: discord.Embed, *, buttons: Optional[List[ui.Button]] = None, select: Optional[ui.Select] = None, timeout: Optional[float] = 180.0) -> ui.LayoutView:
        fields = [(f.name, f.value) for f in embed.fields] if embed.fields else None
        return V2.card(
            title=embed.title,
            description=embed.description,
            fields=fields,
            footer=embed.footer.text if embed.footer else None,
            color=None,
            thumbnail=embed.thumbnail.url if embed.thumbnail else None,
            image=embed.image.url if embed.image else None,
            author=embed.author.name if embed.author else None,
            buttons=buttons,
            select=select,
            timeout=timeout,
        )

    @staticmethod
    def confirm_view(text: str, *, title: Optional[str] = None, color: Optional[int] = None, confirm_label: str = "Confirm", cancel_label: str = "Cancel", confirm_style: discord.ButtonStyle = discord.ButtonStyle.green, cancel_style: discord.ButtonStyle = discord.ButtonStyle.red, timeout: float = 60.0):
        confirm_btn = ui.Button(label=confirm_label, style=confirm_style)
        cancel_btn = ui.Button(label=cancel_label, style=cancel_style)
        return V2.simple(text, title=title, color=color, buttons=[confirm_btn, cancel_btn], timeout=timeout), confirm_btn, cancel_btn
