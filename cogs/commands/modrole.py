"""
Modrole commands: add / remove / edit / show / limit.

The authorization engine lives in ``utils/modrole.py``; this cog only manages
configuration and provides the interactive menus.
"""

from __future__ import annotations

import math
import re
import time
from typing import Callable, Dict, List, Optional

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

from core.v2 import V2
from utils.emojis import E
from utils.Tools import blacklist_check, ignore_check
from utils.modrole import (
    MAX_ACTIONS,
    MAX_MODROLES_PER_GUILD,
    MAX_WINDOW,
    Limit,
    ModroleAccessDenied,
    PermissionEntry,
    RoleConfig,
    format_duration,
    modrole,
    parse_duration,
)

NO_PINGS = discord.AllowedMentions.none()
PAGE_SIZE = 25
CATEGORY_WINDOW = 23          # categories per select page when paging (+2 nav options)
VIEW_TIMEOUT = 600
TEXT_BUDGET = 3500            # stay under Discord's 4000-char text limit per message

_CUSTOM_EMOJI_RE = re.compile(r"<a?:[A-Za-z0-9_~]{2,32}:(\d{15,25})>")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def can_manage(member: object) -> bool:
    """
    Only the server owner, or a member with Discord Administrator whose highest role
    is above the bot's highest role, can configure Modroles. Deliberately NOT
    grantable through a Modrole.
    """
    if not isinstance(member, discord.Member):
        return False
    guild = member.guild
    if member.id == guild.owner_id:
        return True
    return member.guild_permissions.administrator and member.top_role > guild.me.top_role


def manager_only():
    async def predicate(ctx: commands.Context) -> bool:
        if ctx.guild is None:
            raise commands.NoPrivateMessage()
        if can_manage(ctx.author):
            return True
        raise ModroleAccessDenied(
            "Only the server owner, or an Administrator whose highest role is above "
            f"{ctx.guild.me.top_role.mention}, can manage Modroles."
        )
    return commands.check(predicate)


def available_entries(bot: commands.Bot) -> List[PermissionEntry]:
    return [e for e in modrole.registry.entries() if bot.get_command(e.key) is not None]


def normalize_emoji(bot: commands.Bot, raw: str) -> Optional[str]:
    """Return a usable emoji string, None to clear, or raise ValueError."""
    raw = (raw or "").strip()
    if not raw:
        return None
    match = _CUSTOM_EMOJI_RE.fullmatch(raw)
    if match:
        if bot.get_emoji(int(match.group(1))) is None:
            raise ValueError("I can't use that custom emoji. It must be from a server I'm in.")
        return raw
    if len(raw) <= 16 and not any(ch.isspace() for ch in raw) and any(not ch.isascii() for ch in raw):
        return raw
    raise ValueError("That doesn't look like an emoji. Use a standard emoji or a custom one like `<:name:id>`.")


def panel(text: str, *, title: Optional[str] = None) -> ui.LayoutView:
    return V2.simple(text, title=title)


def truncate_lines(lines: List[str], budget: int) -> str:
    out: List[str] = []
    used = 0
    for index, line in enumerate(lines):
        if used + len(line) + 1 > budget:
            out.append(f"-# …and {len(lines) - index} more")
            break
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


def make_button(label: Optional[str], callback: Callable, *, style=discord.ButtonStyle.secondary,
                disabled: bool = False, emoji: Optional[str] = None) -> ui.Button:
    button = ui.Button(label=label, style=style, disabled=disabled, emoji=emoji)
    button.callback = callback
    return button


class OwnedLayout(ui.LayoutView):
    """A LayoutView only its invoker can use; disables itself on timeout."""

    def __init__(self, author: discord.abc.User, *, timeout: float = VIEW_TIMEOUT):
        super().__init__(timeout=timeout)
        self.author = author
        self.message: Optional[discord.Message] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.author.id:
            return True
        await interaction.response.send_message(view=V2.simple("Only the person who opened this menu can use it."), ephemeral=True)
        return False

    def disable_all(self) -> None:
        for item in self.walk_children():
            if isinstance(item, (ui.Button, ui.select.BaseSelect)):
                item.disabled = True

    async def on_timeout(self) -> None:
        self.disable_all()
        if self.message is not None:
            try:
                await self.message.edit(view=self, allowed_mentions=NO_PINGS)
            except discord.HTTPException:
                pass


# --------------------------------------------------------------------------- #
# modrole edit
# --------------------------------------------------------------------------- #

