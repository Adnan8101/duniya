import discord
from discord .ext import commands
from discord import ui
from utils.emojis import E
from utils .Tools import *
from core.v2 import V2
from ._shared import Denied ,audit_reason ,check_click ,is_banned ,rank_error ,retract_dm ,send_dm ,tell

class BanContainer(ui.Container):
    def __init__(self, user, author):
        super().__init__(accent_color=None)
        self.user = user
        self.author = author

        self.add_item(ui.TextDisplay(f"**{user.name} is Not Banned!**\n\n**Requested User is not banned in this server.**\n\n__Ban__: Click on the `Ban` button to ban the mentioned user."))

        self.ban_row = ui.ActionRow()
        self.ban_row.add_item(ui.Button(label="Ban", style=discord.ButtonStyle.danger, custom_id="ban_user"))
        self.ban_row.add_item(ui.Button(emoji=E.DELETE, style=discord.ButtonStyle.gray, custom_id="delete_message"))
        self.add_item(self.ban_row)

class UnbanSuccessContainer(ui.Container):
    def __init__(self, user, author, dm_status, reason):
        super().__init__(accent_color=None)
        self.user = user
        self.author = author

        description = f"**Successfully Unbanned {user.name}**\n\n"
        description += f"**Target User:** [{user}](https://discord.com/users/{user.id})\n"
        description += f"**User Mention:** {user.mention}\n"
        description += f"**DM Sent:** {dm_status}\n"
        description += f"**Reason:** {reason}\n\n"
        description += f"**Moderator:** {author.mention}"

        self.add_item(ui.TextDisplay(description))

        self.action_row = ui.ActionRow()
        self.action_row.add_item(ui.Button(label="Ban", style=discord.ButtonStyle.danger, custom_id="ban_user"))
        self.action_row.add_item(ui.Button(emoji=E.DELETE, style=discord.ButtonStyle.gray, custom_id="delete_message"))
        self.add_item(self.action_row)

class BanSuccessContainer(ui.Container):
    def __init__(self, user, author, dm_status, reason):
        super().__init__(accent_color=None)
        self.user = user
        self.author = author

        description = f"**Successfully Banned {user.name}**\n\n"
        description += f"**Target User:** [{user}](https://discord.com/users/{user.id})\n"
        description += f"**User Mention:** {user.mention}\n"
        description += f"**DM Sent:** {dm_status}\n"
        description += f"**Reason:** {reason}\n\n"
        description += f"**Moderator:** {author.mention}"

        self.add_item(ui.TextDisplay(description))

class ReasonModal(ui.Modal):
    def __init__(self, user, author, view):
        super().__init__(title="Ban Reason")
        self.user = user
        self.author = author
        self.view = view
        self.reason_input = ui.TextInput(
            label="Reason for Banning",
            placeholder="Provide a reason for banning or leave it blank for no reason.",
            required=False,
            max_length=2000,
            style=discord.TextStyle.paragraph
        )
        self.add_item(self.reason_input)

    async def on_submit(self, interaction: discord.Interaction):
        reason = self.reason_input.value or "No reason provided"

        # Same rules as the ban command, checked now: ranks may have changed since the card was sent.
        member = interaction.guild.get_member(self.user.id)
        problem = "I can't ban the Server Owner!" if self.user.id == interaction.guild.owner_id else None
        if member is not None:
            problem = rank_error(interaction.guild, interaction.user, member, "ban")
        if problem:
            return await tell(interaction, f"{E.ERROR} {problem}")
        try:
            refund = await check_click(interaction, "ban", "ban_members", top_check=True)
        except Denied as error:
            return await tell(interaction, str(error))
        await interaction.response.defer()

        dm = await send_dm(self.user, f"{E.WARN} You have been Banned from **{self.author.guild.name}** by **{self.author}**. Reason: {reason}")
        dm_status = "Yes" if dm else "No"

        try:
            await interaction.guild.ban(self.user, reason=audit_reason(f"Ban requested by {self.author} for reason: {reason}"))
        except discord.HTTPException:
            await retract_dm(dm)
            await refund()
            return await tell(interaction, f"{E.ERROR} I couldn't ban that user. Check my **Ban Members** permission and role position.")

        success_container = BanSuccessContainer(self.user, self.author, dm_status, reason)
        self.view.clear_items()
        self.view.add_item(success_container)

        try:
            await interaction.edit_original_response(view=self.view)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass

class UnbanLayoutView(ui.LayoutView):
    def __init__(self, user, author, is_banned=True, dm_status=None, reason=None):
        super().__init__(timeout=120.0)
        self.user = user
        self.author = author
        self.message = None

        if is_banned:
            container = UnbanSuccessContainer(user, author, dm_status, reason)
        else:
            container = BanContainer(user, author)

        self.add_item(container)
        for i in self.walk_children():
            if isinstance(i, ui.Button): i.callback = self.interaction_handler

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user != self.author:
            await interaction.response.send_message(view=V2.simple("You are not allowed to interact with this!"), ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for container in self.children:
            if hasattr(container, 'ban_row'):
                for item in container.ban_row.children:
                    item.disabled = True
            elif hasattr(container, 'action_row'):
                for item in container.action_row.children:
                    item.disabled = True

        if self.message:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass

    async def interaction_handler(self, interaction: discord.Interaction):
        if not await self.interaction_check(interaction):
            return

        custom_id = interaction.data.get("custom_id")

        if custom_id == "ban_user":
            modal = ReasonModal(user=self.user, author=self.author, view=self)
            await interaction.response.send_modal(modal)
        elif custom_id == "delete_message":
            try:
                await interaction.message.delete()
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass

class Unban(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.color = discord.Color.from_rgb(0, 0, 0)

    def get_user_avatar(self, user):
        return user.avatar.url if user.avatar else user.default_avatar.url

    @commands.hybrid_command(
        name="unban",
        help="Unbans a user from the Server",
        usage="unban <member>",
        aliases=["forgive", "pardon"]
    )
    @blacklist_check()
    @ignore_check()
    @commands.cooldown(1, 10, commands.BucketType.member)
    @commands.max_concurrency(1, per=commands.BucketType.guild, wait=False)
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def unban(self, ctx, user: discord.User, *, reason=None):
        if not await is_banned(ctx.guild, user):
            view = UnbanLayoutView(user=user, author=ctx.author, is_banned=False)
            message = await ctx.reply(view=view)
            view.message = message
            return

        await ctx.guild.unban(user, reason=audit_reason(f"Unban requested by {ctx.author} for reason: {reason or 'No reason provided'}"))

        dm = await send_dm(user, f"{E.VERIFIED} You have been unbanned from **{ctx.guild.name}** by **{ctx.author}**. Reason: {reason or 'No reason provided'}")
        dm_status = "Yes" if dm else "No"

        reasonn = reason or "No reason provided"

        view = UnbanLayoutView(user=user, author=ctx.author, is_banned=True, dm_status=dm_status, reason=reasonn)
        message = await ctx.reply(view=view)
        view.message = message

async def setup(bot):
    await bot.add_cog(Unban(bot))
