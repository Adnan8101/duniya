import discord
from discord .ext import commands
from discord import ui
from utils.emojis import E
from core.v2 import V2

class LockUnlockView (ui .View ):
    def __init__ (self ,channel ,author ,ctx ):
        super ().__init__ (timeout =120 )
        self .channel =channel
        self .author =author
        self .ctx =ctx
        self .message =None

    async def interaction_check (self ,interaction :discord .Interaction )->bool :
        if interaction .user !=self .author :
            await interaction .response .send_message (view=V2.simple("You are not allowed to interact with this!"),ephemeral =True )
            return False
        return True

    async def on_timeout (self ):
        for item in self .children :
            if item .label !="Delete":
                item .disabled =True
        if self .message :
            try :
                await self .message .edit(content=None, view=V2.refresh(self))
            except Exception as e :
                pass

    @ui .button (label ="Unlock",style =discord .ButtonStyle .success )
    async def unlock (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        await self .channel .set_permissions (interaction .guild .default_role ,send_messages =True )
        await interaction .response .send_message (view=V2.simple(f"{E.UNLOCK} {self.channel.mention} has been unlocked."),ephemeral =True )

        embed =discord .Embed (
        description =f"{E.HASHTAG} **Channel**: {self.channel.mention}\n{E.VERIFIED} **Status**: Unlocked\n{E.TEXT} **Reason:** Unlock request by {self.author}",
        color =0x000000
        )
        embed .add_field (name =f"{E.HAMMER} **Moderator:**",value =self .ctx .author .mention ,inline =False )
        embed .set_author (name =f"Successfully Unlocked {self.channel.name}",icon_url ="https://i.ibb.co/TxtQNnyH/2400e46b-9674-4142-b2dc-73244e769c3b.png")
        await self.message.edit(content=None, view=V2.from_view(embed, self))

        for item in self .children :
            if item .label !="Delete":
                item .disabled =True
        await self .message .edit(content=None, view=V2.refresh(self))

    @ui .button (style =discord .ButtonStyle .gray ,emoji =E.DELETE)
    async def delete (self ,interaction :discord .Interaction ,button :discord .ui .Button ):
        await interaction .message .delete ()

class Lock (commands .Cog ):
    def __init__ (self ,bot ):
        self .bot =bot
        self .color =discord .Color .from_rgb (0 ,0 ,0 )

    @commands .hybrid_command (
    name ="lock",
    help ="Locks a channel to prevent sending messages.",
    usage ="lock <channel>",
    aliases =["lockchannel"])
    @commands .has_permissions (manage_roles =True )
    @commands .bot_has_permissions (manage_roles =True )
    async def lock_command (self ,ctx ,channel :discord .TextChannel =None ):
        channel =channel or ctx .channel
        if channel .permissions_for (ctx .guild .default_role ).send_messages is False :
            embed =discord .Embed (
            description =f"**{E.HASHTAG} Channel**: {channel.mention}\n{E.VERIFIED} **Status**: Already Locked",
            color =self .color
            )
            embed .set_author (name =f"{channel.name} is Already Locked",icon_url ="https://i.ibb.co/TxtQNnyH/2400e46b-9674-4142-b2dc-73244e769c3b.png")
            embed .set_footer (text =f"Requested by {ctx.author}",icon_url =ctx .author .display_avatar .url )
            view =LockUnlockView (channel =channel ,author =ctx .author ,ctx =ctx )
            message =await ctx.send(view=V2.from_view(embed, view))
            view .message =message
            return

        await channel .set_permissions (ctx .guild .default_role ,send_messages =False )

        embed =discord .Embed (
        description =f"{E.HASHTAG} **Channel**: {channel.mention}\n{E.VERIFIED} **Status**: Locked\n{E.TEXT} **Reason:** Lock request by {ctx.author}",
        color =self .color
        )
        embed .add_field (name =f"{E.HAMMER} **Moderator:**",value =ctx .author .mention ,inline =False )
        embed .set_author (name =f"Successfully Locked {channel.name}",icon_url ="https://i.ibb.co/TxtQNnyH/2400e46b-9674-4142-b2dc-73244e769c3b.png")
        embed .set_footer (text =f"Requested by {ctx.author}",icon_url =ctx .author .display_avatar .url )
        view =LockUnlockView (channel =channel ,author =ctx .author ,ctx =ctx )
        message =await ctx.send(view=V2.from_view(embed, view))
        view .message =message