class EmojiModal(ui.Modal):
    def __init__(self, editor: "ModroleEditor", entries: List[PermissionEntry]):
        super().__init__(title="Command Emoji Response")
        self.editor = editor
        draft = editor.drafts[editor.role_id]
        options = []
        for e in entries:
            current = draft.emojis.get(e.key)
            options.append(discord.SelectOption(
                label=e.key[:100], value=e.key,
                description=(f"Current emoji: {current}" if current else "No emoji set")[:100],
            ))
        self.command_select = ui.Select(placeholder="Choose a command", options=options, min_values=1, max_values=1)
        self.emoji_input = ui.TextInput(
            placeholder="e.g. 🔨 or <:name:id>. Leave blank to remove.",
            required=False, max_length=64,
        )
        self.add_item(ui.Label(text="Command", component=self.command_select))
        self.add_item(ui.Label(
            text="Emoji",
            description="The bot reacts with this when a member uses the command through this Modrole.",
            component=self.emoji_input,
        ))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        editor = self.editor
        key = self.command_select.values[0]
        draft = editor.drafts[editor.role_id]
        try:
            emoji = normalize_emoji(interaction.client, self.emoji_input.value)
        except ValueError as exc:
            editor.notice = f"{E.WARN} {exc}"
        else:
            if emoji is None:
                draft.emojis.pop(key, None)
                editor.notice = f"Removed the emoji for `{key}`."
            else:
                draft.emojis[key] = emoji
                editor.notice = f"`{key}` will react with {emoji}."
        editor.render()
        await interaction.response.edit_message(view=editor, allowed_mentions=NO_PINGS)


