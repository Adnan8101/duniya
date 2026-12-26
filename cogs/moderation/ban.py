import discord
from discord .ext import commands
from discord import ui
from utils.emojis import E
from utils .Tools import *
from core.v2 import V2
from ._shared import Denied ,audit_reason ,check_click ,is_banned ,retract_dm ,send_dm ,tell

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

        self.action_row = ui.ActionRow()
        self.action_row.add_item(ui.Button(label="Unban", style=discord.ButtonStyle.success, custom_id="unban_user"))
        self.action_row.add_item(ui.Button(emoji=E.DELETE, style=discord.ButtonStyle.gray, custom_id="delete_message"))
        self.add_item(self.action_row)

class AlreadyBannedContainer(ui.Container):
    def __init__(self, user, author):
        super().__init__(accent_color=None)
        self.user = user
        self.author = author

        self.add_item(ui.TextDisplay(f"**{user.name} is Already Banned!**\n\n**Requested User is already banned in this server.**\n\n__Unban__: Click on the `Unban` button to unban the mentioned user."))

        self.action_row = ui.ActionRow()
        self.action_row.add_item(ui.Button(label="Unban", style=discord.ButtonStyle.success, custom_id="unban_user"))
        self.action_row.add_item(ui.Button(emoji=E.DELETE, style=discord.ButtonStyle.gray, custom_id="delete_message"))
        self.add_item(self.action_row)

class UnbanModal(ui.Modal):
    def __init__(self, user, author, view):
        super().__init__(title="Unban Reason")
        self.user = user
        self.author = author
        self.view = view
        self.reason_input = ui.TextInput(
            label="Reason for Unbanning",
            placeholder="Provide a reason to unban or leave it blank for no reason.",
            required=False,
            max_length=2000,
            style=discord.TextStyle.paragraph
        )
        self.add_item(self.reason_input)

    async def on_submit(self, interaction: discord.Interaction):
        reason = self.reason_input.value or "No reason provided"

        try:
            refund = await check_click(interaction, "unban", "ban_members")
        except Denied as error:
            return await tell(interaction, str(error))
        await interaction.response.defer()

        try:
            await interaction.guild.unban(self.user, reason=audit_reason(f"Unban requested by {self.author} for reason: {reason}"))
        except discord.HTTPException as error:
            await refund()
            text = "That user is not banned any more." if isinstance(error, discord.NotFound) else "I couldn't unban that user. Check my **Ban Members** permission."
            return await tell(interaction, f"{E.ERROR} {text}")

        dm = await send_dm(self.user, f"{E.VERIFIED} You have been Unbanned from **{self.author.guild.name}** by **{self.author}**. Reason: {reason}")
        dm_status = "Yes" if dm else "No"

        from .unban import UnbanSuccessContainer
        success_container = UnbanSuccessContainer(self.user, self.author, dm_status, reason)
        self.view.clear_items()
        self.view.add_item(success_container)
        self.view.wire_buttons()

        try:
            await interaction.edit_original_response(view=self.view)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass

