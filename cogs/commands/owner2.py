import discord
from discord.ext import commands
from discord import Member, ui
from utils import Paginator, DescriptionEmbedPaginator
from datetime import timedelta
import asyncio
from utils.emojis import E
from core.v2 import V2

class Global(commands.Cog):
    def __init__(self, client):
        self.client = client
        self.local_frozen_nicks = {}
        self.client.frozen_nicknames = {}

    async def _run_global_action(
        self,
        ctx: commands.Context,
        user: discord.User,
        *,
        title: str,
        confirm_label: str,
        confirm_style: discord.ButtonStyle,
        accent_color: int,
        details: str,
        warning_text: str,
        processing_text: str,
        result_title: str,
        action_fn,
        success_title: str,
        failure_title: str,
        extra_result_text: str = "",
        on_complete=None,
        stop_button_cb=None,
    ):
        mutual_guilds = [g for g in self.client.guilds if g.get_member(user.id)]
        mutual_count = len(mutual_guilds)
        view = ui.LayoutView()
        container = ui.Container(accent_color=None)
        container.add_item(ui.TextDisplay(f"# ⚠️ {title}"))
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(details.replace("{mutual_count}", str(mutual_count))))
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(warning_text))

        yes_button = ui.Button(label=confirm_label, style=confirm_style)
        no_button = ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)
        action_row = ui.ActionRow(yes_button, no_button)
        container.add_item(action_row)
        view.add_item(container)
        await ctx.send(view=view)

        async def confirm_callback(interaction: discord.Interaction):
            if interaction.user != ctx.author:
                return await interaction.response.send_message(view=V2.simple("This interaction is not for you."), ephemeral=True)
            proc_view = ui.LayoutView()
            proc_container = ui.Container(accent_color=None)
            proc_container.add_item(ui.TextDisplay(processing_text.replace("{mutual_count}", str(mutual_count))))
            proc_view.add_item(proc_container)
            await interaction.response.edit_message(view=proc_view)

            if on_complete:
                on_complete(mutual_guilds)

            success, failure = [], []
            for guild in mutual_guilds:
                try:
                    await action_fn(guild)
                    success.append(guild.name)
                except Exception:
                    failure.append(guild.name)

            res_view = ui.LayoutView()
            res_container = ui.Container(accent_color=None)
            res_container.add_item(ui.TextDisplay(f"# {E.VERIFIED} {result_title}"))
            res_container.add_item(ui.Separator())
            summary = (
                f"**Target User:** {user.display_name}\n"
                f"{extra_result_text}"
                f"**Total Guilds:** {mutual_count}\n"
                f"**{E.VERIFIED} Success:** {len(success)} guilds\n"
                f"**{E.ERROR} Failed:** {len(failure)} guilds"
            )
            res_container.add_item(ui.TextDisplay(summary))

            btn_row = ui.ActionRow()
            if success:
                s_btn = ui.Button(label=f"View Successful ({len(success)})", style=discord.ButtonStyle.success)

                async def list_s(inter: discord.Interaction):
                    if inter.user != ctx.author:
                        return await inter.response.send_message(view=V2.simple("This interaction is not for you."), ephemeral=True)
                    await inter.response.defer()
                    entries = [f"{i + 1}. {n}" for i, n in enumerate(success)]
                    p = Paginator(source=DescriptionEmbedPaginator(entries=entries, description="", title=f"{success_title} [{len(success)}]", color=0x000000, per_page=10), ctx=ctx)
                    await p.paginate()

                s_btn.callback = list_s
                btn_row.add_item(s_btn)

            if failure:
                f_btn = ui.Button(label=f"View Failed ({len(failure)})", style=discord.ButtonStyle.danger)

                async def list_f(inter: discord.Interaction):
                    if inter.user != ctx.author:
                        return await inter.response.send_message(view=V2.simple("This interaction is not for you."), ephemeral=True)
                    await inter.response.defer()
                    entries = [f"{i + 1}. {n}" for i, n in enumerate(failure)]
                    p = Paginator(source=DescriptionEmbedPaginator(entries=entries, description="", title=f"{failure_title} [{len(failure)}]", color=0x000000, per_page=10), ctx=ctx)
                    await p.paginate()

                f_btn.callback = list_f
                btn_row.add_item(f_btn)

            if stop_button_cb:
                stop_btn = ui.Button(label="Stop Freezing", style=discord.ButtonStyle.danger)
                stop_btn.callback = stop_button_cb
                btn_row.add_item(stop_btn)

            if btn_row.children:
                res_container.add_item(btn_row)
            res_view.add_item(res_container)
            await interaction.edit_original_response(view=res_view)

        async def cancel_callback(interaction: discord.Interaction):
            if interaction.user != ctx.author:
                return await interaction.response.send_message(view=V2.simple("This interaction is not for you."), ephemeral=True)
            await interaction.message.delete()

        yes_button.callback = confirm_callback
        no_button.callback = cancel_callback

    @commands.group(name="global", invoke_without_command=True)
    @commands.is_owner()
    async def global_command(self, ctx: commands.Context):
        if ctx.subcommand_passed is None:
            await ctx.send_help(ctx.command)
            ctx.command.reset_cooldown(ctx)

    @global_command.command(name="ban", help="Bans the user from all mutual guilds.")
    @commands.is_owner()
    async def global_ban(self, ctx: commands.Context, user: discord.User, *, reason: str = "Severe violations of Discord's terms of service."):
        await self._run_global_action(
            ctx,
            user,
            title="Global Ban Confirmation",
            confirm_label="Confirm Ban",
            confirm_style=discord.ButtonStyle.danger,
            accent_color=None,
            details=f"**Target User:** {user.display_name} ({user.mention})\n**User ID:** `{user.id}`\n**Mutual Guilds:** {{mutual_count}}\n**Reason:** {reason}\n\n**Requestor:** {ctx.author.mention}",
            warning_text="⚠️ **This action will ban the user from all mutual guilds. Are you sure?**",
            processing_text=f"# 🔄 Processing Global Ban\n\nBanning {user.display_name} from {{mutual_count}} guilds...",
            result_title="Global Ban Complete",
            action_fn=lambda g: g.ban(user, reason=reason),
            success_title="Successful Bans",
            failure_title="Failed Bans",
        )

    @global_command.command(name="kick", help="Kicks the user from all mutual guilds.")
    @commands.is_owner()
    async def global_kick(self, ctx: commands.Context, user: discord.User, *, reason: str = "Severe violations of Discord's terms of service."):
        await self._run_global_action(
            ctx,
            user,
            title="Global Kick Confirmation",
            confirm_label="Confirm Kick",
            confirm_style=discord.ButtonStyle.danger,
            accent_color=None,
            details=f"**Target User:** {user.display_name} ({user.mention})\n**User ID:** `{user.id}`\n**Mutual Guilds:** {{mutual_count}}\n**Reason:** {reason}\n\n**Requestor:** {ctx.author.mention}",
            warning_text="⚠️ **This action will kick the user from all mutual guilds. Are you sure?**",
            processing_text=f"# 🔄 Processing Global Kick\n\nKicking {user.display_name} from {{mutual_count}} guilds...",
            result_title="Global Kick Complete",
            action_fn=lambda g: g.kick(user, reason=reason),
            success_title="Successful Kicks",
            failure_title="Failed Kicks",
        )

    @global_command.command(name="timeout", help="Timeouts the user for 28 days in all mutual guilds.")
    @commands.is_owner()
    async def global_timeout(self, ctx: commands.Context, user: discord.User, *, reason: str = "Severe violations of Discord's terms of service."):
        time_delta = timedelta(days=28)

        async def _timeout_guild(g: discord.Guild):
            m = g.get_member(user.id)
            if m:
                await m.edit(timed_out_until=discord.utils.utcnow() + time_delta, reason=reason)

        await self._run_global_action(
            ctx,
            user,
            title="Global Timeout Confirmation",
            confirm_label="Confirm Timeout",
            confirm_style=discord.ButtonStyle.danger,
            accent_color=None,
            details=f"**Target User:** {user.display_name} ({user.mention})\n**User ID:** `{user.id}`\n**Mutual Guilds:** {{mutual_count}}\n**Timeout Duration:** 28 days\n**Reason:** {reason}\n\n**Requestor:** {ctx.author.mention}",
            warning_text="⚠️ **This action will timeout the user for 28 days in all mutual guilds. Are you sure?**",
            processing_text=f"# 🔄 Processing Global Timeout\n\nTiming out {user.display_name} in {{mutual_count}} guilds...",
            result_title="Global Timeout Complete",
            action_fn=_timeout_guild,
            success_title="Successful Timeouts",
            failure_title="Failed Timeouts",
        )

    @global_command.command(name="nick", help="Changes the nickname of a user in all mutual guilds.")
    @commands.is_owner()
    async def global_nick(self, ctx: commands.Context, user: discord.User, *, name: str):
        if len(name) > 32:
            return await ctx.send(view=V2.simple("Nickname cannot exceed 32 characters. Please provide a shorter nickname."))

        async def _nick_guild(g: discord.Guild):
            m = g.get_member(user.id)
            if m:
                await m.edit(nick=name)

        await self._run_global_action(
            ctx,
            user,
            title="Global Nickname Change Confirmation",
            confirm_label="Confirm Change",
            confirm_style=discord.ButtonStyle.success,
            accent_color=None,
            details=f"**Target User:** {user.display_name} ({user.mention})\n**User ID:** `{user.id}`\n**Mutual Guilds:** {{mutual_count}}\n**New Nickname:** {name}\n\n**Requestor:** {ctx.author.mention}",
            warning_text="⚠️ **This action will change the user's nickname in all mutual guilds. Are you sure?**",
            processing_text=f"# 🔄 Processing Global Nickname Change\n\nChanging {user.display_name}'s nickname in {{mutual_count}} guilds...",
            result_title="Global Nickname Change Complete",
            action_fn=_nick_guild,
            success_title="Successful Nickname Changes",
            failure_title="Failed Nickname Changes",
            extra_result_text=f"**New Nickname:** {name}\n",
        )

    @global_command.command(name="clearnick", help="Clears the nickname of a user in all mutual guilds.")
    @commands.is_owner()
    async def global_clearnick(self, ctx: commands.Context, user: discord.User):
        async def _clear_guild(g: discord.Guild):
            m = g.get_member(user.id)
            if m:
                await m.edit(nick=None)

        await self._run_global_action(
            ctx,
            user,
            title="Global Nickname Clear Confirmation",
            confirm_label="Confirm Clear",
            confirm_style=discord.ButtonStyle.success,
            accent_color=None,
            details=f"**Target User:** {user.display_name} ({user.mention})\n**User ID:** `{user.id}`\n**Mutual Guilds:** {{mutual_count}}\n\n**Requestor:** {ctx.author.mention}",
            warning_text="⚠️ **This action will clear the user's nickname in all mutual guilds. Are you sure?**",
            processing_text=f"# 🔄 Processing Global Nickname Clear\n\nClearing {user.display_name}'s nickname in {{mutual_count}} guilds...",
            result_title="Global Nickname Clear Complete",
            action_fn=_clear_guild,
            success_title="Successful Nickname Clears",
            failure_title="Failed Nickname Clears",
        )

    @global_command.command(name="freezenick", help="Freezes a user's nickname in all mutual guilds.")
    @commands.is_owner()
    async def global_freezenick(self, ctx: commands.Context, user: discord.User, *, name: str):
        if len(name) > 32:
            return await ctx.send(view=V2.simple("Nickname cannot exceed 32 characters. Please provide a shorter nickname."))
        if not hasattr(self.client, "frozen_nicknames"):
            self.client.frozen_nicknames = {}

        def _register_freeze(mutual_guilds):
            self.client.frozen_nicknames[user.id] = {
                "name": name,
                "guild_ids": [g.id for g in mutual_guilds],
            }
            self.client.loop.create_task(self.nickname_freeze_task(user.id))

        async def _stop_freeze(inter: discord.Interaction):
            if inter.user != ctx.author:
                return await inter.response.send_message(view=V2.simple("This interaction is not for you."), ephemeral=True)
            self.client.frozen_nicknames.pop(user.id, None)
            await inter.response.send_message(view=V2.simple(f"Nickname freezing stopped for {user.name}."), ephemeral=True)

        async def _freeze_guild(g: discord.Guild):
            m = g.get_member(user.id)
            if m:
                await m.edit(nick=name)

        await self._run_global_action(
            ctx,
            user,
            title="Global Nickname Freeze Confirmation",
            confirm_label="Confirm Freeze",
            confirm_style=discord.ButtonStyle.success,
            accent_color=None,
            details=f"**Target User:** {user.display_name} ({user.mention})\n**User ID:** `{user.id}`\n**Mutual Guilds:** {{mutual_count}}\n**Frozen Nickname:** {name}\n\n**Requestor:** {ctx.author.mention}",
            warning_text="⚠️ **This action will freeze the user's nickname in all mutual guilds. The nickname will be automatically restored if changed. Are you sure?**",
            processing_text=f"# 🔄 Processing Global Nickname Freeze\n\nFreezing {user.display_name}'s nickname in {{mutual_count}} guilds...",
            result_title="Global Nickname Freeze Active",
            action_fn=_freeze_guild,
            success_title="Successful Freezes",
            failure_title="Failed Freezes",
            extra_result_text=f"**Frozen Nickname:** {name}\n",
            on_complete=_register_freeze,
            stop_button_cb=_stop_freeze,
        )

    async def nickname_freeze_task(self, user_id: int):
        # Freezing the same user again stores a new entry, which ends the loop of the old one.
        user_data = self.client.frozen_nicknames.get(user_id)
        while user_data is not None and self.client.frozen_nicknames.get(user_id) is user_data:
            frozen_name = user_data["name"]
            for guild_id in user_data["guild_ids"]:
                guild = self.client.get_guild(guild_id)
                if not guild:
                    continue
                member = guild.get_member(user_id)
                if member and member.nick != frozen_name:
                    try:
                        await member.edit(nick=frozen_name)
                    except Exception:
                        pass
            await asyncio.sleep(10)

    @global_command.command(name="unfreezenick", help="Unfreezes a user's nickname in all mutual guilds.")
    @commands.is_owner()
    async def global_unfreezenick(self, ctx: commands.Context, user: discord.User):
        if not hasattr(self.client, "frozen_nicknames"):
            self.client.frozen_nicknames = {}
        if user.id not in self.client.frozen_nicknames:
            return await ctx.send(view=V2.simple(f"{E.ERROR} | {user.name}'s nickname is not being frozen."))
        del self.client.frozen_nicknames[user.id]
        await ctx.send(view=V2.simple(f"{E.VERIFIED} | Nickname freezing stopped for {user.name}."))

    @commands.command(name="freezenick", help="Freezes a member's nickname in the current server.")
    @commands.has_permissions(manage_nicknames=True)
    async def freeze_nickname(self, ctx: commands.Context, member: Member, *, nickname: str):
        guild_id = ctx.guild.id
        self.local_frozen_nicks.setdefault(guild_id, {})
        if member.id in self.local_frozen_nicks[guild_id]:
            return await ctx.send(view=V2.simple(f"{member.mention}'s nickname is already being frozen."))
        if ctx.author.id not in (ctx.guild.owner_id, member.id) and (member.id == ctx.guild.owner_id or member.top_role >= ctx.author.top_role):
            return await ctx.send(view=V2.simple(f"{E.ERROR} | You can only freeze the nickname of members below your top role."))
        entry = {"name": nickname}  # freezing again creates a new entry, which ends this loop
        try:
            await member.edit(nick=nickname)
            self.local_frozen_nicks.setdefault(guild_id, {})[member.id] = entry
            await ctx.send(view=V2.simple(f"Freezing {member.mention}'s nickname as '{nickname}'."))
        except Exception:
            return await ctx.send(view=V2.simple(f"Could not change {member.mention}'s nickname due to insufficient permissions."))

        async def monitor_nickname():
            while self.local_frozen_nicks.get(guild_id, {}).get(member.id) is entry:
                current_member = ctx.guild.get_member(member.id)
                if current_member and current_member.nick != nickname:
                    try:
                        await current_member.edit(nick=nickname)
                    except Exception:
                        self.local_frozen_nicks[guild_id].pop(member.id, None)
                        await ctx.send(view=V2.simple(f"Stopped monitoring {member.mention}'s nickname due to insufficient permissions."))
                        break
                await asyncio.sleep(10)
            if guild_id in self.local_frozen_nicks and not self.local_frozen_nicks[guild_id]:
                del self.local_frozen_nicks[guild_id]

        self.client.loop.create_task(monitor_nickname())

    @commands.command(name="unfreezenick", help="Unfreezes a member's nickname in the current server.")
    @commands.has_permissions(manage_nicknames=True)
    async def unfreeze_nickname(self, ctx: commands.Context, member: Member):
        guild_id = ctx.guild.id
        if guild_id in self.local_frozen_nicks and member.id in self.local_frozen_nicks[guild_id]:
            self.local_frozen_nicks[guild_id].pop(member.id, None)
            if not self.local_frozen_nicks[guild_id]:
                del self.local_frozen_nicks[guild_id]
            await ctx.send(view=V2.simple(f"{E.VERIFIED} | Stopped freezing {member.mention}'s nickname."))
        else:
            await ctx.send(view=V2.simple(f"{E.ERROR} | {member.mention}'s nickname is not currently being frozen."))

async def setup(client):
    await client.add_cog(Global(client))
