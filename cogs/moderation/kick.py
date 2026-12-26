import discord
from discord .ext import commands
from discord import ui
from utils.emojis import E
from utils .Tools import *
from core.v2 import V2
from ._shared import audit_reason ,retract_dm ,send_dm

class KickView (ui .View ):
    def __init__ (self ,member ,author ):
        super ().__init__ (timeout =120 )
        self .member =member
        self .author =author
        self .message =None

    async def interaction_check (self ,interaction :discord .Interaction )->bool :
        if interaction .user !=self .author :
            await interaction .response .send_message (view=V2.simple("You are not allowed to interact with this!"),ephemeral =True )
            return False
        return True

    async def on_timeout (self ):
        for item in self .children :
            item .disabled =True
        if self .message :
            try :
                await self .message .edit(content=None, view=V2.refresh(self))
            except Exception as e :
                pass

    @ui .button (style =discord .ButtonStyle .gray ,emoji =E.DELETE)
    async def delete (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        await interaction .message .delete ()

class Kick (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .color =discord .Color .from_rgb (0 ,0 ,0 )

    @commands .hybrid_command (
    name ="kick",
    help ="Kicks a member from the server.",
    usage ="kick <member> [reason]",
    aliases =["kickmember"])
    @blacklist_check ()
    @ignore_check ()
    @top_check ()
    @commands .has_permissions (kick_members =True )
    @commands .bot_has_permissions (kick_members =True )
    @commands .guild_only ()
    async def kick_command (self ,ctx ,member :discord .Member ,*,reason :str =None ):
        reason =reason or "No reason provided"

        if member ==ctx .author :
            return await ctx .reply (view=V2.simple("You cannot kick yourself."))

        if member ==ctx .bot .user :
            return await ctx .reply (view=V2.simple("You cannot kick me."))

        if not ctx .author ==ctx .guild .owner :
            if member ==ctx .guild .owner :
                return await ctx .reply (view=V2.simple("I cannot kick the server owner."))

            if ctx .author .top_role <=member .top_role :
                return await ctx .reply (view=V2.simple("You cannot kick a member with a higher or equal role."))

        if ctx .guild .me .top_role <=member .top_role :
            return await ctx .reply (view=V2.simple("I cannot kick a member with a higher or equal role."))

        if member not in ctx .guild .members :
            embed =discord .Embed (
            description =f"**Member Not Found:** The specified member does not exist in this server.",
            color =self .color
            )
            view =KickView (member ,ctx .author )
            message =await ctx.send(view=V2.from_view(embed, view))
            view .message =message
            return

        dm =await send_dm (member ,f"You have been kicked from **{ctx.guild.name}**. Reason: {reason}")
        dm_status ="Yes"if dm else "No"

        try :
            await member .kick (reason =audit_reason (f"Kicked by {ctx.author} | Reason: {reason}"))
        except discord .HTTPException :
            await retract_dm (dm )
            raise

        embed =discord .Embed (
        description =(
        f"**{E.MEMBERS} Target User:** [{member}](https://discord.com/users/{member.id})\n"
        f"{E.TAG} **User Mention:** {member.mention}\n"
        f"{E.TEXT} **Reason:** {reason}\n"
        f"{E.VERIFIED} **DM Sent:** {dm_status}"
        ),
        color =self .color
        )
        embed .set_author (name =f"Successfully Kicked {member.name}",icon_url =member .avatar .url if member .avatar else member .default_avatar .url )
        embed .add_field (name =f"{E.HAMMER} Moderator:",value =ctx .author .mention ,inline =False )
        embed .set_footer (text =f"Requested by {ctx.author}",icon_url =ctx .author .avatar .url if ctx .author .avatar else ctx .author .default_avatar .url )
        embed .timestamp =discord .utils .utcnow ()

        view =KickView (member ,ctx .author )
        message =await ctx.send(view=V2.from_view(embed, view))
        view .message =message