class BanLayoutView(ui.LayoutView):
    def __init__(self, user, author, is_banned=False, dm_status=None, reason=None):
        super().__init__(timeout=120.0)
        self.user = user
        self.author = author
        self.message = None

        if is_banned:
            container = AlreadyBannedContainer(user, author)
        else:
            container = BanSuccessContainer(user, author, dm_status, reason)

        self.add_item(container)
        self.wire_buttons()

    def wire_buttons(self):
        for i in self.walk_children():
            if isinstance(i, ui.Button):
                i.callback = self.interaction_handler
                i.disabled = self.is_finished()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user != self.author:
            await interaction.response.send_message(view=V2.simple("You are not allowed to interact with this!"), ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for container in self.children:
            if hasattr(container, 'action_row'):
                for item in container.action_row.children:
                    item.disabled = True

        if self.message:
            try:
                await self.message.edit(content=None, view=V2.refresh(self))
            except Exception:
                pass

    async def interaction_handler(self, interaction: discord.Interaction):
        if not await self.interaction_check(interaction):
            return

        custom_id = interaction.data.get("custom_id")

        if custom_id == "unban_user":
            modal = UnbanModal(user=self.user, author=self.author, view=self)
            await interaction.response.send_modal(modal)
        elif custom_id == "ban_user":
            from .unban import ReasonModal
            await interaction.response.send_modal(ReasonModal(user=self.user, author=self.author, view=self))
        elif custom_id == "delete_message":
            try:
                await interaction.message.delete()
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass

class Ban (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .color =discord .Color .from_rgb (0 ,0 ,0 )

    def get_user_avatar (self ,user ):
        return user .avatar .url if user .avatar else user .default_avatar .url

    @commands .hybrid_command (
    name ="ban",
    help ="Bans a user from the Server",
    usage ="ban <member>",
    aliases =["fuckban","hackban"])
    @blacklist_check ()
    @ignore_check ()
    @top_check ()
    @commands .cooldown (1 ,10 ,commands .BucketType .member )
    @commands .max_concurrency (1 ,per =commands .BucketType .guild ,wait =False )
    @commands .guild_only ()
    @commands .has_permissions (ban_members =True )
    @commands .bot_has_permissions (ban_members =True )
    async def ban (self ,ctx ,user :discord .User ,*,reason =None ):

        member =ctx .guild .get_member (user .id )
        if not member :
            try :
                user =await self .bot .fetch_user (user .id )
            except discord .NotFound :
                await ctx .send (view=V2.simple(f"User with ID {user.id} not found."))
                return

        if await is_banned (ctx .guild ,user ):
            view = BanLayoutView(user=user, author=ctx.author, is_banned=True)
            message = await ctx.reply(view=view)
            view.message = message
            return

        if user .id ==ctx .guild .owner_id :
            error =discord .Embed (color =self .color ,description ="I can't ban the Server Owner!")
            error .set_author (name ="Error Banning User",icon_url ="https://i.ibb.co/TxtQNnyH/2400e46b-9674-4142-b2dc-73244e769c3b.png")
            error .set_footer (text =f"Requested by {ctx.author}",icon_url =self .get_user_avatar (ctx .author ))
            await ctx.reply(view=V2.embed_to_v2(error))
            return

        if isinstance (member ,discord .Member )and member .top_role >=ctx .guild .me .top_role :
            error =discord .Embed (color =self .color ,description ="I can't ban a user with a higher or equal role!")
            error .set_footer (text =f"Requested by {ctx.author}",icon_url =self .get_user_avatar (ctx .author ))
            error .set_author (name ="Error Banning User",icon_url ="https://i.ibb.co/TxtQNnyH/2400e46b-9674-4142-b2dc-73244e769c3b.png")
            await ctx.reply(view=V2.embed_to_v2(error))
            return

        if isinstance (member ,discord .Member ):
            if ctx .author !=ctx .guild .owner :
                if member .top_role >=ctx .author .top_role :
                    error =discord .Embed (color =self .color ,description ="You can't ban a user with a higher or equal role!")
                    error .set_footer (text =f"Requested by {ctx.author}",icon_url =self .get_user_avatar (ctx .author ))
                    error .set_author (name ="Error Banning User",icon_url ="https://i.ibb.co/TxtQNnyH/2400e46b-9674-4142-b2dc-73244e769c3b.png")
                    await ctx.reply(view=V2.embed_to_v2(error))
                    return

        dm =await send_dm (user ,f"{E.WARN} You have been banned from **{ctx.guild.name}** by **{ctx.author}**. Reason: {reason or 'No reason provided'}")
        dm_status ="Yes"if dm else "No"

        try :
            await ctx .guild .ban (user ,reason =audit_reason (f"Ban requested by {ctx.author} for reason: {reason or 'No reason provided'}"))
        except discord .HTTPException :
            await retract_dm (dm )
            raise

        reasonn = reason or "No reason provided"

        view = BanLayoutView(user=user, author=ctx.author, is_banned=False, dm_status=dm_status, reason=reasonn)
        message = await ctx.reply(view=view)
        view.message = message

async def setup(bot):
    await bot.add_cog(Ban(bot))