class ModroleEditor(OwnedLayout):
    def __init__(self, ctx: commands.Context, config: Dict[int, RoleConfig], role_id: int):
        super().__init__(ctx.author)
        self.guild: discord.Guild = ctx.guild
        self.bot = ctx.bot
        self.saved: Dict[int, RoleConfig] = {rid: rc.copy() for rid, rc in config.items()}
        self.drafts: Dict[int, RoleConfig] = {rid: rc.copy() for rid, rc in config.items()}
        self.role_id = role_id
        self.entries = available_entries(self.bot)
        self.categories = sorted({e.category for e in self.entries}, key=str.lower)
        self.category: Optional[str] = self.categories[0] if self.categories else None
        self.cat_offset = 0
        self.page = 0
        self.notice: Optional[str] = None
        self.render()

    # ---- state helpers ---------------------------------------------------- #

    def _dirty(self, role_id: int) -> bool:
        a, b = self.drafts.get(role_id), self.saved.get(role_id)
        return a is not None and b is not None and (a.permissions != b.permissions or a.emojis != b.emojis)

    def _category_entries(self) -> List[PermissionEntry]:
        return [e for e in self.entries if e.category == self.category]

    def _page_count(self) -> int:
        return max(1, math.ceil(len(self._category_entries()) / PAGE_SIZE))

    def _page_entries(self) -> List[PermissionEntry]:
        entries = self._category_entries()
        return entries[self.page * PAGE_SIZE:(self.page + 1) * PAGE_SIZE]

    async def _refresh(self, interaction: discord.Interaction, notice: Optional[str] = None) -> None:
        self.notice = notice
        self.render()
        await interaction.response.edit_message(view=self, allowed_mentions=NO_PINGS)

    # ---- rendering -------------------------------------------------------- #

    def render(self) -> None:
        self.clear_items()
        role = self.guild.get_role(self.role_id)
        draft = self.drafts[self.role_id]
        valid = {e.key for e in self.entries}
        dirty = [rid for rid in self.drafts if self._dirty(rid)]

        container = ui.Container()
        header = (
            f"## Modrole Editor\n"
            f"{role.mention if role else f'`{self.role_id}`'} · "
            f"**{len(draft.permissions & valid)}** of **{len(valid)}** permissions enabled"
        )
        if dirty:
            header += f"\n-# {E.INFO} Unsaved changes in {len(dirty)} role{'s' if len(dirty) != 1 else ''}. Press **Save** to apply."
        container.add_item(ui.TextDisplay(header))
        if self.notice:
            container.add_item(ui.TextDisplay(f"-# {self.notice}"))
        container.add_item(ui.Separator())
        container.add_item(ui.ActionRow(self._role_select()))

        if not self.entries:
            container.add_item(ui.TextDisplay("No permission-gated commands are registered."))
        else:
            page_entries = self._page_entries()
            container.add_item(ui.ActionRow(self._category_select(draft)))
            lines = [f"### {self.category} · page {self.page + 1}/{self._page_count()}"]
            for e in page_entries:
                mark = E.ENABLED if e.key in draft.permissions else E.DISABLED
                emoji = draft.emojis.get(e.key)
                lines.append(f"{mark} `{e.key}` · {e.native_label}" + (f" · {emoji}" if emoji else ""))
            container.add_item(ui.TextDisplay("\n".join(lines)))
            container.add_item(ui.ActionRow(self._command_select(page_entries, draft)))
            container.add_item(ui.ActionRow(
                make_button(None, emoji=E.PREV, callback=self._on_prev, disabled=self.page == 0),
                make_button(None, emoji=E.NEXT, callback=self._on_next, disabled=self.page >= self._page_count() - 1),
                make_button("Enable category", emoji=E.ENABLED, callback=self._on_enable_category, style=discord.ButtonStyle.success),
                make_button("Disable category", emoji=E.DISABLED, callback=self._on_disable_category, style=discord.ButtonStyle.danger),
                make_button("Emoji", self._on_emoji, emoji=E.ADD_REACT),
            ))

        container.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
        container.add_item(ui.ActionRow(
            make_button("Save", emoji=E.VERIFIED, callback=self._on_save, style=discord.ButtonStyle.success, disabled=not dirty),
            make_button("Cancel", self._on_cancel, style=discord.ButtonStyle.danger),
        ))
        self.add_item(container)

    def _role_select(self) -> ui.Select:
        options = []
        roles = [self.guild.get_role(rid) for rid in self.drafts]
        for role in sorted((r for r in roles if r), key=lambda r: r.position, reverse=True)[:25]:
            count = len(self.drafts[role.id].permissions)
            options.append(discord.SelectOption(
                label=role.name[:100], value=str(role.id), default=role.id == self.role_id,
                description=f"{count} permission{'s' if count != 1 else ''}" + (" · unsaved" if self._dirty(role.id) else ""),
            ))
        if not options:  # every Modrole's Discord role was deleted while the editor was open
            options.append(discord.SelectOption(label="No Modroles left", value="0"))
        select = ui.Select(placeholder="Select a Modrole", options=options, disabled=options[0].value == "0")

        async def callback(interaction: discord.Interaction) -> None:
            self.role_id = int(select.values[0])
            await self._refresh(interaction)

        select.callback = callback
        return select

    def _category_select(self, draft: RoleConfig) -> ui.Select:
        cats = self.categories
        paged = len(cats) > 25
        shown = cats[self.cat_offset:self.cat_offset + CATEGORY_WINDOW] if paged else cats
        options = []
        if paged and self.cat_offset > 0:
            options.append(discord.SelectOption(label="Previous categories", value="__prev__", emoji=E.PREV))
        for cat in shown:
            keys = {e.key for e in self.entries if e.category == cat}
            on = len(keys & draft.permissions)
            options.append(discord.SelectOption(
                label=cat[:100], value=cat, default=cat == self.category,
                description=f"{on}/{len(keys)} enabled",
            ))
        if paged and self.cat_offset + CATEGORY_WINDOW < len(cats):
            options.append(discord.SelectOption(label="More categories", value="__next__", emoji=E.NEXT))
        select = ui.Select(placeholder="Select a category", options=options)

        async def callback(interaction: discord.Interaction) -> None:
            value = select.values[0]
            if value == "__prev__":
                self.cat_offset = max(0, self.cat_offset - CATEGORY_WINDOW)
            elif value == "__next__":
                self.cat_offset += CATEGORY_WINDOW
            else:
                self.category, self.page = value, 0
            await self._refresh(interaction)

        select.callback = callback
        return select

    def _command_select(self, entries: List[PermissionEntry], draft: RoleConfig) -> ui.Select:
        options = [
            discord.SelectOption(
                label=e.key[:100], value=e.key, default=e.key in draft.permissions,
                description=(e.description or f"Normally requires {e.native_label}")[:100],
            )
            for e in entries
        ]
        select = ui.Select(
            placeholder="Choose which commands this role can use",
            options=options, min_values=0, max_values=len(options),
        )

        async def callback(interaction: discord.Interaction) -> None:
            page_keys = {e.key for e in entries}
            role_draft = self.drafts[self.role_id]
            role_draft.permissions = (role_draft.permissions - page_keys) | set(select.values)
            await self._refresh(interaction)

        select.callback = callback
        return select

    # ---- buttons ---------------------------------------------------------- #

    async def _on_prev(self, interaction: discord.Interaction) -> None:
        self.page = max(0, self.page - 1)
        await self._refresh(interaction)

    async def _on_next(self, interaction: discord.Interaction) -> None:
        self.page = min(self._page_count() - 1, self.page + 1)
        await self._refresh(interaction)

    async def _on_enable_category(self, interaction: discord.Interaction) -> None:
        keys = {e.key for e in self._category_entries()}
        self.drafts[self.role_id].permissions |= keys
        await self._refresh(interaction, f"Enabled all {len(keys)} commands in **{self.category}**.")

    async def _on_disable_category(self, interaction: discord.Interaction) -> None:
        keys = {e.key for e in self._category_entries()}
        self.drafts[self.role_id].permissions -= keys
        await self._refresh(interaction, f"Disabled all commands in **{self.category}**.")

    async def _on_emoji(self, interaction: discord.Interaction) -> None:
        entries = self._page_entries()
        if not entries:
            await self._refresh(interaction, "No commands on this page.")
            return
        await interaction.response.send_modal(EmojiModal(self, entries))

    async def _on_save(self, interaction: discord.Interaction) -> None:
        if not can_manage(interaction.user):
            await interaction.response.send_message(view=V2.simple("You no longer have permission to manage Modroles."), ephemeral=True)
            return
        saved, gone = 0, []
        for rid in [rid for rid in self.drafts if self._dirty(rid)]:
            draft = self.drafts[rid]
            if await modrole.store.save_permissions(self.guild.id, rid, draft.permissions, draft.emojis):
                self.saved[rid] = draft.copy()
                saved += 1
            else:
                gone.append(rid)
        for rid in gone:  # removed from the Modrole system while the editor was open
            self.drafts.pop(rid, None)
            self.saved.pop(rid, None)
        if not self.drafts:
            self.stop()
            await interaction.response.edit_message(
                view=panel("Every role in this editor was removed from the Modrole system.", title="Modrole Editor"),
                allowed_mentions=NO_PINGS,
            )
            return
        if self.role_id not in self.drafts:
            self.role_id = next(iter(self.drafts))
        notice = f"{E.VERIFIED} Saved changes for {saved} role{'s' if saved != 1 else ''}."
        if gone:
            notice += f" {len(gone)} role(s) were removed from the Modrole system and skipped."
        await self._refresh(interaction, notice)

    async def _on_cancel(self, interaction: discord.Interaction) -> None:
        dirty = any(self._dirty(rid) for rid in self.drafts)
        self.stop()
        text = "Unsaved changes were discarded." if dirty else "No changes were pending."
        await interaction.response.edit_message(view=panel(text, title="Modrole Editor Closed"), allowed_mentions=NO_PINGS)


# --------------------------------------------------------------------------- #
# modrole limit
# --------------------------------------------------------------------------- #

class LimitModal(ui.Modal):
    def __init__(self, editor: "ModroleLimitEditor", keys: List[str], current: Optional[Limit], title: str):
        super().__init__(title=title[:45])
        self.editor = editor
        self.keys = keys
        self.max_input = ui.TextInput(
            label="Maximum actions",
            placeholder=f"1-{MAX_ACTIONS}. Leave both fields blank to remove the limit.",
            default=str(current.max_actions) if current else None,
            required=False, max_length=4,
        )
        self.window_input = ui.TextInput(
            label="Time window",
            placeholder=f"e.g. 30s, 10m, 1h, 1d (max {format_duration(MAX_WINDOW)})",
            default=format_duration(current.window) if current else None,
            required=False, max_length=16,
        )
        self.add_item(self.max_input)
        self.add_item(self.window_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        editor = self.editor
        raw_max = (self.max_input.value or "").strip()
        raw_window = (self.window_input.value or "").strip()
        label = f"`{self.keys[0]}`" if len(self.keys) == 1 else f"{len(self.keys)} commands"
        if not raw_max and not raw_window:
            for key in self.keys:
                editor.draft.pop(key, None)
            editor.notice = f"Removed the limit for {label}."
        else:
            try:
                if not raw_max.isdigit() or not 1 <= int(raw_max) <= MAX_ACTIONS:
                    raise ValueError(f"Maximum actions must be a whole number from 1 to {MAX_ACTIONS}.")
                limit = Limit(int(raw_max), parse_duration(raw_window))
            except ValueError as exc:
                editor.notice = f"{E.WARN} {exc}"
            else:
                for key in self.keys:
                    editor.draft[key] = limit
                editor.notice = f"{label}: **{limit.describe()}**."
        editor.render()
        await interaction.response.edit_message(view=editor, allowed_mentions=NO_PINGS)


class ModroleLimitEditor(OwnedLayout):
    def __init__(self, ctx: commands.Context, role: discord.Role, rc: RoleConfig):
        super().__init__(ctx.author)
        self.guild: discord.Guild = ctx.guild
        self.role = role
        self.saved: Dict[str, Limit] = dict(rc.limits)
        self.draft: Dict[str, Limit] = dict(rc.limits)
        valid = {e.key for e in available_entries(ctx.bot)}
        self.enabled = sorted(rc.permissions & valid)
        # Include stale limits (command since disabled) so they can be cleared.
        self.keys = sorted(set(self.enabled) | set(rc.limits))
        self.page = 0
        self.notice: Optional[str] = None
        self.render()

    def _page_count(self) -> int:
        return max(1, math.ceil(len(self.keys) / PAGE_SIZE))

    async def _refresh(self, interaction: discord.Interaction, notice: Optional[str] = None) -> None:
        self.notice = notice
        self.render()
        await interaction.response.edit_message(view=self, allowed_mentions=NO_PINGS)

    def render(self) -> None:
        self.clear_items()
        dirty = self.draft != self.saved
        container = ui.Container()
        header = (
            f"## Action Limits\n{self.role.mention} · limits are tracked per member, per command, "
            f"over a rolling time window. Commands without a limit are unlimited."
        )
        if dirty:
            header += f"\n-# {E.INFO} Unsaved changes. Press **Save** to apply."
        container.add_item(ui.TextDisplay(header))
        if self.notice:
            container.add_item(ui.TextDisplay(f"-# {self.notice}"))
        container.add_item(ui.Separator())

        if not self.keys:
            container.add_item(ui.TextDisplay(
                "This role has no permissions enabled yet. Use `modrole edit` to enable commands, then set limits here."
            ))
        else:
            lines = ["**Configured limits**"]
            for key in sorted(self.draft):
                suffix = "" if key in self.enabled else " · *command not enabled*"
                lines.append(f"`{key}` · **{self.draft[key].describe()}**{suffix}")
            if not self.draft:
                lines.append("No limits set. Every enabled command is unlimited.")
            container.add_item(ui.TextDisplay(truncate_lines(lines, 1800)))
            container.add_item(ui.ActionRow(self._command_select()))
            container.add_item(ui.ActionRow(
                make_button(None, emoji=E.PREV, callback=self._on_prev, disabled=self.page == 0),
                make_button(f"Page {self.page + 1}/{self._page_count()}", self._on_noop, disabled=True),
                make_button(None, emoji=E.NEXT, callback=self._on_next, disabled=self.page >= self._page_count() - 1),
                make_button("Apply to all", self._on_apply_all, style=discord.ButtonStyle.primary, disabled=not self.enabled),
                make_button("Clear all", self._on_clear_all, style=discord.ButtonStyle.danger, disabled=not self.draft),
            ))

        container.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
        container.add_item(ui.ActionRow(
            make_button("Save", emoji=E.VERIFIED, callback=self._on_save, style=discord.ButtonStyle.success, disabled=not dirty),
            make_button("Cancel", self._on_cancel, style=discord.ButtonStyle.danger),
        ))
        self.add_item(container)

    def _command_select(self) -> ui.Select:
        page_keys = self.keys[self.page * PAGE_SIZE:(self.page + 1) * PAGE_SIZE]
        options = []
        for key in page_keys:
            limit = self.draft.get(key)
            desc = f"Limit: {limit.describe()}" if limit else "No limit"
            if key not in self.enabled:
                desc += " · not enabled"
            options.append(discord.SelectOption(label=key[:100], value=key, description=desc[:100]))
        select = ui.Select(placeholder="Choose a command to set its limit", options=options)

        async def callback(interaction: discord.Interaction) -> None:
            key = select.values[0]
            await interaction.response.send_modal(LimitModal(self, [key], self.draft.get(key), f"Limit: {key}"))

        select.callback = callback
        return select

    async def _on_noop(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()

    async def _on_prev(self, interaction: discord.Interaction) -> None:
        self.page = max(0, self.page - 1)
        await self._refresh(interaction)

    async def _on_next(self, interaction: discord.Interaction) -> None:
        self.page = min(self._page_count() - 1, self.page + 1)
        await self._refresh(interaction)

    async def _on_apply_all(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(
            LimitModal(self, list(self.enabled), None, f"Limit all {len(self.enabled)} enabled commands")
        )

    async def _on_clear_all(self, interaction: discord.Interaction) -> None:
        self.draft.clear()
        await self._refresh(interaction, "Cleared all limits.")

    async def _on_save(self, interaction: discord.Interaction) -> None:
        if not can_manage(interaction.user):
            await interaction.response.send_message(view=V2.simple("You no longer have permission to manage Modroles."), ephemeral=True)
            return
        if not await modrole.store.save_limits(self.guild.id, self.role.id, self.draft):
            self.stop()
            await interaction.response.edit_message(
                view=panel(f"{self.role.mention} is no longer a Modrole. Nothing was saved.", title="Action Limits"),
                allowed_mentions=NO_PINGS,
            )
            return
        self.saved = dict(self.draft)
        await self._refresh(interaction, f"{E.VERIFIED} Saved {len(self.draft)} limit{'s' if len(self.draft) != 1 else ''}.")

    async def _on_cancel(self, interaction: discord.Interaction) -> None:
        dirty = self.draft != self.saved
        self.stop()
        text = "Unsaved changes were discarded." if dirty else "No changes were pending."
        await interaction.response.edit_message(view=panel(text, title="Action Limits Closed"), allowed_mentions=NO_PINGS)


# --------------------------------------------------------------------------- #
# modrole show / remove
# --------------------------------------------------------------------------- #

class PagedLayout(OwnedLayout):
    def __init__(self, author: discord.abc.User, pages: List[str]):
        super().__init__(author)
        self.pages = pages
        self.index = 0
        self.render()

    def render(self) -> None:
        self.clear_items()
        container = ui.Container()
        container.add_item(ui.TextDisplay(self.pages[self.index]))
        if len(self.pages) > 1:
            container.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
            container.add_item(ui.ActionRow(
                make_button(None, emoji=E.PREV, callback=self._on_prev, disabled=self.index == 0),
                make_button(f"{self.index + 1}/{len(self.pages)}", self._on_noop, disabled=True),
                make_button(None, emoji=E.NEXT, callback=self._on_next, disabled=self.index >= len(self.pages) - 1),
            ))
        self.add_item(container)

    async def _on_noop(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()

    async def _on_prev(self, interaction: discord.Interaction) -> None:
        self.index = max(0, self.index - 1)
        self.render()
        await interaction.response.edit_message(view=self, allowed_mentions=NO_PINGS)

    async def _on_next(self, interaction: discord.Interaction) -> None:
        self.index = min(len(self.pages) - 1, self.index + 1)
        self.render()
        await interaction.response.edit_message(view=self, allowed_mentions=NO_PINGS)


class ConfirmLayout(OwnedLayout):
    def __init__(self, author: discord.abc.User, text: str, on_confirm: Callable):
        super().__init__(author, timeout=60)
        self.on_confirm = on_confirm
        container = ui.Container()
        container.add_item(ui.TextDisplay(text))
        container.add_item(ui.ActionRow(
            make_button("Remove", emoji=E.DELETE, callback=self._confirm, style=discord.ButtonStyle.danger),
            make_button("Cancel", self._cancel),
        ))
        self.add_item(container)

    async def _confirm(self, interaction: discord.Interaction) -> None:
        self.stop()
        await interaction.response.edit_message(view=await self.on_confirm(interaction), allowed_mentions=NO_PINGS)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        self.stop()
        await interaction.response.edit_message(view=panel("Cancelled. Nothing was removed."), allowed_mentions=NO_PINGS)


def build_show_pages(guild: discord.Guild, config: Dict[int, RoleConfig], entries: List[PermissionEntry]) -> List[str]:
    by_key = {e.key: e for e in entries}
    roles = sorted((guild.get_role(rid) for rid in config), key=lambda r: r.position, reverse=True)
    overview = [
        "## Modroles",
        f"**{len(roles)}** configured · **{len(entries)}** grantable permissions",
        "",
    ]
    for i, role in enumerate(roles, 1):
        rc = config[role.id]
        perms = len(rc.permissions & by_key.keys())
        overview.append(
            f"**{i}.** {role.mention} · {perms} permission{'s' if perms != 1 else ''} · "
            f"{len(rc.limits)} limit{'s' if len(rc.limits) != 1 else ''} · {len(role.members)} member{'s' if len(role.members) != 1 else ''}"
        )
    overview.append("\n-# Use the arrows to see each role's full configuration.")
    pages = [truncate_lines(overview, TEXT_BUDGET)]

    for role in roles:
        rc = config[role.id]
        enabled = sorted((by_key[k] for k in rc.permissions if k in by_key), key=lambda e: (e.category.lower(), e.key))
        lines = [
            f"## {role.mention}",
            f"-# {len(role.members)} members · {len(enabled)} permissions · {len(rc.limits)} limits · "
            f"{len(rc.emojis)} emoji responses",
            "",
            "### Permissions",
        ]
        if not enabled:
            lines.append("None enabled yet. Use `modrole edit`.")
        current_cat = None
        bucket: List[str] = []
        for e in enabled + [None]:  # sentinel flushes the last category
            if e is None or e.category != current_cat:
                if bucket:
                    lines.append(f"**{current_cat}:** " + ", ".join(bucket))
                bucket = []
                if e is None:
                    break
                current_cat = e.category
            emoji = rc.emojis.get(e.key)
            bucket.append(f"`{e.key}`" + (f" {emoji}" if emoji else ""))
        lines.append("")
        lines.append("### Action limits")
        if rc.limits:
            for key in sorted(rc.limits):
                lines.append(f"`{key}` · **{rc.limits[key].describe()}**")
        else:
            lines.append("No limits. Enabled commands are unlimited.")
        pages.append(truncate_lines(lines, TEXT_BUDGET))
    return pages


# --------------------------------------------------------------------------- #
# Cog
# --------------------------------------------------------------------------- #

class Modrole(commands.Cog):
    """Role-based command permissions that work independently of Discord permissions."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        self.prune_actions.start()

    async def cog_unload(self) -> None:
        self.prune_actions.cancel()
        # An open SQLite connection keeps its thread alive and would block shutdown.
        await modrole.store.close()

    @tasks.loop(hours=1)
    async def prune_actions(self) -> None:
        await modrole.store.prune_actions(time.time() - MAX_WINDOW)

    @prune_actions.before_loop
    async def _before_prune(self) -> None:
        await self.bot.wait_until_ready()

    async def _config(self, guild: discord.Guild) -> Dict[int, RoleConfig]:
        """Load the guild's Modroles, dropping any whose Discord role no longer exists."""
        config = await modrole.store.guild_config(guild.id)
        stale = [rid for rid in config if guild.get_role(rid) is None]
        for rid in stale:
            await modrole.store.remove_role(guild.id, rid)
        return await modrole.store.guild_config(guild.id) if stale else config

    async def _send(self, ctx: commands.Context, view: ui.LayoutView) -> None:
        message = await ctx.reply(view=view, allowed_mentions=NO_PINGS)
        if isinstance(view, OwnedLayout):
            view.message = message

    # ---- listeners -------------------------------------------------------- #

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        config = await modrole.store.guild_config(role.guild.id)
        if role.id in config:
            await modrole.store.remove_role(role.guild.id, role.id)

    @commands.Cog.listener()
    async def on_command_error(self, ctx: commands.Context, error: Exception) -> None:
        # The command failed after a Modrole action was recorded: give the action back.
        await modrole.refund(ctx)

    @commands.Cog.listener()
    async def on_command_completion(self, ctx: commands.Context) -> None:
        if ctx.interaction is not None:
            return
        emoji = await modrole.success_emoji(ctx)
        if emoji:
            try:
                await ctx.message.add_reaction(emoji)
            except (discord.HTTPException, TypeError, ValueError):
                pass

    # ---- commands --------------------------------------------------------- #

    @commands.hybrid_group(
        name="modrole",
        invoke_without_command=True,
        help="Role-based command permissions that work without Discord permissions.",
        usage="modrole <add|remove|edit|show|limit>",
    )
    @blacklist_check()
    @ignore_check()
    @commands.guild_only()
    @manager_only()
    async def modrole_group(self, ctx: commands.Context):
        await ctx.send_help(ctx.command)

    @modrole_group.command(name="add", help="Add a role to the Modrole system.", usage="modrole add <role>")
    @app_commands.describe(role="The role to add to the Modrole system")
    @blacklist_check()
    @ignore_check()
    @commands.guild_only()
    @manager_only()
    async def modrole_add(self, ctx: commands.Context, *, role: discord.Role):
        if role.is_default():
            return await self._send(ctx, panel("`@everyone` can't be a Modrole: it would grant permissions to every member.", title="Can't Add Role"))
        if role.is_bot_managed() or role.is_integration():
            return await self._send(ctx, panel(f"{role.mention} is managed by an integration and can't be a Modrole.", title="Can't Add Role"))
        config = await self._config(ctx.guild)
        if role.id in config:
            return await self._send(ctx, panel(f"{role.mention} is already a Modrole. Use `{ctx.clean_prefix}modrole edit` to configure it.", title="Already Added"))
        if len(config) >= MAX_MODROLES_PER_GUILD:
            return await self._send(ctx, panel(f"This server already has the maximum of {MAX_MODROLES_PER_GUILD} Modroles.", title="Can't Add Role"))
        await modrole.store.add_role(ctx.guild.id, role.id, ctx.author.id)
        await self._send(ctx, panel(
            f"{role.mention} is now a Modrole with **no permissions** enabled.\n\n"
            f"Use `{ctx.clean_prefix}modrole edit` to choose its commands and `{ctx.clean_prefix}modrole limit` "
            f"to set action limits.",
            title="Modrole Added",
        ))

    @modrole_group.command(name="remove", help="Remove a role from the Modrole system.", usage="modrole remove <role>")
    @app_commands.describe(role="The Modrole to remove")
    @blacklist_check()
    @ignore_check()
    @commands.guild_only()
    @manager_only()
    async def modrole_remove(self, ctx: commands.Context, *, role: discord.Role):
        config = await self._config(ctx.guild)
        if role.id not in config:
            return await self._send(ctx, panel(f"{role.mention} isn't a Modrole.", title="Not a Modrole"))
        rc = config[role.id]

        async def confirm(interaction: discord.Interaction) -> ui.LayoutView:
            if not can_manage(interaction.user):
                return panel("You no longer have permission to manage Modroles.", title="Not Removed")
            await modrole.store.remove_role(ctx.guild.id, role.id)
            return panel(f"{role.mention} was removed from the Modrole system and its configuration was deleted.", title="Modrole Removed")

        view = ConfirmLayout(
            ctx.author,
            f"## Remove Modrole?\n{role.mention} has **{len(rc.permissions)}** permissions, **{len(rc.limits)}** limits "
            f"and **{len(rc.emojis)}** emoji responses configured. Removing it deletes this configuration.",
            confirm,
        )
        await self._send(ctx, view)

    @modrole_group.command(name="edit", help="Open the interactive Modrole permission editor.", usage="modrole edit [role]")
    @app_commands.describe(role="The Modrole to open first (optional)")
    @blacklist_check()
    @ignore_check()
    @commands.guild_only()
    @manager_only()
    async def modrole_edit(self, ctx: commands.Context, *, role: Optional[discord.Role] = None):
        config = await self._config(ctx.guild)
        if not config:
            return await self._send(ctx, panel(f"There are no Modroles yet. Add one with `{ctx.clean_prefix}modrole add <role>`.", title="No Modroles"))
        if role is not None and role.id not in config:
            return await self._send(ctx, panel(f"{role.mention} isn't a Modrole. Add it with `{ctx.clean_prefix}modrole add`.", title="Not a Modrole"))
        if role is None:
            role = max((ctx.guild.get_role(rid) for rid in config), key=lambda r: r.position)
        await self._send(ctx, ModroleEditor(ctx, config, role.id))

    @modrole_group.command(name="show", help="Show all Modroles and their configuration.", usage="modrole show")
    @blacklist_check()
    @ignore_check()
    @commands.guild_only()
    @manager_only()
    async def modrole_show(self, ctx: commands.Context):
        config = await self._config(ctx.guild)
        if not config:
            return await self._send(ctx, panel(f"There are no Modroles yet. Add one with `{ctx.clean_prefix}modrole add <role>`.", title="No Modroles"))
        pages = build_show_pages(ctx.guild, config, available_entries(self.bot))
        await self._send(ctx, PagedLayout(ctx.author, pages))

    @modrole_group.command(name="limit", help="Configure action limits for a Modrole.", usage="modrole limit <role>")
    @app_commands.describe(role="The Modrole to configure limits for")
    @blacklist_check()
    @ignore_check()
    @commands.guild_only()
    @manager_only()
    async def modrole_limit(self, ctx: commands.Context, *, role: discord.Role):
        config = await self._config(ctx.guild)
        if role.id not in config:
            return await self._send(ctx, panel(f"{role.mention} isn't a Modrole. Add it with `{ctx.clean_prefix}modrole add`.", title="Not a Modrole"))
        await self._send(ctx, ModroleLimitEditor(ctx, role, config[role.id]))


async def setup(bot: commands.Bot):
    await bot.add_cog(Modrole(bot))
